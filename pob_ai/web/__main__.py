"""`python -m pob_ai.web` 실행 진입점."""

from __future__ import annotations

import argparse
import uvicorn

from .server import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="PoB AI Web (PoE1 + PoE2) 서버 실행")
    parser.add_argument("--host", default="127.0.0.1", help="바인딩 호스트 (기본 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="포트 번호 (기본 8765)")
    args = parser.parse_args()
    app = create_app()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
