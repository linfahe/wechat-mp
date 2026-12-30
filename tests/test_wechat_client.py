import json
import unittest
from urllib.parse import parse_qs, urlparse

from app.wechat.client import WechatApiError, WechatClient


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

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

