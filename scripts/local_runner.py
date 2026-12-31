"""Local development runner with default .env loading, auto-reload, and ngrok tunnel.

Examples
--------
python3 scripts/local_runner.py
python3 scripts/local_runner.py --no-ngrok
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
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import (  # noqa: E402
    DEFAULT_ENV_FILE,
    NgrokSettings,
    Settings,
    load_env_file,
    load_environment,
    load_settings,
    parse_env_line,
    project_root,
    resolve_env_files,
)
from app.frontend import ensure_frontend_build  # noqa: E402
from app.tunnel import NgrokTunnel, TunnelResult  # noqa: E402


DEFAULT_TARGET = "app.main:main"
WEB_TARGETS = {
    "app.main:main",
    "app.main",
    "app/main.py:main",
    "./app/main.py:main",
}
IGNORED_WATCH_PARTS = {".git", ".venv", "__pycache__", ".pytest_cache", "data", "node_modules", "dist"}
FRONTEND_WATCH_FILES = ("package.json", "package-lock.json", "vite.config.js", "index.html")


def is_web_target(target: str) -> bool:
    normalized = target.strip()
    return normalized in WEB_TARGETS or normalized.endswith("/app/main.py:main")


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
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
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


def is_frontend_path(path: Path, root: Path) -> bool:
    frontend_dir = (root / "frontend").resolve()
    resolved = path.resolve()
    return frontend_dir in resolved.parents or resolved == frontend_dir


def classify_watch_changes(
    changed: list[Path],
    root: Path,
    env_paths: list[Path] | None = None,
) -> tuple[bool, bool, bool]:
    """Return ``(backend_changed, env_changed, frontend_changed)`` flags."""

    resolved_env_paths = {path.resolve() for path in (env_paths or [])}
    backend_changed = False
    env_changed = False
    frontend_changed = False
    for path in changed:
        resolved = path.resolve()
        if resolved in resolved_env_paths:
            env_changed = True
        elif is_frontend_path(resolved, root):
            frontend_changed = True
        else:
            backend_changed = True
    return backend_changed, env_changed, frontend_changed


def resolve_runtime_settings(
    root: Path,
    *,
    environment: str | None = None,
    explicit: list[str] | None = None,
    override: bool = False,
    no_env: bool = False,
    ngrok_override: bool | None = None,
    web_target: bool = True,
) -> tuple[Settings, list[Path], bool]:
    """Compute effective runtime Settings without mutating parent ``os.environ``."""

    env_copy = os.environ.copy()
    loaded_paths: list[Path] = []
    if not no_env:
        loaded_paths = load_environment(
            root,
            environment=environment,
            explicit=explicit or [],
            override=override,
            environ=env_copy,
        )
    settings = load_settings(root, environ=env_copy, load_dotenv=False)
    if ngrok_override is not None:
        ngrok_enabled = ngrok_override
    else:
        ngrok_enabled = web_target and settings.ngrok.enabled
    return settings, loaded_paths, ngrok_enabled


def wait_for_port(
    host: str,
    port: int,
    *,
    timeout: float = 15.0,
    proc: subprocess.Popen[bytes] | None = None,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.3)
            if sock.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.15)
    return False


def format_access_banner(
    settings: Settings,
    env_paths: list[Path],
    tunnel_result: TunnelResult | None,
    *,
    reload_enabled: bool,
    ngrok_enabled: bool,
) -> str:
    env_display = ", ".join(str(path) for path in env_paths) if env_paths else "none"
    lines = [
        "=" * 64,
        "WeChat MP 服务已就绪（前后端统一端口 APP_PORT）",
        f"  环境文件: {env_display}",
        f"  本地访问: {settings.local_url}",
    ]
    if settings.host != settings.local_host:
        lines.append(f"  监听地址: {settings.bind_url}")
    if ngrok_enabled:
        if tunnel_result and tunnel_result.ok:
            lines.append(f"  外网访问: {tunnel_result.public_url}  (ngrok)")
            if tunnel_result.inspect_url:
                lines.append(f"  ngrok 面板: {tunnel_result.inspect_url}")
        elif tunnel_result and tunnel_result.error:
            lines.append(f"  外网访问: 未启动（{tunnel_result.error}）")
        else:
            lines.append("  外网访问: 未启动")
    else:
        lines.append("  外网访问: 已关闭（使用 --ngrok 或 NGROK_ENABLED=1 开启）")
    reload_text = "已开启（Python / .env / Frontend 自动热更新）" if reload_enabled else "已关闭"
    lines.append(f"  热更新:   {reload_text}")
    lines.append("=" * 64)
    return "\n".join(lines)


def _tunnel_signature(settings: Settings, ngrok_enabled: bool) -> tuple[Any, ...]:
    ngrok: NgrokSettings = settings.ngrok
    return (
        ngrok_enabled,
        settings.local_host,
        settings.port,
        ngrok.binary,
        ngrok.config_path,
        ngrok.url,
        ngrok.authtoken,
        ngrok.pooling_enabled,
        ngrok.api_url,
    )


def _build_worker_command(args: argparse.Namespace, root: Path) -> list[str]:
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
    return command


def run_worker(target: str, root: Path) -> int:
    try:
        return invoke_target(target, root)
    except KeyboardInterrupt:
        return 130


def run_supervisor(args: argparse.Namespace, root: Path) -> int:
    web_target = is_web_target(args.target)
    command = _build_worker_command(args, root)
    env_paths = [] if args.no_env else resolve_env_files(root, args.environment, args.env_file or [])
    previous_files = collect_watch_files(root, env_paths) if args.reload else {}

    child: subprocess.Popen[bytes] | None = None
    tunnel: NgrokTunnel | None = None
    tunnel_result: TunnelResult | None = None
    active_tunnel_sig: tuple[Any, ...] | None = None

    def worker_env() -> dict[str, str]:
        env = os.environ.copy()
        if args.reload and web_target:
            env["APP_DEV_RELOAD"] = "1"
        else:
            env.pop("APP_DEV_RELOAD", None)
        return env

    def stop_tunnel() -> None:
        nonlocal tunnel, tunnel_result, active_tunnel_sig
        if tunnel is not None:
            tunnel.stop()
            tunnel = None
        tunnel_result = None
        active_tunnel_sig = None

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

    def sync_tunnel_and_banner(force_banner: bool = False) -> None:
        nonlocal tunnel, tunnel_result, active_tunnel_sig
        if not web_target:
            return
        try:
            settings, loaded_paths, ngrok_enabled = resolve_runtime_settings(
                root,
                environment=args.environment,
                explicit=args.env_file or [],
                override=args.override,
                no_env=args.no_env,
                ngrok_override=args.ngrok,
                web_target=web_target,
            )
        except ValueError as exc:
            print(f"[local-runner] 配置错误: {exc}", flush=True)
            return

        if child is not None and not wait_for_port(settings.local_host, settings.port, timeout=20.0, proc=child):
            return

        new_sig = _tunnel_signature(settings, ngrok_enabled)
        tunnel_changed = new_sig != active_tunnel_sig
        if tunnel_changed:
            stop_tunnel()
            if ngrok_enabled:
                print(
                    f"[ngrok] 正在建立外网隧道 -> {settings.local_host}:{settings.port} ...",
                    flush=True,
                )
                tunnel = NgrokTunnel(settings.ngrok)
                tunnel_result = tunnel.start(settings.local_host, settings.port)
                if not tunnel_result.ok:
                    tunnel = None
            active_tunnel_sig = new_sig

        if force_banner or tunnel_changed:
            print(
                format_access_banner(
                    settings,
                    loaded_paths,
                    tunnel_result,
                    reload_enabled=args.reload,
                    ngrok_enabled=ngrok_enabled,
                ),
                flush=True,
            )
        else:
            public_note = f" | 外网: {tunnel_result.public_url}" if (tunnel_result and tunnel_result.ok) else ""
            print(f"[local-runner] 服务已重载 -> 本地: {settings.local_url}{public_note}", flush=True)

    def start_child(force_banner: bool = False) -> subprocess.Popen[bytes]:
        nonlocal child
        print(f"[local-runner] starting {args.target}", flush=True)
        child = subprocess.Popen(command, cwd=root, env=worker_env())
        sync_tunnel_and_banner(force_banner=force_banner)
        return child

    def stop_from_signal(_signum: int, _frame: Any) -> None:
        stop_tunnel()
        stop_child()
        raise SystemExit(130)

    signal.signal(signal.SIGINT, stop_from_signal)
    signal.signal(signal.SIGTERM, stop_from_signal)

    try:
        child = start_child(force_banner=True)
        if not args.reload:
            return child.wait()

        while True:
            try:
                return child.wait(timeout=args.interval)
            except subprocess.TimeoutExpired:
                pass
            current_files = collect_watch_files(root, env_paths)
            changed = find_watch_changes(previous_files, current_files)
            if not changed:
                continue
            changed_display = ", ".join(
                str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
                for path in changed[:3]
            )
            if len(changed) > 3:
                changed_display += f" (+{len(changed) - 3})"
            backend_changed, env_changed, frontend_changed = classify_watch_changes(changed, root, env_paths)
            previous_files = current_files

            if web_target and frontend_changed and not backend_changed and not env_changed and child.poll() is None:
                print(f"[local-runner] detected frontend change ({changed_display}), rebuilding bundle", flush=True)
                try:
                    ensure_frontend_build(root, force=True)
                    print("[local-runner] frontend rebuilt, connected browsers will refresh automatically", flush=True)
                except RuntimeError as exc:
                    print(f"[local-runner] frontend rebuild failed: {exc}", flush=True)
                continue

            print(f"[local-runner] detected change ({changed_display}), restarting", flush=True)
            stop_child()
            child = start_child(force_banner=env_changed)
    finally:
        stop_tunnel()
        stop_child()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="默认加载 .env、开启前后端自动热更新并通过 ngrok 暴露 APP_PORT 外网地址"
    )
    parser.add_argument("--target", default=DEFAULT_TARGET, help="入口，格式为 module:callable，默认 app.main:main")
    parser.add_argument("--root", default=str(project_root()), help="项目根目录，默认仓库根目录")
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
        help="监控 Python、前端源码与环境文件并自动热更新（默认开启，可用 --no-reload 关闭）",
    )
    parser.add_argument(
        "--ngrok",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="使用 ngrok 暴露 APP_PORT 到外网并打印外网地址（Web 服务默认跟随 NGROK_ENABLED=1，可用 --no-ngrok 关闭）",
    )
    parser.add_argument("--interval", type=float, default=0.6, help="reload 检查间隔，单位为秒")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"项目根目录不存在: {root}")
    if args.worker:
        os.environ["APP_ENV_MANAGED"] = "1"
        if not args.no_env:
            loaded_paths = load_environment(root, args.environment, args.env_file or [], args.override)
            print(
                "[local-runner] env files: " + (", ".join(str(path) for path in loaded_paths) if loaded_paths else "none"),
                flush=True,
            )
        return run_worker(args.target, root)

    if not args.reload and not is_web_target(args.target) and args.ngrok is not True:
        os.environ["APP_ENV_MANAGED"] = "1"
        if not args.no_env:
            loaded_paths = load_environment(root, args.environment, args.env_file or [], args.override)
            print(
                "[local-runner] env files: " + (", ".join(str(path) for path in loaded_paths) if loaded_paths else "none"),
                flush=True,
            )
        return run_worker(args.target, root)

    return run_supervisor(args, root)


if __name__ == "__main__":
    raise SystemExit(main())
