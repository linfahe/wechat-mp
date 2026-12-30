"""Small, testable client for the WeChat Official Account API."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class WechatApiError(Exception):
    def __init__(self, message: str, error_code: int | None = None, response: dict[str, Any] | None = None):
        super().__init__(message)
        self.error_code = error_code
        self.response = response or {}


@dataclass
class DraftBatchResult:
    total_count: int
    item_count: int
    items: list[dict[str, Any]]
    raw: dict[str, Any]


class WechatClient:
    def __init__(
        self,
        appid: str,
        appsecret: str,
        base_url: str = "https://api.weixin.qq.com",
        timeout: float = 15,
        opener: Callable[..., Any] = urlopen,
    ):
        self.appid = appid
        self.appsecret = appsecret
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.opener = opener

    def _request_json(self, request: Request) -> dict[str, Any]:
        try:
            with self.opener(request, timeout=self.timeout) as response:
                payload = response.read().decode("utf-8")
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise WechatApiError(f"微信接口 HTTP 错误 {exc.code}: {body}") from exc
        except URLError as exc:
            raise WechatApiError(f"无法连接微信接口: {exc.reason}") from exc
        except TimeoutError as exc:
            raise WechatApiError("请求微信接口超时") from exc
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise WechatApiError("微信接口返回了无法解析的 JSON") from exc
        if not isinstance(data, dict):
            raise WechatApiError("微信接口返回格式不是 JSON 对象")
        if data.get("errcode") not in (None, 0):
            code = int(data.get("errcode"))
            message = str(data.get("errmsg") or "微信接口返回错误")
            raise WechatApiError(f"微信接口错误 {code}: {message}", code, data)
        return data

    def get_access_token(self) -> dict[str, Any]:
        if not self.appid or not self.appsecret:
            raise WechatApiError("缺少 WECHAT_APPID 或 WECHAT_APPSECRET")
        query = urlencode({"grant_type": "client_credential", "appid": self.appid, "secret": self.appsecret})
        request = Request(f"{self.base_url}/cgi-bin/token?{query}", method="GET")
        return self._request_json(request)

    def batch_get_drafts(self, offset: int = 0, count: int = 1, no_content: int = 1) -> DraftBatchResult:
        if offset < 0:
            raise ValueError("offset 必须大于等于 0")
        if count < 1 or count > 20:
            raise ValueError("count 必须在 1 到 20 之间")
        token_response = self.get_access_token()
        access_token = str(token_response.get("access_token") or "")
        if not access_token:
            raise WechatApiError("微信令牌响应中没有 access_token", response=token_response)
        payload = json.dumps({"offset": offset, "count": count, "no_content": 1 if no_content else 0}).encode("utf-8")
        request = Request(
            f"{self.base_url}/cgi-bin/draft/batchget?access_token={access_token}",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        response = self._request_json(request)
        items = response.get("item") or []
        return DraftBatchResult(
            total_count=int(response.get("total_count") or 0),
            item_count=int(response.get("item_count") or len(items)),
            items=items,
            raw=response,
        )

