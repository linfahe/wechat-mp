"""Dependency-free HTTP server for the local management UI."""

from __future__ import annotations

import hmac
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.auth import SessionManager
from app.config import Settings
from app.db import Database
from app.service import DraftService


class AppState:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.database = Database(settings.database_path)
        self.draft_service = DraftService(settings, self.database)
        self.template_dir = Path(__file__).parent / "templates"
        self.static_path = Path(__file__).parent / "static"
        self.sessions = SessionManager(settings.session_secret)


def json_bytes(data: dict[str, Any]) -> bytes:
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


def render_file(path: Path, replacements: dict[str, str] | None = None) -> bytes:
    content = path.read_text(encoding="utf-8")
    for key, value in (replacements or {}).items():
        content = content.replace("{{" + key + "}}", value)
    return content.encode("utf-8")


def make_handler(state: AppState):
    class RequestHandler(BaseHTTPRequestHandler):
        server_version = "WechatMP/0.1"

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[{self.log_date_time_string()}] {format % args}")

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

        def render_login(self, error: str = "", status: int = 200) -> None:
            self.send_bytes(
                render_file(state.template_dir / "login.html", {"ERROR": html.escape(error)}),
                "text/html; charset=utf-8",
                status,
            )

        def render_app_page(self, page: str, username: str) -> None:
            page_names = {
                "dashboard": ("微信公众号工作台", "dashboard_content.html"),
                "drafts": ("草稿箱", "drafts_content.html"),
                "writing": ("AI 写作", "writing_content.html"),
                "publishing": ("发布管理", "publishing_content.html"),
                "settings": ("系统设置", "settings_content.html"),
            }
            title, content_name = page_names[page]
            active = {
                "DASHBOARD_ACTIVE": "active" if page == "dashboard" else "",
                "DRAFTS_ACTIVE": "active" if page == "drafts" else "",
                "WRITING_ACTIVE": "active" if page == "writing" else "",
                "PUBLISHING_ACTIVE": "active" if page == "publishing" else "",
                "SETTINGS_ACTIVE": "active" if page == "settings" else "",
            }
            content = render_file(state.template_dir / content_name).decode("utf-8")
            replacements = {
                **active,
                "PAGE_TITLE": html.escape(title),
                "USERNAME": html.escape(username),
                "CONTENT": content,
            }
            self.send_bytes(
                render_file(state.template_dir / "layout.html", replacements),
                "text/html; charset=utf-8",
            )

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/health":
                self.send_json({"ok": True, "service": "wechat-mp"})
                return
            if path == "/login":
                username = self.current_user()
                if username:
                    self.send_redirect("/dashboard")
                else:
                    self.render_login()
                return
            if path == "/logout":
                token = state.sessions.read_cookie(self.headers.get("Cookie"))
                state.sessions.destroy(token)
                self.send_redirect("/login", {"Set-Cookie": state.sessions.clear_cookie()})
                return
            if path.startswith("/static/"):
                self.serve_static(path.removeprefix("/static/"))
                return
            if path == "/":
                self.send_redirect("/dashboard" if self.current_user() else "/login")
                return

            page = {
                "/dashboard": "dashboard",
                "/drafts": "drafts",
                "/writing": "writing",
                "/publishing": "publishing",
                "/settings": "settings",
            }.get(path)
            if page:
                username = self.require_auth()
                if username:
                    self.render_app_page(page, username)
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
            self.send_json({"ok": False, "message": "Not found"}, 404)

        def serve_static(self, relative_path: str) -> None:
            target = (state.static_path / relative_path).resolve()
            if state.static_path.resolve() not in target.parents or not target.is_file():
                self.send_json({"ok": False, "message": "Not found"}, 404)
                return
            content_type = "text/plain; charset=utf-8"
            if target.suffix == ".css":
                content_type = "text/css; charset=utf-8"
            elif target.suffix == ".js":
                content_type = "application/javascript; charset=utf-8"
            self.send_bytes(target.read_bytes(), content_type)

        def read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length", "0"))
            return self.rfile.read(length) if length else b""

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if path == "/login":
                self.handle_login()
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
                    self.render_login(message, 401)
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
    server = ThreadingHTTPServer((settings.host, settings.port), make_handler(state))
    print(f"Wechat MP server listening on http://{settings.host}:{settings.port}")
    print(f"SQLite database: {settings.database_path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server")
    finally:
        server.server_close()

