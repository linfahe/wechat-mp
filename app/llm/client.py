"""Dependency-free unified LLM client supporting OpenAI-compatible, Anthropic, and Gemini APIs."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen


VALID_PROVIDERS = {"openai_compatible", "anthropic", "gemini"}
DEFAULT_MODEL_TIMEOUT = 120.0
MIN_MODEL_TIMEOUT = 5.0
MAX_MODEL_TIMEOUT = 600.0
MIN_MAX_TOKENS = 64
MAX_MAX_TOKENS = 128000

SENSITIVE_HEADER_KEYS = {
    "authorization",
    "x-api-key",
    "api-key",
    "x-goog-api-key",
    "cookie",
    "proxy-authorization",
}

PROVIDER_PRESETS: list[dict[str, Any]] = [
    {
        "id": "openai",
        "label": "OpenAI",
        "provider": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "model_name": "gpt-4o",
        "requires_key": True,
    },
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "provider": "openai_compatible",
        "base_url": "https://api.deepseek.com/v1",
        "model_name": "deepseek-chat",
        "requires_key": True,
    },
    {
        "id": "qwen",
        "label": "通义千问 (DashScope)",
        "provider": "openai_compatible",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model_name": "qwen-plus",
        "requires_key": True,
    },
    {
        "id": "zhipu",
        "label": "智谱 GLM",
        "provider": "openai_compatible",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model_name": "glm-4-plus",
        "requires_key": True,
    },
    {
        "id": "moonshot",
        "label": "Moonshot / Kimi",
        "provider": "openai_compatible",
        "base_url": "https://api.moonshot.cn/v1",
        "model_name": "moonshot-v1-8k",
        "requires_key": True,
    },
    {
        "id": "anthropic",
        "label": "Anthropic Claude",
        "provider": "anthropic",
        "base_url": "https://api.anthropic.com",
        "model_name": "claude-3-7-sonnet-latest",
        "requires_key": True,
    },
    {
        "id": "gemini",
        "label": "Google Gemini",
        "provider": "gemini",
        "base_url": "https://generativelanguage.googleapis.com",
        "model_name": "gemini-2.5-pro",
        "requires_key": True,
    },
    {
        "id": "ollama",
        "label": "Ollama (本地模型)",
        "provider": "openai_compatible",
        "base_url": "http://127.0.0.1:11434/v1",
        "model_name": "qwen2.5:14b",
        "requires_key": False,
    },
]


class LlmApiError(Exception):
    def __init__(
        self,
        message: str,
        *,
        stage: str = "llm_api",
        status_code: int | None = None,
        response: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.stage = stage
        self.status_code = status_code
        self.response = response or {}


@dataclass(frozen=True)
class LlmModelConfig:
    id: int | None
    name: str
    provider: str
    base_url: str
    model_name: str
    api_key: str = ""
    temperature: float = 0.7
    max_tokens: int = 4096
    timeout_seconds: float = DEFAULT_MODEL_TIMEOUT
    system_prompt: str = ""
    extra_headers: dict[str, str] = field(default_factory=dict)


@dataclass
class LlmChatResult:
    content: str
    model: str
    usage: dict[str, int]
    latency_ms: int
    raw: dict[str, Any]


def mask_api_key(api_key: str) -> str:
    cleaned = str(api_key or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "***"
    return f"{cleaned[:4]}***{cleaned[-4:]}"


def redact_secret_text(text: str, secret: str = "") -> str:
    result = str(text or "")
    if secret and len(secret) >= 4:
        result = result.replace(secret, "***")
    result = re.sub(r"(Bearer\s+)[A-Za-z0-9._\-]+", r"\1***", result, flags=re.IGNORECASE)
    result = re.sub(r"([?&](?:key|api_key|token)=)[^&\s]+", r"\1***", result, flags=re.IGNORECASE)
    return result


def sanitize_headers(headers: dict[str, str]) -> dict[str, str]:
    sanitized: dict[str, str] = {}
    for key, value in headers.items():
        if str(key).strip().lower() in SENSITIVE_HEADER_KEYS:
            sanitized[str(key)] = "***"
        else:
            sanitized[str(key)] = str(value)
    return sanitized


def normalize_base_url(base_url: str, provider: str = "openai_compatible") -> str:
    cleaned = str(base_url or "").strip().rstrip("/")
    if not cleaned:
        raise ValueError("模型接口地址（base_url）不能为空")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("模型接口地址必须是以 http:// 或 https:// 开头的有效 URL")
    if provider not in VALID_PROVIDERS:
        raise ValueError(f"不支持的模型协议类型：{provider}")
    return cleaned


def _parse_extra_headers(raw_headers: Any) -> dict[str, str]:
    if raw_headers is None or raw_headers == "":
        return {}
    if isinstance(raw_headers, str):
        try:
            parsed = json.loads(raw_headers)
        except json.JSONDecodeError as exc:
            raise ValueError(f"extra_headers 必须是合法的 JSON 对象：{exc}") from exc
    elif isinstance(raw_headers, dict):
        parsed = raw_headers
    else:
        raise ValueError("extra_headers 必须是 JSON 对象")

    if not isinstance(parsed, dict):
        raise ValueError("extra_headers 必须是 JSON 对象")

    cleaned: dict[str, str] = {}
    for key, value in parsed.items():
        k = str(key).strip()
        if not k:
            continue
        if "\n" in k or "\r" in k or "\n" in str(value) or "\r" in str(value):
            raise ValueError(f"自定义请求头 {k!r} 包含非法换行符")
        cleaned[k] = str(value).strip()
    return cleaned


def validate_model_payload(payload: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    """Validate and normalize model creation/update fields."""

    if not isinstance(payload, dict):
        raise ValueError("请求参数必须是 JSON 对象")

    result: dict[str, Any] = {}

    if not partial or "name" in payload:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("模型名称（name）不能为空")
        if len(name) > 80:
            raise ValueError("模型名称不能超过 80 个字符")
        result["name"] = name

    provider = str(payload.get("provider") or "openai_compatible").strip() or "openai_compatible"
    if not partial or "provider" in payload:
        if provider not in VALID_PROVIDERS:
            raise ValueError(f"模型协议 provider 仅支持 {', '.join(sorted(VALID_PROVIDERS))}")
        result["provider"] = provider

    if not partial or "base_url" in payload:
        result["base_url"] = normalize_base_url(str(payload.get("base_url") or ""), result.get("provider", provider))

    if not partial or "model_name" in payload:
        model_name = str(payload.get("model_name") or "").strip()
        if not model_name:
            raise ValueError("模型标识（model_name）不能为空")
        if len(model_name) > 120:
            raise ValueError("模型标识不能超过 120 个字符")
        result["model_name"] = model_name

    if "clear_api_key" in payload and bool(payload.get("clear_api_key")):
        result["api_key"] = ""
    elif "api_key" in payload:
        raw_key = payload.get("api_key")
        if raw_key is not None:
            cleaned_key = str(raw_key).strip()
            if not partial or cleaned_key:
                result["api_key"] = cleaned_key
    elif not partial:
        result["api_key"] = ""

    if not partial or "temperature" in payload:
        raw_temp = payload.get("temperature", 0.7)
        try:
            temp = float(raw_temp)
        except (TypeError, ValueError) as exc:
            raise ValueError("temperature 必须是数字") from exc
        if not (0.0 <= temp <= 2.0):
            raise ValueError("temperature 必须在 0 到 2 之间")
        result["temperature"] = round(temp, 3)

    if not partial or "max_tokens" in payload:
        raw_max = payload.get("max_tokens", 4096)
        if isinstance(raw_max, bool):
            raise ValueError("max_tokens 必须是整数")
        try:
            max_tokens = int(raw_max)
        except (TypeError, ValueError) as exc:
            raise ValueError("max_tokens 必须是整数") from exc
        if not (MIN_MAX_TOKENS <= max_tokens <= MAX_MAX_TOKENS):
            raise ValueError(f"max_tokens 必须在 {MIN_MAX_TOKENS} 到 {MAX_MAX_TOKENS} 之间")
        result["max_tokens"] = max_tokens

    if not partial or "timeout_seconds" in payload:
        raw_timeout = payload.get("timeout_seconds", DEFAULT_MODEL_TIMEOUT)
        try:
            timeout_seconds = float(raw_timeout)
        except (TypeError, ValueError) as exc:
            raise ValueError("timeout_seconds 必须是数字") from exc
        if not (MIN_MODEL_TIMEOUT <= timeout_seconds <= MAX_MODEL_TIMEOUT):
            raise ValueError(f"超时时间必须在 {int(MIN_MODEL_TIMEOUT)} 到 {int(MAX_MODEL_TIMEOUT)} 秒之间")
        result["timeout_seconds"] = round(timeout_seconds, 2)

    if not partial or "system_prompt" in payload:
        result["system_prompt"] = str(payload.get("system_prompt") or "").strip()

    if not partial or "extra_headers" in payload:
        result["extra_headers"] = _parse_extra_headers(payload.get("extra_headers"))

    if not partial or "is_default" in payload:
        result["is_default"] = bool(payload.get("is_default", False))

    if not partial or "enabled" in payload:
        result["enabled"] = bool(payload.get("enabled", True))

    return result


class LlmClient:
    """Unified stdlib HTTP client for calling configured LLM endpoints."""

    def __init__(
        self,
        config: LlmModelConfig,
        *,
        opener: Callable[..., Any] = urlopen,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.config = config
        self.opener = opener
        self._clock = clock

    def _endpoint_url(self) -> str:
        base = self.config.base_url.rstrip("/")
        if self.config.provider == "openai_compatible":
            if base.endswith("/chat/completions"):
                return base
            return f"{base}/chat/completions"
        if self.config.provider == "anthropic":
            if base.endswith("/messages"):
                return base
            if base.endswith("/v1"):
                return f"{base}/messages"
            return f"{base}/v1/messages"
        if self.config.provider == "gemini":
            if base.endswith(":generateContent"):
                return base
            encoded_model = quote(self.config.model_name, safe=".-_:")
            if base.endswith("/v1beta") or base.endswith("/v1"):
                return f"{base}/models/{encoded_model}:generateContent"
            return f"{base}/v1beta/models/{encoded_model}:generateContent"
        raise LlmApiError(f"不支持的模型协议：{self.config.provider}", stage="validation")

    def _build_request(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> tuple[Request, float]:
        eff_temp = self.config.temperature if temperature is None else temperature
        eff_max_tokens = self.config.max_tokens if max_tokens is None else max_tokens
        eff_timeout = self.config.timeout_seconds if timeout is None else timeout

        url = self._endpoint_url()
        headers: dict[str, str] = {
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
            "User-Agent": "wechat-mp-studio/0.1",
        }
        headers.update(self.config.extra_headers)

        if self.config.provider == "openai_compatible":
            if self.config.api_key:
                headers["Authorization"] = f"Bearer {self.config.api_key}"
            body: dict[str, Any] = {
                "model": self.config.model_name,
                "messages": messages,
                "temperature": eff_temp,
                "max_tokens": eff_max_tokens,
            }
        elif self.config.provider == "anthropic":
            headers.setdefault("anthropic-version", "2023-06-01")
            if self.config.api_key:
                headers["x-api-key"] = self.config.api_key
            system_parts = [m["content"] for m in messages if m.get("role") == "system" and m.get("content")]
            chat_messages = [
                {"role": "assistant" if m.get("role") == "assistant" else "user", "content": m.get("content", "")}
                for m in messages
                if m.get("role") != "system"
            ]
            if not chat_messages:
                chat_messages = [{"role": "user", "content": "Hello"}]
            body = {
                "model": self.config.model_name,
                "messages": chat_messages,
                "max_tokens": eff_max_tokens,
                "temperature": eff_temp,
            }
            if system_parts:
                body["system"] = "\n\n".join(system_parts)
        elif self.config.provider == "gemini":
            if self.config.api_key:
                headers["x-goog-api-key"] = self.config.api_key
            system_parts = [m["content"] for m in messages if m.get("role") == "system" and m.get("content")]
            contents = []
            for m in messages:
                if m.get("role") == "system":
                    continue
                role = "model" if m.get("role") == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": m.get("content", "")}]})
            if not contents:
                contents = [{"role": "user", "parts": [{"text": "Hello"}]}]
            body = {
                "contents": contents,
                "generationConfig": {
                    "temperature": eff_temp,
                    "maxOutputTokens": eff_max_tokens,
                },
            }
            if system_parts:
                body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
        else:
            raise LlmApiError(f"不支持的模型协议：{self.config.provider}", stage="validation")

        raw_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
        return Request(url, data=raw_bytes, headers=headers, method="POST"), eff_timeout

    def _parse_response(self, data: dict[str, Any]) -> tuple[str, str, dict[str, int]]:
        if self.config.provider == "openai_compatible":
            if "error" in data and data["error"]:
                err = data["error"]
                err_msg = err.get("message") if isinstance(err, dict) else str(err)
                raise LlmApiError(
                    redact_secret_text(f"模型接口返回错误：{err_msg}", self.config.api_key),
                    response=data,
                )
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                raise LlmApiError("模型响应中缺少 choices 字段", response=data)
            message = choices[0].get("message") or {}
            content_raw = message.get("content")
            if isinstance(content_raw, list):
                parts = [
                    str(block.get("text") or "")
                    for block in content_raw
                    if isinstance(block, dict) and block.get("text")
                ]
                content = "\n".join(parts).strip()
            else:
                content = str(content_raw or "").strip()
            if not content and message.get("reasoning_content"):
                content = str(message.get("reasoning_content") or "").strip()
            usage_raw = data.get("usage") or {}
            usage = {
                "prompt_tokens": int(usage_raw.get("prompt_tokens") or 0),
                "completion_tokens": int(usage_raw.get("completion_tokens") or 0),
                "total_tokens": int(usage_raw.get("total_tokens") or 0),
            }
            if usage["total_tokens"] == 0 and (usage["prompt_tokens"] or usage["completion_tokens"]):
                usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
            model_used = str(data.get("model") or self.config.model_name)
            return content, model_used, usage

        if self.config.provider == "anthropic":
            if data.get("type") == "error" or data.get("error"):
                err = data.get("error") or {}
                err_msg = err.get("message") if isinstance(err, dict) else str(err)
                raise LlmApiError(
                    redact_secret_text(f"Anthropic 接口返回错误：{err_msg}", self.config.api_key),
                    response=data,
                )
            blocks = data.get("content")
            if not isinstance(blocks, list) or not blocks:
                raise LlmApiError("Anthropic 响应中缺少 content 字段", response=data)
            parts = [
                str(block.get("text") or "")
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            content = "\n".join(parts).strip()
            usage_raw = data.get("usage") or {}
            prompt_tokens = int(usage_raw.get("input_tokens") or 0)
            completion_tokens = int(usage_raw.get("output_tokens") or 0)
            usage = {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            }
            model_used = str(data.get("model") or self.config.model_name)
            return content, model_used, usage

        if self.config.provider == "gemini":
            if data.get("error"):
                err = data["error"]
                err_msg = err.get("message") if isinstance(err, dict) else str(err)
                raise LlmApiError(
                    redact_secret_text(f"Gemini 接口返回错误：{err_msg}", self.config.api_key),
                    response=data,
                )
            candidates = data.get("candidates")
            if not isinstance(candidates, list) or not candidates:
                raise LlmApiError("Gemini 响应中缺少 candidates 字段", response=data)
            parts_raw = ((candidates[0].get("content") or {}).get("parts")) or []
            parts = [str(part.get("text") or "") for part in parts_raw if isinstance(part, dict) and part.get("text")]
            content = "\n".join(parts).strip()
            usage_raw = data.get("usageMetadata") or {}
            prompt_tokens = int(usage_raw.get("promptTokenCount") or 0)
            completion_tokens = int(usage_raw.get("candidatesTokenCount") or 0)
            total_tokens = int(usage_raw.get("totalTokenCount") or (prompt_tokens + completion_tokens))
            usage = {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            }
            model_used = str(data.get("modelVersion") or self.config.model_name)
            return content, model_used, usage

        raise LlmApiError(f"不支持的模型协议：{self.config.provider}", stage="validation")

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> LlmChatResult:
        request, eff_timeout = self._build_request(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )
        started = self._clock()
        try:
            with self.opener(request, timeout=eff_timeout) as response:
                raw_text = response.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            detail = _extract_http_error_detail(body)
            safe_detail = redact_secret_text(detail, self.config.api_key)
            raise LlmApiError(
                f"模型接口 HTTP {exc.code} 错误：{safe_detail}",
                stage="llm_api",
                status_code=exc.code,
                response={"status_code": exc.code, "body": safe_detail[:1000]},
            ) from exc
        except URLError as exc:
            safe_reason = redact_secret_text(str(exc.reason), self.config.api_key)
            raise LlmApiError(f"无法连接模型接口：{safe_reason}", stage="network") from exc
        except TimeoutError as exc:
            raise LlmApiError(f"请求模型接口超时（>{eff_timeout:.0f}s）", stage="timeout") from exc
        except OSError as exc:
            safe_err = redact_secret_text(str(exc), self.config.api_key)
            raise LlmApiError(f"模型接口网络异常：{safe_err}", stage="network") from exc

        latency_ms = max(0, int((self._clock() - started) * 1000))
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            snippet = redact_secret_text(raw_text[:240], self.config.api_key)
            raise LlmApiError(f"模型接口返回了无法解析的 JSON：{snippet}", stage="parse") from exc

        if not isinstance(parsed, dict):
            raise LlmApiError("模型接口返回格式不是 JSON 对象", stage="parse")

        content, model_used, usage = self._parse_response(parsed)
        if not content:
            raise LlmApiError("模型返回了空内容，请检查模型配置或提示词", stage="empty_output", response=parsed)

        return LlmChatResult(
            content=content,
            model=model_used,
            usage=usage,
            latency_ms=latency_ms,
            raw=parsed,
        )

    def test_connection(self) -> LlmChatResult:
        """Run a lightweight connectivity check against the configured model."""

        messages = [
            {"role": "system", "content": "You are a connectivity test assistant. Reply briefly with OK."},
            {"role": "user", "content": "Please reply OK."},
        ]
        return self.chat(
            messages,
            temperature=0.0,
            max_tokens=64,
            timeout=min(self.config.timeout_seconds, 30.0),
        )


def _extract_http_error_detail(body: str) -> str:
    cleaned = body.strip()
    if not cleaned:
        return "空响应"
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        return cleaned[:400]
    if isinstance(parsed, dict):
        err = parsed.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("detail") or err.get("type")
            if msg:
                return str(msg)[:400]
        elif isinstance(err, str) and err:
            return err[:400]
        if parsed.get("message"):
            return str(parsed["message"])[:400]
    return cleaned[:400]
