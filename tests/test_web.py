import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from app.config import Settings
from app.web import AppState, ReusableThreadingHTTPServer, guess_content_type, make_handler


class WebApiTest(unittest.TestCase):
    def test_json_login_and_spa_shell_share_one_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(
                appid="",
                appsecret="",
                login_username="admin",
                login_password="password",
                session_secret="test-session",
                host="127.0.0.1",
                port=0,
                database_path=Path(tmp) / "test.sqlite3",
                wechat_api_base_url="https://example.test",
                request_timeout=1,
            )
            server = ReusableThreadingHTTPServer(("127.0.0.1", 0), make_handler(AppState(settings)))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                address = server.server_address
                connection = http.client.HTTPConnection(address[0], address[1])
                connection.request(
                    "POST",
                    "/api/login",
                    body=json.dumps({"username": "admin", "password": "password"}),
                    headers={"Content-Type": "application/json"},
                )
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(json.loads(response.read())["username"], "admin")
                cookie = response.getheader("Set-Cookie").split(";", 1)[0]

                connection.request("GET", "/dashboard", headers={"Cookie": cookie})
                shell = connection.getresponse()
                body = shell.read().decode("utf-8")
                self.assertEqual(shell.status, 200)
                self.assertIn("<div id=\"root\"></div>", body)
                self.assertNotIn("/__dev/events", body)

                connection.request("GET", "/__dev/events")
                dev_disabled = connection.getresponse()
                dev_disabled.read()
                self.assertEqual(dev_disabled.status, 404)

                connection.request("GET", "/api/config", headers={"Cookie": cookie})
                config = connection.getresponse()
                self.assertEqual(config.status, 200)
                self.assertEqual(json.loads(config.read())["user"], "admin")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_dev_reload_injects_script_and_streams_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            dist.mkdir()
            (dist / "index.html").write_text("<html><body><div id='root'></div></body></html>", encoding="utf-8")
            settings = Settings(
                appid="",
                appsecret="",
                login_username="admin",
                login_password="password",
                session_secret="test-session",
                host="127.0.0.1",
                port=0,
                database_path=Path(tmp) / "test.sqlite3",
                wechat_api_base_url="https://example.test",
                request_timeout=1,
                dev_reload=True,
            )
            state = AppState(settings, frontend_path=dist)
            server = ReusableThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                address = server.server_address
                connection = http.client.HTTPConnection(address[0], address[1], timeout=3)
                connection.request("GET", "/login")
                response = connection.getresponse()
                html = response.read().decode("utf-8")
                self.assertEqual(response.status, 200)
                self.assertIn("EventSource('/__dev/events')", html)

                connection.request("GET", "/__dev/events")
                sse = connection.getresponse()
                self.assertEqual(sse.status, 200)
                self.assertIn("text/event-stream", sse.getheader("Content-Type", ""))
                first_event = sse.readline().decode("utf-8")
                first_data = sse.readline().decode("utf-8")
                self.assertEqual(first_event.strip(), "event: version")
                self.assertTrue(first_data.startswith(f"data: {state.boot_id}:"))
                state.shutdown_event.set()
                connection.close()
            finally:
                state.shutdown_event.set()
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_guess_content_type(self):
        self.assertEqual(guess_content_type(Path("app.js")), "application/javascript; charset=utf-8")
        self.assertEqual(guess_content_type(Path("icon.ico")), "image/x-icon")
        self.assertEqual(guess_content_type(Path("font.woff2")), "font/woff2")

    def test_draft_management_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(
                appid="wx1234567890",
                appsecret="secret-value",
                login_username="admin",
                login_password="password",
                session_secret="test-session",
                host="127.0.0.1",
                port=0,
                database_path=Path(tmp) / "test.sqlite3",
                wechat_api_base_url="https://example.test",
                request_timeout=1,
            )
            state = AppState(settings)

            class FakeResp:
                def __init__(self, data):
                    self.data = json.dumps(data, ensure_ascii=False).encode("utf-8")

                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return False

                def read(self):
                    return self.data

            def fake_opener(request, timeout):
                url = request.full_url
                body = json.loads(request.data.decode("utf-8")) if request.data else {}
                if "/cgi-bin/token" in url:
                    return FakeResp({"access_token": "tok", "expires_in": 7200})
                if "/cgi-bin/draft/count" in url:
                    return FakeResp({"total_count": 1})
                if "/cgi-bin/draft/add" in url:
                    return FakeResp({"media_id": "web-draft-1"})
                if "/cgi-bin/draft/get" in url:
                    return FakeResp(
                        {
                            "news_item": [
                                {
                                    "article_type": "news",
                                    "title": "接口草稿",
                                    "content": "<p>正文</p>",
                                    "thumb_media_id": "thumb-1",
                                }
                            ]
                        }
                    )
                if "/cgi-bin/draft/update" in url:
                    return FakeResp({"errcode": 0, "errmsg": "ok"})
                if "/cgi-bin/draft/delete" in url:
                    return FakeResp({"errcode": 0, "errmsg": "ok"})
                if "/cgi-bin/draft/switch" in url:
                    return FakeResp({"errcode": 0, "errmsg": "ok", "is_open": 1})
                if "/cgi-bin/draft/batchget" in url:
                    return FakeResp(
                        {
                            "total_count": 1,
                            "item_count": 1,
                            "item": [
                                {
                                    "media_id": "web-draft-1",
                                    "update_time": 1700000000,
                                    "content": {"news_item": [{"title": "接口草稿", "content": "<p>正文</p>"}]},
                                }
                            ],
                        }
                    )
                raise AssertionError(f"Unexpected URL: {url} {body}")

            from app.wechat.client import WechatClient

            state.draft_service._client_factory = lambda cfg: WechatClient(
                cfg.appid, cfg.appsecret, cfg.wechat_api_base_url, opener=fake_opener
            )
            server = ReusableThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                address = server.server_address
                conn = http.client.HTTPConnection(address[0], address[1], timeout=3)
                conn.request(
                    "POST",
                    "/api/login",
                    body=json.dumps({"username": "admin", "password": "password"}),
                    headers={"Content-Type": "application/json"},
                )
                login_resp = conn.getresponse()
                login_resp.read()
                cookie = login_resp.getheader("Set-Cookie").split(";", 1)[0]
                headers = {"Cookie": cookie, "Content-Type": "application/json"}

                # GET /api/wechat/drafts/count
                conn.request("GET", "/api/wechat/drafts/count", headers={"Cookie": cookie})
                resp = conn.getresponse()
                data = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(data["total_count"], 1)

                # POST /api/wechat/drafts/add
                conn.request(
                    "POST",
                    "/api/wechat/drafts/add",
                    body=json.dumps(
                        {"articles": [{"title": "接口草稿", "content": "<p>正文</p>", "thumb_media_id": "thumb-1"}]}
                    ),
                    headers=headers,
                )
                resp = conn.getresponse()
                data = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(data["media_id"], "web-draft-1")

                # GET /api/drafts/local/detail
                conn.request("GET", "/api/drafts/local/detail?media_id=web-draft-1", headers={"Cookie": cookie})
                resp = conn.getresponse()
                data = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(data["draft"]["title"], "接口草稿")

                # POST /api/wechat/drafts/get
                conn.request("POST", "/api/wechat/drafts/get", body=json.dumps({"media_id": "web-draft-1"}), headers=headers)
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                self.assertEqual(len(json.loads(resp.read())["news_item"]), 1)

                # POST /api/wechat/drafts/update
                conn.request(
                    "POST",
                    "/api/wechat/drafts/update",
                    body=json.dumps(
                        {
                            "media_id": "web-draft-1",
                            "index": 0,
                            "articles": {"title": "更新后标题", "content": "<p>新内容</p>", "thumb_media_id": "thumb-1"},
                        }
                    ),
                    headers=headers,
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read())["draft"]["title"], "更新后标题")

                # POST /api/wechat/drafts/switch
                conn.request("POST", "/api/wechat/drafts/switch", body=json.dumps({"checkonly": True}), headers=headers)
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                self.assertTrue(json.loads(resp.read())["is_open"])

                # POST /api/wechat/drafts/sync
                conn.request(
                    "POST",
                    "/api/wechat/drafts/sync",
                    body=json.dumps({"no_content": 0, "prune_missing": True}),
                    headers=headers,
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read())["saved_count"], 1)

                # POST /api/wechat/drafts/delete (without confirmation -> 400; with confirmation -> 200)
                conn.request(
                    "POST",
                    "/api/wechat/drafts/delete",
                    body=json.dumps({"media_id": "web-draft-1", "confirmed": False}),
                    headers=headers,
                )
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 400)

                conn.request(
                    "POST",
                    "/api/wechat/drafts/delete",
                    body=json.dumps({"media_id": "web-draft-1", "confirmed": True}),
                    headers=headers,
                )
                resp = conn.getresponse()
                data = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertTrue(data["local_deleted"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_models_and_ai_writing_http_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(
                appid="wx1234567890",
                appsecret="secret-value",
                login_username="admin",
                login_password="password",
                session_secret="test-session",
                host="127.0.0.1",
                port=0,
                database_path=Path(tmp) / "test.sqlite3",
                wechat_api_base_url="https://example.test",
                request_timeout=1,
            )
            state = AppState(settings)

            class FakeResp:
                def __init__(self, data):
                    self.data = json.dumps(data, ensure_ascii=False).encode("utf-8")

                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return False

                def read(self):
                    return self.data

            def fake_llm_opener(request, timeout):
                body = json.loads(request.data.decode("utf-8"))
                user_msg = body["messages"][-1]["content"]
                if "reply OK" in user_msg:
                    content = "OK"
                elif "备选标题" in user_msg:
                    content = json.dumps(
                        {"candidates": [{"title": "AI 生成的精选标题", "angle": "干货直给", "reason": "简洁有力"}]},
                        ensure_ascii=False,
                    )
                elif "候选摘要" in user_msg:
                    content = json.dumps(
                        {"candidates": [{"digest": "AI 自动生成的推荐摘要内容。", "style": "核心提炼", "subtitle": "导语"}]},
                        ensure_ascii=False,
                    )
                elif "封面 AI 配图提示词" in user_msg:
                    content = json.dumps(
                        {
                            "candidates": [
                                {
                                    "style": "现代扁平插画",
                                    "aspect_ratio": "2.35:1",
                                    "concept": "效率工作流封面",
                                    "prompt_zh": "现代扁平插画风格，清新绿调创意工作室桌面，主体居中，无文字无水印",
                                    "prompt_en": "modern flat illustration, emerald green studio desk, centered, no text",
                                    "negative_prompt": "文字, 水印",
                                    "color_palette": "翡翠绿 + 米白",
                                    "composition_tip": "主体居中",
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                else:
                    content = json.dumps(
                        {
                            "title": "HTTP 端到端 AI 文章",
                            "subtitle": "副标题",
                            "digest": "端到端测试摘要",
                            "sections": [{"heading": "第一节", "paragraphs": ["这是 AI 生成的正文段落。"]}],
                            "sources": [],
                            "open_questions": [],
                            "self_check": {"facts_need_review": [], "format_notes": []},
                        },
                        ensure_ascii=False,
                    )
                return FakeResp(
                    {
                        "model": body["model"],
                        "choices": [{"message": {"content": content}}],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
                    }
                )

            def fake_wechat_opener(request, timeout):
                url = request.full_url
                if "/cgi-bin/token" in url:
                    return FakeResp({"access_token": "tok", "expires_in": 7200})
                if "/cgi-bin/draft/add" in url:
                    return FakeResp({"media_id": "ai-submitted-draft-1"})
                raise AssertionError(f"Unexpected URL: {url}")

            from app.llm import LlmClient
            from app.wechat.client import WechatClient

            state.model_service._client_factory = lambda cfg: LlmClient(cfg, opener=fake_llm_opener)
            state.draft_service._client_factory = lambda cfg: WechatClient(
                cfg.appid, cfg.appsecret, cfg.wechat_api_base_url, opener=fake_wechat_opener
            )

            server = ReusableThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                address = server.server_address
                conn = http.client.HTTPConnection(address[0], address[1], timeout=3)
                conn.request(
                    "POST",
                    "/api/login",
                    body=json.dumps({"username": "admin", "password": "password"}),
                    headers={"Content-Type": "application/json"},
                )
                login_resp = conn.getresponse()
                login_resp.read()
                cookie = login_resp.getheader("Set-Cookie").split(";", 1)[0]
                headers = {"Cookie": cookie, "Content-Type": "application/json"}

                # SPA route /models
                conn.request("GET", "/models", headers={"Cookie": cookie})
                shell = conn.getresponse()
                self.assertEqual(shell.status, 200)
                self.assertIn('<div id="root"></div>', shell.read().decode("utf-8"))

                # POST /api/models/create
                conn.request(
                    "POST",
                    "/api/models/create",
                    body=json.dumps(
                        {
                            "name": "测试模型",
                            "provider": "openai_compatible",
                            "base_url": "https://llm.example.test/v1",
                            "model_name": "gpt-4o-mini",
                            "api_key": "sk-never-leak-1234",
                        }
                    ),
                    headers=headers,
                )
                resp = conn.getresponse()
                raw_create = resp.read().decode("utf-8")
                self.assertEqual(resp.status, 200)
                self.assertNotIn("sk-never-leak-1234", raw_create)
                model_id = json.loads(raw_create)["model"]["id"]

                # POST /api/models/test
                conn.request("POST", "/api/models/test", body=json.dumps({"id": model_id}), headers=headers)
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                self.assertTrue(json.loads(resp.read())["ok"])

                # GET /api/writing/meta
                conn.request("GET", "/api/writing/meta", headers={"Cookie": cookie})
                resp = conn.getresponse()
                meta = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(meta["default_model_id"], model_id)

                # POST /api/writing/articles/create (draft-first flow)
                conn.request(
                    "POST",
                    "/api/writing/articles/create",
                    body=json.dumps(
                        {
                            "draft_name": "端到端草稿项目",
                            "topic": "AI 写作端到端",
                            "idea_notes": "测试先建草稿再迭代优化",
                            "tags": ["测试"],
                        }
                    ),
                    headers=headers,
                )
                resp = conn.getresponse()
                created_draft = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                article_id = created_draft["article"]["id"]
                self.assertEqual(created_draft["article"]["draft_name"], "端到端草稿项目")

                # POST /api/writing/generate
                conn.request(
                    "POST",
                    "/api/writing/generate",
                    body=json.dumps({"article_id": article_id, "model_id": model_id}),
                    headers=headers,
                )
                resp = conn.getresponse()
                gen = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(gen["article"]["title"], "HTTP 端到端 AI 文章")
                self.assertEqual(gen["article"]["version_number"], 1)

                # POST /api/writing/generate-title & /api/writing/generate-digest
                conn.request(
                    "POST",
                    "/api/writing/generate-title",
                    body=json.dumps({"article_id": article_id, "model_id": model_id}),
                    headers=headers,
                )
                resp = conn.getresponse()
                titles = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(titles["candidates"][0]["title"], "AI 生成的精选标题")

                conn.request(
                    "POST",
                    "/api/writing/generate-digest",
                    body=json.dumps({"article_id": article_id, "model_id": model_id}),
                    headers=headers,
                )
                resp = conn.getresponse()
                digests = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertIn("推荐摘要", digests["candidates"][0]["digest"])

                # POST /api/writing/generate-cover-prompt
                conn.request(
                    "POST",
                    "/api/writing/generate-cover-prompt",
                    body=json.dumps({"article_id": article_id, "model_id": model_id, "aspect_ratio": "2.35:1"}),
                    headers=headers,
                )
                resp = conn.getresponse()
                covers = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(covers["candidates"][0]["style"], "现代扁平插画")
                self.assertIn("现代扁平插画", covers["article"]["cover_prompt"])

                # POST /api/writing/generate (regenerate v2) & restore v1 -> v3
                conn.request(
                    "POST",
                    "/api/writing/generate",
                    body=json.dumps({"article_id": article_id, "model_id": model_id, "regenerate": True}),
                    headers=headers,
                )
                resp = conn.getresponse()
                regen = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(regen["article"]["version_number"], 2)
                rev_v1_id = next(r["id"] for r in regen["revisions"] if r["version_number"] == 1)

                conn.request(
                    "POST",
                    "/api/writing/revisions/restore",
                    body=json.dumps({"article_id": article_id, "revision_id": rev_v1_id}),
                    headers=headers,
                )
                resp = conn.getresponse()
                restored = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(restored["article"]["version_number"], 3)

                # POST /api/writing/submit-draft without confirmation -> 400
                conn.request(
                    "POST",
                    "/api/writing/submit-draft",
                    body=json.dumps({"article_id": article_id, "confirmed": False, "thumb_media_id": "thumb-1"}),
                    headers=headers,
                )
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 400)

                # POST /api/writing/submit-draft with confirmation -> 200
                conn.request(
                    "POST",
                    "/api/writing/submit-draft",
                    body=json.dumps({"article_id": article_id, "confirmed": True, "thumb_media_id": "thumb-1"}),
                    headers=headers,
                )
                resp = conn.getresponse()
                submitted = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(submitted["media_id"], "ai-submitted-draft-1")

                # GET /api/writing/articles/detail
                conn.request("GET", f"/api/writing/articles/detail?id={article_id}", headers={"Cookie": cookie})
                resp = conn.getresponse()
                detail = json.loads(resp.read())
                self.assertEqual(resp.status, 200)
                self.assertEqual(detail["article"]["status"], "draft_saved")
                self.assertEqual(len(detail["revisions"]), 3)
                self.assertEqual(len(detail["tasks"]), 6)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
