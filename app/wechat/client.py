"""Small, testable client for the WeChat Official Account API."""

from __future__ import annotations

import json
import logging
import secrets
import struct
import threading
import time
import zlib
from dataclasses import dataclass
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


logger = logging.getLogger(__name__)

VALID_ARTICLE_TYPES = {"news", "newspic"}
MAX_ARTICLES_PER_DRAFT = 8
MAX_NEWSPIC_IMAGES = 20
MAX_CONTENT_BYTES = 1024 * 1024
MAX_ARTICLE_IMAGE_BYTES = 1024 * 1024
TOKEN_REFRESH_BUFFER_SECONDS = 120

WECHAT_ERROR_HINTS: dict[int, str] = {
    40001: "access_token 无效，通常是 AppSecret 错误、令牌失效或公众号配置不匹配",
    40007: "不合法的媒体文件 media_id，请确认封面图 thumb_media_id 或图片 image_media_id 为有效的永久素材 ID",
    40009: "正文图片过大，请将图表拆分后重试",
    40013: "AppID 无效，请确认使用的是目标公众号的 AppID",
    40164: "调用来源 IP 不在公众号平台配置的白名单中",
    42001: "access_token 已过期，请重新获取令牌后重试",
    45003: "文章标题超过微信长度限制（建议不超过 32 个字）",
    45004: "文章摘要超过微信长度限制（建议不超过 120 个字）",
    45008: "图文正文大小或子文章数量超过微信限制（单篇草稿最多 8 篇，正文需少于 2 万字符且小于 1MB）",
    45009: "接口调用超过公众号每日限额",
    45011: "接口调用频率超过每分钟限制，请稍后重试",
    48001: "当前公众号或应用没有该接口权限，请检查公众号类型、开发者权限和接口白名单",
    53402: "指定的草稿 media_id 不存在、已删除或文章索引越界",
}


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


@dataclass
class DraftCountResult:
    total_count: int
    raw: dict[str, Any]


@dataclass
class DraftDetailResult:
    media_id: str
    news_item: list[dict[str, Any]]
    raw: dict[str, Any]


@dataclass
class DraftCreateResult:
    media_id: str
    raw: dict[str, Any]


@dataclass
class DraftActionResult:
    media_id: str
    raw: dict[str, Any]


@dataclass
class DraftSwitchResult:
    is_open: bool | None
    checkonly: bool
    raw: dict[str, Any]


def get_error_hint(error_code: int | None) -> str:
    if error_code is None:
        return ""
    return WECHAT_ERROR_HINTS.get(error_code, "")


def validate_article_png(data: bytes) -> None:
    """Check the browser's PNG container without inflating untrusted pixel data."""
    if len(data) >= MAX_ARTICLE_IMAGE_BYTES:
        raise ValueError("正文 PNG 图片必须小于 1 MB")
    if not data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") or len(data) < 33:
        raise ValueError("正文图片不是有效的 PNG")
    width, height = struct.unpack_from(">II", data, 16)
    if not width or not height or max(width, height) > 8192 or width * height > 16_000_000:
        raise ValueError("PNG 尺寸无效或图表过大，请拆分")
    offset = 8
    has_pixels = False
    while offset + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 8 + size
        if end + 4 > len(data) or zlib.crc32(data[offset + 4:end]) != struct.unpack_from(">I", data, end)[0]:
            break
        if kind == b"IDAT" and size:
            has_pixels = True
        if kind == b"IEND":
            if has_pixels and not size and end + 4 == len(data):
                return
            break
        offset = end + 4
    raise ValueError("PNG 数据不完整或已损坏")


def _parse_flag(value: Any, field_name: str) -> int:
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int) and value in (0, 1):
        return value
    raise ValueError(f"{field_name} 必须是 0 或 1")


def normalize_draft_article(article: Any) -> dict[str, Any]:
    """Validate and normalize a single WeChat draft article payload."""

    if not isinstance(article, dict):
        raise ValueError("文章数据必须是 JSON 对象")

    raw_type = str(article.get("article_type") or "news").strip() or "news"
    if raw_type not in VALID_ARTICLE_TYPES:
        raise ValueError(f"article_type 仅支持 news 或 newspic，收到 {raw_type!r}")

    title = str(article.get("title") or "").strip()
    if not title:
        raise ValueError("文章标题 title 不能为空")

    content_raw = article.get("content")
    if content_raw is None:
        content = ""
    elif isinstance(content_raw, str):
        content = content_raw
    else:
        raise ValueError("文章正文 content 必须是字符串")

    if raw_type == "news" and not content.strip():
        raise ValueError("图文消息（news）的正文 content 不能为空")
    if len(content.encode("utf-8")) > MAX_CONTENT_BYTES:
        raise ValueError("文章正文 content 超过 1MB 限制")

    normalized: dict[str, Any] = {
        "article_type": raw_type,
        "title": title,
        "content": content,
    }

    for optional_text in ("author", "digest", "content_source_url", "pic_crop_235_1", "pic_crop_1_1"):
        if optional_text in article and article[optional_text] is not None:
            text_value = str(article[optional_text]).strip()
            if text_value:
                normalized[optional_text] = text_value

    thumb_media_id = str(article.get("thumb_media_id") or "").strip()
    if raw_type == "news":
        if not thumb_media_id:
            raise ValueError("图文消息（news）必须填写封面永久素材 ID（thumb_media_id）")
        normalized["thumb_media_id"] = thumb_media_id
    elif thumb_media_id:
        normalized["thumb_media_id"] = thumb_media_id

    for flag_field in ("need_open_comment", "only_fans_can_comment"):
        if flag_field in article and article[flag_field] is not None:
            normalized[flag_field] = _parse_flag(article[flag_field], flag_field)

    image_info = article.get("image_info")
    if raw_type == "newspic":
        if not isinstance(image_info, dict):
            raise ValueError("图片消息（newspic）必须提供 image_info 对象")
        raw_list = image_info.get("image_list")
        if not isinstance(raw_list, list) or not raw_list:
            raise ValueError("图片消息（newspic）的 image_info.image_list 不能为空")
        if len(raw_list) > MAX_NEWSPIC_IMAGES:
            raise ValueError(f"图片消息最多支持 {MAX_NEWSPIC_IMAGES} 张图片")
        cleaned_images: list[dict[str, str]] = []
        for idx, item in enumerate(raw_list):
            if not isinstance(item, dict) or not str(item.get("image_media_id") or "").strip():
                raise ValueError(f"image_info.image_list[{idx}] 缺少有效的 image_media_id")
            cleaned_images.append({"image_media_id": str(item["image_media_id"]).strip()})
        normalized["image_info"] = {"image_list": cleaned_images}
    elif image_info is not None:
        if not isinstance(image_info, dict):
            raise ValueError("image_info 必须是 JSON 对象")
        normalized["image_info"] = image_info

    for object_field in ("cover_info", "product_info"):
        if object_field in article and article[object_field] is not None:
            if not isinstance(article[object_field], dict):
                raise ValueError(f"{object_field} 必须是 JSON 对象")
            if article[object_field]:
                normalized[object_field] = article[object_field]

    return normalized


class WechatClient:
    def __init__(
        self,
        appid: str,
        appsecret: str,
        base_url: str = "https://api.weixin.qq.com",
        timeout: float = 15,
        opener: Callable[..., Any] = urlopen,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.appid = appid
        self.appsecret = appsecret
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.opener = opener
        self._clock = clock
        self._token_lock = threading.Lock()
        self._cached_token: str | None = None
        self._token_expires_at: float = 0.0

    def invalidate_token(self) -> None:
        with self._token_lock:
            self._cached_token = None
            self._token_expires_at = 0.0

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

    def _acquire_access_token(self, *, force_refresh: bool = False) -> tuple[str, bool]:
        with self._token_lock:
            now = self._clock()
            if not force_refresh and self._cached_token and now < self._token_expires_at:
                return self._cached_token, True
            token_response = self.get_access_token()
            access_token = str(token_response.get("access_token") or "")
            if not access_token:
                raise WechatApiError("微信令牌响应中没有 access_token", response=token_response)
            expires_in = int(token_response.get("expires_in") or 7200)
            ttl = max(0, expires_in - TOKEN_REFRESH_BUFFER_SECONDS)
            self._cached_token = access_token
            self._token_expires_at = self._clock() + ttl
            return access_token, False

    def _authed_request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        multipart: tuple[str, bytes] | None = None,
    ) -> dict[str, Any]:
        access_token, from_cache = self._acquire_access_token()
        for attempt in range(2):
            params: dict[str, Any] = {"access_token": access_token}
            if query:
                params.update(query)
            url = f"{self.base_url}{path}?{urlencode(params)}"
            headers: dict[str, str] = {}
            data: bytes | None = None
            if multipart is not None:
                boundary, data = multipart
                headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
            elif json_body is not None:
                # WeChat draft APIs explicitly disallow Unicode-escaped Chinese (\uXXXX).
                data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
                headers["Content-Type"] = "application/json; charset=utf-8"
            elif method.upper() == "POST":
                data = b""
            request = Request(url, data=data, headers=headers, method=method.upper())
            try:
                return self._request_json(request)
            except WechatApiError as exc:
                if attempt == 0 and from_cache and exc.error_code in (40001, 42001):
                    logger.info("微信接口 %s 刷新令牌后重试，重试次数 1，错误码 %s", path, exc.error_code)
                    access_token, from_cache = self._acquire_access_token(force_refresh=True)
                    continue
                raise
        raise WechatApiError("微信接口请求失败")

    def upload_article_image(self, png: bytes) -> str:
        validate_article_png(png)
        boundary = "wechat-" + secrets.token_hex(16)
        body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="media"; filename="diagram.png"\r\n'
            'Content-Type: image/png\r\n\r\n'
        ).encode("ascii") + png + f"\r\n--{boundary}--\r\n".encode("ascii")
        response = self._authed_request("POST", "/cgi-bin/media/uploadimg", multipart=(boundary, body))
        url = str(response.get("url") or "").strip()
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or "access_token" in url.lower()
            or any(ch.isspace() for ch in url)
        ):
            raise WechatApiError("微信未返回有效的正文图片 URL")
        return url

    def batch_get_drafts(self, offset: int = 0, count: int = 1, no_content: int = 1) -> DraftBatchResult:
        if offset < 0:
            raise ValueError("offset 必须大于等于 0")
        if count < 1 or count > 20:
            raise ValueError("count 必须在 1 到 20 之间")
        response = self._authed_request(
            "POST",
            "/cgi-bin/draft/batchget",
            json_body={"offset": offset, "count": count, "no_content": 1 if no_content else 0},
        )
        items = response.get("item") or []
        return DraftBatchResult(
            total_count=int(response.get("total_count") or 0),
            item_count=int(response.get("item_count") or len(items)),
            items=items,
            raw=response,
        )

    def get_draft_count(self) -> DraftCountResult:
        response = self._authed_request("GET", "/cgi-bin/draft/count")
        return DraftCountResult(total_count=int(response.get("total_count") or 0), raw=response)

    def get_draft(self, media_id: str) -> DraftDetailResult:
        cleaned = str(media_id or "").strip()
        if not cleaned:
            raise ValueError("media_id 不能为空")
        response = self._authed_request("POST", "/cgi-bin/draft/get", json_body={"media_id": cleaned})
        news_item = response.get("news_item") or []
        if not isinstance(news_item, list):
            raise WechatApiError("微信草稿详情响应中的 news_item 格式无效", response=response)
        return DraftDetailResult(media_id=cleaned, news_item=news_item, raw=response)

    def add_draft(self, articles: list[dict[str, Any]]) -> DraftCreateResult:
        if not isinstance(articles, list) or not articles:
            raise ValueError("articles 必须是非空数组")
        if len(articles) > MAX_ARTICLES_PER_DRAFT:
            raise ValueError(f"单篇草稿最多包含 {MAX_ARTICLES_PER_DRAFT} 篇文章")
        normalized = [normalize_draft_article(item) for item in articles]
        response = self._authed_request("POST", "/cgi-bin/draft/add", json_body={"articles": normalized})
        media_id = str(response.get("media_id") or "").strip()
        if not media_id:
            raise WechatApiError("微信新建草稿响应中缺少 media_id", response=response)
        return DraftCreateResult(media_id=media_id, raw=response)

    def update_draft(self, media_id: str, index: int, article: dict[str, Any]) -> DraftActionResult:
        cleaned = str(media_id or "").strip()
        if not cleaned:
            raise ValueError("media_id 不能为空")
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError("index 必须是大于等于 0 的整数")
        normalized = normalize_draft_article(article)
        response = self._authed_request(
            "POST",
            "/cgi-bin/draft/update",
            json_body={"media_id": cleaned, "index": index, "articles": normalized},
        )
        return DraftActionResult(media_id=cleaned, raw=response)

    def delete_draft(self, media_id: str) -> DraftActionResult:
        cleaned = str(media_id or "").strip()
        if not cleaned:
            raise ValueError("media_id 不能为空")
        response = self._authed_request("POST", "/cgi-bin/draft/delete", json_body={"media_id": cleaned})
        return DraftActionResult(media_id=cleaned, raw=response)

    def switch_draft(self, checkonly: bool = True) -> DraftSwitchResult:
        query = {"checkonly": 1} if checkonly else None
        response = self._authed_request("POST", "/cgi-bin/draft/switch", query=query)
        is_open: bool | None = None
        if "is_open" in response and response["is_open"] is not None:
            is_open = bool(int(response["is_open"]))
        return DraftSwitchResult(is_open=is_open, checkonly=checkonly, raw=response)
