"""`python -m pob_ai.web` 실행 진입점."""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

import uvicorn

from .jobs import DEFAULT_RECOMMEND_MAX_CONCURRENT, DEFAULT_RECOMMEND_MAX_QUEUED
from .server import create_app
from .session_store import DEFAULT_SESSION_DIR, DEFAULT_SESSION_STORE_LIMIT


def _redact_pairing_query(record: logging.LogRecord) -> bool:
    """Keep OAuth and pairing parameters out of local HTTP access logs."""
    args = record.args
    if isinstance(args, tuple) and len(args) == 5:
        target = args[2]
        if isinstance(target, str) and target.startswith(
            (
                "/api/overlay/pairing/info?",
                "/api/overlay/auth/start?",
                "/api/auth/google/callback?",
                "/api/auth/desktop/",
            )
        ):
            record.args = (*args[:2], target.partition("?")[0], *args[3:])
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="PoB AI Web (PoE1 + PoE2) 서버 실행")
    parser.add_argument(
        "--host", default="127.0.0.1", help="바인딩 호스트 (기본 127.0.0.1)"
    )
    parser.add_argument("--port", type=int, default=8765, help="포트 번호 (기본 8765)")
    parser.add_argument(
        "--session-dir",
        type=Path,
        default=DEFAULT_SESSION_DIR,
        help="빌드, 편집 기록과 사용자 제보를 보관할 디렉터리",
    )
    parser.add_argument(
        "--session-store-limit",
        type=int,
        default=os.environ.get("POB_SESSION_STORE_LIMIT", DEFAULT_SESSION_STORE_LIMIT),
        help="최근 접근 순으로 보관할 빌드의 최대 개수 (최소 1)",
    )
    parser.add_argument(
        "--public",
        action="store_true",
        help="공개 서버의 세션 보호, 요청 제한 및 캐시 정책 적용",
    )
    parser.add_argument(
        "--trust-proxy",
        nargs="?",
        const="127.0.0.1/32,::1/128",
        default=os.environ.get("POB_TRUST_PROXY", ""),
        metavar="CIDR[,CIDR...]",
        help="클라이언트 IP 헤더를 전달하는 신뢰 프록시 (옵션만 쓰면 루프백, 기본 비활성)",
    )
    parser.add_argument(
        "--recommend-max-concurrent",
        type=int,
        default=os.environ.get(
            "POB_RECOMMEND_MAX_CONCURRENT", DEFAULT_RECOMMEND_MAX_CONCURRENT
        ),
        help="동시에 실행할 추천 작업 수",
    )
    parser.add_argument(
        "--recommend-max-queued",
        type=int,
        default=os.environ.get(
            "POB_RECOMMEND_MAX_QUEUED", DEFAULT_RECOMMEND_MAX_QUEUED
        ),
        help="대기할 수 있는 추천 작업 수",
    )
    parser.add_argument(
        "--i18n-bundle-dir",
        type=Path,
        default=os.environ.get("POB_I18N_BUNDLE_DIR") or None,
        help="공식 한국어 사전 배포본 디렉터리",
    )
    parser.add_argument(
        "--db-bundle-dir",
        type=Path,
        default=os.environ.get("POB_DB_BUNDLE_DIR") or None,
        help="정적 도감(DB) 스냅샷 번들 디렉터리",
    )
    args = parser.parse_args()
    proxies = tuple(args.trust_proxy.split(",")) if args.trust_proxy else ()
    try:
        app = create_app(
            session_store_dir=args.session_dir,
            session_store_limit=args.session_store_limit,
            public_mode=args.public,
            trusted_proxies=proxies,
            recommend_max_concurrent=args.recommend_max_concurrent,
            recommend_max_queued=args.recommend_max_queued,
            i18n_bundle_dir=args.i18n_bundle_dir,
            db_bundle_dir=args.db_bundle_dir,
        )
    except ValueError as exc:
        parser.error(str(exc))
    if not args.public:
        logging.getLogger("uvicorn.access").addFilter(_redact_pairing_query)
    # Let ClientLimits see the transport peer before it evaluates forwarding headers.
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="info",
        proxy_headers=False,
        access_log=not args.public,
        timeout_graceful_shutdown=8,
    )


if __name__ == "__main__":
    main()
