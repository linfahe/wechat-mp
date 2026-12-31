import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.config import Settings
from app.db import Database
from app.llm import LlmClient
from app.service import DraftService, ModelService, WritingService
from app.wechat.client import WechatClient


class FakeResponse:
    def __init__(self, payload: dict):
        self.payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


def make_settings(db_path: Path) -> Settings:
    return Settings(
        appid="wx1234567890",
        appsecret="wechat-secret-value",
        login_username="admin",
        login_password="password",
        session_secret="test-session",
        host="127.0.0.1",
        port=0,
        database_path=db_path,
        wechat_api_base_url="https://wechat.example.test",
        request_timeout=5,
    )


class ModelAndWritingServiceTest(unittest.TestCase):
    def test_model_crud_secret_masking_and_connectivity(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.sqlite3")
            llm_calls: list[dict] = []

            def llm_opener(request, timeout):
                llm_calls.append(
                    {
                        "url": request.full_url,
                        "auth": request.get_header("Authorization"),
                        "body": json.loads(request.data.decode("utf-8")),
                    }
                )
                return FakeResponse(
                    {
                        "model": "deepseek-chat",
                        "choices": [{"message": {"content": "OK"}}],
                        "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
                    }
                )

            service = ModelService(db, client_factory=lambda cfg: LlmClient(cfg, opener=llm_opener))

            c1 = service.create_model(
                {
                    "name": "DeepSeek 主力",
                    "provider": "openai_compatible",
                    "base_url": "https://api.deepseek.com/v1",
                    "model_name": "deepseek-chat",
                    "api_key": "sk-secret-alpha-9999",
                }
            )
            self.assertTrue(c1["ok"])
            self.assertTrue(c1["model"]["is_default"])
            self.assertTrue(c1["model"]["has_api_key"])
            self.assertEqual(c1["model"]["api_key_masked"], "sk-s***9999")
            self.assertNotIn("api_key", c1["model"])

            c2 = service.create_model(
                {
                    "name": "Ollama 本地",
                    "provider": "openai_compatible",
                    "base_url": "http://127.0.0.1:11434/v1",
                    "model_name": "qwen2.5:14b",
                    "api_key": "",
                }
            )
            self.assertTrue(c2["ok"])
            self.assertFalse(c2["model"]["is_default"])

            # Editing without api_key preserves stored secret
            u1 = service.update_model(c1["model"]["id"], {"name": "DeepSeek V3", "api_key": ""})
            self.assertTrue(u1["ok"])
            self.assertEqual(u1["model"]["api_key_masked"], "sk-s***9999")

            # Test saved model connection
            t1 = service.test_model({"id": c1["model"]["id"]})
            self.assertTrue(t1["ok"])
            self.assertEqual(t1["model_record"]["last_test_status"], "ok")
            self.assertEqual(llm_calls[-1]["auth"], "Bearer sk-secret-alpha-9999")

            # Logs must never contain the secret key
            logs = db.list_logs(limit=20)
            for log in logs:
                self.assertNotIn("sk-secret-alpha-9999", log["request_json"])
                self.assertNotIn("sk-secret-alpha-9999", log["response_json"])

            # Deleting default model promotes the next enabled model
            d1 = service.delete_model(c1["model"]["id"])
            self.assertTrue(d1["ok"])
            remaining = service.list_models()["items"]
            self.assertEqual(len(remaining), 1)
            self.assertTrue(remaining[0]["is_default"])

    def test_full_ai_writing_to_wechat_draft_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.sqlite3"
            db = Database(db_path)
            settings = make_settings(db_path)

            # Seed one local WeChat draft so reusable thumb_media_id list is populated
            db.save_draft_detail(
                "existing-draft-1",
                [{"title": "历史图文", "content": "<p>旧文</p>", "thumb_media_id": "thumb-reusable-1"}],
            )

            def llm_opener(request, timeout):
                body = json.loads(request.data.decode("utf-8"))
                user_msg = body["messages"][-1]["content"]
                if "结构化提纲" in user_msg:
                    reply = {
                        "title_options": ["AI 写作工作流实战", "轻量公众号创作指南"],
                        "digest_hint": "三步构建可控的公众号 AI 写作流程",
                        "angle": "从人工确认与结构化写作切入",
                        "sections": [
                            {"heading": "为什么要结构化写作", "key_points": ["减少幻觉", "便于审校"]},
                            {"heading": "如何提交到草稿箱", "key_points": ["排版预览", "人工确认"]},
                        ],
                        "open_questions": ["是否需要补充个人实践耗时对比"],
                    }
                elif "审校以下" in user_msg:
                    reply = {
                        "approved": True,
                        "summary": "结构清晰，符合微信公众号发布规范",
                        "issues": [],
                        "publish_blockers": [],
                    }
                elif "按指令改写" in user_msg:
                    reply = {
                        "title": "AI 写作工作流实战（精简版）",
                        "subtitle": "更紧凑的手机阅读版本",
                        "digest": "三步搞定公众号 AI 写作、审校与草稿提交。",
                        "sections": [
                            {"heading": "核心方法", "paragraphs": ["先搭提纲，再写正文，最后人工确认提交草稿箱。"]}
                        ],
                        "sources": ["作者内部笔记"],
                        "open_questions": [],
                        "self_check": {"facts_need_review": [], "format_notes": ["段落短小"]},
                    }
                else:
                    reply = {
                        "title": "AI 写作工作流实战",
                        "subtitle": "可控、可审校的公众号生产方式",
                        "digest": "介绍如何在本地安全配置模型，完成提纲、写作、排版与微信草稿提交。",
                        "sections": [
                            {"heading": "为什么要结构化写作", "paragraphs": ["**结构化输出**让标题、摘要与正文分离，便于后续审校。"]},
                            {"heading": "提交前的人工确认", "paragraphs": ["任何外部草稿提交动作都必须经过创作者确认。"]},
                        ],
                        "sources": ["微信公众号开发文档"],
                        "open_questions": ["确认封面素材 ID"],
                        "self_check": {"facts_need_review": [], "format_notes": ["移动端可读性良好"]},
                    }
                return FakeResponse(
                    {
                        "model": body["model"],
                        "choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}],
                        "usage": {"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200},
                    }
                )

            wechat_ops: list[tuple[str, dict]] = []

            def wechat_opener(request, timeout):
                url = request.full_url
                body = json.loads(request.data.decode("utf-8")) if request.data else {}
                if "/cgi-bin/token" in url:
                    return FakeResponse({"access_token": "tok-123", "expires_in": 7200})
                if "/cgi-bin/draft/add" in url:
                    wechat_ops.append(("add", body))
                    return FakeResponse({"media_id": "wx-ai-draft-001"})
                if "/cgi-bin/draft/update" in url:
                    wechat_ops.append(("update", body))
                    return FakeResponse({"errcode": 0, "errmsg": "ok"})
                raise AssertionError(f"Unexpected WeChat URL: {url}")

            model_service = ModelService(db, client_factory=lambda cfg: LlmClient(cfg, opener=llm_opener))
            draft_service = DraftService(
                settings,
                db,
                client_factory=lambda cfg: WechatClient(cfg.appid, cfg.appsecret, cfg.wechat_api_base_url, opener=wechat_opener),
            )
            writing_service = WritingService(settings, db, model_service, draft_service)

            created_model = model_service.create_model(
                {
                    "name": "写作模型A",
                    "provider": "openai_compatible",
                    "base_url": "https://llm.example.test/v1",
                    "model_name": "writer-pro",
                    "api_key": "sk-writer-123456",
                }
            )["model"]

            meta = writing_service.get_meta()
            self.assertEqual(meta["default_model_id"], created_model["id"])
            self.assertEqual(meta["reusable_thumbs"][0]["thumb_media_id"], "thumb-reusable-1")

            # 1. Generate outline
            out_res = writing_service.generate_outline(
                {"topic": "个人公众号 AI 写作工作流", "model_id": created_model["id"]},
                username="admin",
            )
            self.assertTrue(out_res["ok"])
            article_id = out_res["article"]["id"]
            self.assertEqual(len(out_res["article"]["outline"]), 2)

            # 2. Generate article
            gen_res = writing_service.generate_article(
                {"article_id": article_id, "model_id": created_model["id"], "theme": "wechat_clean"},
                username="admin",
            )
            self.assertTrue(gen_res["ok"])
            self.assertEqual(gen_res["article"]["title"], "AI 写作工作流实战")
            self.assertEqual(gen_res["article"]["model_display_name"], "写作模型A")
            self.assertEqual(gen_res["article"]["prompt_version"], "writer-v1.0")
            self.assertIn("<h2 style=", gen_res["article"]["content_html"])

            # 3. Rewrite article
            rw_res = writing_service.rewrite_article(
                article_id,
                {"instruction": "更精简紧凑", "model_id": created_model["id"]},
                username="admin",
            )
            self.assertTrue(rw_res["ok"])
            self.assertIn("精简版", rw_res["article"]["title"])

            # 4. Review & human approve
            rev_res = writing_service.review_article(article_id, {"model_id": created_model["id"]}, username="admin")
            self.assertTrue(rev_res["ok"])
            self.assertEqual(rev_res["article"]["review_status"], "approved")

            app_res = writing_service.approve_article(article_id, True, username="admin")
            self.assertTrue(app_res["ok"])
            self.assertTrue(app_res["article"]["review"]["human_approved"])

            # 5. Submit without confirmation must fail
            blocked = writing_service.submit_to_draft(
                article_id,
                {"confirmed": False, "thumb_media_id": "thumb-reusable-1"},
                username="admin",
            )
            self.assertFalse(blocked["ok"])
            self.assertEqual(blocked["stage"], "confirmation")

            # 6. Submit as new WeChat draft
            sub_res = writing_service.submit_to_draft(
                article_id,
                {
                    "confirmed": True,
                    "mode": "add",
                    "author": "林创作者",
                    "thumb_media_id": "thumb-reusable-1",
                    "need_open_comment": True,
                },
                username="admin",
            )
            self.assertTrue(sub_res["ok"])
            self.assertEqual(sub_res["media_id"], "wx-ai-draft-001")
            self.assertEqual(sub_res["article"]["status"], "draft_saved")
            self.assertEqual(sub_res["article"]["wechat_media_id"], "wx-ai-draft-001")
            self.assertEqual(wechat_ops[-1][0], "add")
            self.assertEqual(wechat_ops[-1][1]["articles"][0]["thumb_media_id"], "thumb-reusable-1")

            # 7. Re-submit in update mode updates the linked WeChat draft
            upd_res = writing_service.submit_to_draft(
                article_id,
                {
                    "confirmed": True,
                    "mode": "update",
                    "title": "AI 写作工作流实战（终稿）",
                    "thumb_media_id": "thumb-reusable-1",
                },
                username="admin",
            )
            self.assertTrue(upd_res["ok"])
            self.assertEqual(wechat_ops[-1][0], "update")
            self.assertEqual(wechat_ops[-1][1]["media_id"], "wx-ai-draft-001")

            # 8. Task history contains all 6 stages
            detail = writing_service.get_article(article_id)
            task_types = [t["task_type"] for t in detail["tasks"]]
            self.assertIn("article.outline", task_types)
            self.assertIn("article.write", task_types)
            self.assertIn("article.rewrite", task_types)
            self.assertIn("article.review", task_types)
            self.assertEqual(task_types.count("article.submit_draft"), 2)

    def test_draft_first_iterative_workflow_revisions_and_ai_title_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.sqlite3"
            db = Database(db_path)
            settings = make_settings(db_path)
            gen_counter = {"n": 0}

            def llm_opener(request, timeout):
                body = json.loads(request.data.decode("utf-8"))
                user_msg = body["messages"][-1]["content"]
                if "备选标题" in user_msg:
                    reply = {
                        "candidates": [
                            {"title": "先建草稿再迭代：我的公众号AI写作法", "angle": "方法论", "reason": "准确贴题"},
                            {"title": "写不好公众号？你可能少了二创这一步", "angle": "痛点反问", "reason": "有共鸣"},
                        ]
                    }
                elif "候选摘要" in user_msg:
                    reply = {
                        "candidates": [
                            {
                                "digest": "从记录一个 Idea 开始，通过初创、二创、三创不断打磨，最后人工确认提交微信草稿箱。",
                                "style": "核心提炼",
                                "subtitle": "一套真正可控的个人创作工作流",
                            }
                        ]
                    }
                elif "封面 AI 配图提示词" in user_msg:
                    reply = {
                        "candidates": [
                            {
                                "style": "极简3D质感",
                                "aspect_ratio": "2.35:1",
                                "concept": "象征多轮打磨的光束书桌",
                                "prompt_zh": "极简3D插画，柔和翡翠绿与暖金光束照亮书桌与笔记本，主体居中构图，无任何文字、无水印",
                                "prompt_en": "minimalist 3d illustration of a glowing desk, centered, no text, no watermark",
                                "negative_prompt": "文字, 水印, 模糊",
                                "color_palette": "翡翠绿 + 暖金",
                                "composition_tip": "主体居中以适配微信 2.35:1 与 1:1 裁切",
                            }
                        ]
                    }
                elif "按指令改写" in user_msg:
                    reply = {
                        "title": "AI 迭代写作实战（二创版）",
                        "subtitle": "更紧凑的版本",
                        "digest": "二创优化后的摘要。",
                        "sections": [{"heading": "二创优化", "paragraphs": ["这是第二轮优化后的正文。"]}],
                        "sources": [],
                        "open_questions": [],
                        "self_check": {"facts_need_review": [], "format_notes": []},
                    }
                else:
                    gen_counter["n"] += 1
                    idx = gen_counter["n"]
                    reply = {
                        "title": f"AI 创作版本 {idx}",
                        "subtitle": f"导语 {idx}",
                        "digest": f"摘要 {idx}",
                        "sections": [{"heading": f"章节 {idx}", "paragraphs": [f"这是第 {idx} 次完整创作的正文。"]}],
                        "sources": [],
                        "open_questions": [],
                        "self_check": {"facts_need_review": [], "format_notes": []},
                    }
                return FakeResponse(
                    {
                        "model": body["model"],
                        "choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}],
                        "usage": {"prompt_tokens": 50, "completion_tokens": 40, "total_tokens": 90},
                    }
                )

            model_service = ModelService(db, client_factory=lambda cfg: LlmClient(cfg, opener=llm_opener))
            draft_service = DraftService(settings, db)
            writing_service = WritingService(settings, db, model_service, draft_service)

            model = model_service.create_model(
                {
                    "name": "迭代模型",
                    "provider": "openai_compatible",
                    "base_url": "https://llm.example.test/v1",
                    "model_name": "iter-model",
                    "api_key": "sk-iter-1234",
                }
            )["model"]

            # 1. Create draft project with draft_name + idea_notes + tags
            created = writing_service.create_article(
                {
                    "draft_name": "第12期-AI多轮创作",
                    "topic": "如何通过多轮迭代写出好文章",
                    "idea_notes": "先写一个粗糙 idea，再用 AI 不断打磨和二创",
                    "tags": ["AI写作", "工作流"],
                    "model_id": model["id"],
                },
                username="admin",
            )
            self.assertTrue(created["ok"])
            article_id = created["article"]["id"]
            self.assertEqual(created["article"]["draft_name"], "第12期-AI多轮创作")
            self.assertEqual(created["article"]["tags"], ["AI写作", "工作流"])
            self.assertEqual(created["article"]["version_number"], 0)

            # Search by draft_name and idea_notes
            hits = writing_service.list_articles(keyword="第12期")["items"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["id"], article_id)

            # 2. First generation -> v1
            v1 = writing_service.generate_article({"article_id": article_id, "model_id": model["id"]}, username="admin")
            self.assertTrue(v1["ok"])
            self.assertEqual(v1["article"]["version_number"], 1)
            self.assertEqual(v1["article"]["iteration_count"], 1)

            # 3. Second-round rewrite (二创) -> v2
            v2 = writing_service.rewrite_article(
                article_id,
                {"instruction": "压缩段落长度", "rewrite_mode": "condense", "model_id": model["id"]},
                username="admin",
            )
            self.assertTrue(v2["ok"])
            self.assertEqual(v2["article"]["version_number"], 2)
            self.assertEqual(v2["article"]["iteration_count"], 2)

            # 4. Regenerate entire article (重新创作 / 三创) -> v3
            v3 = writing_service.generate_article(
                {"article_id": article_id, "model_id": model["id"], "regenerate": True, "regenerate_hint": "换故事化切入"},
                username="admin",
            )
            self.assertTrue(v3["ok"])
            self.assertEqual(v3["article"]["version_number"], 3)
            self.assertEqual(v3["article"]["iteration_count"], 3)
            self.assertEqual(len(v3["revisions"]), 3)
            self.assertEqual(v3["revisions"][0]["action_type"], "regenerate")

            # 5. Manual snapshot -> v4
            v4 = writing_service.update_article(
                article_id,
                {"title": "手工微调标题", "save_snapshot": True, "snapshot_note": "手工精修"},
                username="admin",
            )
            self.assertTrue(v4["ok"])
            self.assertEqual(v4["article"]["version_number"], 4)

            # 6. Restore v1 -> creates v5 with v1 content
            rev_v1 = next(r for r in v4["revisions"] if r["version_number"] == 1)
            restored = writing_service.restore_revision(article_id, rev_v1["id"], username="admin")
            self.assertTrue(restored["ok"])
            self.assertEqual(restored["article"]["version_number"], 5)
            self.assertEqual(restored["article"]["title"], "AI 创作版本 1")
            self.assertEqual(len(restored["revisions"]), 5)

            # 7. Independent AI title and digest generation
            titles_res = writing_service.generate_titles(
                {"article_id": article_id, "model_id": model["id"], "extra_requirement": "更有传播力"},
                username="admin",
            )
            self.assertTrue(titles_res["ok"])
            self.assertEqual(len(titles_res["candidates"]), 2)

            digests_res = writing_service.generate_digests(
                {"article_id": article_id, "model_id": model["id"]},
                username="admin",
            )
            self.assertTrue(digests_res["ok"])
            self.assertEqual(len(digests_res["candidates"]), 1)
            self.assertIn("草稿箱", digests_res["candidates"][0]["digest"])

            # 8. Independent AI cover prompt generation & persistence
            covers_res = writing_service.generate_cover_prompts(
                {"article_id": article_id, "model_id": model["id"], "aspect_ratio": "2.35:1"},
                username="admin",
            )
            self.assertTrue(covers_res["ok"])
            self.assertEqual(len(covers_res["candidates"]), 1)
            self.assertIn("无任何文字", covers_res["article"]["cover_prompt"])
            self.assertEqual(len(covers_res["article"]["cover_prompts"]), 1)

    def test_legacy_writing_articles_table_migrates_new_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy_writing.sqlite3"
            with sqlite3.connect(db_path) as conn:
                conn.executescript(
                    """
                    CREATE TABLE writing_articles (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        title TEXT NOT NULL DEFAULT '',
                        subtitle TEXT NOT NULL DEFAULT '',
                        author TEXT NOT NULL DEFAULT '',
                        digest TEXT NOT NULL DEFAULT '',
                        topic TEXT NOT NULL DEFAULT '',
                        audience TEXT NOT NULL DEFAULT '',
                        tone TEXT NOT NULL DEFAULT '',
                        target_length TEXT NOT NULL DEFAULT 'medium',
                        research_notes TEXT NOT NULL DEFAULT '',
                        style_constraints TEXT NOT NULL DEFAULT '',
                        outline_json TEXT NOT NULL DEFAULT '[]',
                        sections_json TEXT NOT NULL DEFAULT '[]',
                        content_markdown TEXT NOT NULL DEFAULT '',
                        content_html TEXT NOT NULL DEFAULT '',
                        theme TEXT NOT NULL DEFAULT 'wechat_clean',
                        sources_json TEXT NOT NULL DEFAULT '[]',
                        open_questions_json TEXT NOT NULL DEFAULT '[]',
                        self_check_json TEXT NOT NULL DEFAULT '{}',
                        review_json TEXT NOT NULL DEFAULT '{}',
                        review_status TEXT NOT NULL DEFAULT 'unreviewed',
                        status TEXT NOT NULL DEFAULT 'drafting',
                        model_id INTEGER,
                        model_name TEXT NOT NULL DEFAULT '',
                        model_display_name TEXT NOT NULL DEFAULT '',
                        prompt_version TEXT NOT NULL DEFAULT '',
                        token_usage_json TEXT NOT NULL DEFAULT '{}',
                        thumb_media_id TEXT NOT NULL DEFAULT '',
                        content_source_url TEXT NOT NULL DEFAULT '',
                        need_open_comment INTEGER NOT NULL DEFAULT 0,
                        only_fans_can_comment INTEGER NOT NULL DEFAULT 0,
                        wechat_media_id TEXT NOT NULL DEFAULT '',
                        submitted_at TEXT NOT NULL DEFAULT '',
                        created_by TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    INSERT INTO writing_articles (title, topic, created_at, updated_at)
                    VALUES ('旧版本文章', '旧选题', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
                    """
                )
            db = Database(db_path)
            article = db.get_writing_article(1)
            self.assertIsNotNone(article)
            self.assertEqual(article["draft_name"], "旧版本文章")
            self.assertEqual(article["version_number"], 0)
            self.assertEqual(article["tags"], [])
