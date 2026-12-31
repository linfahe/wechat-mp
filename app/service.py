"""Application services that coordinate config, WeChat and persistence."""

from __future__ import annotations

import base64
import time
from typing import Any, Callable

from app.config import Settings
from app.db import Database, utc_now
from app.llm import (
    COVER_ASPECT_RATIOS,
    COVER_PROMPT_VERSION,
    DIGEST_PROMPT_VERSION,
    OUTLINE_PROMPT_VERSION,
    PROVIDER_PRESETS,
    REVIEWER_PROMPT_VERSION,
    REWRITE_PROMPT_VERSION,
    TITLE_PROMPT_VERSION,
    WECHAT_THEMES,
    WRITER_PROMPT_VERSION,
    LlmApiError,
    LlmClient,
    LlmModelConfig,
    build_cover_prompt_messages,
    build_digest_messages,
    build_outline_messages,
    build_review_messages,
    build_rewrite_messages,
    build_title_messages,
    build_write_messages,
    parse_cover_prompt_output,
    parse_digest_output,
    parse_outline_output,
    parse_review_output,
    parse_title_output,
    parse_write_output,
    render_wechat_html,
    sanitize_wechat_html,
    validate_model_payload,
)
from app.wechat.client import (
    MAX_ARTICLE_IMAGE_BYTES,
    WechatApiError,
    WechatClient,
    get_error_hint,
    normalize_draft_article,
    validate_article_png,
)


SYNC_PAGE_SIZE = 20
MAX_SYNC_PAGES = 100


def _decode_diagrams(diagrams: list[dict[str, Any]], images: Any) -> dict[str, bytes]:
    if not isinstance(images, dict) or set(images) != {d["id"] for d in diagrams}:
        raise ValueError("Mermaid 图片缺失或与正文不符，请刷新手机排版预览")
    decoded: dict[str, bytes] = {}
    for diagram in diagrams:
        key = diagram["id"]
        prefix = f"第 {diagram['line']} 行的 Mermaid 图表"
        if diagram["error"]:
            raise ValueError(f"{prefix}，{diagram['error']}")
        if key in decoded:
            continue
        encoded = images[key]
        if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_ARTICLE_IMAGE_BYTES + 2) // 3):
            raise ValueError(f"{prefix} 需要小于 1 MB 的 PNG")
        try:
            png = base64.b64decode(encoded, validate=True)
        except ValueError as exc:
            raise ValueError(f"{prefix} 的 Base64 编码无效") from exc
        try:
            validate_article_png(png)
        except ValueError as exc:
            raise ValueError(f"{prefix}，{exc}") from exc
        decoded[key] = png
    return decoded


class DraftService:
    def __init__(
        self,
        settings: Settings,
        database: Database,
        client_factory: Callable[[Settings], WechatClient] | None = None,
    ):
        self.settings = settings
        self.database = database
        self._client_factory = client_factory
        self._client: WechatClient | None = None

    def _get_client(self) -> WechatClient:
        if self._client is None:
            if self._client_factory is not None:
                self._client = self._client_factory(self.settings)
            else:
                self._client = WechatClient(
                    self.settings.appid,
                    self.settings.appsecret,
                    self.settings.wechat_api_base_url,
                    self.settings.request_timeout,
                )
        return self._client

    def _missing_credentials_result(self, operation: str, request_data: dict[str, Any]) -> dict[str, Any]:
        message = "未配置公众号凭证，请复制 .env.example 为 .env 并填写 WECHAT_APPID、WECHAT_APPSECRET"
        self.database.log_request(operation, False, request_data, error_message=message)
        return {"ok": False, "stage": "config", "message": message}

    def _handle_api_error(
        self,
        operation: str,
        request_data: dict[str, Any],
        exc: WechatApiError | ValueError,
    ) -> dict[str, Any]:
        is_wechat_error = isinstance(exc, WechatApiError)
        error_code = exc.error_code if is_wechat_error else None
        stage = "wechat_api" if is_wechat_error else "validation"
        message = str(exc)
        hint = self._permission_hint(error_code)
        if hint:
            message = f"{message}。{hint}"
        response = exc.response if is_wechat_error else {}
        self.database.log_request(operation, False, request_data, response, error_code, message)
        return {
            "ok": False,
            "stage": stage,
            "error_code": error_code,
            "message": message,
            "response": response,
        }

    def check_and_fetch(self, offset: int = 0, count: int = 1, no_content: int = 1) -> dict[str, Any]:
        request_data = {"offset": offset, "count": count, "no_content": no_content}
        if not self.settings.has_wechat_credentials:
            return self._missing_credentials_result("draft.batchget", request_data)
        try:
            result = self._get_client().batch_get_drafts(offset, count, no_content)
        except (WechatApiError, ValueError) as exc:
            return self._handle_api_error("draft.batchget", request_data, exc)
        saved_count = self.database.save_drafts(result.items)
        self.database.log_request("draft.batchget", True, request_data, result.raw)
        return {
            "ok": True,
            "stage": "wechat_api",
            "total_count": result.total_count,
            "item_count": result.item_count,
            "saved_count": saved_count,
            "items": result.items,
            "message": "接口调用成功，公众号具备草稿批量获取的可用权限",
        }

    def get_draft_count(self) -> dict[str, Any]:
        request_data: dict[str, Any] = {}
        if not self.settings.has_wechat_credentials:
            return self._missing_credentials_result("draft.count", request_data)
        try:
            result = self._get_client().get_draft_count()
        except (WechatApiError, ValueError) as exc:
            return self._handle_api_error("draft.count", request_data, exc)
        local_count = self.database.count_drafts()
        self.database.log_request("draft.count", True, request_data, result.raw)
        return {
            "ok": True,
            "stage": "wechat_api",
            "total_count": result.total_count,
            "local_count": local_count,
            "message": f"微信草稿箱当前共有 {result.total_count} 篇草稿（本地缓存 {local_count} 篇）",
        }

    def get_draft_detail(self, media_id: str) -> dict[str, Any]:
        cleaned_id = str(media_id or "").strip()
        request_data = {"media_id": cleaned_id}
        if not cleaned_id:
            return self._handle_api_error("draft.get", request_data, ValueError("media_id 不能为空"))
        if not self.settings.has_wechat_credentials:
            return self._missing_credentials_result("draft.get", request_data)
        try:
            result = self._get_client().get_draft(cleaned_id)
        except (WechatApiError, ValueError) as exc:
            return self._handle_api_error("draft.get", request_data, exc)
        draft = self.database.save_draft_detail(result.media_id, result.news_item)
        self.database.log_request("draft.get", True, request_data, result.raw)
        return {
            "ok": True,
            "stage": "wechat_api",
            "media_id": result.media_id,
            "news_item": result.news_item,
            "draft": draft,
            "message": f"已从微信获取草稿详情（共 {len(result.news_item)} 篇子文章）",
        }

    def upload_article_image(self, png: bytes, task_id: int, line: int) -> dict[str, Any]:
        operation = "media.uploadimg"
        metadata = {"task_id": task_id, "line": line, "bytes": len(png)}
        if not self.settings.has_wechat_credentials:
            return self._missing_credentials_result(operation, metadata)
        try:
            url = self._get_client().upload_article_image(png)
        except (WechatApiError, ValueError) as exc:
            code = exc.error_code if isinstance(exc, WechatApiError) else None
            # Never echo a multipart body, token-bearing URL or remote error body.
            reason = get_error_hint(code) or "请检查微信接口权限、网络和图片格式"
            message = f"第 {line} 行的 Mermaid 图片上传失败，{reason}。未提交草稿"
            self.database.log_request(operation, False, metadata, error_code=code, error_message=message)
            return {"ok": False, "stage": "mermaid_upload", "error_code": code or "UPLOAD_FAILED", "message": message}
        self.database.log_request(operation, True, metadata)
        return {"ok": True, "url": url}

    def add_draft(self, articles: list[dict[str, Any]]) -> dict[str, Any]:
        request_data = {"article_count": len(articles) if isinstance(articles, list) else 0}
        try:
            if not isinstance(articles, list) or not articles:
                raise ValueError("articles 必须是非空数组")
            normalized = [normalize_draft_article(item) for item in articles]
        except ValueError as exc:
            return self._handle_api_error("draft.add", request_data, exc)

        log_request_data = {
            "articles": [
                {
                    "article_type": item.get("article_type"),
                    "title": item.get("title"),
                    "author": item.get("author", ""),
                    "thumb_media_id": item.get("thumb_media_id", ""),
                }
                for item in normalized
            ]
        }
        if not self.settings.has_wechat_credentials:
            return self._missing_credentials_result("draft.add", log_request_data)
        try:
            result = self._get_client().add_draft(normalized)
        except (WechatApiError, ValueError) as exc:
            return self._handle_api_error("draft.add", log_request_data, exc)

        draft = self.database.save_draft_detail(result.media_id, normalized, update_time=int(time.time()))
        self.database.log_request("draft.add", True, log_request_data, result.raw)
        return {
            "ok": True,
            "stage": "wechat_api",
            "media_id": result.media_id,
            "article_count": len(normalized),
            "draft": draft,
            "message": "草稿已新建并保存到微信草稿箱与本地缓存",
        }

    def update_draft(self, media_id: str, index: int, article: dict[str, Any]) -> dict[str, Any]:
        cleaned_id = str(media_id or "").strip()
        request_data = {"media_id": cleaned_id, "index": index}
        try:
            if not cleaned_id:
                raise ValueError("media_id 不能为空")
            if isinstance(index, bool) or not isinstance(index, int) or index < 0:
                raise ValueError("index 必须是大于等于 0 的整数")
            normalized = normalize_draft_article(article)
        except ValueError as exc:
            return self._handle_api_error("draft.update", request_data, exc)

        log_request_data = {
            "media_id": cleaned_id,
            "index": index,
            "title": normalized.get("title"),
            "article_type": normalized.get("article_type"),
        }
        if not self.settings.has_wechat_credentials:
            return self._missing_credentials_result("draft.update", log_request_data)
        try:
            result = self._get_client().update_draft(cleaned_id, index, normalized)
        except (WechatApiError, ValueError) as exc:
            return self._handle_api_error("draft.update", log_request_data, exc)

        existing = self.database.get_draft(cleaned_id)
        news_items = list(existing["news_item"]) if existing and existing.get("news_item") else []
        if index < len(news_items):
            merged_article = dict(news_items[index])
            merged_article.update(normalized)
            news_items[index] = merged_article
        elif index == len(news_items):
            news_items.append(normalized)
        else:
            # Index exceeds locally cached items; pad or store the updated article cleanly.
            while len(news_items) < index:
                news_items.append({})
            news_items.append(normalized)

        draft = self.database.save_draft_detail(cleaned_id, news_items, update_time=int(time.time()))
        self.database.log_request("draft.update", True, log_request_data, result.raw)
        return {
            "ok": True,
            "stage": "wechat_api",
            "media_id": cleaned_id,
            "index": index,
            "draft": draft,
            "message": f"已更新草稿第 {index + 1} 篇文章并同步本地缓存",
        }

    def delete_draft(self, media_id: str, confirmed: bool = False) -> dict[str, Any]:
        cleaned_id = str(media_id or "").strip()
        request_data = {"media_id": cleaned_id, "confirmed": bool(confirmed)}
        if not cleaned_id:
            return self._handle_api_error("draft.delete", request_data, ValueError("media_id 不能为空"))
        if not confirmed:
            message = "删除草稿操作不可撤销，请明确确认（confirmed=true）后再执行"
            self.database.log_request("draft.delete", False, request_data, error_message=message)
            return {"ok": False, "stage": "confirmation", "message": message}
        if not self.settings.has_wechat_credentials:
            return self._missing_credentials_result("draft.delete", request_data)
        try:
            result = self._get_client().delete_draft(cleaned_id)
        except (WechatApiError, ValueError) as exc:
            return self._handle_api_error("draft.delete", request_data, exc)

        local_deleted = self.database.delete_draft(cleaned_id)
        self.database.log_request("draft.delete", True, request_data, result.raw)
        return {
            "ok": True,
            "stage": "wechat_api",
            "media_id": cleaned_id,
            "local_deleted": local_deleted,
            "message": "已从微信草稿箱和本地缓存中删除该草稿",
        }

    def draft_switch(self, checkonly: bool = True, confirmed: bool = False) -> dict[str, Any]:
        request_data = {"checkonly": bool(checkonly), "confirmed": bool(confirmed)}
        if not checkonly and not confirmed:
            message = "开启草稿箱开关不可逆（且微信官方已标记该接口废弃并全量开放），请明确确认后再执行"
            self.database.log_request("draft.switch", False, request_data, error_message=message)
            return {"ok": False, "stage": "confirmation", "message": message}
        if not self.settings.has_wechat_credentials:
            return self._missing_credentials_result("draft.switch", request_data)
        try:
            result = self._get_client().switch_draft(checkonly=checkonly)
        except (WechatApiError, ValueError) as exc:
            return self._handle_api_error("draft.switch", request_data, exc)

        self.database.log_request("draft.switch", True, request_data, result.raw)
        if result.is_open is True:
            status_text = "草稿箱开关已开启"
        elif result.is_open is False:
            status_text = "草稿箱开关处于关闭状态"
        else:
            status_text = "已调用草稿箱开关接口"
        return {
            "ok": True,
            "stage": "wechat_api",
            "checkonly": result.checkonly,
            "is_open": result.is_open,
            "deprecated": True,
            "response": result.raw,
            "message": f"{status_text}（微信官方已全量开放草稿箱，此接口已标记废弃）",
        }

    def sync_all_drafts(self, no_content: int = 0, prune_missing: bool = False) -> dict[str, Any]:
        request_data = {"no_content": 1 if no_content else 0, "prune_missing": bool(prune_missing)}
        if not self.settings.has_wechat_credentials:
            return self._missing_credentials_result("draft.sync", request_data)

        client = self._get_client()
        try:
            count_result = client.get_draft_count()
            total_count = count_result.total_count
            fetched_items: list[dict[str, Any]] = []
            offset = 0
            pages = 0
            while offset < total_count and pages < MAX_SYNC_PAGES:
                batch_size = min(SYNC_PAGE_SIZE, total_count - offset)
                batch = client.batch_get_drafts(offset=offset, count=batch_size, no_content=no_content)
                pages += 1
                if not batch.items:
                    break
                fetched_items.extend(batch.items)
                offset += len(batch.items)
                if len(batch.items) < batch_size:
                    break
        except (WechatApiError, ValueError) as exc:
            return self._handle_api_error("draft.sync", request_data, exc)

        saved_count = self.database.save_drafts(fetched_items)
        pruned_count = 0
        if prune_missing and offset >= total_count:
            valid_ids = {str(item.get("media_id") or "").strip() for item in fetched_items if item.get("media_id")}
            pruned_count = self.database.delete_missing_drafts(valid_ids)

        summary = {
            "total_count": total_count,
            "fetched_count": len(fetched_items),
            "saved_count": saved_count,
            "pruned_count": pruned_count,
            "pages": pages,
        }
        self.database.log_request("draft.sync", True, request_data, summary)
        prune_note = f"，清理本地已失效草稿 {pruned_count} 篇" if prune_missing else ""
        return {
            "ok": True,
            "stage": "wechat_api",
            **summary,
            "message": f"全量同步完成：微信共 {total_count} 篇，已同步保存 {saved_count} 篇{prune_note}",
        }

    @staticmethod
    def _permission_hint(error_code: int | None) -> str:
        return get_error_hint(error_code)


def _model_record_to_config(record: dict[str, Any]) -> LlmModelConfig:
    return LlmModelConfig(
        id=record.get("id"),
        name=str(record.get("name") or record.get("model_name") or ""),
        provider=str(record.get("provider") or "openai_compatible"),
        base_url=str(record.get("base_url") or ""),
        model_name=str(record.get("model_name") or ""),
        api_key=str(record.get("api_key") or ""),
        temperature=float(record.get("temperature", 0.7)),
        max_tokens=int(record.get("max_tokens", 4096)),
        timeout_seconds=float(record.get("timeout_seconds", 120.0)),
        system_prompt=str(record.get("system_prompt") or ""),
        extra_headers=dict(record.get("extra_headers") or {}),
    )


class ModelService:
    def __init__(
        self,
        database: Database,
        client_factory: Callable[[LlmModelConfig], LlmClient] | None = None,
    ):
        self.database = database
        self._client_factory = client_factory

    def build_client(self, config: LlmModelConfig) -> LlmClient:
        if self._client_factory is not None:
            return self._client_factory(config)
        return LlmClient(config)

    def list_models(self, *, enabled_only: bool = False) -> dict[str, Any]:
        items = self.database.list_models(enabled_only=enabled_only, include_secret=False)
        return {
            "ok": True,
            "items": items,
            "presets": PROVIDER_PRESETS,
        }

    def create_model(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            validated = validate_model_payload(payload, partial=False)
        except ValueError as exc:
            self.database.log_request("model.create", False, payload, error_message=str(exc))
            return {"ok": False, "stage": "validation", "message": str(exc)}
        created = self.database.create_model(validated)
        self.database.log_request(
            "model.create",
            True,
            {"name": created["name"], "provider": created["provider"], "model_name": created["model_name"]},
            {"id": created["id"]},
        )
        return {
            "ok": True,
            "stage": "local_db",
            "model": created,
            "message": f"模型「{created['name']}」已保存",
        }

    def update_model(self, model_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        existing = self.database.get_model(model_id, include_secret=False)
        if existing is None:
            return {"ok": False, "stage": "local_db", "message": "未找到指定的模型配置"}
        try:
            merged_for_validation = dict(payload)
            if "base_url" in payload and "provider" not in payload:
                merged_for_validation["provider"] = existing["provider"]
            validated = validate_model_payload(merged_for_validation, partial=True)
        except ValueError as exc:
            self.database.log_request("model.update", False, {"id": model_id}, error_message=str(exc))
            return {"ok": False, "stage": "validation", "message": str(exc)}

        updated = self.database.update_model(model_id, validated)
        assert updated is not None
        self.database.log_request(
            "model.update",
            True,
            {"id": model_id, "name": updated["name"], "provider": updated["provider"]},
            {"id": model_id},
        )
        return {
            "ok": True,
            "stage": "local_db",
            "model": updated,
            "message": f"模型「{updated['name']}」已更新",
        }

    def delete_model(self, model_id: int) -> dict[str, Any]:
        existing = self.database.get_model(model_id, include_secret=False)
        if existing is None:
            return {"ok": False, "stage": "local_db", "message": "未找到指定的模型配置"}
        self.database.delete_model(model_id)
        self.database.log_request("model.delete", True, {"id": model_id, "name": existing["name"]}, {"deleted": True})
        return {
            "ok": True,
            "stage": "local_db",
            "id": model_id,
            "message": f"已删除模型「{existing['name']}」",
        }

    def set_default_model(self, model_id: int) -> dict[str, Any]:
        updated = self.database.set_default_model(model_id)
        if updated is None:
            return {"ok": False, "stage": "local_db", "message": "未找到指定的模型配置"}
        self.database.log_request("model.set_default", True, {"id": model_id}, {"name": updated["name"]})
        return {
            "ok": True,
            "stage": "local_db",
            "model": updated,
            "message": f"已将「{updated['name']}」设为默认模型",
        }

    def resolve_model_config(self, model_id: int | None = None) -> LlmModelConfig:
        if model_id is not None:
            record = self.database.get_model(int(model_id), include_secret=True)
            if record is None:
                raise ValueError("所选模型不存在，请重新选择或前往模型管理配置")
            if not record["enabled"]:
                raise ValueError(f"模型「{record['name']}」已被禁用，请先启用或切换其他模型")
            return _model_record_to_config(record)

        record = self.database.get_default_model(include_secret=True)
        if record is None:
            raise ValueError("尚未配置可用的 AI 模型，请先前往「模型管理」添加模型")
        return _model_record_to_config(record)

    def test_model(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_id = payload.get("id")
        model_id = int(raw_id) if raw_id not in (None, "", 0) else None
        stored = self.database.get_model(model_id, include_secret=True) if model_id is not None else None
        if model_id is not None and stored is None:
            return {"ok": False, "stage": "local_db", "message": "未找到要测试的模型配置"}

        has_override_fields = any(
            key in payload for key in ("provider", "base_url", "model_name", "api_key", "extra_headers", "clear_api_key")
        )
        try:
            if stored is not None and not has_override_fields:
                config = _model_record_to_config(stored)
            else:
                merged = dict(stored or {})
                merged.update({k: v for k, v in payload.items() if k != "id"})
                if stored is not None and not payload.get("clear_api_key") and not str(payload.get("api_key") or "").strip():
                    merged["api_key"] = stored["api_key"]
                merged.setdefault("name", merged.get("model_name") or "临时测试模型")
                validated = validate_model_payload(merged, partial=False)
                validated["id"] = model_id
                config = _model_record_to_config(validated)
        except ValueError as exc:
            return {"ok": False, "stage": "validation", "message": str(exc)}

        log_req = {
            "id": model_id,
            "provider": config.provider,
            "base_url": config.base_url,
            "model_name": config.model_name,
        }
        try:
            result = self.build_client(config).test_connection()
        except LlmApiError as exc:
            message = str(exc)
            updated_record = None
            if model_id is not None and not has_override_fields:
                updated_record = self.database.record_model_test(model_id, "error", message)
            self.database.log_request("model.test", False, log_req, exc.response, exc.status_code, message)
            return {
                "ok": False,
                "stage": exc.stage,
                "error_code": exc.status_code,
                "message": message,
                "model_record": updated_record,
            }

        summary = f"连接成功（{result.latency_ms} ms），回复：{result.content[:80]}"
        updated_record = None
        if model_id is not None and not has_override_fields:
            updated_record = self.database.record_model_test(model_id, "ok", summary)
        self.database.log_request(
            "model.test",
            True,
            log_req,
            {"model": result.model, "latency_ms": result.latency_ms, "usage": result.usage},
        )
        return {
            "ok": True,
            "stage": "llm_api",
            "latency_ms": result.latency_ms,
            "model": result.model,
            "reply_preview": result.content[:160],
            "usage": result.usage,
            "model_record": updated_record,
            "message": summary,
        }


class WritingService:
    def __init__(
        self,
        settings: Settings,
        database: Database,
        model_service: ModelService,
        draft_service: DraftService,
    ):
        self.settings = settings
        self.database = database
        self.model_service = model_service
        self.draft_service = draft_service

    def get_meta(self) -> dict[str, Any]:
        models = self.database.list_models(enabled_only=True, include_secret=False)
        default_model = next((m for m in models if m["is_default"]), models[0] if models else None)
        return {
            "ok": True,
            "themes": WECHAT_THEMES,
            "models": models,
            "default_model_id": default_model["id"] if default_model else None,
            "reusable_thumbs": self.database.list_reusable_thumb_media_ids(limit=20),
            "has_wechat_credentials": self.settings.has_wechat_credentials,
        }

    def list_articles(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        keyword: str = "",
        status: str = "",
    ) -> dict[str, Any]:
        items = self.database.list_writing_articles(limit=limit, offset=offset, keyword=keyword, status=status)
        total = self.database.count_writing_articles(keyword=keyword, status=status)
        return {"ok": True, "items": items, "total": total}

    def get_article(self, article_id: int) -> dict[str, Any]:
        article = self.database.get_writing_article(article_id)
        if article is None:
            return {"ok": False, "stage": "local_db", "message": "未找到该草稿文章"}
        tasks = self.database.list_writing_tasks(article_id=article_id, limit=30)
        revisions = self.database.list_writing_revisions(article_id, limit=50)
        return {"ok": True, "article": article, "tasks": tasks, "revisions": revisions}

    @staticmethod
    def _clean_tags(raw_tags: Any) -> list[str]:
        if isinstance(raw_tags, list):
            items = [str(tag).strip() for tag in raw_tags if str(tag or "").strip()]
        elif isinstance(raw_tags, str):
            items = [part.strip() for part in raw_tags.replace("，", ",").split(",") if part.strip()]
        else:
            items = []
        deduped: list[str] = []
        for tag in items:
            cleaned = tag[:24]
            if cleaned not in deduped:
                deduped.append(cleaned)
            if len(deduped) >= 10:
                break
        return deduped

    def create_article(self, payload: dict[str, Any], username: str) -> dict[str, Any]:
        draft_name = str(payload.get("draft_name") or "").strip()
        title = str(payload.get("title") or "").strip()
        topic = str(payload.get("topic") or "").strip()
        if not draft_name:
            draft_name = (title or topic)[:60]
        if not draft_name:
            return {"ok": False, "stage": "validation", "message": "请填写草稿名称"}
        if len(draft_name) > 80:
            return {"ok": False, "stage": "validation", "message": "草稿名称不能超过 80 个字"}

        theme = str(payload.get("theme") or "wechat_clean").strip() or "wechat_clean"
        markdown = str(payload.get("content_markdown") or "")
        subtitle = str(payload.get("subtitle") or "")
        raw_html = str(payload.get("content_html") or "")
        content_html = (
            sanitize_wechat_html(raw_html)
            if raw_html.strip()
            else (render_wechat_html(markdown, theme=theme, subtitle=subtitle) if markdown.strip() else "")
        )
        raw_model_id = payload.get("model_id")
        model_id = int(raw_model_id) if raw_model_id not in (None, "", 0) else None
        has_content = bool(markdown.strip())
        article = self.database.create_writing_article(
            {
                "draft_name": draft_name,
                "title": title,
                "subtitle": subtitle.strip(),
                "author": str(payload.get("author") or "").strip(),
                "digest": str(payload.get("digest") or "").strip(),
                "topic": topic,
                "idea_notes": str(payload.get("idea_notes") or ""),
                "tags": self._clean_tags(payload.get("tags")),
                "audience": str(payload.get("audience") or "").strip(),
                "tone": str(payload.get("tone") or "").strip(),
                "target_length": str(payload.get("target_length") or "medium").strip() or "medium",
                "research_notes": str(payload.get("research_notes") or ""),
                "style_constraints": str(payload.get("style_constraints") or ""),
                "outline": payload.get("outline") if isinstance(payload.get("outline"), list) else [],
                "content_markdown": markdown,
                "content_html": content_html,
                "theme": theme,
                "model_id": model_id,
                "cover_prompt": str(payload.get("cover_prompt") or "").strip(),
                "cover_prompts": payload.get("cover_prompts") if isinstance(payload.get("cover_prompts"), list) else [],
                "thumb_media_id": str(payload.get("thumb_media_id") or "").strip(),
                "content_source_url": str(payload.get("content_source_url") or "").strip(),
                "need_open_comment": bool(payload.get("need_open_comment", False)),
                "only_fans_can_comment": bool(payload.get("only_fans_can_comment", False)),
                "status": "drafting" if has_content else "idea",
                "version_number": 1 if has_content else 0,
                "created_by": username,
            }
        )
        revisions: list[dict[str, Any]] = []
        if has_content:
            self.database.create_writing_revision(
                article_id=article["id"],
                version_number=1,
                action_type="manual_edit",
                note="创建草稿并保存初始正文",
                title=article["title"],
                subtitle=article["subtitle"],
                digest=article["digest"],
                content_markdown=article["content_markdown"],
                content_html=article["content_html"],
                theme=article["theme"],
                outline=article["outline"],
                created_by=username,
            )
            revisions = self.database.list_writing_revisions(article["id"], limit=50)
        return {
            "ok": True,
            "stage": "local_db",
            "article": article,
            "revisions": revisions,
            "tasks": [],
            "message": f"已创建草稿文章「{article['draft_name']}」",
        }

    def update_article(self, article_id: int, payload: dict[str, Any], username: str = "") -> dict[str, Any]:
        existing = self.database.get_writing_article(article_id)
        if existing is None:
            return {"ok": False, "stage": "local_db", "message": "未找到该草稿文章"}

        allowed_fields = {
            "draft_name",
            "title",
            "subtitle",
            "author",
            "digest",
            "topic",
            "idea_notes",
            "tags",
            "audience",
            "tone",
            "target_length",
            "research_notes",
            "style_constraints",
            "outline",
            "content_markdown",
            "content_html",
            "theme",
            "sources",
            "open_questions",
            "model_id",
            "cover_prompt",
            "cover_prompts",
            "thumb_media_id",
            "content_source_url",
            "need_open_comment",
            "only_fans_can_comment",
        }
        updates = {k: payload[k] for k in allowed_fields if k in payload}
        if "draft_name" in updates:
            cleaned_name = str(updates["draft_name"] or "").strip()
            if not cleaned_name:
                return {"ok": False, "stage": "validation", "message": "草稿名称不能为空"}
            if len(cleaned_name) > 80:
                return {"ok": False, "stage": "validation", "message": "草稿名称不能超过 80 个字"}
            updates["draft_name"] = cleaned_name
        if "tags" in updates:
            updates["tags"] = self._clean_tags(updates["tags"])

        rerender_html = bool(payload.get("rerender_html", False))
        if "content_html" in updates and not rerender_html:
            updates["content_html"] = sanitize_wechat_html(str(updates["content_html"] or ""))
        elif rerender_html or (
            ("content_markdown" in updates or "theme" in updates or "subtitle" in updates)
            and "content_html" not in updates
        ):
            md = str(updates.get("content_markdown", existing["content_markdown"]))
            theme = str(updates.get("theme", existing["theme"]))
            subtitle = str(updates.get("subtitle", existing["subtitle"]))
            if md.strip():
                updates["content_html"] = render_wechat_html(md, theme=theme, subtitle=subtitle)

        save_snapshot = bool(payload.get("save_snapshot", False))
        if save_snapshot:
            next_version = int(existing["version_number"] or 0) + 1
            updates["version_number"] = next_version

        updated = self.database.update_writing_article(article_id, updates)
        assert updated is not None

        if save_snapshot:
            snapshot_note = str(payload.get("snapshot_note") or "手动微调保存快照").strip()
            self.database.create_writing_revision(
                article_id=article_id,
                version_number=updated["version_number"],
                action_type="manual_edit",
                note=snapshot_note,
                title=updated["title"],
                subtitle=updated["subtitle"],
                digest=updated["digest"],
                content_markdown=updated["content_markdown"],
                content_html=updated["content_html"],
                theme=updated["theme"],
                outline=updated["outline"],
                sources=updated["sources"],
                open_questions=updated["open_questions"],
                model_id=updated["model_id"],
                model_name=updated["model_name"],
                model_display_name=updated["model_display_name"],
                prompt_version=updated["prompt_version"],
                created_by=username,
            )

        return {
            "ok": True,
            "stage": "local_db",
            "article": updated,
            "revisions": self.database.list_writing_revisions(article_id, limit=50),
            "message": f"已保存版本快照 v{updated['version_number']}" if save_snapshot else "草稿文章已保存",
        }

    def delete_article(self, article_id: int) -> dict[str, Any]:
        deleted = self.database.delete_writing_article(article_id)
        if not deleted:
            return {"ok": False, "stage": "local_db", "message": "未找到该草稿文章"}
        return {"ok": True, "stage": "local_db", "id": article_id, "message": "已删除本地草稿文章"}

    def restore_revision(self, article_id: int, revision_id: int, username: str) -> dict[str, Any]:
        article = self.database.get_writing_article(article_id)
        if article is None:
            return {"ok": False, "stage": "local_db", "message": "未找到该草稿文章"}
        revision = self.database.get_writing_revision(revision_id)
        if revision is None or revision["article_id"] != article_id:
            return {"ok": False, "stage": "local_db", "message": "未找到指定的历史版本"}

        next_version = int(article["version_number"] or 0) + 1
        updated = self.database.update_writing_article(
            article_id,
            {
                "title": revision["title"],
                "subtitle": revision["subtitle"],
                "digest": revision["digest"],
                "content_markdown": revision["content_markdown"],
                "content_html": revision["content_html"]
                or render_wechat_html(revision["content_markdown"], theme=revision["theme"], subtitle=revision["subtitle"]),
                "theme": revision["theme"],
                "outline": revision["outline"] or article["outline"],
                "sources": revision["sources"],
                "open_questions": revision["open_questions"],
                "version_number": next_version,
                "status": "waiting_review",
                "review_status": "unreviewed",
            },
        )
        assert updated is not None
        self.database.create_writing_revision(
            article_id=article_id,
            version_number=next_version,
            action_type="restore",
            note=f"恢复自历史版本 v{revision['version_number']}",
            title=updated["title"],
            subtitle=updated["subtitle"],
            digest=updated["digest"],
            content_markdown=updated["content_markdown"],
            content_html=updated["content_html"],
            theme=updated["theme"],
            outline=updated["outline"],
            sources=updated["sources"],
            open_questions=updated["open_questions"],
            model_id=revision["model_id"],
            model_name=revision["model_name"],
            model_display_name=revision["model_display_name"],
            prompt_version=revision["prompt_version"],
            created_by=username,
        )
        return {
            "ok": True,
            "stage": "local_db",
            "article": updated,
            "revisions": self.database.list_writing_revisions(article_id, limit=50),
            "message": f"已恢复到 v{revision['version_number']}（已记录为新版本 v{next_version}）",
        }

    def render_html(
        self, markdown_text: str, theme: str = "wechat_clean", subtitle: str = "", content_html: str = ""
    ) -> dict[str, Any]:
        diagrams: list[dict[str, Any]] = []
        rendered = render_wechat_html(markdown_text, theme=theme, subtitle=subtitle, mermaid_diagrams=diagrams)
        if content_html.strip():
            markers: list[str] = []
            custom = sanitize_wechat_html(content_html, mermaid_ids=markers)
            if markers == [d["id"] for d in diagrams]:
                rendered = custom
            else:
                # Upgrade unmodified pre-Mermaid HTML, but never overwrite manual edits silently.
                legacy = render_wechat_html(markdown_text, theme=theme, subtitle=subtitle, render_mermaid=False)
                if markers or custom != sanitize_wechat_html(legacy):
                    raise ValueError("Mermaid 标记与正文不一致，请核对自定义 HTML 或点击「从 Markdown 覆盖生成」")
        return {
            "ok": True,
            "theme": theme,
            "content_html": rendered,
            "mermaid_diagrams": diagrams,
            "char_count": len(rendered),
            "byte_size": len(rendered.encode("utf-8")),
        }

    def _ensure_article_for_generation(self, payload: dict[str, Any], username: str) -> dict[str, Any]:
        raw_id = payload.get("article_id")
        if raw_id not in (None, "", 0):
            existing = self.database.get_writing_article(int(raw_id))
            if existing is None:
                raise ValueError("关联的草稿文章不存在")
            sync_fields: dict[str, Any] = {}
            for field in (
                "draft_name",
                "topic",
                "idea_notes",
                "audience",
                "tone",
                "target_length",
                "research_notes",
                "style_constraints",
                "author",
                "theme",
                "outline",
            ):
                if field in payload and payload[field] is not None:
                    if field == "draft_name" and not str(payload[field]).strip():
                        continue
                    sync_fields[field] = payload[field]
            if "tags" in payload and payload["tags"] is not None:
                sync_fields["tags"] = self._clean_tags(payload["tags"])
            if sync_fields:
                updated = self.database.update_writing_article(existing["id"], sync_fields)
                assert updated is not None
                return updated
            return existing

        topic = str(payload.get("topic") or "").strip()
        draft_name = str(payload.get("draft_name") or payload.get("preferred_title") or payload.get("title") or topic).strip()[:60] or "未命名草稿"
        return self.database.create_writing_article(
            {
                "draft_name": draft_name,
                "title": str(payload.get("preferred_title") or payload.get("title") or topic[:32]).strip(),
                "author": str(payload.get("author") or "").strip(),
                "topic": topic,
                "idea_notes": str(payload.get("idea_notes") or ""),
                "tags": self._clean_tags(payload.get("tags")),
                "audience": str(payload.get("audience") or "").strip(),
                "tone": str(payload.get("tone") or "").strip(),
                "target_length": str(payload.get("target_length") or "medium").strip() or "medium",
                "research_notes": str(payload.get("research_notes") or ""),
                "style_constraints": str(payload.get("style_constraints") or ""),
                "outline": payload.get("outline") if isinstance(payload.get("outline"), list) else [],
                "theme": str(payload.get("theme") or "wechat_clean").strip() or "wechat_clean",
                "status": "drafting",
                "created_by": username,
            }
        )

    def _optional_float(self, value: Any, name: str, lo: float, hi: float) -> float | None:
        if value in (None, ""):
            return None
        try:
            parsed = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} 必须是数字") from exc
        if not (lo <= parsed <= hi):
            raise ValueError(f"{name} 必须在 {lo} 到 {hi} 之间")
        return parsed

    def _optional_int(self, value: Any, name: str, lo: int, hi: int) -> int | None:
        if value in (None, ""):
            return None
        if isinstance(value, bool):
            raise ValueError(f"{name} 必须是整数")
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} 必须是整数") from exc
        if not (lo <= parsed <= hi):
            raise ValueError(f"{name} 必须在 {lo} 到 {hi} 之间")
        return parsed

    def generate_outline(self, payload: dict[str, Any], username: str) -> dict[str, Any]:
        try:
            article = self._ensure_article_for_generation(payload, username)
            topic = str(payload.get("topic") or article["topic"] or "").strip()
            if not topic:
                raise ValueError("请填写选题方向（topic）")
            raw_model_id = payload.get("model_id")
            model_id = int(raw_model_id) if raw_model_id not in (None, "", 0) else None
            model_cfg = self.model_service.resolve_model_config(model_id)
            temperature = self._optional_float(payload.get("temperature"), "temperature", 0.0, 2.0)
            max_tokens = self._optional_int(payload.get("max_tokens"), "max_tokens", 256, 128000)
        except ValueError as exc:
            return {"ok": False, "stage": "validation", "message": str(exc)}

        task_id = self.database.create_writing_task(
            article_id=article["id"],
            task_type="article.outline",
            model_id=model_cfg.id,
            model_name=model_cfg.model_name,
            prompt_version=OUTLINE_PROMPT_VERSION,
            input_data={"topic": topic, "target_length": article["target_length"]},
            status="running",
        )
        messages = build_outline_messages(
            topic=topic,
            idea_notes=article["idea_notes"],
            audience=article["audience"],
            tone=article["tone"],
            target_length=article["target_length"],
            research_notes=article["research_notes"],
            style_constraints=article["style_constraints"],
            model_system_prompt=model_cfg.system_prompt,
        )
        try:
            result = self.model_service.build_client(model_cfg).chat(
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except LlmApiError as exc:
            self.database.finish_writing_task(
                task_id,
                status="failed",
                error_stage=exc.stage,
                error_message=str(exc),
            )
            self.database.log_request(
                "writing.outline",
                False,
                {"article_id": article["id"], "model": model_cfg.model_name},
                exc.response,
                exc.status_code,
                str(exc),
            )
            return {"ok": False, "stage": exc.stage, "error_code": exc.status_code, "message": str(exc)}

        outline_data, warnings = parse_outline_output(result.content, fallback_topic=topic)
        updates: dict[str, Any] = {
            "topic": topic,
            "outline": outline_data["sections"],
            "open_questions": outline_data["open_questions"],
            "model_id": model_cfg.id,
            "model_name": result.model,
            "model_display_name": model_cfg.name,
            "prompt_version": OUTLINE_PROMPT_VERSION,
            "token_usage": result.usage,
            "status": "outlined" if not article["content_markdown"].strip() else article["status"],
        }
        if not article["title"].strip() and outline_data["title_options"]:
            updates["title"] = outline_data["title_options"][0]
        if not article["digest"].strip() and outline_data["digest_hint"]:
            updates["digest"] = outline_data["digest_hint"]
        updated = self.database.update_writing_article(article["id"], updates)
        assert updated is not None

        self.database.finish_writing_task(
            task_id,
            status="completed",
            output_data={
                "title_options": outline_data["title_options"],
                "section_count": len(outline_data["sections"]),
                "warnings": warnings,
            },
            token_usage=result.usage,
            duration_ms=result.latency_ms,
        )
        self.database.log_request(
            "writing.outline",
            True,
            {"article_id": article["id"], "model": result.model},
            {"task_id": task_id, "latency_ms": result.latency_ms, "usage": result.usage},
        )
        return {
            "ok": True,
            "stage": "llm_api",
            "article": updated,
            "outline": outline_data,
            "warnings": warnings,
            "task_id": task_id,
            "latency_ms": result.latency_ms,
            "token_usage": result.usage,
            "tasks": self.database.list_writing_tasks(article_id=article["id"], limit=30),
            "message": f"提纲生成完成（共 {len(outline_data['sections'])} 个章节，耗时 {result.latency_ms} ms）",
        }

    def generate_article(self, payload: dict[str, Any], username: str) -> dict[str, Any]:
        try:
            article = self._ensure_article_for_generation(payload, username)
            topic = str(payload.get("topic") or article["topic"] or "").strip()
            if not topic:
                raise ValueError("请填写选题方向（topic）")
            raw_model_id = payload.get("model_id")
            model_id = int(raw_model_id) if raw_model_id not in (None, "", 0) else None
            model_cfg = self.model_service.resolve_model_config(model_id)
            temperature = self._optional_float(payload.get("temperature"), "temperature", 0.0, 2.0)
            max_tokens = self._optional_int(payload.get("max_tokens"), "max_tokens", 256, 128000)
        except ValueError as exc:
            return {"ok": False, "stage": "validation", "message": str(exc)}

        outline = payload.get("outline") if isinstance(payload.get("outline"), list) else article["outline"]
        preferred_title = str(payload.get("preferred_title") or "").strip()
        regenerate_hint = str(payload.get("regenerate_hint") or "").strip()
        is_regenerate = bool(payload.get("regenerate", False)) or bool(article["content_markdown"].strip())
        theme = str(payload.get("theme") or article["theme"] or "wechat_clean").strip() or "wechat_clean"

        task_id = self.database.create_writing_task(
            article_id=article["id"],
            task_type="article.regenerate" if is_regenerate else "article.write",
            model_id=model_cfg.id,
            model_name=model_cfg.model_name,
            prompt_version=WRITER_PROMPT_VERSION,
            input_data={
                "topic": topic,
                "target_length": article["target_length"],
                "outline_sections": len(outline),
                "regenerate": is_regenerate,
                "regenerate_hint": regenerate_hint[:200],
            },
            status="running",
        )
        messages = build_write_messages(
            topic=topic,
            idea_notes=article["idea_notes"],
            audience=article["audience"],
            tone=article["tone"],
            target_length=article["target_length"],
            research_notes=article["research_notes"],
            style_constraints=article["style_constraints"],
            outline=outline,
            preferred_title=preferred_title,
            regenerate_hint=regenerate_hint,
            model_system_prompt=model_cfg.system_prompt,
        )
        try:
            result = self.model_service.build_client(model_cfg).chat(
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except LlmApiError as exc:
            self.database.finish_writing_task(
                task_id,
                status="failed",
                error_stage=exc.stage,
                error_message=str(exc),
            )
            self.database.log_request(
                "writing.generate",
                False,
                {"article_id": article["id"], "model": model_cfg.model_name},
                exc.response,
                exc.status_code,
                str(exc),
            )
            return {"ok": False, "stage": exc.stage, "error_code": exc.status_code, "message": str(exc)}

        # Ensure pre-existing content is preserved in revision history before replacing
        current_version = int(article["version_number"] or 0)
        if article["content_markdown"].strip() and current_version == 0:
            current_version = 1
            self.database.create_writing_revision(
                article_id=article["id"],
                version_number=1,
                action_type="manual_edit",
                note="重新创作前自动备份原稿",
                title=article["title"],
                subtitle=article["subtitle"],
                digest=article["digest"],
                content_markdown=article["content_markdown"],
                content_html=article["content_html"],
                theme=article["theme"],
                outline=article["outline"],
                sources=article["sources"],
                open_questions=article["open_questions"],
                model_id=article["model_id"],
                model_name=article["model_name"],
                model_display_name=article["model_display_name"],
                prompt_version=article["prompt_version"],
                created_by=username,
            )

        next_version = current_version + 1
        next_iterations = int(article["iteration_count"] or 0) + 1
        parsed, warnings = parse_write_output(result.content, fallback_topic=topic)
        content_html = render_wechat_html(parsed["content_markdown"], theme=theme, subtitle=parsed["subtitle"])
        updated = self.database.update_writing_article(
            article["id"],
            {
                "topic": topic,
                "title": parsed["title"],
                "subtitle": parsed["subtitle"],
                "digest": parsed["digest"],
                "sections": parsed["sections"],
                "content_markdown": parsed["content_markdown"],
                "content_html": content_html,
                "theme": theme,
                "sources": parsed["sources"],
                "open_questions": parsed["open_questions"],
                "self_check": parsed["self_check"],
                "review": {},
                "review_status": "unreviewed",
                "status": "waiting_review",
                "version_number": next_version,
                "iteration_count": next_iterations,
                "model_id": model_cfg.id,
                "model_name": result.model,
                "model_display_name": model_cfg.name,
                "prompt_version": WRITER_PROMPT_VERSION,
                "token_usage": result.usage,
            },
        )
        assert updated is not None

        rev_note = (
            f"重新创作：{regenerate_hint[:80]}"
            if is_regenerate and regenerate_hint
            else ("按当前思路重新创作" if is_regenerate else "首次 AI 创作初稿")
        )
        self.database.create_writing_revision(
            article_id=article["id"],
            version_number=next_version,
            action_type="regenerate" if is_regenerate else "generate",
            note=rev_note,
            title=updated["title"],
            subtitle=updated["subtitle"],
            digest=updated["digest"],
            content_markdown=updated["content_markdown"],
            content_html=updated["content_html"],
            theme=updated["theme"],
            outline=updated["outline"],
            sources=updated["sources"],
            open_questions=updated["open_questions"],
            model_id=model_cfg.id,
            model_name=result.model,
            model_display_name=model_cfg.name,
            prompt_version=WRITER_PROMPT_VERSION,
            token_usage=result.usage,
            created_by=username,
        )

        self.database.finish_writing_task(
            task_id,
            status="completed",
            output_data={
                "version_number": next_version,
                "title": parsed["title"],
                "markdown_chars": len(parsed["content_markdown"]),
                "open_questions_count": len(parsed["open_questions"]),
                "warnings": warnings,
            },
            token_usage=result.usage,
            duration_ms=result.latency_ms,
        )
        self.database.log_request(
            "writing.generate",
            True,
            {"article_id": article["id"], "model": result.model, "version": next_version},
            {"task_id": task_id, "latency_ms": result.latency_ms, "usage": result.usage},
        )
        verb = "重新创作完成" if is_regenerate else "文章初稿生成完成"
        return {
            "ok": True,
            "stage": "llm_api",
            "article": updated,
            "revisions": self.database.list_writing_revisions(article["id"], limit=50),
            "warnings": warnings,
            "task_id": task_id,
            "latency_ms": result.latency_ms,
            "token_usage": result.usage,
            "tasks": self.database.list_writing_tasks(article_id=article["id"], limit=30),
            "message": f"{verb}（v{next_version} · {model_cfg.name}，耗时 {result.latency_ms} ms）",
        }

    def rewrite_article(self, article_id: int, payload: dict[str, Any], username: str) -> dict[str, Any]:
        article = self.database.get_writing_article(article_id)
        if article is None:
            return {"ok": False, "stage": "local_db", "message": "未找到该草稿文章"}
        instruction = str(payload.get("instruction") or "").strip()
        if not instruction:
            return {"ok": False, "stage": "validation", "message": "请输入二创或优化指令（instruction）"}
        if not article["content_markdown"].strip():
            return {"ok": False, "stage": "validation", "message": "当前文章没有正文内容，请先生成或填写正文"}

        rewrite_mode = str(payload.get("rewrite_mode") or "polish").strip() or "polish"
        try:
            raw_model_id = payload.get("model_id")
            model_id = int(raw_model_id) if raw_model_id not in (None, "", 0) else article["model_id"]
            model_cfg = self.model_service.resolve_model_config(model_id)
            temperature = self._optional_float(payload.get("temperature"), "temperature", 0.0, 2.0)
            max_tokens = self._optional_int(payload.get("max_tokens"), "max_tokens", 256, 128000)
        except ValueError as exc:
            return {"ok": False, "stage": "validation", "message": str(exc)}

        task_id = self.database.create_writing_task(
            article_id=article_id,
            task_type="article.rewrite",
            model_id=model_cfg.id,
            model_name=model_cfg.model_name,
            prompt_version=REWRITE_PROMPT_VERSION,
            input_data={"rewrite_mode": rewrite_mode, "instruction": instruction[:500]},
            status="running",
        )
        messages = build_rewrite_messages(
            title=article["title"],
            subtitle=article["subtitle"],
            digest=article["digest"],
            content_markdown=article["content_markdown"],
            instruction=instruction,
            rewrite_mode=rewrite_mode,
            idea_notes=article["idea_notes"],
            research_notes=article["research_notes"],
            sources=article["sources"],
            model_system_prompt=model_cfg.system_prompt,
        )
        try:
            result = self.model_service.build_client(model_cfg).chat(
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except LlmApiError as exc:
            self.database.finish_writing_task(
                task_id,
                status="failed",
                error_stage=exc.stage,
                error_message=str(exc),
            )
            self.database.log_request(
                "writing.rewrite",
                False,
                {"article_id": article_id, "model": model_cfg.model_name},
                exc.response,
                exc.status_code,
                str(exc),
            )
            return {"ok": False, "stage": exc.stage, "error_code": exc.status_code, "message": str(exc)}

        current_version = int(article["version_number"] or 0)
        if current_version == 0:
            current_version = 1
            self.database.create_writing_revision(
                article_id=article_id,
                version_number=1,
                action_type="manual_edit",
                note="二创前自动备份原稿",
                title=article["title"],
                subtitle=article["subtitle"],
                digest=article["digest"],
                content_markdown=article["content_markdown"],
                content_html=article["content_html"],
                theme=article["theme"],
                outline=article["outline"],
                sources=article["sources"],
                open_questions=article["open_questions"],
                created_by=username,
            )
        next_version = current_version + 1
        next_iterations = int(article["iteration_count"] or 0) + 1

        parsed, warnings = parse_write_output(result.content, fallback_topic=article["title"] or article["topic"])
        theme = article["theme"] or "wechat_clean"
        content_html = render_wechat_html(parsed["content_markdown"], theme=theme, subtitle=parsed["subtitle"])
        updated = self.database.update_writing_article(
            article_id,
            {
                "title": parsed["title"],
                "subtitle": parsed["subtitle"],
                "digest": parsed["digest"],
                "sections": parsed["sections"],
                "content_markdown": parsed["content_markdown"],
                "content_html": content_html,
                "sources": parsed["sources"] or article["sources"],
                "open_questions": parsed["open_questions"],
                "self_check": parsed["self_check"],
                "review": {},
                "review_status": "unreviewed",
                "status": "waiting_review",
                "version_number": next_version,
                "iteration_count": next_iterations,
                "model_id": model_cfg.id,
                "model_name": result.model,
                "model_display_name": model_cfg.name,
                "prompt_version": REWRITE_PROMPT_VERSION,
                "token_usage": result.usage,
            },
        )
        assert updated is not None

        self.database.create_writing_revision(
            article_id=article_id,
            version_number=next_version,
            action_type="rewrite",
            note=f"迭代优化：{instruction[:120]}",
            title=updated["title"],
            subtitle=updated["subtitle"],
            digest=updated["digest"],
            content_markdown=updated["content_markdown"],
            content_html=updated["content_html"],
            theme=updated["theme"],
            outline=updated["outline"],
            sources=updated["sources"],
            open_questions=updated["open_questions"],
            model_id=model_cfg.id,
            model_name=result.model,
            model_display_name=model_cfg.name,
            prompt_version=REWRITE_PROMPT_VERSION,
            token_usage=result.usage,
            created_by=username,
        )

        self.database.finish_writing_task(
            task_id,
            status="completed",
            output_data={"version_number": next_version, "title": parsed["title"], "warnings": warnings},
            token_usage=result.usage,
            duration_ms=result.latency_ms,
        )
        self.database.log_request(
            "writing.rewrite",
            True,
            {"article_id": article_id, "model": result.model, "version": next_version},
            {"task_id": task_id, "latency_ms": result.latency_ms, "usage": result.usage},
        )
        return {
            "ok": True,
            "stage": "llm_api",
            "article": updated,
            "revisions": self.database.list_writing_revisions(article_id, limit=50),
            "warnings": warnings,
            "task_id": task_id,
            "latency_ms": result.latency_ms,
            "token_usage": result.usage,
            "tasks": self.database.list_writing_tasks(article_id=article_id, limit=30),
            "message": f"第 {next_iterations} 轮优化完成（v{next_version}，耗时 {result.latency_ms} ms）",
        }

    def generate_titles(self, payload: dict[str, Any], username: str) -> dict[str, Any]:
        del username
        raw_id = payload.get("article_id")
        article = self.database.get_writing_article(int(raw_id)) if raw_id not in (None, "", 0) else None
        if raw_id not in (None, "", 0) and article is None:
            return {"ok": False, "stage": "local_db", "message": "未找到关联的草稿文章"}

        topic = str(payload.get("topic") or (article["topic"] if article else "") or "").strip()
        idea_notes = str(payload.get("idea_notes") or (article["idea_notes"] if article else "") or "").strip()
        content_markdown = str(
            payload.get("content_markdown") or (article["content_markdown"] if article else "") or ""
        ).strip()
        current_title = str(payload.get("title") or (article["title"] if article else "") or "").strip()
        if not (topic or idea_notes or content_markdown or current_title):
            return {"ok": False, "stage": "validation", "message": "请至少填写选题、灵感想法或正文内容后再生成标题"}

        try:
            raw_model_id = payload.get("model_id")
            model_id = (
                int(raw_model_id)
                if raw_model_id not in (None, "", 0)
                else (article["model_id"] if article else None)
            )
            model_cfg = self.model_service.resolve_model_config(model_id)
            count = self._optional_int(payload.get("count"), "count", 3, 8) or 5
        except ValueError as exc:
            return {"ok": False, "stage": "validation", "message": str(exc)}

        extra_requirement = str(payload.get("extra_requirement") or "").strip()
        task_id = self.database.create_writing_task(
            article_id=article["id"] if article else None,
            task_type="article.generate_title",
            model_id=model_cfg.id,
            model_name=model_cfg.model_name,
            prompt_version=TITLE_PROMPT_VERSION,
            input_data={"topic": topic[:120], "count": count, "extra_requirement": extra_requirement[:200]},
            status="running",
        )
        messages = build_title_messages(
            topic=topic or current_title,
            idea_notes=idea_notes,
            current_title=current_title,
            content_markdown=content_markdown,
            tone=str(payload.get("tone") or (article["tone"] if article else "") or ""),
            audience=str(payload.get("audience") or (article["audience"] if article else "") or ""),
            extra_requirement=extra_requirement,
            count=count,
            model_system_prompt=model_cfg.system_prompt,
        )
        try:
            result = self.model_service.build_client(model_cfg).chat(messages, temperature=0.85, max_tokens=1024)
        except LlmApiError as exc:
            self.database.finish_writing_task(task_id, status="failed", error_stage=exc.stage, error_message=str(exc))
            self.database.log_request(
                "writing.generate_title",
                False,
                {"article_id": article["id"] if article else None, "model": model_cfg.model_name},
                exc.response,
                exc.status_code,
                str(exc),
            )
            return {"ok": False, "stage": exc.stage, "error_code": exc.status_code, "message": str(exc)}

        candidates, warnings = parse_title_output(result.content)
        self.database.finish_writing_task(
            task_id,
            status="completed",
            output_data={"candidate_count": len(candidates), "warnings": warnings},
            token_usage=result.usage,
            duration_ms=result.latency_ms,
        )
        self.database.log_request(
            "writing.generate_title",
            True,
            {"article_id": article["id"] if article else None, "model": result.model},
            {"task_id": task_id, "count": len(candidates)},
        )
        return {
            "ok": True,
            "stage": "llm_api",
            "candidates": candidates,
            "warnings": warnings,
            "task_id": task_id,
            "latency_ms": result.latency_ms,
            "token_usage": result.usage,
            "tasks": self.database.list_writing_tasks(article_id=article["id"], limit=30) if article else [],
            "message": f"已生成 {len(candidates)} 个候选标题（耗时 {result.latency_ms} ms）",
        }

    def generate_digests(self, payload: dict[str, Any], username: str) -> dict[str, Any]:
        del username
        raw_id = payload.get("article_id")
        article = self.database.get_writing_article(int(raw_id)) if raw_id not in (None, "", 0) else None
        if raw_id not in (None, "", 0) and article is None:
            return {"ok": False, "stage": "local_db", "message": "未找到关联的草稿文章"}

        title = str(payload.get("title") or (article["title"] if article else "") or "").strip()
        topic = str(payload.get("topic") or (article["topic"] if article else "") or "").strip()
        idea_notes = str(payload.get("idea_notes") or (article["idea_notes"] if article else "") or "").strip()
        content_markdown = str(
            payload.get("content_markdown") or (article["content_markdown"] if article else "") or ""
        ).strip()
        if not (content_markdown or title or topic or idea_notes):
            return {"ok": False, "stage": "validation", "message": "请先填写正文、标题或选题方向后再生成摘要"}

        try:
            raw_model_id = payload.get("model_id")
            model_id = (
                int(raw_model_id)
                if raw_model_id not in (None, "", 0)
                else (article["model_id"] if article else None)
            )
            model_cfg = self.model_service.resolve_model_config(model_id)
            count = self._optional_int(payload.get("count"), "count", 2, 5) or 3
        except ValueError as exc:
            return {"ok": False, "stage": "validation", "message": str(exc)}

        extra_requirement = str(payload.get("extra_requirement") or "").strip()
        task_id = self.database.create_writing_task(
            article_id=article["id"] if article else None,
            task_type="article.generate_digest",
            model_id=model_cfg.id,
            model_name=model_cfg.model_name,
            prompt_version=DIGEST_PROMPT_VERSION,
            input_data={"title": title[:80], "count": count, "extra_requirement": extra_requirement[:200]},
            status="running",
        )
        messages = build_digest_messages(
            title=title or topic,
            topic=topic,
            idea_notes=idea_notes,
            content_markdown=content_markdown,
            tone=str(payload.get("tone") or (article["tone"] if article else "") or ""),
            extra_requirement=extra_requirement,
            count=count,
            model_system_prompt=model_cfg.system_prompt,
        )
        try:
            result = self.model_service.build_client(model_cfg).chat(messages, temperature=0.7, max_tokens=1024)
        except LlmApiError as exc:
            self.database.finish_writing_task(task_id, status="failed", error_stage=exc.stage, error_message=str(exc))
            self.database.log_request(
                "writing.generate_digest",
                False,
                {"article_id": article["id"] if article else None, "model": model_cfg.model_name},
                exc.response,
                exc.status_code,
                str(exc),
            )
            return {"ok": False, "stage": exc.stage, "error_code": exc.status_code, "message": str(exc)}

        candidates, warnings = parse_digest_output(result.content)
        self.database.finish_writing_task(
            task_id,
            status="completed",
            output_data={"candidate_count": len(candidates), "warnings": warnings},
            token_usage=result.usage,
            duration_ms=result.latency_ms,
        )
        self.database.log_request(
            "writing.generate_digest",
            True,
            {"article_id": article["id"] if article else None, "model": result.model},
            {"task_id": task_id, "count": len(candidates)},
        )
        return {
            "ok": True,
            "stage": "llm_api",
            "candidates": candidates,
            "warnings": warnings,
            "task_id": task_id,
            "latency_ms": result.latency_ms,
            "token_usage": result.usage,
            "tasks": self.database.list_writing_tasks(article_id=article["id"], limit=30) if article else [],
            "message": f"已生成 {len(candidates)} 条推荐摘要（耗时 {result.latency_ms} ms）",
        }

    def generate_cover_prompts(self, payload: dict[str, Any], username: str) -> dict[str, Any]:
        del username
        raw_id = payload.get("article_id")
        article = self.database.get_writing_article(int(raw_id)) if raw_id not in (None, "", 0) else None
        if raw_id not in (None, "", 0) and article is None:
            return {"ok": False, "stage": "local_db", "message": "未找到关联的草稿文章"}

        title = str(payload.get("title") or (article["title"] if article else "") or "").strip()
        topic = str(payload.get("topic") or (article["topic"] if article else "") or "").strip()
        digest = str(payload.get("digest") or (article["digest"] if article else "") or "").strip()
        idea_notes = str(payload.get("idea_notes") or (article["idea_notes"] if article else "") or "").strip()
        content_markdown = str(
            payload.get("content_markdown") or (article["content_markdown"] if article else "") or ""
        ).strip()
        if not (title or topic or digest or idea_notes or content_markdown):
            return {"ok": False, "stage": "validation", "message": "请先填写标题、选题、灵感或正文内容后再生成封面提示词"}

        aspect_ratio = str(payload.get("aspect_ratio") or "2.35:1").strip() or "2.35:1"
        if aspect_ratio not in COVER_ASPECT_RATIOS:
            aspect_ratio = "2.35:1"
        visual_style = str(payload.get("visual_style") or "").strip()
        extra_requirement = str(payload.get("extra_requirement") or "").strip()

        try:
            raw_model_id = payload.get("model_id")
            model_id = (
                int(raw_model_id)
                if raw_model_id not in (None, "", 0)
                else (article["model_id"] if article else None)
            )
            model_cfg = self.model_service.resolve_model_config(model_id)
            count = self._optional_int(payload.get("count"), "count", 2, 5) or 3
        except ValueError as exc:
            return {"ok": False, "stage": "validation", "message": str(exc)}

        task_id = self.database.create_writing_task(
            article_id=article["id"] if article else None,
            task_type="article.generate_cover_prompt",
            model_id=model_cfg.id,
            model_name=model_cfg.model_name,
            prompt_version=COVER_PROMPT_VERSION,
            input_data={
                "title": title[:80],
                "aspect_ratio": aspect_ratio,
                "visual_style": visual_style[:60],
                "count": count,
            },
            status="running",
        )
        messages = build_cover_prompt_messages(
            title=title or topic,
            topic=topic,
            digest=digest,
            idea_notes=idea_notes,
            content_markdown=content_markdown,
            tone=str(payload.get("tone") or (article["tone"] if article else "") or ""),
            aspect_ratio=aspect_ratio,
            visual_style=visual_style,
            extra_requirement=extra_requirement,
            count=count,
            model_system_prompt=model_cfg.system_prompt,
        )
        try:
            result = self.model_service.build_client(model_cfg).chat(messages, temperature=0.85, max_tokens=2048)
        except LlmApiError as exc:
            self.database.finish_writing_task(task_id, status="failed", error_stage=exc.stage, error_message=str(exc))
            self.database.log_request(
                "writing.generate_cover_prompt",
                False,
                {"article_id": article["id"] if article else None, "model": model_cfg.model_name},
                exc.response,
                exc.status_code,
                str(exc),
            )
            return {"ok": False, "stage": exc.stage, "error_code": exc.status_code, "message": str(exc)}

        candidates, warnings = parse_cover_prompt_output(result.content, aspect_ratio=aspect_ratio)
        updated_article = article
        if article is not None and candidates:
            patch: dict[str, Any] = {"cover_prompts": candidates}
            if not article["cover_prompt"].strip():
                patch["cover_prompt"] = candidates[0].get("prompt_zh") or candidates[0].get("prompt_en") or ""
            updated_article = self.database.update_writing_article(article["id"], patch)

        self.database.finish_writing_task(
            task_id,
            status="completed",
            output_data={"candidate_count": len(candidates), "aspect_ratio": aspect_ratio, "warnings": warnings},
            token_usage=result.usage,
            duration_ms=result.latency_ms,
        )
        self.database.log_request(
            "writing.generate_cover_prompt",
            True,
            {"article_id": article["id"] if article else None, "model": result.model, "aspect_ratio": aspect_ratio},
            {"task_id": task_id, "count": len(candidates)},
        )
        return {
            "ok": True,
            "stage": "llm_api",
            "article": updated_article,
            "candidates": candidates,
            "warnings": warnings,
            "task_id": task_id,
            "latency_ms": result.latency_ms,
            "token_usage": result.usage,
            "tasks": self.database.list_writing_tasks(article_id=article["id"], limit=30) if article else [],
            "message": f"已生成 {len(candidates)} 套微信公众号封面 AI 配图提示词（耗时 {result.latency_ms} ms）",
        }

    def review_article(self, article_id: int, payload: dict[str, Any], username: str) -> dict[str, Any]:
        del username
        article = self.database.get_writing_article(article_id)
        if article is None:
            return {"ok": False, "stage": "local_db", "message": "未找到该写作文章"}
        if not article["content_markdown"].strip():
            return {"ok": False, "stage": "validation", "message": "当前文章正文为空，无法执行审校"}

        try:
            raw_model_id = payload.get("model_id")
            model_id = int(raw_model_id) if raw_model_id not in (None, "", 0) else article["model_id"]
            model_cfg = self.model_service.resolve_model_config(model_id)
        except ValueError as exc:
            return {"ok": False, "stage": "validation", "message": str(exc)}

        task_id = self.database.create_writing_task(
            article_id=article_id,
            task_type="article.review",
            model_id=model_cfg.id,
            model_name=model_cfg.model_name,
            prompt_version=REVIEWER_PROMPT_VERSION,
            input_data={"title": article["title"], "markdown_chars": len(article["content_markdown"])},
            status="running",
        )
        messages = build_review_messages(
            title=article["title"],
            digest=article["digest"],
            content_markdown=article["content_markdown"],
            sources=article["sources"],
            research_notes=article["research_notes"],
            model_system_prompt=model_cfg.system_prompt,
        )
        try:
            result = self.model_service.build_client(model_cfg).chat(messages, temperature=0.2)
        except LlmApiError as exc:
            self.database.finish_writing_task(
                task_id,
                status="failed",
                error_stage=exc.stage,
                error_message=str(exc),
            )
            self.database.log_request(
                "writing.review",
                False,
                {"article_id": article_id, "model": model_cfg.model_name},
                exc.response,
                exc.status_code,
                str(exc),
            )
            return {"ok": False, "stage": exc.stage, "error_code": exc.status_code, "message": str(exc)}

        review_data, warnings = parse_review_output(result.content)
        review_status = "approved" if review_data["approved"] else "needs_revision"
        next_status = "approved" if review_data["approved"] else "waiting_review"
        updated = self.database.update_writing_article(
            article_id,
            {
                "review": review_data,
                "review_status": review_status,
                "status": next_status if article["status"] != "draft_saved" else article["status"],
            },
        )
        assert updated is not None

        self.database.finish_writing_task(
            task_id,
            status="completed",
            output_data={
                "approved": review_data["approved"],
                "issues_count": len(review_data["issues"]),
                "blockers_count": len(review_data["publish_blockers"]),
                "warnings": warnings,
            },
            token_usage=result.usage,
            duration_ms=result.latency_ms,
        )
        self.database.log_request(
            "writing.review",
            True,
            {"article_id": article_id, "model": result.model},
            {"task_id": task_id, "approved": review_data["approved"], "issues": len(review_data["issues"])},
        )
        review_summary = "建议通过" if review_data["approved"] else f"发现 {len(review_data['issues'])} 条建议"
        return {
            "ok": True,
            "stage": "llm_api",
            "article": updated,
            "review": review_data,
            "warnings": warnings,
            "task_id": task_id,
            "latency_ms": result.latency_ms,
            "token_usage": result.usage,
            "tasks": self.database.list_writing_tasks(article_id=article_id, limit=30),
            "message": f"AI 审校完成：{review_summary}",
        }

    def approve_article(self, article_id: int, approved: bool, username: str) -> dict[str, Any]:
        article = self.database.get_writing_article(article_id)
        if article is None:
            return {"ok": False, "stage": "local_db", "message": "未找到该写作文章"}
        review = dict(article["review"] or {})
        review["human_approved"] = bool(approved)
        review["human_approved_by"] = username
        review["human_approved_at"] = utc_now()
        updated = self.database.update_writing_article(
            article_id,
            {
                "review": review,
                "review_status": "approved" if approved else "needs_revision",
                "status": "approved" if approved else "waiting_review",
            },
        )
        assert updated is not None
        return {
            "ok": True,
            "stage": "local_db",
            "article": updated,
            "message": "已人工确认审校通过" if approved else "已标记为待修改",
        }

    def submit_to_draft(self, article_id: int, payload: dict[str, Any], username: str) -> dict[str, Any]:
        article = self.database.get_writing_article(article_id)
        if article is None:
            return {"ok": False, "stage": "local_db", "message": "未找到该写作文章"}

        if payload.get("confirmed") is not True:
            return {
                "ok": False,
                "stage": "confirmation",
                "message": "提交到微信公众号草稿箱前请人工核对内容，并明确确认（confirmed=true）",
            }

        title = str(payload.get("title") if "title" in payload else article["title"]).strip()
        author = str(payload.get("author") if "author" in payload else article["author"]).strip()
        digest = str(payload.get("digest") if "digest" in payload else article["digest"]).strip()
        thumb_media_id = str(
            payload.get("thumb_media_id") if "thumb_media_id" in payload else article["thumb_media_id"]
        ).strip()
        content_source_url = str(
            payload.get("content_source_url") if "content_source_url" in payload else article["content_source_url"]
        ).strip()
        need_open_comment = bool(
            payload.get("need_open_comment") if "need_open_comment" in payload else article["need_open_comment"]
        )
        only_fans_can_comment = bool(
            payload.get("only_fans_can_comment")
            if "only_fans_can_comment" in payload
            else article["only_fans_can_comment"]
        )
        theme = str(payload.get("theme") or article["theme"] or "wechat_clean").strip() or "wechat_clean"

        raw_html = str(payload.get("content_html") if "content_html" in payload else article["content_html"]).strip()
        if not title:
            return {"ok": False, "stage": "validation", "message": "文章标题不能为空"}
        if not raw_html and not article["content_markdown"].strip():
            return {"ok": False, "stage": "validation", "message": "文章正文不能为空"}
        if not thumb_media_id:
            return {
                "ok": False,
                "stage": "validation",
                "message": "提交微信图文草稿必须填写封面永久素材 ID（thumb_media_id）",
            }

        mode = str(payload.get("mode") or "add").strip().lower()
        target_media_id = str(payload.get("wechat_media_id") or article["wechat_media_id"] or "").strip()
        if mode not in ("add", "update"):
            return {"ok": False, "stage": "validation", "message": "提交方式必须是 add 或 update"}
        if mode == "update" and not target_media_id:
            return {"ok": False, "stage": "validation", "message": "当前文章尚未关联微信草稿 media_id，请使用新建模式"}
        try:
            layout = self.render_html(article["content_markdown"], theme, article["subtitle"], raw_html)
            content_html = layout["content_html"]
            diagrams = layout["mermaid_diagrams"]
            images = _decode_diagrams(diagrams, payload.get("mermaid_images", {}))
        except ValueError as exc:
            return {"ok": False, "stage": "mermaid_validation", "error_code": "INVALID_DIAGRAM", "message": str(exc)}
        if not content_html:
            return {"ok": False, "stage": "validation", "message": "文章正文不能为空"}

        draft_article: dict[str, Any] = {
            "article_type": "news",
            "title": title,
            "content": content_html,
            "thumb_media_id": thumb_media_id,
            "need_open_comment": 1 if need_open_comment else 0,
            "only_fans_can_comment": 1 if (need_open_comment and only_fans_can_comment) else 0,
        }
        if author:
            draft_article["author"] = author
        if digest:
            draft_article["digest"] = digest
        if content_source_url:
            draft_article["content_source_url"] = content_source_url

        try:
            normalize_draft_article(draft_article)
        except ValueError as exc:
            return {"ok": False, "stage": "validation", "message": str(exc)}

        task_id = self.database.create_writing_task(
            article_id=article_id,
            task_type="article.submit_draft",
            model_id=article["model_id"],
            model_name=article["model_name"],
            prompt_version=article["prompt_version"],
            input_data={
                "mode": mode,
                "title": title,
                "thumb_media_id": thumb_media_id,
                "target_media_id": target_media_id if mode == "update" else "",
                "confirmed_by": username,
                "mermaid_images": len(images),
            },
            status="running",
        )

        started = time.monotonic()
        urls: dict[str, str] = {}
        for diagram in diagrams:
            key = diagram["id"]
            if key in urls:
                continue
            draft_result = self.draft_service.upload_article_image(images[key], task_id, diagram["line"])
            if not draft_result["ok"]:
                break
            urls[key] = draft_result["url"]
        else:
            # Keep the editable template in writing_articles. Only the WeChat copy gets remote URLs.
            if urls:
                draft_article["content"] = sanitize_wechat_html(content_html, mermaid_urls=urls)
            if mode == "update":
                draft_result = self.draft_service.update_draft(target_media_id, 0, draft_article)
            else:
                draft_result = self.draft_service.add_draft([draft_article])
        duration_ms = max(0, int((time.monotonic() - started) * 1000))

        if not draft_result.get("ok"):
            self.database.finish_writing_task(
                task_id,
                status="failed",
                error_stage=str(draft_result.get("stage") or "wechat_api"),
                error_message=str(draft_result.get("message") or "提交草稿失败"),
                duration_ms=duration_ms,
            )
            return {
                **draft_result,
                "task_id": task_id,
            }

        saved_media_id = str(draft_result.get("media_id") or target_media_id)
        now = utc_now()
        updated = self.database.update_writing_article(
            article_id,
            {
                "title": title,
                "author": author,
                "digest": digest,
                "content_html": content_html,
                "theme": theme,
                "thumb_media_id": thumb_media_id,
                "content_source_url": content_source_url,
                "need_open_comment": need_open_comment,
                "only_fans_can_comment": need_open_comment and only_fans_can_comment,
                "wechat_media_id": saved_media_id,
                "submitted_at": now,
                "status": "draft_saved",
            },
        )
        assert updated is not None

        self.database.finish_writing_task(
            task_id,
            status="completed",
            output_data={"mode": mode, "media_id": saved_media_id, "uploaded_images": len(urls)},
            duration_ms=duration_ms,
        )
        action_label = "已更新微信草稿箱原草稿" if mode == "update" else "已成功提交到微信公众号草稿箱"
        if urls:
            action_label += f"，已上传 {len(urls)} 张 Mermaid 图片"
        return {
            "ok": True,
            "stage": "wechat_api",
            "mode": mode,
            "media_id": saved_media_id,
            "article": updated,
            "draft": draft_result.get("draft"),
            "task_id": task_id,
            "tasks": self.database.list_writing_tasks(article_id=article_id, limit=30),
            "message": f"{action_label}（media_id: {saved_media_id}）",
        }
