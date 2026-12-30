"""SQLite persistence for fetched drafts and API diagnostics."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS drafts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    media_id TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL DEFAULT '',
                    author TEXT NOT NULL DEFAULT '',
                    digest TEXT NOT NULL DEFAULT '',
                    content_url TEXT NOT NULL DEFAULT '',
                    update_time INTEGER,
                    raw_json TEXT NOT NULL,
                    fetched_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS api_request_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    operation TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    error_code INTEGER,
                    error_message TEXT NOT NULL DEFAULT '',
                    request_json TEXT NOT NULL DEFAULT '{}',
                    response_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                """
            )

    def save_drafts(self, items: list[dict[str, Any]]) -> int:
        saved = 0
        with self.connect() as connection:
            for item in items:
                content = item.get("content") or {}
                news_items = content.get("news_item") or []
                first = news_items[0] if news_items else {}
                media_id = str(item.get("media_id") or "")
                if not media_id:
                    continue
                connection.execute(
                    """
                    INSERT INTO drafts
                        (media_id, title, author, digest, content_url, update_time, raw_json, fetched_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(media_id) DO UPDATE SET
                        title=excluded.title,
                        author=excluded.author,
                        digest=excluded.digest,
                        content_url=excluded.content_url,
                        update_time=excluded.update_time,
                        raw_json=excluded.raw_json,
                        fetched_at=excluded.fetched_at
                    """,
                    (
                        media_id,
                        str(first.get("title") or ""),
                        str(first.get("author") or ""),
                        str(first.get("digest") or ""),
                        str(first.get("url") or ""),
                        item.get("update_time"),
                        json.dumps(item, ensure_ascii=False),
                        utc_now(),
                    ),
                )
                saved += 1
        return saved

    def log_request(
        self,
        operation: str,
        success: bool,
        request_data: dict[str, Any] | None = None,
        response_data: dict[str, Any] | None = None,
        error_code: int | None = None,
        error_message: str = "",
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO api_request_logs
                    (operation, success, error_code, error_message, request_json, response_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    operation,
                    int(success),
                    error_code,
                    error_message,
                    json.dumps(request_data or {}, ensure_ascii=False),
                    json.dumps(response_data or {}, ensure_ascii=False),
                    utc_now(),
                ),
            )

    def list_drafts(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM drafts ORDER BY update_time DESC, id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def list_logs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM api_request_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

