"""Local development runner with default .env loading and auto-reload.

Examples
--------
python3 scripts/local_runner.py
python3 scripts/local_runner.py --no-reload
python3 scripts/local_runner.py --environment dev
python3 scripts/local_runner.py --env-file .env.personal --target scripts.job:main
python3 scripts/local_runner.py --no-reload --target ./scripts/check_draft_permission.py:main
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import importlib.util
import inspect
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any


DEFAULT_TARGET = "app.main:main"
DEFAULT_ENV_FILE = ".env"
IGNORED_WATCH_PARTS = {".git", ".venv", "__pycache__", ".pytest_cache", "data"}
FRONTEND_WATCH_FILES = ("package.json", "package-lock.json", "vite.config.js", "index.html")


def parse_env_line(line: str) -> tuple[str, str] | None:
    """Parse one dotenv line without expanding shell syntax."""

    text = line.strip()
    if not text or text.startswith("#"):
        return None
    if text.startswith("export "):
        text = text[7:].lstrip()
    if "=" not in text:
        return None
    key, value = text.split("=", 1)
    key = key.strip()
    if not key:
        return None
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1]
    return key, value


def load_env_file(
    path: Path,
    *,
    override: bool = False,
    protected_keys: set[str] | None = None,
) -> dict[str, str]:
    """Load a dotenv file into ``os.environ`` and return loaded values."""

    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded
    blocked = set() if override else (protected_keys if protected_keys is not None else set(os.environ))
    for line in path.read_text(encoding="utf-8").splitlines():
        parsed = parse_env_line(line)
        if parsed is None:
            continue
        key, value = parsed
        if override or key not in blocked:
            os.environ[key] = value
            loaded[key] = value
    return loaded


def resolve_env_files(
    root: Path,
    environment: str | None = None,
    explicit: list[str] | None = None,
) -> list[Path]:
    """Resolve dotenv files in low-to-high precedence order.

    Defaults to ``<root>/.env``. When ``explicit`` is given, those files are
    used directly; otherwise, when ``environment`` is specified, layered
    environment files are returned in precedence order.
    """

    if explicit:
        paths = [Path(item) for item in explicit]
        return [path if path.is_absolute() else root / path for path in paths]
    if not environment:
        return [root / DEFAULT_ENV_FILE]
    candidates = [
        root / DEFAULT_ENV_FILE,
        root / f".env.{environment}",
        root / ".env.local",
        root / f".env.{environment}.local",
    ]
    deduped: list[Path] = []
    for path in candidates:
        if path not in deduped:
            deduped.append(path)
    return deduped


def load_environment(
    root: Path,
    environment: str | None,
    explicit: list[str],
    override: bool,
) -> list[Path]:
    paths = resolve_env_files(root, environment, explicit)
    initial_env_keys = set(os.environ)
    loaded_paths: list[Path] = []
    for path in paths:
        if path.is_file():
            load_env_file(path, override=override, protected_keys=initial_env_keys)
            loaded_paths.append(path)
    os.environ.setdefault("APP_ENV", environment or "local")
    return loaded_paths


def split_target(target: str) -> tuple[str, str]:
    if ":" not in target:
        return target, "main"
    module_name, function_name = target.rsplit(":", 1)
    if not module_name or not function_name:
        raise ValueError(f"目标格式应为 module:callable，收到 {target!r}")
    return module_name, function_name


def load_target(target: str, root: Path) -> Any:
    module_name, function_name = split_target(target)
    if module_name.endswith(".py") or "/" in module_name:
        module_path = Path(module_name)
        if not module_path.is_absolute():
            module_path = root / module_path
        module_path = module_path.resolve()
        module_spec = importlib.util.spec_from_file_location("local_runner_dynamic_module", module_path)
        if module_spec is None or module_spec.loader is None:
            raise ImportError(f"无法加载代码文件 {module_path}")
        module = importlib.util.module_from_spec(module_spec)
        sys.modules[module_spec.name] = module
        module_spec.loader.exec_module(module)
    else:
        module = importlib.import_module(module_name)
    try:
        return getattr(module, function_name)
    except AttributeError as exc:
        raise AttributeError(f"目标 {target!r} 中没有可调用对象 {function_name!r}") from exc


def invoke_target(target: str, root: Path) -> int:
    sys.path.insert(0, str(root)) if str(root) not in sys.path else None
    callable_target = load_target(target, root)
    if not callable(callable_target):
        raise TypeError(f"目标 {target!r} 不是可调用对象")
    original_argv = sys.argv
    sys.argv = [target]
    try:
        result = callable_target()
    finally:
        sys.argv = original_argv
    if inspect.isawaitable(result):
        result = asyncio.run(result)
    if isinstance(result, int):
        return result
    return 0


def collect_watch_files(root: Path, env_paths: list[Path] | None = None) -> dict[Path, int]:
    files: dict[Path, int] = {}
    for path in root.rglob("*.py"):
        if any(part in IGNORED_WATCH_PARTS for part in path.parts):
            continue
        try:
            files[path] = path.stat().st_mtime_ns
        except FileNotFoundError:
            continue
    for path in env_paths or []:
        try:
            files[path] = path.stat().st_mtime_ns
        except FileNotFoundError:
            continue
    frontend_root = root / "frontend"
    for relative in FRONTEND_WATCH_FILES:
        path = frontend_root / relative
        try:
            files[path] = path.stat().st_mtime_ns
        except FileNotFoundError:
            continue
    source_root = frontend_root / "src"
    if source_root.is_dir():
        for path in source_root.rglob("*"):
            if not path.is_file():
                continue
            try:
                files[path] = path.stat().st_mtime_ns
            except FileNotFoundError:
                continue
    return files


def find_watch_changes(previous: dict[Path, int], current: dict[Path, int]) -> list[Path]:
    changed = [
        path
        for path in set(previous) | set(current)
        if previous.get(path) != current.get(path)
    ]
    return sorted(changed)


def has_watch_changes(previous: dict[Path, int], current: dict[Path, int]) -> bool:
    return previous != current


def run_worker(target: str, root: Path) -> int:
    try:
        return invoke_target(target, root)
    except KeyboardInterrupt:
        return 130


def run_reloader(args: argparse.Namespace, root: Path) -> int:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker",
        "--target",
        args.target,
        "--root",
        str(root),
    ]
    if args.environment:
        command.extend(["--environment", args.environment])
    for env_file in args.env_file or []:
        command.extend(["--env-file", env_file])
    if args.override:
        command.append("--override")
    if args.no_env:
        command.append("--no-env")
    env_paths = [] if args.no_env else resolve_env_files(root, args.environment, args.env_file or [])
    previous_files = collect_watch_files(root, env_paths)
    child: subprocess.Popen[bytes] | None = None

    def start_child() -> subprocess.Popen[bytes]:
        print(f"[local-runner] starting {args.target}", flush=True)
        return subprocess.Popen(command, cwd=root, env=os.environ.copy())

    def stop_child() -> None:
        nonlocal child
        if child is None or child.poll() is not None:
            return
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()

    def stop_from_signal(_signum: int, _frame: Any) -> None:
        stop_child()
        raise SystemExit(130)

    signal.signal(signal.SIGINT, stop_from_signal)
    signal.signal(signal.SIGTERM, stop_from_signal)
    try:
        child = start_child()
        while True:
            try:
                return child.wait(timeout=args.interval)
            except subprocess.TimeoutExpired:
                pass
            current_files = collect_watch_files(root, env_paths)
            changed = find_watch_changes(previous_files, current_files)
            if changed:
                changed_display = ", ".join(
                    str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
                    for path in changed[:3]
                )
                if len(changed) > 3:
                    changed_display += f" (+{len(changed) - 3})"
                print(f"[local-runner] detected change ({changed_display}), restarting", flush=True)
                stop_child()
                previous_files = current_files
                child = start_child()
    finally:
        stop_child()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="默认加载 .env 并以热更新模式动态运行本地 Python 入口")
    parser.add_argument("--target", default=DEFAULT_TARGET, help="入口，格式为 module:callable，默认 app.main:main")
    parser.add_argument("--root", default=".", help="项目根目录，默认当前目录")
    parser.add_argument(
        "--environment",
        default=None,
        help="可选环境名（如 dev、test），未指定时默认仅加载根目录 .env",
    )
    parser.add_argument(
        "--env-file",
        action="append",
        help="显式指定 dotenv 文件（默认 .env），可重复传入",
    )
    parser.add_argument("--override", action="store_true", help="dotenv 变量覆盖已有系统环境变量")
    parser.add_argument("--no-env", action="store_true", help="不加载 dotenv 文件")
    parser.add_argument(
        "--reload",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="监控 Python 与环境文件并自动重启入口（默认开启，可用 --no-reload 关闭）",
    )
    parser.add_argument("--interval", type=float, default=0.8, help="reload 检查间隔，单位为秒")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"项目根目录不存在: {root}")
    if args.worker or not args.reload:
        if not args.no_env:
            loaded_paths = load_environment(root, args.environment, args.env_file or [], args.override)
            print(
                "[local-runner] env files: " + (", ".join(str(path) for path in loaded_paths) if loaded_paths else "none"),
                flush=True,
            )
        return run_worker(args.target, root)
    return run_reloader(args, root)


if __name__ == "__main__":
    raise SystemExit(main())

