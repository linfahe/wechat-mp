"""SQLite persistence for fetched drafts and API diagnostics."""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.llm.client import mask_api_key, sanitize_headers


SENSITIVE_LOG_KEYS = {
    "access_token",
    "authorizer_access_token",
    "appsecret",
    "secret",
    "cookie",
    "set-cookie",
    "authorization",
    "password",
    "authtoken",
    "session_secret",
    "api_key",
    "apikey",
    "x-api-key",
    "x-goog-api-key",
    "openai_api_key",
    "anthropic_api_key",
}
MAX_LOG_STRING_LENGTH = 4000


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sanitize_log_payload(value: Any) -> Any:
    """Redact credentials and truncate huge strings before writing API logs."""

    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if key_text.lower() in SENSITIVE_LOG_KEYS:
                sanitized[key_text] = "***"
            else:
                sanitized[key_text] = sanitize_log_payload(item)
        return sanitized
    if isinstance(value, list):
        return [sanitize_log_payload(item) for item in value]
    if isinstance(value, str) and len(value) > MAX_LOG_STRING_LENGTH:
        return f"{value[:MAX_LOG_STRING_LENGTH]}...(truncated, {len(value)} chars)"
    return value


def _extract_news_items(raw_json: str) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(raw_json)
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, dict):
        return []
    content = parsed.get("content")
    if isinstance(content, dict) and isinstance(content.get("news_item"), list):
        return [item for item in content["news_item"] if isinstance(item, dict)]
    if isinstance(parsed.get("news_item"), list):
        return [item for item in parsed["news_item"] if isinstance(item, dict)]
    return []


def _has_article_content(news_items: list[dict[str, Any]]) -> bool:
    return any(bool(str(article.get("content") or "").strip()) for article in news_items)


def _merge_missing_content(
    incoming_items: list[dict[str, Any]], existing_items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Keep cached article HTML content when a no_content=1 batchget omits it."""

    if not incoming_items or not existing_items or len(incoming_items) != len(existing_items):
        return incoming_items
    merged: list[dict[str, Any]] = []
    for incoming, existing in zip(incoming_items, existing_items):
        item = dict(incoming)
        if not str(item.get("content") or "").strip() and str(existing.get("content") or "").strip():
            item["content"] = existing["content"]
        merged.append(item)
    return merged


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        parsed = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return default
    return parsed if isinstance(parsed, type(default)) else default


def _serialize_model_row(row: sqlite3.Row, *, include_secret: bool = False) -> dict[str, Any]:
    raw_key = str(row["api_key"] or "")
    extra_headers = _safe_json_loads(row["extra_headers_json"], {})
    record: dict[str, Any] = {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "provider": str(row["provider"]),
        "base_url": str(row["base_url"]),
        "model_name": str(row["model_name"]),
        "has_api_key": bool(raw_key),
        "api_key_masked": mask_api_key(raw_key),
        "temperature": float(row["temperature"]),
        "max_tokens": int(row["max_tokens"]),
        "timeout_seconds": float(row["timeout_seconds"]),
        "system_prompt": str(row["system_prompt"] or ""),
        "extra_headers": extra_headers if include_secret else sanitize_headers(extra_headers),
        "is_default": bool(row["is_default"]),
        "enabled": bool(row["enabled"]),
        "last_test_status": str(row["last_test_status"] or ""),
        "last_test_message": str(row["last_test_message"] or ""),
        "last_tested_at": str(row["last_tested_at"] or ""),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }
    if include_secret:
        record["api_key"] = raw_key
    return record


def _serialize_article_row(row: sqlite3.Row) -> dict[str, Any]:
    keys = set(row.keys())
    draft_name = str(row["draft_name"] or "") if "draft_name" in keys else ""
    title = str(row["title"] or "")
    topic = str(row["topic"] or "")
    return {
        "id": int(row["id"]),
        "draft_name": draft_name or title or topic or f"草稿 #{row['id']}",
        "title": title,
        "subtitle": str(row["subtitle"] or ""),
        "author": str(row["author"] or ""),
        "digest": str(row["digest"] or ""),
        "topic": topic,
        "idea_notes": str(row["idea_notes"] or "") if "idea_notes" in keys else "",
        "tags": _safe_json_loads(row["tags_json"], []) if "tags_json" in keys else [],
        "audience": str(row["audience"] or ""),
        "tone": str(row["tone"] or ""),
        "target_length": str(row["target_length"] or "medium"),
        "research_notes": str(row["research_notes"] or ""),
        "style_constraints": str(row["style_constraints"] or ""),
        "outline": _safe_json_loads(row["outline_json"], []),
        "sections": _safe_json_loads(row["sections_json"], []),
        "content_markdown": str(row["content_markdown"] or ""),
        "content_html": str(row["content_html"] or ""),
        "theme": str(row["theme"] or "wechat_clean"),
        "sources": _safe_json_loads(row["sources_json"], []),
        "open_questions": _safe_json_loads(row["open_questions_json"], []),
        "self_check": _safe_json_loads(row["self_check_json"], {}),
        "review": _safe_json_loads(row["review_json"], {}),
        "review_status": str(row["review_status"] or "unreviewed"),
        "status": str(row["status"] or "drafting"),
        "version_number": int(row["version_number"] or 0) if "version_number" in keys else 0,
        "iteration_count": int(row["iteration_count"] or 0) if "iteration_count" in keys else 0,
        "model_id": int(row["model_id"]) if row["model_id"] is not None else None,
        "model_name": str(row["model_name"] or ""),
        "model_display_name": str(row["model_display_name"] or ""),
        "prompt_version": str(row["prompt_version"] or ""),
        "token_usage": _safe_json_loads(row["token_usage_json"], {}),
        "cover_prompt": str(row["cover_prompt"] or "") if "cover_prompt" in keys else "",
        "cover_prompts": _safe_json_loads(row["cover_prompts_json"], []) if "cover_prompts_json" in keys else [],
        "thumb_media_id": str(row["thumb_media_id"] or ""),
        "content_source_url": str(row["content_source_url"] or ""),
        "need_open_comment": bool(row["need_open_comment"]),
        "only_fans_can_comment": bool(row["only_fans_can_comment"]),
        "wechat_media_id": str(row["wechat_media_id"] or ""),
        "submitted_at": str(row["submitted_at"] or ""),
        "created_by": str(row["created_by"] or ""),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _serialize_revision_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "article_id": int(row["article_id"]),
        "version_number": int(row["version_number"]),
        "action_type": str(row["action_type"] or "generate"),
        "note": str(row["note"] or ""),
        "title": str(row["title"] or ""),
        "subtitle": str(row["subtitle"] or ""),
        "digest": str(row["digest"] or ""),
        "content_markdown": str(row["content_markdown"] or ""),
        "content_html": str(row["content_html"] or ""),
        "theme": str(row["theme"] or "wechat_clean"),
        "outline": _safe_json_loads(row["outline_json"], []),
        "sources": _safe_json_loads(row["sources_json"], []),
        "open_questions": _safe_json_loads(row["open_questions_json"], []),
        "model_id": int(row["model_id"]) if row["model_id"] is not None else None,
        "model_name": str(row["model_name"] or ""),
        "model_display_name": str(row["model_display_name"] or ""),
        "prompt_version": str(row["prompt_version"] or ""),
        "token_usage": _safe_json_loads(row["token_usage_json"], {}),
        "created_by": str(row["created_by"] or ""),
        "created_at": str(row["created_at"]),
    }


def _serialize_task_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "article_id": int(row["article_id"]) if row["article_id"] is not None else None,
        "task_type": str(row["task_type"]),
        "status": str(row["status"]),
        "model_id": int(row["model_id"]) if row["model_id"] is not None else None,
        "model_name": str(row["model_name"] or ""),
        "prompt_version": str(row["prompt_version"] or ""),
        "input": _safe_json_loads(row["input_json"], {}),
        "output": _safe_json_loads(row["output_json"], {}),
        "error_stage": str(row["error_stage"] or ""),
        "error_message": str(row["error_message"] or ""),
        "token_usage": _safe_json_loads(row["token_usage_json"], {}),
        "duration_ms": int(row["duration_ms"] or 0),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _enrich_draft_row(row: sqlite3.Row, *, include_news_item: bool = False) -> dict[str, Any]:
    record = dict(row)
    news_items = _extract_news_items(record.get("raw_json", ""))
    record["article_count"] = int(record.get("article_count") or len(news_items) or 1)
    first = news_items[0] if news_items else {}
    record["article_type"] = str(record.get("article_type") or first.get("article_type") or "news")
    record["has_content"] = _has_article_content(news_items)
    if include_news_item:
        record["news_item"] = news_items
    return record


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
                    article_count INTEGER NOT NULL DEFAULT 1,
                    article_type TEXT NOT NULL DEFAULT 'news',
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
                CREATE TABLE IF NOT EXISTS llm_models (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT 'openai_compatible',
                    base_url TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    api_key TEXT NOT NULL DEFAULT '',
                    temperature REAL NOT NULL DEFAULT 0.7,
                    max_tokens INTEGER NOT NULL DEFAULT 4096,
                    timeout_seconds REAL NOT NULL DEFAULT 120.0,
                    system_prompt TEXT NOT NULL DEFAULT '',
                    extra_headers_json TEXT NOT NULL DEFAULT '{}',
                    is_default INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_test_status TEXT NOT NULL DEFAULT '',
                    last_test_message TEXT NOT NULL DEFAULT '',
                    last_tested_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS writing_articles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    draft_name TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    subtitle TEXT NOT NULL DEFAULT '',
                    author TEXT NOT NULL DEFAULT '',
                    digest TEXT NOT NULL DEFAULT '',
                    topic TEXT NOT NULL DEFAULT '',
                    idea_notes TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    audience TEXT NOT NULL DEFAULT '',
                    tone TEXT NOT NULL DEFAULT '',
                    target_length TEXT NOT NULL DEFAULT 'medium',
                    research_notes TEXT NOT NULL DEFAULT '',
                    style_constraints TEXT NOT NULL DEFAULT '',
                    outline_json TEXT NOT NULL DEFAULT '[]',
                    sections_json TEXT NOT NULL DEFAULT '[]',
                    content_markdown TEXT NOT NULL DEFAULT '',
                    content_html TEXT NOT NULL DEFAULT '',
                    theme TEXT NOT NULL DEFAULT 'wechat_clean',
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    open_questions_json TEXT NOT NULL DEFAULT '[]',
                    self_check_json TEXT NOT NULL DEFAULT '{}',
                    review_json TEXT NOT NULL DEFAULT '{}',
                    review_status TEXT NOT NULL DEFAULT 'unreviewed',
                    status TEXT NOT NULL DEFAULT 'idea',
                    version_number INTEGER NOT NULL DEFAULT 0,
                    iteration_count INTEGER NOT NULL DEFAULT 0,
                    model_id INTEGER,
                    model_name TEXT NOT NULL DEFAULT '',
                    model_display_name TEXT NOT NULL DEFAULT '',
                    prompt_version TEXT NOT NULL DEFAULT '',
                    token_usage_json TEXT NOT NULL DEFAULT '{}',
                    cover_prompt TEXT NOT NULL DEFAULT '',
                    cover_prompts_json TEXT NOT NULL DEFAULT '[]',
                    thumb_media_id TEXT NOT NULL DEFAULT '',
                    content_source_url TEXT NOT NULL DEFAULT '',
                    need_open_comment INTEGER NOT NULL DEFAULT 0,
                    only_fans_can_comment INTEGER NOT NULL DEFAULT 0,
                    wechat_media_id TEXT NOT NULL DEFAULT '',
                    submitted_at TEXT NOT NULL DEFAULT '',
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS writing_revisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    article_id INTEGER NOT NULL,
                    version_number INTEGER NOT NULL,
                    action_type TEXT NOT NULL DEFAULT 'generate',
                    note TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    subtitle TEXT NOT NULL DEFAULT '',
                    digest TEXT NOT NULL DEFAULT '',
                    content_markdown TEXT NOT NULL DEFAULT '',
                    content_html TEXT NOT NULL DEFAULT '',
                    theme TEXT NOT NULL DEFAULT 'wechat_clean',
                    outline_json TEXT NOT NULL DEFAULT '[]',
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    open_questions_json TEXT NOT NULL DEFAULT '[]',
                    model_id INTEGER,
                    model_name TEXT NOT NULL DEFAULT '',
                    model_display_name TEXT NOT NULL DEFAULT '',
                    prompt_version TEXT NOT NULL DEFAULT '',
                    token_usage_json TEXT NOT NULL DEFAULT '{}',
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS writing_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    article_id INTEGER,
                    task_type TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    model_id INTEGER,
                    model_name TEXT NOT NULL DEFAULT '',
                    prompt_version TEXT NOT NULL DEFAULT '',
                    input_json TEXT NOT NULL DEFAULT '{}',
                    output_json TEXT NOT NULL DEFAULT '{}',
                    error_stage TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    token_usage_json TEXT NOT NULL DEFAULT '{}',
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(drafts)").fetchall()
            }
            if "article_count" not in columns:
                connection.execute("ALTER TABLE drafts ADD COLUMN article_count INTEGER NOT NULL DEFAULT 1")
            if "article_type" not in columns:
                connection.execute("ALTER TABLE drafts ADD COLUMN article_type TEXT NOT NULL DEFAULT 'news'")

            writing_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(writing_articles)").fetchall()
            }
            if "draft_name" not in writing_columns:
                connection.execute("ALTER TABLE writing_articles ADD COLUMN draft_name TEXT NOT NULL DEFAULT ''")
            if "idea_notes" not in writing_columns:
                connection.execute("ALTER TABLE writing_articles ADD COLUMN idea_notes TEXT NOT NULL DEFAULT ''")
            if "tags_json" not in writing_columns:
                connection.execute("ALTER TABLE writing_articles ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'")
            if "version_number" not in writing_columns:
                connection.execute("ALTER TABLE writing_articles ADD COLUMN version_number INTEGER NOT NULL DEFAULT 0")
            if "iteration_count" not in writing_columns:
                connection.execute("ALTER TABLE writing_articles ADD COLUMN iteration_count INTEGER NOT NULL DEFAULT 0")
            if "cover_prompt" not in writing_columns:
                connection.execute("ALTER TABLE writing_articles ADD COLUMN cover_prompt TEXT NOT NULL DEFAULT ''")
            if "cover_prompts_json" not in writing_columns:
                connection.execute("ALTER TABLE writing_articles ADD COLUMN cover_prompts_json TEXT NOT NULL DEFAULT '[]'")

    def save_drafts(self, items: list[dict[str, Any]]) -> int:
        saved = 0
        with self.connect() as connection:
            for item in items:
                media_id = str(item.get("media_id") or "").strip()
                if not media_id:
                    continue
                content = item.get("content") or {}
                news_items = [entry for entry in (content.get("news_item") or []) if isinstance(entry, dict)]
                incoming_update_time = item.get("update_time")
                if incoming_update_time is None and isinstance(content, dict):
                    incoming_update_time = content.get("update_time")

                existing = connection.execute(
                    "SELECT update_time, raw_json FROM drafts WHERE media_id = ?", (media_id,)
                ).fetchone()
                stored_item = dict(item)
                if existing is not None and not _has_article_content(news_items):
                    if existing["update_time"] == incoming_update_time:
                        merged = _merge_missing_content(news_items, _extract_news_items(existing["raw_json"]))
                        if merged is not news_items:
                            news_items = merged
                            stored_content = dict(content) if isinstance(content, dict) else {}
                            stored_content["news_item"] = news_items
                            stored_item["content"] = stored_content

                first = news_items[0] if news_items else {}
                article_count = max(1, len(news_items)) if news_items else 1
                article_type = str(first.get("article_type") or "news")
                connection.execute(
                    """
                    INSERT INTO drafts (
                        media_id, title, author, digest, content_url,
                        update_time, article_count, article_type, raw_json, fetched_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(media_id) DO UPDATE SET
                        title=excluded.title,
                        author=excluded.author,
                        digest=excluded.digest,
                        content_url=excluded.content_url,
                        update_time=excluded.update_time,
                        article_count=excluded.article_count,
                        article_type=excluded.article_type,
                        raw_json=excluded.raw_json,
                        fetched_at=excluded.fetched_at
                    """,
                    (
                        media_id,
                        str(first.get("title") or ""),
                        str(first.get("author") or ""),
                        str(first.get("digest") or ""),
                        str(first.get("url") or first.get("content_source_url") or ""),
                        incoming_update_time,
                        article_count,
                        article_type,
                        json.dumps(stored_item, ensure_ascii=False),
                        utc_now(),
                    ),
                )
                saved += 1
        return saved

    def save_draft_detail(
        self,
        media_id: str,
        news_item: list[dict[str, Any]],
        update_time: int | None = None,
    ) -> dict[str, Any]:
        cleaned_id = str(media_id or "").strip()
        if not cleaned_id:
            raise ValueError("media_id 不能为空")
        with self.connect() as connection:
            existing = connection.execute(
                "SELECT update_time FROM drafts WHERE media_id = ?", (cleaned_id,)
            ).fetchone()
        effective_update_time = (
            update_time
            if update_time is not None
            else (existing["update_time"] if existing is not None and existing["update_time"] else int(time.time()))
        )
        canonical_item = {
            "media_id": cleaned_id,
            "content": {"news_item": news_item},
            "update_time": effective_update_time,
        }
        self.save_drafts([canonical_item])
        saved = self.get_draft(cleaned_id)
        assert saved is not None
        return saved

    def get_draft(self, media_id: str) -> dict[str, Any] | None:
        cleaned_id = str(media_id or "").strip()
        if not cleaned_id:
            return None
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM drafts WHERE media_id = ?", (cleaned_id,)).fetchone()
        if row is None:
            return None
        return _enrich_draft_row(row, include_news_item=True)

    def delete_draft(self, media_id: str) -> bool:
        cleaned_id = str(media_id or "").strip()
        if not cleaned_id:
            return False
        with self.connect() as connection:
            cursor = connection.execute("DELETE FROM drafts WHERE media_id = ?", (cleaned_id,))
        return cursor.rowcount > 0

    def delete_missing_drafts(self, valid_media_ids: set[str]) -> int:
        with self.connect() as connection:
            if not valid_media_ids:
                cursor = connection.execute("DELETE FROM drafts")
                return cursor.rowcount
            placeholders = ",".join("?" for _ in valid_media_ids)
            cursor = connection.execute(
                f"DELETE FROM drafts WHERE media_id NOT IN ({placeholders})",
                tuple(valid_media_ids),
            )
            return cursor.rowcount

    def log_request(
        self,
        operation: str,
        success: bool,
        request_data: dict[str, Any] | None = None,
        response_data: dict[str, Any] | None = None,
        error_code: int | None = None,
        error_message: str = "",
    ) -> None:
        safe_request = sanitize_log_payload(request_data or {})
        safe_response = sanitize_log_payload(response_data or {})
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
                    json.dumps(safe_request, ensure_ascii=False),
                    json.dumps(safe_response, ensure_ascii=False),
                    utc_now(),
                ),
            )

    def count_drafts(self, keyword: str = "") -> int:
        query = keyword.strip()
        with self.connect() as connection:
            if query:
                like = f"%{query}%"
                row = connection.execute(
                    "SELECT COUNT(*) AS cnt FROM drafts WHERE title LIKE ? OR author LIKE ? OR media_id LIKE ? OR digest LIKE ?",
                    (like, like, like, like),
                ).fetchone()
            else:
                row = connection.execute("SELECT COUNT(*) AS cnt FROM drafts").fetchone()
        return int(row["cnt"]) if row else 0

    def list_drafts(self, limit: int = 50, offset: int = 0, keyword: str = "") -> list[dict[str, Any]]:
        query = keyword.strip()
        with self.connect() as connection:
            if query:
                like = f"%{query}%"
                rows = connection.execute(
                    """
                    SELECT * FROM drafts
                    WHERE title LIKE ? OR author LIKE ? OR media_id LIKE ? OR digest LIKE ?
                    ORDER BY update_time DESC, id DESC
                    LIMIT ? OFFSET ?
                    """,
                    (like, like, like, like, limit, offset),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM drafts ORDER BY update_time DESC, id DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
        return [_enrich_draft_row(row) for row in rows]

    def list_logs(self, limit: int = 20, operation: str = "") -> list[dict[str, Any]]:
        op = operation.strip()
        with self.connect() as connection:
            if op:
                rows = connection.execute(
                    "SELECT * FROM api_request_logs WHERE operation = ? ORDER BY id DESC LIMIT ?",
                    (op, limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM api_request_logs ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(row) for row in rows]

    def list_reusable_thumb_media_ids(self, limit: int = 20) -> list[dict[str, str]]:
        """Extract unique cover thumb_media_id values from cached WeChat drafts."""

        with self.connect() as connection:
            rows = connection.execute(
                "SELECT media_id, title, raw_json FROM drafts ORDER BY update_time DESC, id DESC LIMIT 100"
            ).fetchall()
        seen: set[str] = set()
        results: list[dict[str, str]] = []
        for row in rows:
            for item in _extract_news_items(row["raw_json"]):
                thumb = str(item.get("thumb_media_id") or "").strip()
                if not thumb or thumb in seen:
                    continue
                seen.add(thumb)
                results.append(
                    {
                        "thumb_media_id": thumb,
                        "title": str(item.get("title") or row["title"] or "未命名草稿"),
                        "draft_media_id": str(row["media_id"]),
                    }
                )
                if len(results) >= limit:
                    return results
        return results

    # --- LLM Model Management ---

    def list_models(self, *, enabled_only: bool = False, include_secret: bool = False) -> list[dict[str, Any]]:
        with self.connect() as connection:
            if enabled_only:
                rows = connection.execute(
                    "SELECT * FROM llm_models WHERE enabled = 1 ORDER BY is_default DESC, id ASC"
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM llm_models ORDER BY is_default DESC, enabled DESC, id ASC"
                ).fetchall()
        return [_serialize_model_row(row, include_secret=include_secret) for row in rows]

    def get_model(self, model_id: int, *, include_secret: bool = False) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM llm_models WHERE id = ?", (model_id,)).fetchone()
        if row is None:
            return None
        return _serialize_model_row(row, include_secret=include_secret)

    def get_default_model(self, *, include_secret: bool = False) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM llm_models WHERE enabled = 1 ORDER BY is_default DESC, id ASC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return _serialize_model_row(row, include_secret=include_secret)

    def create_model(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        with self.connect() as connection:
            existing_count = int(connection.execute("SELECT COUNT(*) AS cnt FROM llm_models").fetchone()["cnt"])
            is_default = bool(data.get("is_default", False)) or existing_count == 0
            if is_default:
                connection.execute("UPDATE llm_models SET is_default = 0")
            cursor = connection.execute(
                """
                INSERT INTO llm_models (
                    name, provider, base_url, model_name, api_key,
                    temperature, max_tokens, timeout_seconds, system_prompt,
                    extra_headers_json, is_default, enabled, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["name"],
                    data["provider"],
                    data["base_url"],
                    data["model_name"],
                    data.get("api_key", ""),
                    float(data.get("temperature", 0.7)),
                    int(data.get("max_tokens", 4096)),
                    float(data.get("timeout_seconds", 120.0)),
                    data.get("system_prompt", ""),
                    json.dumps(data.get("extra_headers") or {}, ensure_ascii=False),
                    int(is_default),
                    int(bool(data.get("enabled", True))),
                    now,
                    now,
                ),
            )
            model_id = int(cursor.lastrowid)
        created = self.get_model(model_id)
        assert created is not None
        return created

    def update_model(self, model_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        now = utc_now()
        with self.connect() as connection:
            existing = connection.execute("SELECT * FROM llm_models WHERE id = ?", (model_id,)).fetchone()
            if existing is None:
                return None

            is_default = bool(data["is_default"]) if "is_default" in data else bool(existing["is_default"])
            if is_default:
                connection.execute("UPDATE llm_models SET is_default = 0 WHERE id != ?", (model_id,))

            api_key = data["api_key"] if "api_key" in data else existing["api_key"]
            extra_headers_json = (
                json.dumps(data["extra_headers"], ensure_ascii=False)
                if "extra_headers" in data
                else existing["extra_headers_json"]
            )
            connection.execute(
                """
                UPDATE llm_models SET
                    name = ?,
                    provider = ?,
                    base_url = ?,
                    model_name = ?,
                    api_key = ?,
                    temperature = ?,
                    max_tokens = ?,
                    timeout_seconds = ?,
                    system_prompt = ?,
                    extra_headers_json = ?,
                    is_default = ?,
                    enabled = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    data.get("name", existing["name"]),
                    data.get("provider", existing["provider"]),
                    data.get("base_url", existing["base_url"]),
                    data.get("model_name", existing["model_name"]),
                    api_key,
                    float(data.get("temperature", existing["temperature"])),
                    int(data.get("max_tokens", existing["max_tokens"])),
                    float(data.get("timeout_seconds", existing["timeout_seconds"])),
                    data.get("system_prompt", existing["system_prompt"]),
                    extra_headers_json,
                    int(is_default),
                    int(bool(data.get("enabled", bool(existing["enabled"])))),
                    now,
                    model_id,
                ),
            )
        return self.get_model(model_id)

    def set_default_model(self, model_id: int) -> dict[str, Any] | None:
        now = utc_now()
        with self.connect() as connection:
            existing = connection.execute("SELECT id FROM llm_models WHERE id = ?", (model_id,)).fetchone()
            if existing is None:
                return None
            connection.execute("UPDATE llm_models SET is_default = 0")
            connection.execute(
                "UPDATE llm_models SET is_default = 1, enabled = 1, updated_at = ? WHERE id = ?",
                (now, model_id),
            )
        return self.get_model(model_id)

    def delete_model(self, model_id: int) -> bool:
        with self.connect() as connection:
            existing = connection.execute("SELECT is_default FROM llm_models WHERE id = ?", (model_id,)).fetchone()
            if existing is None:
                return False
            was_default = bool(existing["is_default"])
            connection.execute("DELETE FROM llm_models WHERE id = ?", (model_id,))
            if was_default:
                replacement = connection.execute(
                    "SELECT id FROM llm_models WHERE enabled = 1 ORDER BY id ASC LIMIT 1"
                ).fetchone()
                if replacement is not None:
                    connection.execute("UPDATE llm_models SET is_default = 1 WHERE id = ?", (replacement["id"],))
        return True

    def record_model_test(self, model_id: int, status: str, message: str) -> dict[str, Any] | None:
        now = utc_now()
        with self.connect() as connection:
            cursor = connection.execute(
                """
                UPDATE llm_models
                SET last_test_status = ?, last_test_message = ?, last_tested_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, message[:500], now, now, model_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_model(model_id)

    # --- AI Writing Articles & Tasks ---

    def count_writing_articles(self, keyword: str = "", status: str = "") -> int:
        query = keyword.strip()
        status_filter = status.strip()
        clauses: list[str] = []
        params: list[Any] = []
        if query:
            like = f"%{query}%"
            clauses.append(
                "(draft_name LIKE ? OR title LIKE ? OR topic LIKE ? OR idea_notes LIKE ? OR digest LIKE ? OR author LIKE ? OR tags_json LIKE ?)"
            )
            params.extend([like, like, like, like, like, like, like])
        if status_filter:
            clauses.append("status = ?")
            params.append(status_filter)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connect() as connection:
            row = connection.execute(f"SELECT COUNT(*) AS cnt FROM writing_articles {where}", tuple(params)).fetchone()
        return int(row["cnt"]) if row else 0

    def list_writing_articles(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        keyword: str = "",
        status: str = "",
    ) -> list[dict[str, Any]]:
        query = keyword.strip()
        status_filter = status.strip()
        clauses: list[str] = []
        params: list[Any] = []
        if query:
            like = f"%{query}%"
            clauses.append(
                "(draft_name LIKE ? OR title LIKE ? OR topic LIKE ? OR idea_notes LIKE ? OR digest LIKE ? OR author LIKE ? OR tags_json LIKE ?)"
            )
            params.extend([like, like, like, like, like, like, like])
        if status_filter:
            clauses.append("status = ?")
            params.append(status_filter)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.extend([limit, offset])
        with self.connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM writing_articles {where} ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
                tuple(params),
            ).fetchall()
        return [_serialize_article_row(row) for row in rows]

    def get_writing_article(self, article_id: int) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM writing_articles WHERE id = ?", (article_id,)).fetchone()
        if row is None:
            return None
        return _serialize_article_row(row)

    def create_writing_article(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        draft_name = str(data.get("draft_name") or "").strip()
        if not draft_name:
            draft_name = str(data.get("title") or data.get("topic") or "未命名草稿").strip()[:60]
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO writing_articles (
                    draft_name, title, subtitle, author, digest, topic, idea_notes, tags_json,
                    audience, tone, target_length, research_notes, style_constraints,
                    outline_json, sections_json, content_markdown, content_html, theme,
                    sources_json, open_questions_json, self_check_json, review_json,
                    review_status, status, version_number, iteration_count, model_id,
                    model_name, model_display_name, prompt_version, token_usage_json,
                    cover_prompt, cover_prompts_json,
                    thumb_media_id, content_source_url, need_open_comment, only_fans_can_comment,
                    wechat_media_id, submitted_at, created_by, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    draft_name,
                    str(data.get("title") or ""),
                    str(data.get("subtitle") or ""),
                    str(data.get("author") or ""),
                    str(data.get("digest") or ""),
                    str(data.get("topic") or ""),
                    str(data.get("idea_notes") or ""),
                    json.dumps(data.get("tags") or [], ensure_ascii=False),
                    str(data.get("audience") or ""),
                    str(data.get("tone") or ""),
                    str(data.get("target_length") or "medium"),
                    str(data.get("research_notes") or ""),
                    str(data.get("style_constraints") or ""),
                    json.dumps(data.get("outline") or [], ensure_ascii=False),
                    json.dumps(data.get("sections") or [], ensure_ascii=False),
                    str(data.get("content_markdown") or ""),
                    str(data.get("content_html") or ""),
                    str(data.get("theme") or "wechat_clean"),
                    json.dumps(data.get("sources") or [], ensure_ascii=False),
                    json.dumps(data.get("open_questions") or [], ensure_ascii=False),
                    json.dumps(data.get("self_check") or {}, ensure_ascii=False),
                    json.dumps(data.get("review") or {}, ensure_ascii=False),
                    str(data.get("review_status") or "unreviewed"),
                    str(data.get("status") or "idea"),
                    int(data.get("version_number") or 0),
                    int(data.get("iteration_count") or 0),
                    data.get("model_id"),
                    str(data.get("model_name") or ""),
                    str(data.get("model_display_name") or ""),
                    str(data.get("prompt_version") or ""),
                    json.dumps(data.get("token_usage") or {}, ensure_ascii=False),
                    str(data.get("cover_prompt") or ""),
                    json.dumps(data.get("cover_prompts") or [], ensure_ascii=False),
                    str(data.get("thumb_media_id") or ""),
                    str(data.get("content_source_url") or ""),
                    int(bool(data.get("need_open_comment", False))),
                    int(bool(data.get("only_fans_can_comment", False))),
                    str(data.get("wechat_media_id") or ""),
                    str(data.get("submitted_at") or ""),
                    str(data.get("created_by") or ""),
                    now,
                    now,
                ),
            )
            article_id = int(cursor.lastrowid)
        created = self.get_writing_article(article_id)
        assert created is not None
        return created

    def update_writing_article(self, article_id: int, fields: dict[str, Any]) -> dict[str, Any] | None:
        json_map = {
            "tags": "tags_json",
            "outline": "outline_json",
            "sections": "sections_json",
            "sources": "sources_json",
            "open_questions": "open_questions_json",
            "self_check": "self_check_json",
            "review": "review_json",
            "token_usage": "token_usage_json",
            "cover_prompts": "cover_prompts_json",
        }
        scalar_fields = {
            "draft_name",
            "title",
            "subtitle",
            "author",
            "digest",
            "topic",
            "idea_notes",
            "audience",
            "tone",
            "target_length",
            "research_notes",
            "style_constraints",
            "content_markdown",
            "content_html",
            "theme",
            "review_status",
            "status",
            "version_number",
            "iteration_count",
            "model_id",
            "model_name",
            "model_display_name",
            "prompt_version",
            "cover_prompt",
            "thumb_media_id",
            "content_source_url",
            "need_open_comment",
            "only_fans_can_comment",
            "wechat_media_id",
            "submitted_at",
        }
        updates: list[str] = []
        values: list[Any] = []
        for key, value in fields.items():
            if key in json_map:
                updates.append(f"{json_map[key]} = ?")
                values.append(json.dumps(value, ensure_ascii=False))
            elif key in scalar_fields:
                updates.append(f"{key} = ?")
                if key in {"need_open_comment", "only_fans_can_comment"}:
                    values.append(int(bool(value)))
                elif key in {"version_number", "iteration_count"}:
                    values.append(int(value or 0))
                elif key == "model_id":
                    values.append(int(value) if value is not None else None)
                else:
                    values.append("" if value is None else str(value))
        if not updates:
            return self.get_writing_article(article_id)

        updates.append("updated_at = ?")
        values.append(utc_now())
        values.append(article_id)
        with self.connect() as connection:
            cursor = connection.execute(
                f"UPDATE writing_articles SET {', '.join(updates)} WHERE id = ?",
                tuple(values),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_writing_article(article_id)

    def delete_writing_article(self, article_id: int) -> bool:
        with self.connect() as connection:
            connection.execute("DELETE FROM writing_revisions WHERE article_id = ?", (article_id,))
            connection.execute("DELETE FROM writing_tasks WHERE article_id = ?", (article_id,))
            cursor = connection.execute("DELETE FROM writing_articles WHERE id = ?", (article_id,))
        return cursor.rowcount > 0

    def create_writing_revision(
        self,
        *,
        article_id: int,
        version_number: int,
        action_type: str,
        note: str = "",
        title: str = "",
        subtitle: str = "",
        digest: str = "",
        content_markdown: str = "",
        content_html: str = "",
        theme: str = "wechat_clean",
        outline: list[dict[str, Any]] | None = None,
        sources: list[str] | None = None,
        open_questions: list[str] | None = None,
        model_id: int | None = None,
        model_name: str = "",
        model_display_name: str = "",
        prompt_version: str = "",
        token_usage: dict[str, Any] | None = None,
        created_by: str = "",
    ) -> dict[str, Any]:
        now = utc_now()
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO writing_revisions (
                    article_id, version_number, action_type, note,
                    title, subtitle, digest, content_markdown, content_html, theme,
                    outline_json, sources_json, open_questions_json,
                    model_id, model_name, model_display_name, prompt_version,
                    token_usage_json, created_by, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    article_id,
                    version_number,
                    action_type,
                    note[:300],
                    title,
                    subtitle,
                    digest,
                    content_markdown,
                    content_html,
                    theme,
                    json.dumps(outline or [], ensure_ascii=False),
                    json.dumps(sources or [], ensure_ascii=False),
                    json.dumps(open_questions or [], ensure_ascii=False),
                    model_id,
                    model_name,
                    model_display_name,
                    prompt_version,
                    json.dumps(token_usage or {}, ensure_ascii=False),
                    created_by,
                    now,
                ),
            )
            revision_id = int(cursor.lastrowid)
        rev = self.get_writing_revision(revision_id)
        assert rev is not None
        return rev

    def list_writing_revisions(self, article_id: int, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM writing_revisions WHERE article_id = ? ORDER BY version_number DESC, id DESC LIMIT ?",
                (article_id, limit),
            ).fetchall()
        return [_serialize_revision_row(row) for row in rows]

    def get_writing_revision(self, revision_id: int) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM writing_revisions WHERE id = ?", (revision_id,)).fetchone()
        if row is None:
            return None
        return _serialize_revision_row(row)

    def create_writing_task(
        self,
        *,
        article_id: int | None,
        task_type: str,
        model_id: int | None = None,
        model_name: str = "",
        prompt_version: str = "",
        input_data: dict[str, Any] | None = None,
        status: str = "running",
    ) -> int:
        now = utc_now()
        safe_input = sanitize_log_payload(input_data or {})
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO writing_tasks (
                    article_id, task_type, status, model_id, model_name,
                    prompt_version, input_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    article_id,
                    task_type,
                    status,
                    model_id,
                    model_name,
                    prompt_version,
                    json.dumps(safe_input, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            return int(cursor.lastrowid)

    def finish_writing_task(
        self,
        task_id: int,
        *,
        status: str,
        output_data: dict[str, Any] | None = None,
        error_stage: str = "",
        error_message: str = "",
        token_usage: dict[str, Any] | None = None,
        duration_ms: int = 0,
    ) -> None:
        safe_output = sanitize_log_payload(output_data or {})
        with self.connect() as connection:
            connection.execute(
                """
                UPDATE writing_tasks
                SET status = ?, output_json = ?, error_stage = ?, error_message = ?,
                    token_usage_json = ?, duration_ms = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    json.dumps(safe_output, ensure_ascii=False),
                    error_stage,
                    error_message[:1000],
                    json.dumps(token_usage or {}, ensure_ascii=False),
                    max(0, int(duration_ms)),
                    utc_now(),
                    task_id,
                ),
            )

    def list_writing_tasks(self, *, article_id: int | None = None, limit: int = 30) -> list[dict[str, Any]]:
        with self.connect() as connection:
            if article_id is not None:
                rows = connection.execute(
                    "SELECT * FROM writing_tasks WHERE article_id = ? ORDER BY id DESC LIMIT ?",
                    (article_id, limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM writing_tasks ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [_serialize_task_row(row) for row in rows]
