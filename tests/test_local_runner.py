import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app.tunnel import TunnelResult
from scripts.local_runner import (
    build_parser,
    classify_watch_changes,
    collect_watch_files,
    find_watch_changes,
    format_access_banner,
    has_watch_changes,
    is_web_target,
    load_environment,
    parse_env_line,
    resolve_env_files,
    resolve_runtime_settings,
    split_target,
)


class LocalRunnerTest(unittest.TestCase):
    def test_parse_env_line(self):
        self.assertEqual(parse_env_line("export APP_ENV='dev'"), ("APP_ENV", "dev"))
        self.assertEqual(parse_env_line("TOKEN=abc=123"), ("TOKEN", "abc=123"))
        self.assertIsNone(parse_env_line("# comment"))

    def test_split_target(self):
        self.assertEqual(split_target("app.main:main"), ("app.main", "main"))
        self.assertEqual(split_target("scripts.job"), ("scripts.job", "main"))

    def test_default_cli_args_enable_reload_and_default_env(self):
        args = build_parser().parse_args([])
        self.assertTrue(args.reload)
        self.assertIsNone(args.environment)
        self.assertIsNone(args.env_file)

        no_reload_args = build_parser().parse_args(["--no-reload"])
        self.assertFalse(no_reload_args.reload)

        explicit_reload_args = build_parser().parse_args(["--reload"])
        self.assertTrue(explicit_reload_args.reload)
        self.assertIsNone(args.ngrok)
        self.assertFalse(build_parser().parse_args(["--no-ngrok"]).ngrok)
        self.assertTrue(build_parser().parse_args(["--ngrok"]).ngrok)

    def test_classify_watch_changes_separates_frontend_backend_and_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_path = root / ".env"
            frontend_file = root / "frontend" / "src" / "main.tsx"
            backend_file = root / "app" / "web.py"

            self.assertEqual(
                classify_watch_changes([frontend_file], root, [env_path]),
                (False, False, True),
            )
            self.assertEqual(
                classify_watch_changes([backend_file], root, [env_path]),
                (True, False, False),
            )
            self.assertEqual(
                classify_watch_changes([env_path], root, [env_path]),
                (False, True, False),
            )

    def test_resolve_runtime_settings_uses_dot_env_without_mutating_parent_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text(
                "APP_HOST=0.0.0.0\nAPP_PORT=9123\nNGROK_ENABLED=1\nNGROK_URL=https://demo.ngrok.app\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                settings, loaded, ngrok_enabled = resolve_runtime_settings(root, web_target=True)
                self.assertEqual(loaded, [root / ".env"])
                self.assertEqual(settings.port, 9123)
                self.assertEqual(settings.local_url, "http://127.0.0.1:9123")
                self.assertEqual(settings.ngrok.url, "https://demo.ngrok.app")
                self.assertTrue(ngrok_enabled)
                self.assertNotIn("APP_PORT", os.environ)

                _, _, disabled_for_script = resolve_runtime_settings(root, web_target=False)
                self.assertFalse(disabled_for_script)

    def test_format_access_banner_prints_local_and_ngrok_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("APP_PORT=8899\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                settings, loaded, ngrok_enabled = resolve_runtime_settings(root, web_target=True)
            banner = format_access_banner(
                settings,
                loaded,
                TunnelResult(
                    ok=True,
                    public_url="https://demo.ngrok-free.dev",
                    inspect_url="http://127.0.0.1:4040",
                ),
                reload_enabled=True,
                ngrok_enabled=ngrok_enabled,
            )
            self.assertIn("http://127.0.0.1:8899", banner)
            self.assertIn("https://demo.ngrok-free.dev", banner)
            self.assertIn("http://127.0.0.1:4040", banner)
            self.assertTrue(is_web_target("app.main:main"))
            self.assertFalse(is_web_target("scripts.check_draft_permission:main"))

    def test_resolve_env_files_defaults_to_dot_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("A=1\n", encoding="utf-8")
            (root / ".env.local").write_text("A=2\n", encoding="utf-8")

            self.assertEqual(resolve_env_files(root), [root / ".env"])
            self.assertEqual(
                resolve_env_files(root, explicit=[".env.custom"]),
                [root / ".env.custom"],
            )
            self.assertEqual(
                resolve_env_files(root, environment="dev"),
                [
                    root / ".env",
                    root / ".env.dev",
                    root / ".env.local",
                    root / ".env.dev.local",
                ],
            )
            self.assertEqual(
                resolve_env_files(root, environment="local"),
                [
                    root / ".env",
                    root / ".env.local",
                    root / ".env.local.local",
                ],
            )

    def test_load_environment_precedence_and_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("SHELL_VAR=from_env\nLAYERED=base\nBASE_ONLY=1\n", encoding="utf-8")
            (root / ".env.dev").write_text("LAYERED=dev\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"SHELL_VAR": "from_shell"}, clear=True):
                loaded = load_environment(root, "dev", [], override=False)
                self.assertEqual(loaded, [root / ".env", root / ".env.dev"])
                self.assertEqual(os.environ["SHELL_VAR"], "from_shell")
                self.assertEqual(os.environ["LAYERED"], "dev")
                self.assertEqual(os.environ["BASE_ONLY"], "1")

            with mock.patch.dict(os.environ, {"SHELL_VAR": "from_shell"}, clear=True):
                load_environment(root, "dev", [], override=True)
                self.assertEqual(os.environ["SHELL_VAR"], "from_env")
                self.assertEqual(os.environ["LAYERED"], "dev")

    def test_watch_change_detection_for_py_and_env(self):
        path = Path("app/main.py")
        self.assertFalse(has_watch_changes({path: 1}, {path: 1}))
        self.assertTrue(has_watch_changes({path: 1}, {path: 2}))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_path = root / ".env"
            env_paths = resolve_env_files(root)

            before_create = collect_watch_files(root, env_paths)
            self.assertNotIn(env_path, before_create)

            env_path.write_text("APP_PORT=8000\n", encoding="utf-8")
            after_create = collect_watch_files(root, env_paths)
            self.assertEqual(find_watch_changes(before_create, after_create), [env_path])

            env_path.unlink()
            after_delete = collect_watch_files(root, env_paths)
            self.assertEqual(find_watch_changes(after_create, after_delete), [env_path])

    def test_reloader_reloads_env_edits_and_key_deletions(self):
        runner = Path(__file__).resolve().parent.parent / "scripts" / "local_runner.py"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_path = root / ".env"
            env_path.write_text("DEMO_VAL=first\nREMOVABLE_VAL=present\n", encoding="utf-8")
            log_path = root / "runs.log"
            worker_path = root / "dummy_app.py"
            worker_path.write_text(
                "import os, time\n"
                "from pathlib import Path\n"
                "def main():\n"
                "    with Path('runs.log').open('a', encoding='utf-8') as f:\n"
                "        f.write(f\"{os.getenv('DEMO_VAL', '<none>')}|{os.getenv('REMOVABLE_VAL', '<none>')}\\n\")\n"
                "        f.flush()\n"
                "    time.sleep(30)\n",
                encoding="utf-8",
            )

            clean_env = {k: v for k, v in os.environ.items() if k not in {"DEMO_VAL", "REMOVABLE_VAL"}}
            with subprocess.Popen(
                [
                    sys.executable,
                    str(runner),
                    "--root",
                    str(root),
                    "--target",
                    "dummy_app:main",
                    "--interval",
                    "0.1",
                ],
                cwd=root,
                env=clean_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as proc:
                try:
                    def wait_for_lines(expected_count: int) -> list[str]:
                        deadline = time.monotonic() + 5.0
                        while time.monotonic() < deadline:
                            if log_path.exists():
                                lines = log_path.read_text(encoding="utf-8").splitlines()
                                if len(lines) >= expected_count:
                                    return lines
                            time.sleep(0.05)
                        raise AssertionError(
                            f"Expected {expected_count} log lines, got: {log_path.read_text() if log_path.exists() else 'none'}"
                        )

                    lines = wait_for_lines(1)
                    self.assertEqual(lines[0], "first|present")

                    # Update one key and delete the other in .env
                    time.sleep(0.05)
                    env_path.write_text("DEMO_VAL=second\n", encoding="utf-8")

                    lines = wait_for_lines(2)
                    self.assertEqual(lines[1], "second|<none>")
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
