import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.config import Settings
from app.db import Database
from app.service import DraftService
from app.wechat.client import WechatClient


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


def make_settings(db_path: Path, appid: str = "wx1234567890", appsecret: str = "secret") -> Settings:
    return Settings(
        appid=appid,
        appsecret=appsecret,
        login_username="admin",
        login_password="password",
        session_secret="test-session",
        host="127.0.0.1",
        port=0,
        database_path=db_path,
        wechat_api_base_url="https://example.test",
        request_timeout=5,
    )


class DraftServiceAndDbTest(unittest.TestCase):
    def test_full_draft_crud_and_sync_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.sqlite3")
            remote_drafts: dict[str, dict] = {
                "existing-1": {
                    "media_id": "existing-1",
                    "update_time": 1700000001,
                    "content": {
                        "news_item": [
                            {
                                "article_type": "news",
                                "title": "旧草稿一",
                                "author": "作者A",
                                "digest": "旧摘要",
                                "content": "<p>旧正文</p>",
                                "thumb_media_id": "thumb-a",
                            }
                        ]
                    },
                }
            }

            def opener(request, timeout):
                url = request.full_url
                body = json.loads(request.data.decode("utf-8")) if request.data else {}
                if "/cgi-bin/token" in url:
                    return FakeResponse({"access_token": "tok-secret-value", "expires_in": 7200})
                if "/cgi-bin/draft/count" in url:
                    return FakeResponse({"total_count": len(remote_drafts)})
                if "/cgi-bin/draft/batchget" in url:
                    items = list(remote_drafts.values())
                    offset = body.get("offset", 0)
                    count = body.get("count", 20)
                    page = items[offset : offset + count]
                    return FakeResponse({"total_count": len(items), "item_count": len(page), "item": page})
                if "/cgi-bin/draft/add" in url:
                    media_id = "created-1"
                    remote_drafts[media_id] = {
                        "media_id": media_id,
                        "update_time": 1700000100,
                        "content": {"news_item": body["articles"]},
                    }
                    return FakeResponse({"media_id": media_id})
                if "/cgi-bin/draft/get" in url:
                    media_id = body["media_id"]
                    return FakeResponse({"news_item": remote_drafts[media_id]["content"]["news_item"]})
                if "/cgi-bin/draft/update" in url:
                    media_id = body["media_id"]
                    idx = body["index"]
                    remote_drafts[media_id]["content"]["news_item"][idx] = body["articles"]
                    return FakeResponse({"errcode": 0, "errmsg": "ok"})
                if "/cgi-bin/draft/delete" in url:
                    remote_drafts.pop(body["media_id"], None)
                    return FakeResponse({"errcode": 0, "errmsg": "ok"})
                if "/cgi-bin/draft/switch" in url:
                    return FakeResponse({"errcode": 0, "errmsg": "ok", "is_open": 1})
                raise AssertionError(f"Unexpected URL: {url}")

            settings = make_settings(Path(tmp) / "test.sqlite3")
            service = DraftService(
                settings,
                db,
                client_factory=lambda cfg: WechatClient(cfg.appid, cfg.appsecret, cfg.wechat_api_base_url, opener=opener),
            )

            # 1. draft/count
            count_res = service.get_draft_count()
            self.assertTrue(count_res["ok"])
            self.assertEqual(count_res["total_count"], 1)

            # 2. draft/switch (checkonly vs unconfirmed enable)
            sw_check = service.draft_switch(checkonly=True)
            self.assertTrue(sw_check["ok"])
            self.assertTrue(sw_check["is_open"])
            self.assertTrue(sw_check["deprecated"])

            sw_blocked = service.draft_switch(checkonly=False, confirmed=False)
            self.assertFalse(sw_blocked["ok"])
            self.assertEqual(sw_blocked["stage"], "confirmation")

            sw_enabled = service.draft_switch(checkonly=False, confirmed=True)
            self.assertTrue(sw_enabled["ok"])

            # 3. draft/add (multi-article)
            add_res = service.add_draft(
                [
                    {"title": "第一篇", "author": "小明", "content": "<p>正文1</p>", "thumb_media_id": "t1"},
                    {"title": "第二篇", "author": "小红", "content": "<p>正文2</p>", "thumb_media_id": "t2"},
                ]
            )
            self.assertTrue(add_res["ok"])
            self.assertEqual(add_res["media_id"], "created-1")
            self.assertEqual(add_res["article_count"], 2)

            # 4. draft/get
            detail_res = service.get_draft_detail("created-1")
            self.assertTrue(detail_res["ok"])
            self.assertEqual(len(detail_res["news_item"]), 2)

            # 5. draft/update (update index 1)
            update_res = service.update_draft(
                "created-1",
                1,
                {"title": "第二篇已修改", "author": "小红", "content": "<p>新正文2</p>", "thumb_media_id": "t2"},
            )
            self.assertTrue(update_res["ok"])
            cached = db.get_draft("created-1")
            self.assertIsNotNone(cached)
            self.assertEqual(cached["news_item"][0]["title"], "第一篇")
            self.assertEqual(cached["news_item"][1]["title"], "第二篇已修改")

            # 6. sync_all_drafts + keyword search
            sync_res = service.sync_all_drafts(no_content=0, prune_missing=True)
            self.assertTrue(sync_res["ok"])
            self.assertEqual(sync_res["saved_count"], 2)
            search_hits = db.list_drafts(keyword="旧草稿")
            self.assertEqual(len(search_hits), 1)
            self.assertEqual(search_hits[0]["media_id"], "existing-1")

            # 7. draft/delete requires confirmation
            del_blocked = service.delete_draft("created-1", confirmed=False)
            self.assertFalse(del_blocked["ok"])
            self.assertEqual(del_blocked["stage"], "confirmation")

            del_ok = service.delete_draft("created-1", confirmed=True)
            self.assertTrue(del_ok["ok"])
            self.assertTrue(del_ok["local_deleted"])
            self.assertIsNone(db.get_draft("created-1"))

    def test_batchget_no_content_preserves_cached_html_when_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.sqlite3")
            db.save_draft_detail(
                "m1",
                [{"title": "标题", "content": "<p>完整正文</p>", "thumb_media_id": "t1"}],
                update_time=1700000500,
            )
            db.save_drafts(
                [
                    {
                        "media_id": "m1",
                        "update_time": 1700000500,
                        "content": {"news_item": [{"title": "标题", "content": "", "thumb_media_id": "t1"}]},
                    }
                ]
            )
            draft = db.get_draft("m1")
            self.assertIsNotNone(draft)
            self.assertTrue(draft["has_content"])
            self.assertEqual(draft["news_item"][0]["content"], "<p>完整正文</p>")

    def test_log_sanitization_redacts_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.sqlite3")
            db.log_request(
                "draft.test",
                True,
                request_data={"access_token": "real-token", "nested": {"appsecret": "my-secret", "title": "ok"}},
                response_data={"cookie": "sid=123", "media_id": "m1"},
            )
            logs = db.list_logs(limit=1)
            self.assertNotIn("real-token", logs[0]["request_json"])
            self.assertNotIn("my-secret", logs[0]["request_json"])
            self.assertNotIn("sid=123", logs[0]["response_json"])
            self.assertIn("m1", logs[0]["response_json"])

    def test_legacy_database_migrates_missing_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.sqlite3"
            with sqlite3.connect(db_path) as conn:
                conn.executescript(
                    """
                    CREATE TABLE drafts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        media_id TEXT NOT NULL UNIQUE,
                        title TEXT NOT NULL DEFAULT '',
                        author TEXT NOT NULL DEFAULT '',
                        digest TEXT NOT NULL DEFAULT '',
                        content_url TEXT NOT NULL DEFAULT '',
                        update_time INTEGER,
                        raw_json TEXT NOT NULL,
                        fetched_at TEXT NOT NULL
                    );
                    """
                )
            db = Database(db_path)
            db.save_draft_detail("legacy-1", [{"title": "迁移测试", "content": "<p>ok</p>"}])
            loaded = db.get_draft("legacy-1")
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["article_count"], 1)
            self.assertEqual(loaded["article_type"], "news")
