"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Load a small, dependency-free subset of dotenv syntax."""

    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    appid: str
    appsecret: str
    login_username: str
    login_password: str
    session_secret: str
    host: str
    port: int
    database_path: Path
    wechat_api_base_url: str
    request_timeout: float

    @property
    def has_wechat_credentials(self) -> bool:
        return bool(self.appid and self.appsecret)

    @property
    def masked_appid(self) -> str:
        if not self.appid:
            return ""
        if len(self.appid) <= 6:
            return "***"
        return f"{self.appid[:3]}***{self.appid[-3:]}"


def load_settings(base_dir: Path | None = None) -> Settings:
    root = (base_dir or Path.cwd()).resolve()
    _load_dotenv(root / ".env")
    database_path = Path(os.getenv("DATABASE_PATH", "data/wechat_mp.sqlite3"))
    if not database_path.is_absolute():
        database_path = root / database_path
    return Settings(
        appid=os.getenv("WECHAT_APPID", "").strip(),
        appsecret=os.getenv("WECHAT_APPSECRET", "").strip(),
        login_username=os.getenv("APP_USERNAME", "admin").strip(),
        login_password=os.getenv("APP_PASSWORD", "change-me").strip(),
        session_secret=os.getenv("APP_SESSION_SECRET", "local-development-secret").strip(),
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=int(os.getenv("APP_PORT", "8000")),
        database_path=database_path,
        wechat_api_base_url=os.getenv("WECHAT_API_BASE_URL", "https://api.weixin.qq.com").rstrip("/"),
        request_timeout=float(os.getenv("WECHAT_REQUEST_TIMEOUT", "15")),
    )

