"""CLI entrypoint for the local web application."""

from app.config import load_settings
from app.web import run_server


def main() -> None:
    run_server(load_settings())


if __name__ == "__main__":
    main()

