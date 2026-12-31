"""CLI smoke test for the WeChat draft management endpoints."""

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
    parser = argparse.ArgumentParser(description="验证微信公众号草稿箱相关接口权限与状态")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--with-content", action="store_true", help="请求返回正文内容")
    parser.add_argument("--only-count", action="store_true", help="仅调用 draft/count 获取草稿总数")
    parser.add_argument("--check-switch", action="store_true", help="仅调用 draft/switch?checkonly=1 查询开关状态")
    parser.add_argument("--media-id", default="", help="调用 draft/get 获取指定 media_id 草稿详情")
    parser.add_argument("--sync-all", action="store_true", help="全量同步草稿到本地数据库")
    args = parser.parse_args()

    settings = load_settings()
    service = DraftService(settings, Database(settings.database_path))
    if args.only_count:
        result = service.get_draft_count()
    elif args.check_switch:
        result = service.draft_switch(checkonly=True)
    elif args.media_id:
        result = service.get_draft_detail(args.media_id)
    elif args.sync_all:
        result = service.sync_all_drafts(no_content=0 if args.with_content else 1)
    else:
        result = service.check_and_fetch(args.offset, args.count, 0 if args.with_content else 1)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
