"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path


DEFAULT_ENV_FILE = ".env"


def project_root() -> Path:
    """Return the repository root directory."""

    return Path(__file__).resolve().parent.parent


def parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def resolve_local_host(host: str) -> str:
    """Convert wildcard bind addresses into a directly reachable local host."""

    cleaned = host.strip()
    if cleaned in {"", "0.0.0.0", "::", "[::]"}:
        return "127.0.0.1"
    return cleaned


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
    environ: MutableMapping[str, str] | None = None,
) -> dict[str, str]:
    """Load a dotenv file into the target environment mapping and return loaded values."""

    target_env = os.environ if environ is None else environ
    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded
    blocked = set() if override else (protected_keys if protected_keys is not None else set(target_env))
    for line in path.read_text(encoding="utf-8").splitlines():
        parsed = parse_env_line(line)
        if parsed is None:
            continue
        key, value = parsed
        if override or key not in blocked:
            target_env[key] = value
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
    environment: str | None = None,
    explicit: list[str] | None = None,
    override: bool = False,
    *,
    environ: MutableMapping[str, str] | None = None,
) -> list[Path]:
    """Load resolved dotenv files into ``environ`` (defaults to ``os.environ``)."""

    target_env = os.environ if environ is None else environ
    paths = resolve_env_files(root, environment, explicit)
    initial_env_keys = set(target_env)
    loaded_paths: list[Path] = []
    for path in paths:
        if path.is_file():
            load_env_file(path, override=override, protected_keys=initial_env_keys, environ=target_env)
            loaded_paths.append(path)
    target_env.setdefault("APP_ENV", environment or "local")
    return loaded_paths


@dataclass(frozen=True)
class NgrokSettings:
    enabled: bool = True
    binary: str = "ngrok"
    config_path: str = ""
    url: str = ""
    authtoken: str = ""
    pooling_enabled: bool = False
    timeout: float = 15.0
    api_url: str = "http://127.0.0.1:4040/api/tunnels"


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
    dev_reload: bool = False
    ngrok: NgrokSettings = field(default_factory=NgrokSettings)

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

    @property
    def local_host(self) -> str:
        return resolve_local_host(self.host)

    @property
    def local_url(self) -> str:
        return f"http://{self.local_host}:{self.port}"

    @property
    def bind_url(self) -> str:
        return f"http://{self.host}:{self.port}"


def _parse_int(value: str, name: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"环境变量 {name} 必须是整数，收到 {value!r}") from exc


def _parse_float(value: str, name: str) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"环境变量 {name} 必须是数字，收到 {value!r}") from exc


def load_ngrok_settings(environ: Mapping[str, str] | None = None) -> NgrokSettings:
    env = os.environ if environ is None else environ
    return NgrokSettings(
        enabled=parse_bool(env.get("NGROK_ENABLED"), default=True),
        binary=(env.get("NGROK_BIN") or "ngrok").strip() or "ngrok",
        config_path=(env.get("NGROK_CONFIG") or "").strip(),
        url=(env.get("NGROK_URL") or "").strip(),
        authtoken=(env.get("NGROK_AUTHTOKEN") or "").strip(),
        pooling_enabled=parse_bool(env.get("NGROK_POOLING_ENABLED"), default=False),
        timeout=_parse_float(env.get("NGROK_TIMEOUT") or "15", "NGROK_TIMEOUT"),
        api_url=(env.get("NGROK_API_URL") or "http://127.0.0.1:4040/api/tunnels").strip(),
    )


def load_settings(
    base_dir: Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    load_dotenv: bool = True,
) -> Settings:
    root = (base_dir or project_root()).resolve()
    if environ is None:
        if load_dotenv and not parse_bool(os.environ.get("APP_ENV_MANAGED"), default=False):
            load_env_file(root / DEFAULT_ENV_FILE)
        env: Mapping[str, str] = os.environ
    else:
        env = environ

    database_path = Path(env.get("DATABASE_PATH") or "data/wechat_mp.sqlite3")
    if not database_path.is_absolute():
        database_path = root / database_path
    port = _parse_int(env.get("APP_PORT") or "8000", "APP_PORT")
    if not (0 <= port <= 65535):
        raise ValueError(f"环境变量 APP_PORT 必须在 0 到 65535 之间，收到 {port}")

    return Settings(
        appid=(env.get("WECHAT_APPID") or "").strip(),
        appsecret=(env.get("WECHAT_APPSECRET") or "").strip(),
        login_username=(env.get("APP_USERNAME") or "admin").strip(),
        login_password=(env.get("APP_PASSWORD") or "change-me").strip(),
        session_secret=(env.get("APP_SESSION_SECRET") or "local-development-secret").strip(),
        host=(env.get("APP_HOST") or "127.0.0.1").strip() or "127.0.0.1",
        port=port,
        database_path=database_path,
        wechat_api_base_url=(env.get("WECHAT_API_BASE_URL") or "https://api.weixin.qq.com").rstrip("/"),
        request_timeout=_parse_float(env.get("WECHAT_REQUEST_TIMEOUT") or "15", "WECHAT_REQUEST_TIMEOUT"),
        dev_reload=parse_bool(env.get("APP_DEV_RELOAD"), default=False),
        ngrok=load_ngrok_settings(env),
    )
