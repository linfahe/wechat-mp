import base64
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from app.db import Database
from app.llm import render_wechat_html, sanitize_wechat_html
from app.service import DraftService, ModelService, WritingService
from app.wechat.client import WechatClient
from tests.test_writing_service import FakeResponse, make_settings


# A one-pixel PNG with valid IHDR, IDAT and IEND chunks.
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
FLOW = "```mermaid\nflowchart TD\n  A[编辑] --> B[提交]\n```"
SEQUENCE = "~~~Mermaid\nsequenceDiagram\n  A->>B: 消息\n~~~"


class MermaidTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = make_settings(Path(directory.name) / "writing.sqlite3")
        self.db = Database(settings.database_path)
        self.ops = []
        self.posts = []
        self.uploads = []
        self.responses = []
        draft = DraftService(settings, self.db, lambda cfg: WechatClient(
            cfg.appid, cfg.appsecret, cfg.wechat_api_base_url, opener=self.opener,
        ))
        self.service = WritingService(settings, self.db, ModelService(self.db), draft)

    def opener(self, request, timeout):
        path = urlsplit(request.full_url).path
        self.ops.append(path)
        if path == "/cgi-bin/token":
            return FakeResponse({"access_token": "test-token"})
        if path == "/cgi-bin/media/uploadimg":
            self.assertEqual(request.get_method(), "POST")
            content_type = request.get_header("Content-type")
            self.assertTrue(content_type.startswith("multipart/form-data; boundary="))
            boundary = content_type.split("boundary=")[1].encode()
            self.assertTrue(request.data.startswith(b"--" + boundary + b"\r\n"))
            self.assertIn(b'form-data; name="media"; filename="diagram.png"', request.data)
            self.assertIn(b"Content-Type: image/png\r\n\r\n" + base64.b64decode(PNG), request.data)
            self.assertTrue(request.data.endswith(b"\r\n--" + boundary + b"--\r\n"))
            self.uploads.append(request.data)
            if self.responses:
                return FakeResponse(self.responses.pop(0))
            return FakeResponse({"url": f"https://mmbiz.qpic.cn/img{len(self.uploads)}?x=1&y=2"})
        self.assertIn(path, ("/cgi-bin/draft/add", "/cgi-bin/draft/update"))
        self.posts.append(json.loads(request.data))
        return FakeResponse({"media_id": "wx-draft", "errcode": 0})

    def create(self, markdown):
        result = self.service.create_article(
            {"title": "图表测试", "content_markdown": markdown, "thumb_media_id": "cover"}, "tester"
        )
        self.article_id = result["article"]["id"]
        self.layout = self.service.render_html(markdown)
        self.images = {d["id"]: PNG for d in self.layout["mermaid_diagrams"]}
        return result["article"]

    def submit(self, **overrides):
        payload = {"confirmed": True, "mermaid_images": self.images, **overrides}
        return self.service.submit_to_draft(self.article_id, payload, "tester")

    def test_only_mermaid_fences_are_converted(self):
        article = self.create("正文\n````md\n" + FLOW + "\n````\n" + SEQUENCE + "\n```js\n<unsafe>\n```")
        diagrams = self.layout["mermaid_diagrams"]
        self.assertEqual(len(diagrams), 1)
        self.assertEqual(diagrams[0]["line"], 8)
        self.assertEqual(diagrams[0]["source"], "sequenceDiagram\n  A->>B: 消息")
        self.assertIn("flowchart TD", article["content_html"])
        self.assertIn("&lt;unsafe&gt;", article["content_html"])
        self.assertNotIn("sequenceDiagram", article["content_html"])
        self.assertEqual(self.ops, [])

    def test_add_update_deduplicate_and_preserve_source(self):
        md = "\n\n".join([FLOW, SEQUENCE, FLOW])
        article = self.create(md)
        template = '<p onclick="x()">手动排版</p>' + article["content_html"].replace(
            "<img ", '<img src="https://example.invalid/untrusted" '
        )
        result = self.submit(content_html=template)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(self.uploads), 2)
        self.assertEqual(self.ops[-1], "/cgi-bin/draft/add")
        sent = self.posts[0]["articles"][0]["content"]
        self.assertEqual(sent.count("https://mmbiz.qpic.cn/img1?x=1&amp;y=2"), 2)
        self.assertEqual(sent.count("https://mmbiz.qpic.cn/img2"), 1)
        self.assertIn("<p>手动排版</p>", sent)
        for forbidden in ("data-mermaid", "base64", "flowchart", "onclick", "example.invalid", "<script"):
            self.assertNotIn(forbidden, sent)
        self.assertEqual(result["draft"]["news_item"][0]["content"], sent)
        self.assertEqual(result["article"]["content_markdown"], md)
        self.assertEqual(result["article"]["content_html"].count("data-mermaid="), 3)
        self.assertEqual(self.db.list_writing_revisions(self.article_id)[0]["content_markdown"], md)
        updated = self.submit(mode="update")
        self.assertTrue(updated["ok"], updated)
        self.assertEqual(self.ops[-1], "/cgi-bin/draft/update")
        self.assertEqual(self.posts[-1]["media_id"], "wx-draft")
        self.assertEqual(self.posts[-1]["articles"]["content"].count("<img "), 3)
        self.assertNotIn(PNG, json.dumps(self.db.list_logs()))
        self.assertNotIn(PNG, json.dumps(updated["tasks"]))

    def test_validate_entire_batch_and_confirmation_before_wechat(self):
        self.create(FLOW + "\n" + SEQUENCE)
        first, last = self.images
        for confirmed in (False, "false", 1, None):
            self.assertEqual(self.submit(confirmed=confirmed)["stage"], "confirmation")
        self.assertFalse(self.submit(mode="update")["ok"])
        self.assertFalse(self.submit(thumb_media_id="")["ok"])
        for invalid in (None, {}, {first: PNG}, {**self.images, "extra": PNG}, {first: PNG, last: "!!!"},
                        {first: PNG, last: PNG[:-4]}, {first: PNG, last: "A" * 1400000}):
            with self.subTest(kind=type(invalid).__name__):
                self.assertEqual(self.submit(mermaid_images=invalid)["stage"], "mermaid_validation")
        self.assertEqual(self.submit(content_html="<p>错误排版</p>")["stage"], "mermaid_validation")
        self.service.update_article(self.article_id, {"content_markdown": FLOW.replace("编辑", "重写")})
        self.assertEqual(self.submit()["stage"], "mermaid_validation")
        self.assertEqual(self.ops, [])

    def test_empty_or_unclosed_block_reports_line(self):
        for malformed in ("```mermaid\n```", "```mermaid\nflowchart TD"):
            self.create("第一行\n\n" + malformed)
            self.assertTrue(self.layout["mermaid_diagrams"][0]["error"])
            self.assertIn("第 3 行", self.submit()["message"])
        self.assertEqual(self.ops, [])

    def test_legacy_unedited_html_upgrades_without_dropping_custom_edits(self):
        self.create(FLOW)
        old = sanitize_wechat_html(render_wechat_html(FLOW, render_mermaid=False))
        layout = self.service.render_html(FLOW, content_html=old)
        self.assertIn("data-mermaid", layout["content_html"])
        self.assertFalse(self.submit(content_html=old + "<p>手动修改</p>")["ok"])
        self.assertEqual(self.ops, [])
        self.assertTrue(self.submit(content_html=old)["ok"])

    def test_failed_second_upload_stops_submission_and_redacts_errors(self):
        self.create(FLOW + "\n" + SEQUENCE)
        self.responses = [
            {"url": "https://mmbiz.qpic.cn/first"},
            {"errcode": 48001, "errmsg": "access_token=test-token", "secret": "hidden-value"},
        ]
        failed = self.submit()
        self.assertEqual(failed["stage"], "mermaid_upload")
        self.assertEqual(failed["error_code"], 48001)
        self.assertIn("第 5 行", failed["message"])
        self.assertEqual(self.posts, [])
        detail = self.service.get_article(self.article_id)
        self.assertEqual(detail["tasks"][0]["status"], "failed")
        self.assertFalse(detail["article"]["wechat_media_id"])
        diagnostics = json.dumps([self.db.list_logs(), failed, detail["tasks"]])
        for secret in ("test-token", "hidden-value", PNG):
            self.assertNotIn(secret, diagnostics)

    def test_missing_or_unsafe_image_url_never_reaches_draft(self):
        self.create(FLOW)
        for response in ({}, {"url": "javascript:alert(1)"}, {"url": "https://x?access_token=abc"}):
            self.responses = [response]
            self.assertEqual(self.submit()["stage"], "mermaid_upload")
        self.assertEqual(self.posts, [])

    def test_token_expiry_retries_same_multipart_bytes(self):
        self.create(FLOW + "\n" + SEQUENCE)
        self.responses = [
            {"url": "https://mmbiz.qpic.cn/first"},
            {"errcode": 42001, "errmsg": "expired"},
            {"url": "https://mmbiz.qpic.cn/second"},
        ]
        self.assertTrue(self.submit()["ok"])
        self.assertEqual(self.ops.count("/cgi-bin/token"), 2)
        self.assertEqual(self.uploads[1], self.uploads[2])
        self.assertEqual(len(self.posts), 1)
