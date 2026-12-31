import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from app.config import NgrokSettings
from app.tunnel import (
    NgrokTunnel,
    fetch_tunnels_from_api,
    parse_ngrok_log_line,
    redact_secrets,
)


class FakeApiResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


class TunnelTest(unittest.TestCase):
    def test_parse_ngrok_log_line_json_events(self):
        self.assertEqual(
            parse_ngrok_log_line(
                '{"lvl":"info","msg":"starting web service","addr":"127.0.0.1:4040"}'
            ),
            {"inspect_url": "http://127.0.0.1:4040"},
        )
        self.assertEqual(
            parse_ngrok_log_line(
                '{"lvl":"info","msg":"started tunnel","url":"https://demo.ngrok-free.dev"}'
            ),
            {"public_url": "https://demo.ngrok-free.dev"},
        )
        self.assertEqual(
            parse_ngrok_log_line(
                '{"lvl":"crit","msg":"command failed","err":"ERR_NGROK_334 endpoint online"}'
            ),
            {"error": "ERR_NGROK_334 endpoint online", "error_structured": "1"},
        )

    def test_parse_ngrok_log_line_plain_text_fallback(self):
        self.assertEqual(
            parse_ngrok_log_line("Forwarding https://demo.example.ngrok.io -> http://127.0.0.1:8000"),
            {"public_url": "https://demo.example.ngrok.io"},
        )
        self.assertEqual(
            parse_ngrok_log_line("Docs: https://ngrok.com/docs/errors/err_ngrok_334"),
            {},
        )
        self.assertEqual(
            parse_ngrok_log_line("ERROR: failed to connect"),
            {"error": "failed to connect"},
        )
        self.assertEqual(
            parse_ngrok_log_line("ERROR:  https://ngrok.com/docs/errors/err_ngrok_334"),
            {},
        )

    def test_redact_secrets(self):
        self.assertEqual(
            redact_secrets("token=super-secret-123 failed", ["super-secret-123"]),
            "token=*** failed",
        )

    def test_fetch_tunnels_from_api_prefers_https(self):
        def opener(_request, timeout):
            return FakeApiResponse(
                {
                    "tunnels": [
                        {"public_url": "http://demo.ngrok-free.dev"},
                        {"public_url": "https://demo.ngrok-free.dev"},
                    ]
                }
            )

        url = fetch_tunnels_from_api("http://127.0.0.1:4040/api/tunnels", opener=opener)
        self.assertEqual(url, "https://demo.ngrok-free.dev")

    def test_build_command_never_exposes_authtoken(self):
        config = NgrokSettings(
            binary="ngrok",
            config_path="/tmp/ngrok.yml",
            url="https://custom.ngrok.app",
            authtoken="secret-token-value",
            pooling_enabled=True,
        )
        tunnel = NgrokTunnel(config)
        command = tunnel.build_command("0.0.0.0", 9001, binary_path="/usr/local/bin/ngrok")
        self.assertEqual(
            command,
            [
                "/usr/local/bin/ngrok",
                "http",
                "127.0.0.1:9001",
                "--log",
                "stdout",
                "--log-format",
                "json",
                "--config",
                "/tmp/ngrok.yml",
                "--url",
                "https://custom.ngrok.app",
                "--pooling-enabled",
            ],
        )
        self.assertNotIn("secret-token-value", " ".join(command))

    def test_start_and_stop_with_fake_ngrok_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "fake_ngrok"
            fake_bin.write_text(
                f"#!{sys.executable}\n"
                "import json, os, sys, time\n"
                "assert os.getenv('NGROK_AUTHTOKEN') == 'fake-secret-token'\n"
                "assert '--config' in sys.argv\n"
                "cfg_path = sys.argv[sys.argv.index('--config') + 1]\n"
                "cfg_text = open(cfg_path, encoding='utf-8').read()\n"
                "assert 'version: \"3\"' in cfg_text and 'fake-secret-token' not in cfg_text\n"
                "print(json.dumps({'lvl': 'info', 'msg': 'starting web service', 'addr': '127.0.0.1:4040'}), flush=True)\n"
                "print(json.dumps({'lvl': 'info', 'msg': 'started tunnel', 'url': 'https://fake.ngrok-free.dev'}), flush=True)\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IXUSR)

            tunnel = NgrokTunnel(
                NgrokSettings(
                    binary=str(fake_bin),
                    authtoken="fake-secret-token",
                    timeout=5.0,
                )
            )
            temp_config_path = None
            try:
                result = tunnel.start("127.0.0.1", 8088)
                self.assertTrue(result.ok)
                self.assertEqual(result.public_url, "https://fake.ngrok-free.dev")
                self.assertEqual(result.inspect_url, "http://127.0.0.1:4040")
                self.assertTrue(tunnel.is_running)
                temp_config_path = Path(result.command[result.command.index("--config") + 1])
                self.assertTrue(temp_config_path.is_file())
            finally:
                tunnel.stop()
            self.assertFalse(tunnel.is_running)
            self.assertIsNotNone(temp_config_path)
            self.assertFalse(temp_config_path.exists())

    def test_start_reports_redacted_error_on_early_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "fake_ngrok_fail"
            fake_bin.write_text(
                f"#!{sys.executable}\n"
                "import json, sys\n"
                "print(json.dumps({'lvl': 'crit', 'msg': 'command failed', 'err': 'ERR_NGROK_334 token=top-secret'}), flush=True)\n"
                "print('ERROR:  https://ngrok.com/docs/errors/err_ngrok_334', flush=True)\n"
                "sys.exit(1)\n",
                encoding="utf-8",
            )
            fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IXUSR)

            tunnel = NgrokTunnel(
                NgrokSettings(
                    binary=str(fake_bin),
                    authtoken="top-secret",
                    timeout=5.0,
                )
            )
            result = tunnel.start("127.0.0.1", 8088)
            self.assertFalse(result.ok)
            self.assertIn("ERR_NGROK_334", result.error)
            self.assertIn("NGROK_POOLING_ENABLED=1", result.error)
            self.assertNotIn("top-secret", result.error)
            self.assertFalse(tunnel.is_running)
