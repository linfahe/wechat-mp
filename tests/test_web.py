import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from app.config import Settings
from app.web import AppState, make_handler
from http.server import ThreadingHTTPServer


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
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(AppState(settings)))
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
                self.assertEqual(shell.status, 200)
                self.assertIn("<div id=\"root\"></div>", shell.read().decode("utf-8"))

                connection.request("GET", "/api/config", headers={"Cookie": cookie})
                config = connection.getresponse()
                self.assertEqual(config.status, 200)
                self.assertEqual(json.loads(config.read())["user"], "admin")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
