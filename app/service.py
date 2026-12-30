"""Application services that coordinate config, WeChat and persistence."""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.db import Database
from app.wechat.client import WechatApiError, WechatClient


class DraftService:
    def __init__(self, settings: Settings, database: Database):
        self.settings = settings
        self.database = database

    def check_and_fetch(self, offset: int = 0, count: int = 1, no_content: int = 1) -> dict[str, Any]:
        request_data = {"offset": offset, "count": count, "no_content": no_content}
        if not self.settings.has_wechat_credentials:
            message = "未配置公众号凭证，请复制 .env.example 为 .env 并填写 WECHAT_APPID、WECHAT_APPSECRET"
            self.database.log_request("draft.batchget", False, request_data, error_message=message)
            return {"ok": False, "stage": "config", "message": message}
        client = WechatClient(
            self.settings.appid,
            self.settings.appsecret,
            self.settings.wechat_api_base_url,
            self.settings.request_timeout,
        )
        try:
            result = client.batch_get_drafts(offset, count, no_content)
        except (WechatApiError, ValueError) as exc:
            error_code = exc.error_code if isinstance(exc, WechatApiError) else None
            message = str(exc)
            hint = self._permission_hint(error_code)
            if hint:
                message = f"{message}。{hint}"
            response = exc.response if isinstance(exc, WechatApiError) else {}
            self.database.log_request("draft.batchget", False, request_data, response, error_code, message)
            return {
                "ok": False,
                "stage": "wechat_api",
                "error_code": error_code,
                "message": message,
                "response": response,
            }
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

    @staticmethod
    def _permission_hint(error_code: int | None) -> str:
        hints = {
            48001: "当前公众号或应用没有该接口权限，请检查公众号类型、开发者权限和接口白名单",
            40001: "access_token 无效，通常是 AppSecret 错误、令牌失效或公众号配置不匹配",
            40013: "AppID 无效，请确认使用的是目标公众号的 AppID",
            40164: "调用来源 IP 不在公众号平台配置的白名单中",
        }
        return hints.get(error_code, "")

