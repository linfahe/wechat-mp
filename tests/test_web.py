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
