import json
import unittest
from urllib.parse import parse_qs, urlparse

from app.wechat.client import WechatApiError, WechatClient, normalize_draft_article


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


class WechatClientTest(unittest.TestCase):
    def test_batch_get_drafts(self):
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            if request.full_url.startswith("https://example.test/cgi-bin/token"):
                return FakeResponse({"access_token": "token", "expires_in": 7200})
            return FakeResponse({"total_count": 2, "item_count": 1, "item": [{"media_id": "m1"}]})

        result = WechatClient("appid", "secret", "https://example.test", opener=opener).batch_get_drafts()
        self.assertEqual(result.total_count, 2)
        self.assertEqual(result.items[0]["media_id"], "m1")
        query = parse_qs(urlparse(requests[0][0].full_url).query)
        self.assertEqual(query["appid"], ["appid"])
        self.assertIn("access_token=token", requests[1][0].full_url)

    def test_get_draft_count(self):
        requests = []

        def opener(request, timeout):
            requests.append(request)
            if "/cgi-bin/token" in request.full_url:
                return FakeResponse({"access_token": "tok", "expires_in": 7200})
            return FakeResponse({"total_count": 15})

        result = WechatClient("appid", "secret", "https://example.test", opener=opener).get_draft_count()
        self.assertEqual(result.total_count, 15)
        self.assertEqual(requests[1].get_method(), "GET")
        self.assertTrue(requests[1].full_url.startswith("https://example.test/cgi-bin/draft/count?"))

    def test_get_draft_detail(self):
        requests = []

        def opener(request, timeout):
            requests.append(request)
            if "/cgi-bin/token" in request.full_url:
                return FakeResponse({"access_token": "tok", "expires_in": 7200})
            return FakeResponse({"news_item": [{"title": "标题", "content": "<p>正文</p>"}]})

        result = WechatClient("appid", "secret", "https://example.test", opener=opener).get_draft("media-123")
        self.assertEqual(result.media_id, "media-123")
        self.assertEqual(len(result.news_item), 1)
        self.assertEqual(json.loads(requests[1].data.decode("utf-8")), {"media_id": "media-123"})

    def test_add_draft_uses_raw_utf8_without_unicode_escape(self):
        requests = []

        def opener(request, timeout):
            requests.append(request)
            if "/cgi-bin/token" in request.full_url:
                return FakeResponse({"access_token": "tok", "expires_in": 7200})
            return FakeResponse({"media_id": "new-draft-id"})

        client = WechatClient("appid", "secret", "https://example.test", opener=opener)
        result = client.add_draft(
            [
                {
                    "title": "中文标题测试",
                    "author": "作者名",
                    "content": "<p>中文正文内容</p>",
                    "thumb_media_id": "thumb-1",
                    "need_open_comment": 1,
                }
            ]
        )
        self.assertEqual(result.media_id, "new-draft-id")
        raw_body = requests[1].data.decode("utf-8")
        self.assertIn("中文标题测试", raw_body)
        self.assertNotIn("\\u", raw_body)
        parsed = json.loads(raw_body)
        self.assertEqual(parsed["articles"][0]["article_type"], "news")
        self.assertEqual(parsed["articles"][0]["need_open_comment"], 1)

    def test_add_newspic_draft_and_validation(self):
        article = normalize_draft_article(
            {
                "article_type": "newspic",
                "title": "图片消息",
                "content": "配文说明",
                "image_info": {"image_list": [{"image_media_id": "img-1"}, {"image_media_id": "img-2"}]},
                "cover_info": {"crop_percent_list": [{"ratio": "1_1", "x1": "0", "y1": "0", "x2": "1", "y2": "1"}]},
            }
        )
        self.assertEqual(article["article_type"], "newspic")
        self.assertEqual(len(article["image_info"]["image_list"]), 2)
        self.assertIn("cover_info", article)

        with self.assertRaises(ValueError):
            normalize_draft_article({"article_type": "news", "title": "无封面", "content": "<p>hi</p>"})
        with self.assertRaises(ValueError):
            normalize_draft_article({"article_type": "newspic", "title": "无图", "content": "hi"})

    def test_update_and_delete_draft(self):
        requests = []

        def opener(request, timeout):
            requests.append(request)
            if "/cgi-bin/token" in request.full_url:
                return FakeResponse({"access_token": "tok", "expires_in": 7200})
            return FakeResponse({"errcode": 0, "errmsg": "ok"})

        client = WechatClient("appid", "secret", "https://example.test", opener=opener)
        client.update_draft(
            "m-1",
            1,
            {"title": "修改后标题", "content": "<p>新正文</p>", "thumb_media_id": "thumb-2"},
        )
        client.delete_draft("m-1")
        # Token cached across calls, so only 1 token call + 1 update + 1 delete = 3 requests.
        self.assertEqual(len(requests), 3)
        update_body = json.loads(requests[1].data.decode("utf-8"))
        self.assertEqual(update_body["media_id"], "m-1")
        self.assertEqual(update_body["index"], 1)
        self.assertIsInstance(update_body["articles"], dict)
        self.assertEqual(update_body["articles"]["title"], "修改后标题")
        delete_body = json.loads(requests[2].data.decode("utf-8"))
        self.assertEqual(delete_body, {"media_id": "m-1"})

    def test_switch_draft_checkonly_and_enable(self):
        requests = []

        def opener(request, timeout):
            requests.append(request)
            if "/cgi-bin/token" in request.full_url:
                return FakeResponse({"access_token": "tok", "expires_in": 7200})
            return FakeResponse({"errcode": 0, "errmsg": "ok", "is_open": 1})

        client = WechatClient("appid", "secret", "https://example.test", opener=opener)
        checked = client.switch_draft(checkonly=True)
        self.assertTrue(checked.is_open)
        self.assertTrue(checked.checkonly)
        self.assertIn("checkonly=1", requests[1].full_url)

        enabled = client.switch_draft(checkonly=False)
        self.assertTrue(enabled.is_open)
        self.assertFalse(enabled.checkonly)
        self.assertNotIn("checkonly=", requests[2].full_url)

    def test_cached_token_refreshes_once_on_42001(self):
        token_calls = 0
        count_calls = 0

        def opener(request, timeout):
            nonlocal token_calls, count_calls
            if "/cgi-bin/token" in request.full_url:
                token_calls += 1
                return FakeResponse({"access_token": f"tok-{token_calls}", "expires_in": 7200})
            count_calls += 1
            if count_calls == 2:
                return FakeResponse({"errcode": 42001, "errmsg": "access_token expired"})
            return FakeResponse({"total_count": 3})

        client = WechatClient("appid", "secret", "https://example.test", opener=opener)
        self.assertEqual(client.get_draft_count().total_count, 3)
        self.assertEqual(client.get_draft_count().total_count, 3)
        self.assertEqual(token_calls, 2)
        self.assertEqual(count_calls, 3)

    def test_wechat_error_is_preserved(self):
        def opener(request, timeout):
            return FakeResponse({"errcode": 48001, "errmsg": "api unauthorized"})

        with self.assertRaises(WechatApiError) as context:
            WechatClient("appid", "secret", "https://example.test", opener=opener).get_access_token()
        self.assertEqual(context.exception.error_code, 48001)

    def test_invalid_count(self):
        client = WechatClient("appid", "secret")
        with self.assertRaises(ValueError):
            client.batch_get_drafts(count=21)
