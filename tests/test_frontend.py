import tempfile
import unittest
from pathlib import Path

from app.frontend import frontend_dist, frontend_dist_version, frontend_root, needs_build


class FrontendBuildTest(unittest.TestCase):
    def test_frontend_paths_are_project_relative(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(frontend_root(root), root / "frontend")
            self.assertEqual(frontend_dist(root), root / "frontend" / "dist")

    def test_missing_bundle_requires_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "frontend" / "src").mkdir(parents=True)
            (root / "frontend" / "package.json").write_text("{}", encoding="utf-8")
            self.assertTrue(needs_build(root))
            self.assertEqual(frontend_dist_version(root), "missing")

            dist = root / "frontend" / "dist"
            dist.mkdir(parents=True)
            index = dist / "index.html"
            index.write_text("<html></html>", encoding="utf-8")
            self.assertNotEqual(frontend_dist_version(root), "missing")
