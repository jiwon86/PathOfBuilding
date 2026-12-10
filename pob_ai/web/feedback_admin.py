"""Read submitted feedback locally with `python -m pob_ai.web.feedback_admin`."""

from __future__ import annotations

import argparse
from io import TextIOWrapper
import json
from pathlib import Path
import sqlite3
import sys

from .feedback import FeedbackStore
from .session_store import DEFAULT_SESSION_DIR


def main() -> int:
    parser = argparse.ArgumentParser(description="로컬 제보함 조회")
    parser.add_argument(
        "--session-dir",
        type=Path,
        default=DEFAULT_SESSION_DIR,
        help="웹 서버의 --session-dir과 같은 디렉터리",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    recent = commands.add_parser("list", help="연락처와 본문을 제외한 최근 제보 목록")
    recent.add_argument("--limit", type=int, default=20, help="조회 건수 (1~100)")
    detail = commands.add_parser("show", help="접수 번호로 원문과 선택 첨부 조회")
    detail.add_argument("id", help="제보 접수 번호")
    args = parser.parse_args()
    store = FeedbackStore(args.session_dir)
    try:
        if args.command == "list":
            result: object = store.recent(args.limit)
        else:
            result = store.get(args.id)
            if result is None:
                parser.exit(1, "해당 접수 번호를 찾을 수 없습니다\n")
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"제보함을 조회하지 못했습니다. {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
