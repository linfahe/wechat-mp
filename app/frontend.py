"""Build and locate the React frontend used by the single-port server."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from app.config import project_root as default_project_root


def frontend_root(project_root: Path | None = None) -> Path:
    return (project_root or default_project_root()) / "frontend"


def frontend_dist(project_root: Path | None = None) -> Path:
    return frontend_root(project_root) / "dist"


def frontend_dist_version(project_root: Path | None = None) -> str:
    """Return a lightweight version fingerprint for the built frontend bundle."""

    index = frontend_dist(project_root) / "index.html"
    try:
        stat = index.stat()
    except FileNotFoundError:
        return "missing"
    return f"{stat.st_mtime_ns}:{stat.st_size}"


def _source_files(root: Path) -> list[Path]:
    files = [root / "package.json", root / "package-lock.json", root / "vite.config.js", root / "index.html"]
    source_dir = root / "src"
    if source_dir.is_dir():
        files.extend(path for path in source_dir.rglob("*") if path.is_file())
    return [path for path in files if path.is_file()]


def needs_build(project_root: Path | None = None) -> bool:
    root = frontend_root(project_root)
    index = frontend_dist(project_root) / "index.html"
    if not index.is_file():
        return True
    built_at = index.stat().st_mtime_ns
    return any(path.stat().st_mtime_ns > built_at for path in _source_files(root))


def ensure_frontend_build(project_root: Path | None = None, *, force: bool = False) -> Path:
    resolved_root = (project_root or default_project_root()).resolve()
    root = frontend_root(resolved_root)
    dist = frontend_dist(resolved_root)
    if not force and not needs_build(resolved_root):
        return dist
    if os.getenv("FRONTEND_AUTO_BUILD", "1").strip().lower() in {"0", "false", "no"}:
        if (dist / "index.html").is_file() and force:
            return dist
        raise RuntimeError(
            "React 前端尚未构建，请运行 'npm --prefix frontend install && npm --prefix frontend run build'"
        )
    npm = shutil.which("npm")
    if npm is None:
        raise RuntimeError(
            "找不到 npm，无法构建 React 前端。请安装 Node.js 20.19+，"
            "再运行 'npm --prefix frontend install && npm --prefix frontend run build'"
        )
    if not (root / "node_modules").is_dir():
        raise RuntimeError(
            "前端依赖未安装，请先运行 'npm --prefix frontend install'，"
            "再重新启动服务"
        )
    print("[frontend] building React + Ant Design bundle", flush=True)
    try:
        subprocess.run(
            [npm, "--prefix", str(root), "run", "build"],
            cwd=resolved_root,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"React 前端构建失败，退出码 {exc.returncode}") from exc
    if not (dist / "index.html").is_file():
        raise RuntimeError("React 前端构建完成但没有生成 frontend/dist/index.html")
    return dist
