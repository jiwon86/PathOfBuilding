"""pobb.in URL 조회 및 PoB 공유코드·XML 입력 해석 유틸리티."""

from __future__ import annotations

import re
from urllib.parse import urlparse

import httpx

from pob_ai.engine import BuildInputTooLarge, decode_build
from pob_ai.games import GameId, GameSelection

# SSRF 방지를 위해 pobb.in 공개 호스트만 허용한다.
_ALLOWED_POBBIN_HOSTS = frozenset({"pobb.in", "www.pobb.in"})
_POBBIN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_MAX_FETCH_BYTES = 2 * 1024 * 1024


class WebInputError(ValueError):
    """사용자 PoB 입력(URL·공유코드·XML)이 유효하지 않을 때 발생한다."""


class WebInputTooLarge(WebInputError):
    """PoB 입력이 허용 바이트 수를 넘었다."""


def parse_pobbin_id(url: str) -> str:
    """pobb.in URL에서 빌드 ID를 검증·추출한다."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise WebInputError("pobb.in URL은 http 또는 https 형식이어야 합니다")
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_POBBIN_HOSTS:
        raise WebInputError("지원하는 외부 URL은 pobb.in 뿐입니다")
    segments = [seg for seg in parsed.path.split("/") if seg]
    if not segments:
        raise WebInputError("pobb.in URL에 빌드 ID가 없습니다")
    build_id = segments[0]
    if not _POBBIN_ID_RE.match(build_id):
        raise WebInputError(f"유효하지 않은 pobb.in 빌드 ID입니다: {build_id!r}")
    return build_id


async def fetch_pobbin_code(url: str, *, timeout: float = 12.0) -> str:
    """pobb.in 공개 raw 엔드포인트에서 PoB 공유코드를 안전하게 가져온다."""
    build_id = parse_pobbin_id(url)
    raw_url = f"https://pobb.in/{build_id}/raw"
    data = bytearray()
    try:
        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=timeout,
            headers={"User-Agent": "pob-ai-web/1.0", "Accept-Encoding": "identity"},
        ) as client:
            async with client.stream("GET", raw_url) as response:
                if response.status_code != 200:
                    raise WebInputError(
                        f"pobb.in 응답 오류(HTTP {response.status_code}): "
                        "공개된 빌드 링크인지 확인하세요"
                    )
                encoding = response.headers.get("content-encoding", "identity")
                if encoding.strip().lower() != "identity":
                    raise WebInputError(
                        "pobb.in이 지원하지 않는 응답 인코딩을 반환했습니다"
                    )
                async for chunk in response.aiter_raw():
                    if len(chunk) > _MAX_FETCH_BYTES - len(data):
                        raise WebInputTooLarge(
                            f"pobb.in 응답이 최대 크기({_MAX_FETCH_BYTES:,}바이트)를 초과했습니다"
                        )
                    data.extend(chunk)
    except httpx.HTTPError as exc:
        raise WebInputError(f"pobb.in에서 빌드를 가져오지 못했습니다: {exc}") from exc
    try:
        text = data.decode("utf-8-sig").strip()
    except UnicodeDecodeError as exc:
        raise WebInputError(
            "pobb.in 응답을 UTF-8 빌드 코드로 읽을 수 없습니다"
        ) from exc
    if not text:
        raise WebInputError("pobb.in에서 빈 빌드 코드가 반환되었습니다")
    return text


def decode_pob_input(text: str, *, game: GameSelection = "auto") -> tuple[GameId, str]:
    """공유코드 또는 XML 텍스트를 정규 XML로 복원하고 PoE1/PoE2를 판별한다."""
    try:
        detected, xml_text = decode_build(text)
    except BuildInputTooLarge as exc:
        raise WebInputTooLarge(str(exc)) from exc
    except ValueError as exc:
        raise WebInputError(str(exc)) from exc

    if game != "auto" and detected != game:
        raise WebInputError(
            f"선택한 게임({game})과 입력 빌드의 게임({detected})이 일치하지 않습니다"
        )
    return detected, xml_text
