"""CLI smoke test for the WeChat draft batch-get endpoint."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import load_settings
from app.db import Database
from app.service import DraftService


def main() -> int:
    parser = argparse.ArgumentParser(description="验证微信公众号 draft/batchget 接口权限")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--with-content", action="store_true", help="请求返回正文内容")
    args = parser.parse_args()
    settings = load_settings()
    result = DraftService(settings, Database(settings.database_path)).check_and_fetch(
        args.offset, args.count, 0 if args.with_content else 1
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())

