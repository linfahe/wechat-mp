"""Local session authentication for the management UI."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from http.cookies import SimpleCookie


SESSION_COOKIE_NAME = "wechat_mp_session"


@dataclass(frozen=True)
class Session:
    username: str
    expires_at: float


class SessionManager:
    def __init__(self, secret: str, ttl_seconds: int = 24 * 60 * 60):
        self.secret = secret.encode("utf-8")
        self.ttl_seconds = ttl_seconds
        self._sessions: dict[str, Session] = {}

    def _sign(self, nonce: str) -> str:
        digest = hmac.new(self.secret, nonce.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{nonce}.{digest}"

    def create(self, username: str) -> str:
        nonce = secrets.token_urlsafe(32)
        token = self._sign(nonce)
        self._sessions[token] = Session(username, time.time() + self.ttl_seconds)
        return token

    def get_username(self, token: str | None) -> str | None:
        if not token:
            return None
        session = self._sessions.get(token)
        if session is None:
            return None
        if session.expires_at <= time.time():
            self._sessions.pop(token, None)
            return None
        nonce, _, signature = token.partition(".")
        if not nonce or not hmac.compare_digest(self._sign(nonce).split(".", 1)[1], signature):
            self._sessions.pop(token, None)
            return None
        return session.username

    def destroy(self, token: str | None) -> None:
        if token:
            self._sessions.pop(token, None)

    @staticmethod
    def read_cookie(cookie_header: str | None) -> str | None:
        if not cookie_header:
            return None
        cookie = SimpleCookie()
        cookie.load(cookie_header)
        morsel = cookie.get(SESSION_COOKIE_NAME)
        return morsel.value if morsel else None

    @staticmethod
    def build_cookie(token: str, max_age: int = 24 * 60 * 60) -> str:
        return f"{SESSION_COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}"

    @staticmethod
    def clear_cookie() -> str:
        return f"{SESSION_COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"

