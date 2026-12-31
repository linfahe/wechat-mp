"""CLI entrypoint for the local web application."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in {None, ""}:
    root = str(Path(__file__).resolve().parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)

from app.config import load_settings
from app.frontend import ensure_frontend_build
from app.web import run_server


def main() -> None:
    try:
        settings = load_settings()
    except ValueError as exc:
        raise SystemExit(f"[config] {exc}") from exc
    try:
        ensure_frontend_build()
    except RuntimeError as exc:
        raise SystemExit(f"[frontend] {exc}") from exc
    run_server(settings)


if __name__ == "__main__":
    main()
