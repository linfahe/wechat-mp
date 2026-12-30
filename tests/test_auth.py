import unittest

from app.auth import SessionManager


class SessionManagerTest(unittest.TestCase):
    def test_create_and_read_session(self):
        manager = SessionManager("test-secret", ttl_seconds=60)
        token = manager.create("admin")
        self.assertEqual(manager.get_username(token), "admin")
        self.assertIn("wechat_mp_session=", manager.build_cookie(token))

    def test_tampered_session_is_rejected(self):
        manager = SessionManager("test-secret", ttl_seconds=60)
        token = manager.create("admin")
        nonce, _, signature = token.partition(".")
        tampered = f"{nonce}.{'0' * len(signature)}"
        self.assertIsNone(manager.get_username(tampered))

    def test_destroy_session(self):
        manager = SessionManager("test-secret", ttl_seconds=60)
        token = manager.create("admin")
        manager.destroy(token)
        self.assertIsNone(manager.get_username(token))

