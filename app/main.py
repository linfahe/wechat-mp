"""CLI entrypoint for the local web application."""

from app.config import load_settings
from app.frontend import ensure_frontend_build
from app.web import run_server


def main() -> None:
    settings = load_settings()
    try:
        ensure_frontend_build()
    except RuntimeError as exc:
        raise SystemExit(f"[frontend] {exc}") from exc
    run_server(settings)


if __name__ == "__main__":
    main()

