"""정복전 전황과 타임랩스의 공개 읽기 전용 경로."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import gzip
from hashlib import sha256
import json
from time import monotonic
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .http_policy import WAR_CACHE_CONTROL
from .war_service import POLL_SECONDS, WarService, WarUnavailable


@dataclass(frozen=True)
class _Payload:
    raw: bytes
    gzipped: bytes
    etag: str

    @classmethod
    def encode(cls, data: bytes | dict[str, Any]) -> _Payload:
        raw = (
            data
            if isinstance(data, bytes)
            else json.dumps(
                data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode()
        )
        return cls(
            raw, gzip.compress(raw, compresslevel=3, mtime=0), sha256(raw).hexdigest()
        )


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse(
        {"error": message}, status, headers={"Cache-Control": "no-store"}
    )


def war_routes(
    service: WarService, encoded_response: Callable[..., Response]
) -> list[Route]:
    # 전황과 두 기간의 이력을 따로 잠가 7일치 압축 중에도 실시간 조회를 처리한다.
    locks = {key: asyncio.Lock() for key in ("state", "24h", "7d")}
    cache: dict[str, tuple[object, _Payload]] = {}

    async def snapshot(request: Request) -> Response:
        key = "state"
        if request.url.path.endswith("/history"):
            key = request.query_params.get("window", "24h")
            if key not in ("24h", "7d"):
                return _error("기간은 24h 또는 7d만 지정할 수 있습니다.", 400)
        async with locks[key]:
            try:
                state = await service.state()
            except WarUnavailable:
                return _error("정복전 전황을 아직 수집하지 못했습니다.", 503)
            # 이력은 새 프레임이 없어도 조회 기간의 시작점이 이동한다.
            version: object = (
                state
                if key == "state"
                else (state["historySummary"], int(monotonic() // POLL_SECONDS))
            )
            cached = cache.get(key)
            if cached is None or cached[0] != version:
                data = state if key == "state" else await service.history(key)
                payload = await asyncio.to_thread(_Payload.encode, data)
                cache[key] = (version, payload)
            else:
                payload = cached[1]
        return encoded_response(
            request,
            raw=payload.raw,
            gzipped=payload.gzipped,
            etag=payload.etag,
            cache_control=WAR_CACHE_CONTROL,
        )

    async def castle(request: Request) -> Response:
        value = request.path_params["index"]
        if not (1 <= len(value) <= 2 and value.isascii() and value.isdecimal()):
            return _error("성채 번호는 0부터 99까지의 정수여야 합니다.", 400)
        try:
            detail = await service.castle(int(value))
        except WarUnavailable:
            return _error("정복전 전황을 아직 수집하지 못했습니다.", 503)
        if detail is None:
            return _error("성채를 찾을 수 없습니다.", 404)
        return JSONResponse(detail, headers={"Cache-Control": "no-store"})

    return [
        Route("/api/war/state", snapshot, methods=["GET"]),
        Route("/api/war/history", snapshot, methods=["GET"]),
        Route("/api/war/castle/{index}", castle, methods=["GET"]),
    ]
