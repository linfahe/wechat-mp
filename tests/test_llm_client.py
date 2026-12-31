import io
import json
import unittest
from urllib.error import HTTPError

from app.llm import (
    LlmApiError,
    LlmClient,
    LlmModelConfig,
    extract_json_object,
    mask_api_key,
    parse_cover_prompt_output,
    parse_digest_output,
    parse_review_output,
    parse_title_output,
    parse_write_output,
    render_wechat_html,
    sanitize_wechat_html,
    validate_model_payload,
)


class FakeHttpResponse:
    def __init__(self, payload: dict):
        self.payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


class LlmClientAndFormatterTest(unittest.TestCase):
    def test_openai_compatible_request_and_response(self):
        captured = {}

        def fake_opener(request, timeout):
            captured["url"] = request.full_url
            captured["headers"] = {k.lower(): v for k, v in request.header_items()}
            captured["body"] = json.loads(request.data.decode("utf-8"))
            captured["timeout"] = timeout
            return FakeHttpResponse(
                {
                    "model": "deepseek-chat",
                    "choices": [{"message": {"content": "OK"}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
                }
            )

        cfg = LlmModelConfig(
            id=1,
            name="DeepSeek",
            provider="openai_compatible",
            base_url="https://api.deepseek.com/v1",
            model_name="deepseek-chat",
            api_key="sk-secret-12345678",
            temperature=0.6,
            max_tokens=2048,
            timeout_seconds=60.0,
            extra_headers={"X-Custom": "demo"},
        )
        client = LlmClient(cfg, opener=fake_opener)
        result = client.chat([{"role": "user", "content": "hi"}])

        self.assertEqual(captured["url"], "https://api.deepseek.com/v1/chat/completions")
        self.assertEqual(captured["headers"]["authorization"], "Bearer sk-secret-12345678")
        self.assertEqual(captured["headers"]["x-custom"], "demo")
        self.assertEqual(captured["body"]["model"], "deepseek-chat")
        self.assertEqual(result.content, "OK")
        self.assertEqual(result.usage["total_tokens"], 15)

    def test_anthropic_request_and_usage_mapping(self):
        captured = {}

        def fake_opener(request, timeout):
            captured["url"] = request.full_url
            captured["headers"] = {k.lower(): v for k, v in request.header_items()}
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return FakeHttpResponse(
                {
                    "model": "claude-3-7-sonnet-latest",
                    "content": [{"type": "text", "text": "Hello from Claude"}],
                    "usage": {"input_tokens": 20, "output_tokens": 8},
                }
            )

        cfg = LlmModelConfig(
            id=2,
            name="Claude",
            provider="anthropic",
            base_url="https://api.anthropic.com",
            model_name="claude-3-7-sonnet-latest",
            api_key="sk-ant-99998888",
        )
        result = LlmClient(cfg, opener=fake_opener).chat(
            [
                {"role": "system", "content": "System guide"},
                {"role": "user", "content": "Write"},
            ]
        )

        self.assertEqual(captured["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(captured["headers"]["x-api-key"], "sk-ant-99998888")
        self.assertEqual(captured["headers"]["anthropic-version"], "2023-06-01")
        self.assertEqual(captured["body"]["system"], "System guide")
        self.assertEqual(len(captured["body"]["messages"]), 1)
        self.assertEqual(result.content, "Hello from Claude")
        self.assertEqual(result.usage["total_tokens"], 28)

    def test_gemini_request_and_usage_mapping(self):
        captured = {}

        def fake_opener(request, timeout):
            captured["url"] = request.full_url
            captured["headers"] = {k.lower(): v for k, v in request.header_items()}
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return FakeHttpResponse(
                {
                    "modelVersion": "gemini-2.5-pro",
                    "candidates": [{"content": {"parts": [{"text": "Gemini reply"}]}}],
                    "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "totalTokenCount": 15},
                }
            )

        cfg = LlmModelConfig(
            id=3,
            name="Gemini",
            provider="gemini",
            base_url="https://generativelanguage.googleapis.com",
            model_name="gemini-2.5-pro",
            api_key="AIza-secret-key-999",
        )
        result = LlmClient(cfg, opener=fake_opener).chat(
            [{"role": "system", "content": "Be concise"}, {"role": "user", "content": "Ping"}]
        )

        self.assertEqual(
            captured["url"],
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-pro:generateContent",
        )
        self.assertEqual(captured["headers"]["x-goog-api-key"], "AIza-secret-key-999")
        self.assertIn("systemInstruction", captured["body"])
        self.assertEqual(result.content, "Gemini reply")
        self.assertEqual(result.usage["total_tokens"], 15)

    def test_http_error_redacts_api_key(self):
        secret = "sk-super-secret-value-98765"

        def failing_opener(request, timeout):
            err_body = json.dumps({"error": {"message": f"Invalid token Bearer {secret} and {secret}"}}).encode("utf-8")
            raise HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(err_body))

        cfg = LlmModelConfig(
            id=1,
            name="Test",
            provider="openai_compatible",
            base_url="https://api.example.test/v1",
            model_name="gpt-test",
            api_key=secret,
        )
        with self.assertRaises(LlmApiError) as ctx:
            LlmClient(cfg, opener=failing_opener).test_connection()
        self.assertNotIn(secret, str(ctx.exception))
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertEqual(mask_api_key(secret), "sk-s***8765")

    def test_validate_model_payload_rules(self):
        with self.assertRaises(ValueError):
            validate_model_payload({"name": "Bad", "provider": "openai_compatible", "base_url": "ftp://bad", "model_name": "m"})
        with self.assertRaises(ValueError):
            validate_model_payload(
                {"name": "BadTemp", "provider": "openai_compatible", "base_url": "https://a.test/v1", "model_name": "m", "temperature": 3.0}
            )
        partial = validate_model_payload({"name": "Renamed", "api_key": ""}, partial=True)
        self.assertEqual(partial["name"], "Renamed")
        self.assertNotIn("api_key", partial)

        cleared = validate_model_payload({"clear_api_key": True}, partial=True)
        self.assertEqual(cleared["api_key"], "")

    def test_json_extraction_and_article_parsing_and_fallback(self):
        fenced = '好的，以下是文章：\n```json\n{"title": "测试标题", "digest": "摘要", "sections": [{"heading": "第一部分", "paragraphs": ["段落A", "段落B"]}], "open_questions": ["需核实年份"]}\n```'
        extracted = extract_json_object(fenced)
        self.assertIsNotNone(extracted)
        parsed, warnings = parse_write_output(fenced, fallback_topic="默认主题")
        self.assertEqual(parsed["title"], "测试标题")
        self.assertIn("## 第一部分", parsed["content_markdown"])
        self.assertEqual(parsed["open_questions"], ["需核实年份"])
        self.assertEqual(warnings, [])

        md_fallback, fb_warnings = parse_write_output("# 降级标题\n\n这里是正文内容。", fallback_topic="默认")
        self.assertEqual(md_fallback["title"], "降级标题")
        self.assertTrue(fb_warnings)

    def test_review_output_blocks_when_high_severity_exists(self):
        raw = json.dumps(
            {
                "approved": True,
                "summary": "存在高风险事实问题",
                "issues": [
                    {
                        "category": "fact",
                        "severity": "high",
                        "location": "第1段",
                        "message": "数据缺少来源",
                        "suggestion": "补充来源或弱化表述",
                        "needs_human_decision": True,
                    }
                ],
                "publish_blockers": [],
            },
            ensure_ascii=False,
        )
        review, _ = parse_review_output(raw)
        self.assertFalse(review["approved"])
        self.assertEqual(len(review["issues"]), 1)

    def test_wechat_html_rendering_and_xss_sanitization(self):
        md = "## 小标题\n\n这是一段包含 **加粗** 和 `code` 的文字。\n\n> 引用一段话\n\n- 列表一\n- 列表二"
        rendered = render_wechat_html(md, theme="tech_minimal", subtitle="导语摘要")
        self.assertIn("<h2 style=", rendered)
        self.assertIn("<strong style=", rendered)
        self.assertIn("<blockquote style=", rendered)
        self.assertIn("<ul style=", rendered)
        self.assertIn("导语摘要", rendered)

        dirty = '<p onclick="alert(1)" style="color:red">安全文本</p><script>alert(2)</script><iframe src="http://x"></iframe><a href="javascript:evil()">点我</a>'
        cleaned = sanitize_wechat_html(dirty)
        self.assertIn("安全文本", cleaned)
        self.assertNotIn("<script", cleaned)
        self.assertNotIn("alert(2)", cleaned)
        self.assertNotIn("<iframe", cleaned)
        self.assertNotIn("onclick", cleaned)
        self.assertNotIn("javascript:", cleaned)

    def test_title_and_digest_candidate_parsing(self):
        raw_titles = json.dumps(
            {
                "candidates": [
                    {"title": "为什么我放弃了全自动写作", "angle": "观点反差", "reason": "引发好奇"},
                    {"title": "3步搭好你的公众号 AI 工作流", "angle": "干货直给", "reason": "清晰实用"},
                ]
            },
            ensure_ascii=False,
        )
        titles, warnings = parse_title_output(raw_titles)
        self.assertEqual(len(titles), 2)
        self.assertEqual(titles[0]["angle"], "观点反差")
        self.assertEqual(warnings, [])

        raw_digests = json.dumps(
            {
                "candidates": [
                    {
                        "digest": "从先建草稿记录灵感到多轮二创优化，分享一套可控的个人公众号写作实践。",
                        "style": "核心提炼",
                        "subtitle": "把 AI 从代笔变成你的编辑搭档",
                    }
                ]
            },
            ensure_ascii=False,
        )
        digests, d_warnings = parse_digest_output(raw_digests)
        self.assertEqual(len(digests), 1)
        self.assertEqual(digests[0]["subtitle"], "把 AI 从代笔变成你的编辑搭档")
        self.assertEqual(d_warnings, [])

        raw_covers = json.dumps(
            {
                "candidates": [
                    {
                        "style": "极简3D质感",
                        "aspect_ratio": "2.35:1",
                        "concept": "以发光工作台表现 AI 辅助创作流程",
                        "prompt_zh": "极简3D渲染风格，柔和翡翠绿与暖白光影下的未来感创意书桌，主体居中构图，画面干净，无任何文字、无水印",
                        "prompt_en": "minimalist 3d render of a futuristic desk in emerald green and warm white light, centered composition, no text, no watermark",
                        "negative_prompt": "文字, 水印, logo, 模糊",
                        "color_palette": "翡翠绿 + 暖白",
                        "composition_tip": "主体居中，左右留白兼容 2.35:1 与 1:1 裁切",
                    }
                ]
            },
            ensure_ascii=False,
        )
        covers, c_warnings = parse_cover_prompt_output(raw_covers, aspect_ratio="2.35:1")
        self.assertEqual(len(covers), 1)
        self.assertEqual(covers[0]["style"], "极简3D质感")
        self.assertIn("无任何文字", covers[0]["prompt_zh"])
        self.assertEqual(c_warnings, [])
