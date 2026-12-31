"""Dependency-free HTTP server for the local management UI."""

from __future__ import annotations

import hmac
import json
import mimetypes
import signal
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.auth import SessionManager
from app.config import Settings
from app.db import Database
from app.frontend import frontend_dist
from app.service import DraftService


DEV_RELOAD_PATH = "/__dev/events"
DEV_RELOAD_SNIPPET = (
    "<script>"
    "(function(){"
    "var current=null;"
    "var es=new EventSource('/__dev/events');"
    "es.addEventListener('version',function(e){"
    "if(current&&current!==e.data){window.location.reload();}"
    "current=e.data;"
    "});"
    "})();"
    "</script>"
)

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".map": "application/json; charset=utf-8",
}

SPA_PROTECTED_ROUTES = {
    "/dashboard",
    "/drafts",
    "/writing",
    "/publishing",
    "/settings",
}


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class AppState:
    def __init__(self, settings: Settings, frontend_path: Path | None = None):
        self.settings = settings
        self.database = Database(settings.database_path)
        self.draft_service = DraftService(settings, self.database)
        self.frontend_path = frontend_path or frontend_dist()
        self.sessions = SessionManager(settings.session_secret)
        self.dev_reload = settings.dev_reload
        self.boot_id = uuid.uuid4().hex[:12]
        self.shutdown_event = threading.Event()

    def live_version(self) -> str:
        index = self.frontend_path / "index.html"
        try:
            stat = index.stat()
            dist_version = f"{stat.st_mtime_ns}:{stat.st_size}"
        except FileNotFoundError:
            dist_version = "missing"
        return f"{self.boot_id}:{dist_version}"


def json_bytes(data: dict[str, Any]) -> bytes:
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


def guess_content_type(target: Path) -> str:
    suffix = target.suffix.lower()
    if suffix in CONTENT_TYPES:
        return CONTENT_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(target.name)
    if guessed:
        return f"{guessed}; charset=utf-8" if guessed.startswith("text/") else guessed
    return "application/octet-stream"


def inject_dev_reload_script(html_bytes: bytes) -> bytes:
    text = html_bytes.decode("utf-8")
    if "</body>" in text:
        updated = text.replace("</body>", f"{DEV_RELOAD_SNIPPET}</body>", 1)
    else:
        updated = text + DEV_RELOAD_SNIPPET
    return updated.encode("utf-8")


def make_handler(state: AppState):
    class RequestHandler(BaseHTTPRequestHandler):
        server_version = "WechatMP/0.1"

        def log_message(self, format: str, *args: Any) -> None:
            if getattr(self, "path", "").startswith(DEV_RELOAD_PATH):
                return
            print(f"[{self.log_date_time_string()}] {format % args}", flush=True)

        def send_bytes(
            self,
            body: bytes,
            content_type: str,
            status: int = 200,
            headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, data: dict[str, Any], status: int = 200, headers: dict[str, str] | None = None) -> None:
            self.send_bytes(json_bytes(data), "application/json; charset=utf-8", status, headers)

        def send_redirect(self, location: str, headers: dict[str, str] | None = None) -> None:
            response_headers = {"Location": location, **(headers or {})}
            self.send_bytes(b"", "text/plain; charset=utf-8", 303, response_headers)

        def current_user(self) -> str | None:
            token = state.sessions.read_cookie(self.headers.get("Cookie"))
            return state.sessions.get_username(token)

        def require_auth(self, api: bool = False) -> str | None:
            username = self.current_user()
            if username:
                return username
            if api:
                self.send_json({"ok": False, "message": "未登录，请先登录"}, 401)
            else:
                self.send_redirect("/login")
            return None

        def resolve_frontend_file(self, relative_path: str) -> Path | None:
            target = (state.frontend_path / relative_path).resolve()
            root = state.frontend_path.resolve()
            if root not in target.parents and target != root:
                return None
            return target

        def serve_frontend(self, relative_path: str = "index.html") -> None:
            target = self.resolve_frontend_file(relative_path)
            if target is None:
                self.send_json({"ok": False, "message": "Not found"}, 404)
                return
            if not target.is_file():
                self.send_json(
                    {
                        "ok": False,
                        "message": "前端构建产物不存在，请运行 npm --prefix frontend run build",
                    },
                    503,
                )
                return
            body = target.read_bytes()
            if relative_path == "index.html" and state.dev_reload:
                body = inject_dev_reload_script(body)
            self.send_bytes(body, guess_content_type(target), headers={"Cache-Control": "no-cache"})

        def serve_dev_events(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            last_version = state.live_version()
            try:
                self.wfile.write(f"event: version\ndata: {last_version}\n\n".encode("utf-8"))
                self.wfile.flush()
                heartbeat_ticks = 0
                while not state.shutdown_event.wait(0.4):
                    current = state.live_version()
                    if current != last_version:
                        last_version = current
                        self.wfile.write(f"event: version\ndata: {current}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        heartbeat_ticks = 0
                    else:
                        heartbeat_ticks += 1
                        if heartbeat_ticks >= 30:
                            self.wfile.write(b": keep-alive\n\n")
                            self.wfile.flush()
                            heartbeat_ticks = 0
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/health":
                self.send_json({"ok": True, "service": "wechat-mp", "port": state.settings.port})
                return
            if path == DEV_RELOAD_PATH and state.dev_reload:
                self.serve_dev_events()
                return
            if path == "/login":
                if self.current_user():
                    self.send_redirect("/dashboard")
                else:
                    self.serve_frontend()
                return
            if path == "/logout":
                token = state.sessions.read_cookie(self.headers.get("Cookie"))
                state.sessions.destroy(token)
                self.send_redirect("/login", {"Set-Cookie": state.sessions.clear_cookie()})
                return
            if path.startswith("/assets/"):
                self.serve_frontend(path.removeprefix("/"))
                return
            if path == "/":
                self.send_redirect("/dashboard" if self.current_user() else "/login")
                return

            if path in SPA_PROTECTED_ROUTES:
                if self.require_auth():
                    self.serve_frontend()
                return

            if path.startswith("/api/"):
                username = self.require_auth(api=True)
                if not username:
                    return
                if path == "/api/config":
                    self.send_json(
                        {
                            "ok": True,
                            "user": username,
                            "has_wechat_credentials": state.settings.has_wechat_credentials,
                            "appid": state.settings.masked_appid,
                            "database_path": str(state.settings.database_path),
                        }
                    )
                    return
                if path == "/api/drafts/local":
                    self.send_json({"ok": True, "items": state.database.list_drafts()})
                    return
                if path == "/api/logs":
                    self.send_json({"ok": True, "items": state.database.list_logs()})
                    return

            static_relative = path.lstrip("/")
            if static_relative and "/" not in static_relative:
                candidate = self.resolve_frontend_file(static_relative)
                if candidate is not None and candidate.is_file():
                    self.serve_frontend(static_relative)
                    return

            self.send_json({"ok": False, "message": "Not found"}, 404)

        def read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length", "0"))
            return self.rfile.read(length) if length else b""

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if path in {"/login", "/api/login"}:
                self.handle_login()
                return
            if path in {"/logout", "/api/logout"}:
                token = state.sessions.read_cookie(self.headers.get("Cookie"))
                state.sessions.destroy(token)
                self.send_json(
                    {"ok": True},
                    headers={"Set-Cookie": state.sessions.clear_cookie()},
                )
                return
            if path != "/api/wechat/drafts/batchget":
                self.send_json({"ok": False, "message": "Not found"}, 404)
                return
            username = self.require_auth(api=True)
            if not username:
                return
            try:
                raw = self.read_body() or b"{}"
                payload = json.loads(raw.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("请求体必须是 JSON 对象")
                offset = int(payload.get("offset", 0))
                count = int(payload.get("count", 1))
                no_content = int(payload.get("no_content", 1))
                result = state.draft_service.check_and_fetch(offset, count, no_content)
                self.send_json(result, 200 if result.get("ok") else 400)
            except (ValueError, json.JSONDecodeError) as exc:
                self.send_json({"ok": False, "stage": "request", "message": str(exc)}, 400)

        def handle_login(self) -> None:
            raw = self.read_body()
            content_type = self.headers.get("Content-Type", "")
            try:
                if "application/json" in content_type:
                    payload = json.loads(raw.decode("utf-8") or "{}")
                else:
                    form = parse_qs(raw.decode("utf-8"), keep_blank_values=True)
                    payload = {key: values[0] for key, values in form.items()}
                username = str(payload.get("username") or "")
                password = str(payload.get("password") or "")
            except (ValueError, json.JSONDecodeError):
                username = password = ""
            valid = hmac.compare_digest(username, state.settings.login_username) and hmac.compare_digest(
                password, state.settings.login_password
            )
            if not valid:
                message = "用户名或密码错误"
                if "application/json" in content_type:
                    self.send_json({"ok": False, "message": message}, 401)
                else:
                    self.send_redirect("/login")
                return
            token = state.sessions.create(username)
            cookie = state.sessions.build_cookie(token)
            if "application/json" in content_type:
                self.send_json({"ok": True, "username": username}, headers={"Set-Cookie": cookie})
            else:
                self.send_redirect("/dashboard", {"Set-Cookie": cookie})

    return RequestHandler


def run_server(settings: Settings) -> None:
    state = AppState(settings)
    try:
        server = ReusableThreadingHTTPServer((settings.host, settings.port), make_handler(state))
    except OSError as exc:
        raise SystemExit(
            f"[server] 无法监听 {settings.bind_url}（APP_PORT={settings.port} 可能已被占用）: {exc}"
        ) from exc

    def handle_stop_signal(_signum: int, _frame: Any) -> None:
        state.shutdown_event.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, handle_stop_signal)

    actual_port = server.server_address[1]
    local_url = f"http://{settings.local_host}:{actual_port}"
    print(f"[server] 本地访问地址: {local_url}", flush=True)
    if settings.host != settings.local_host:
        print(f"[server] 服务监听地址: http://{settings.host}:{actual_port}", flush=True)
    print(f"[server] SQLite 数据库: {settings.database_path}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[server] Stopping server", flush=True)
    finally:
        state.shutdown_event.set()
        server.server_close()
