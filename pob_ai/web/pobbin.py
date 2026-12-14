"""외부 PoB 공유 URL(pobb.in·Maxroll·poe.ninja·pob.codes·Pastebin 등) 조회 및 PoB/.build 입력 해석 유틸리티."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse, urlsplit
import zlib

import httpx

from pob_ai.engine import BuildInputTooLarge, decode_build
from pob_ai.games import GameId, GameSelection

# SSRF 방지를 위해 공개 PoB 공유 사이트의 표준 엔드포인트만 허용한다.
_ALLOWED_POBBIN_HOSTS = frozenset({"pobb.in", "www.pobb.in"})
_EXTERNAL_BUILD_HOSTS = frozenset(
    {
        "pobb.in",
        "maxroll.gg",
        "mobalytics.gg",
        "poe.ninja",
        "poe2.ninja",
        "pob.codes",
        "poe2db.tw",
        "poedb.tw",
        "pastebin.com",
        "rentry.co",
    }
)
_ALLOWED_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
_POBBIN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_PASTEBIN_ID_RE = re.compile(r"^[A-Za-z0-9]{4,32}$")
_MAX_FETCH_BYTES = 2 * 1024 * 1024
_MAX_BUILD_PASSIVES = 1000
_MAX_BUILD_SKILLS = 64
_MAX_BUILD_SLOTS = 64


class WebInputError(ValueError):
    """사용자 PoB 입력(URL·공유코드·XML·.build)이 유효하지 않을 때 발생한다."""


class WebInputTooLarge(WebInputError):
    """PoB 입력이 허용 바이트 수를 넘었다."""


def _validate_build_id(
    build_id: str, *, pattern: re.Pattern[str] = _ALLOWED_ID_RE, provider: str
) -> str:
    if not pattern.match(build_id):
        raise WebInputError(f"유효하지 않은 {provider} 빌드 ID입니다: {build_id!r}")
    return build_id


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


def _external_build_address(url: str) -> tuple[str, str]:
    cleaned = url.strip()
    if not cleaned or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise WebInputError("외부 빌드 URL 형식이 올바르지 않습니다")
    try:
        parsed = urlsplit(cleaned)
    except ValueError as exc:
        raise WebInputError("외부 빌드 URL 형식이 올바르지 않습니다") from exc
    if parsed.scheme not in ("http", "https"):
        raise WebInputError("외부 빌드 URL은 http 또는 https 형식이어야 합니다")
    if "@" in parsed.netloc or ":" in parsed.netloc:
        raise WebInputError("포트나 인증 정보가 포함된 URL은 허용되지 않습니다")
    host = parsed.netloc.lower().removeprefix("www.")
    if host not in _EXTERNAL_BUILD_HOSTS:
        raise WebInputError(
            "지원하는 외부 URL은 pobb.in, maxroll.gg(/poe2/pob, /poe/pob), poe.ninja, pob.codes, poe2db.tw, poedb.tw, pastebin.com, rentry.co 입니다."
        )
    return host, parsed.path


def external_build_provider(url: str) -> str | None:
    """잘못된 공유 경로도 입력 주소 대신 허용된 제공자 이름만 기록한다."""
    try:
        host, _ = _external_build_address(url)
    except WebInputError:
        return None
    return "poe.ninja" if host == "poe2.ninja" else host


def resolve_external_build_url(url: str) -> tuple[str, str]:
    """허용된 외부 PoB 공유 URL을 검증하고 (제공자, raw 다운로드 URL)을 반환한다."""
    host, path = _external_build_address(url)
    segments = [seg for seg in path.split("/") if seg]
    if any(seg in (".", "..") or "\\" in seg or "\x00" in seg for seg in segments):
        raise WebInputError("유효하지 않은 URL 경로입니다")

    if host == "pobb.in":
        if len(segments) >= 2 and segments[0].lower() == "pob":
            bid = _validate_build_id(
                segments[1], pattern=_POBBIN_ID_RE, provider="pobb.in"
            )
        elif segments:
            bid = _validate_build_id(
                segments[0], pattern=_POBBIN_ID_RE, provider="pobb.in"
            )
        else:
            raise WebInputError("pobb.in URL에 빌드 ID가 없습니다")
        return "pobb.in", f"https://pobb.in/{bid}/raw"

    if host == "maxroll.gg":
        if (
            len(segments) >= 3
            and segments[0] in ("poe2", "poe")
            and segments[1] == "pob"
        ):
            game_seg = segments[0]
            bid = _validate_build_id(segments[2], provider="maxroll.gg")
            return "maxroll.gg", f"https://maxroll.gg/{game_seg}/api/pob/{bid}"
        if (
            len(segments) >= 2
            and segments[0] in ("poe2", "poe")
            and segments[1] in ("planner", "build-guides")
        ):
            raise WebInputError(
                "Maxroll 플래너/가이드 웹 주소는 직접 가져올 수 없습니다. "
                "Maxroll 페이지에서 PoB 코드를 복사하거나 'Export Build Planner (.build)' 파일을 내려받아 첨부해 주세요."
            )
        raise WebInputError(
            "Maxroll 링크는 https://maxroll.gg/poe2/pob/... 또는 https://maxroll.gg/poe/pob/... 형식이어야 합니다."
        )

    if host == "mobalytics.gg":
        raise WebInputError(
            "Mobalytics 가이드 URL은 독자 포맷이라 직접 열 수 없습니다. "
            "가이드 내 pobb.in/PoB 코드를 붙여넣거나 'Download Build File (.build)' 파일을 첨부해 주세요."
        )

    if host in ("poe.ninja", "poe2.ninja"):
        game_seg = "poe2" if host == "poe2.ninja" else "poe1"
        if segments and segments[0] in ("poe1", "poe2"):
            game_seg = segments.pop(0)
        if segments[:1] == ["builds"]:
            if len(segments) == 5 and segments[2] == "character":
                raise WebInputError(
                    "poe.ninja 캐릭터 주소입니다. 해당 페이지에서 PoB 공유 링크 또는 내보내기 코드를 복사해 붙여넣어 주세요."
                )
            raise WebInputError(
                "poe.ninja 빌드 목록 주소입니다. 원하는 캐릭터 페이지에서 PoB 공유 링크 또는 내보내기 코드를 복사해 붙여넣어 주세요."
            )
        # Only a single share ID may follow /pob/ or /pob/raw/. In particular,
        # /pob/raw/overview/code is a character export, not a share named overview.
        if segments[:2] == ["pob", "raw"]:
            segments.pop(1)
        if (
            "//" in path
            or len(segments) != 2
            or segments[0] != "pob"
            or not _ALLOWED_ID_RE.fullmatch(segments[1])
        ):
            raise WebInputError(
                "poe.ninja 링크는 .../poe2/pob/<ID> 또는 .../poe1/pob/<ID> 형식이어야 합니다."
            )
        return "poe.ninja", f"https://poe.ninja/{game_seg}/pob/raw/{segments[1]}"

    if host == "pob.codes":
        if len(segments) >= 2 and segments[0] == "b":
            bid = _validate_build_id(segments[1], provider="pob.codes")
            return "pob.codes", f"https://api.pob.codes/{bid}/raw"
        raise WebInputError(
            "pob.codes 링크는 https://pob.codes/b/<ID> 형식이어야 합니다."
        )

    if host == "poe2db.tw":
        if len(segments) >= 2 and segments[0] == "pob":
            bid = _validate_build_id(segments[1], provider="poe2db.tw")
            return "poe2db.tw", f"https://poe2db.tw/pob/{bid}/raw"
        raise WebInputError(
            "poe2db.tw 링크는 https://poe2db.tw/pob/<ID> 형식이어야 합니다."
        )

    if host == "poedb.tw":
        if len(segments) >= 2 and segments[0] == "pob":
            bid = _validate_build_id(segments[1], provider="poedb.tw")
            return "poedb.tw", f"https://poedb.tw/pob/{bid}/raw"
        raise WebInputError(
            "poedb.tw 링크는 https://poedb.tw/pob/<ID> 형식이어야 합니다."
        )

    if host == "pastebin.com":
        if len(segments) >= 2 and segments[0] == "raw":
            bid = _validate_build_id(
                segments[1], pattern=_PASTEBIN_ID_RE, provider="pastebin.com"
            )
        elif len(segments) == 1:
            bid = _validate_build_id(
                segments[0], pattern=_PASTEBIN_ID_RE, provider="pastebin.com"
            )
        else:
            raise WebInputError(
                "유효한 Pastebin 링크(https://pastebin.com/<ID>)가 아닙니다"
            )
        return "pastebin.com", f"https://pastebin.com/raw/{bid}"

    if host == "rentry.co":
        if len(segments) >= 2 and segments[0] == "paste":
            bid = _validate_build_id(segments[1], provider="rentry.co")
        elif len(segments) == 1:
            bid = _validate_build_id(segments[0], provider="rentry.co")
        else:
            raise WebInputError("유효한 Rentry 링크(https://rentry.co/<ID>)가 아닙니다")
        return "rentry.co", f"https://rentry.co/paste/{bid}/raw"

    raise WebInputError("지원되지 않는 외부 빌드 URL입니다")


def _decode_fetched_payload(raw_bytes: bytes, encoding: str, provider: str) -> str:
    """외부 응답 바이트(identity 또는 gzip)를 크기 제한 내에서 디코딩한다."""
    if encoding in ("", "identity"):
        data = raw_bytes
    elif encoding == "gzip":
        dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            out = dec.decompress(raw_bytes, _MAX_FETCH_BYTES + 1)
            if len(out) > _MAX_FETCH_BYTES or dec.unconsumed_tail:
                raise WebInputTooLarge(
                    f"{provider} 응답이 최대 크기({_MAX_FETCH_BYTES:,}바이트)를 초과했습니다"
                )
            rest = dec.flush(_MAX_FETCH_BYTES - len(out) + 1)
            if len(out) + len(rest) > _MAX_FETCH_BYTES:
                raise WebInputTooLarge(
                    f"{provider} 응답이 최대 크기({_MAX_FETCH_BYTES:,}바이트)를 초과했습니다"
                )
            data = out + rest
        except zlib.error as exc:
            raise WebInputError(f"{provider} gzip 응답을 해제하지 못했습니다") from exc
    else:
        raise WebInputError(
            f"{provider}이 지원하지 않는 응답 인코딩({encoding})을 반환했습니다"
        )

    try:
        text = data.decode("utf-8-sig").strip()
    except UnicodeDecodeError as exc:
        raise WebInputError(
            f"{provider} 응답을 UTF-8 빌드 코드로 읽을 수 없습니다"
        ) from exc

    # Maxroll PoB API 등 JSON 문자열 래핑('"eNr..."') 응답을 언래핑한다.
    if text.startswith('"'):
        try:
            unwrapped = json.loads(text)
            if isinstance(unwrapped, str):
                text = unwrapped.strip()
        except ValueError:
            pass
    elif text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict) and not any(
                k in obj
                for k in ("passives", "skills", "inventory_slots", "ascendancy")
            ):
                for key in ("pobCode", "code", "xml"):
                    val = obj.get(key)
                    if isinstance(val, str) and val.strip():
                        text = val.strip()
                        break
        except ValueError:
            pass

    if not text:
        raise WebInputError(f"{provider}에서 빈 빌드 코드가 반환되었습니다")
    return text


async def fetch_pobbin_code(url: str, *, timeout: float = 12.0) -> str:
    """허용된 외부 PoB 공유 엔드포인트에서 빌드 코드/XML/.build 텍스트를 안전하게 가져온다."""
    provider, raw_url = resolve_external_build_url(url)
    raw_bytes = bytearray()
    try:
        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=timeout,
            headers={
                "User-Agent": "pob-ai-web/1.0",
                "Accept-Encoding": "identity, gzip",
            },
        ) as client:
            async with client.stream("GET", raw_url) as response:
                if response.status_code != 200:
                    raise WebInputError(
                        f"{provider} 응답 오류(HTTP {response.status_code}): "
                        "공개된 빌드 링크인지 확인하세요"
                    )
                encoding = (
                    response.headers.get("content-encoding", "identity").strip().lower()
                )
                if encoding not in ("", "identity", "gzip"):
                    raise WebInputError(
                        f"{provider}이 지원하지 않는 응답 인코딩({encoding})을 반환했습니다"
                    )
                async for chunk in response.aiter_raw():
                    if len(chunk) > _MAX_FETCH_BYTES - len(raw_bytes):
                        raise WebInputTooLarge(
                            f"{provider} 응답이 최대 크기({_MAX_FETCH_BYTES:,}바이트)를 초과했습니다"
                        )
                    raw_bytes.extend(chunk)
    except httpx.HTTPError as exc:
        raise WebInputError(
            f"{provider}에서 빌드를 가져오지 못했습니다: {exc}"
        ) from exc

    return _decode_fetched_payload(bytes(raw_bytes), encoding, provider)


fetch_external_build_code = fetch_pobbin_code


def is_poe2_build_planner_json(text: str) -> bool:
    """텍스트가 PoE 2 인게임 Build Planner(.build) JSON 형식인지 판별한다."""
    stripped = text.lstrip()
    if not stripped.startswith("{"):
        return False
    try:
        parsed = json.loads(stripped)
    except (ValueError, RecursionError):
        return False
    return isinstance(parsed, dict) and any(
        key in parsed for key in ("passives", "skills", "inventory_slots", "ascendancy")
    )


def parse_poe2_build_planner_json(text: str) -> dict[str, Any]:
    """PoE 2 인게임 `.build` JSON을 검증·정규화해 엔진 전달용 딕셔너리를 반환한다."""
    try:
        parsed = json.loads(text.strip())
    except (ValueError, RecursionError) as exc:
        raise WebInputError(".build 파일을 유효한 JSON으로 읽을 수 없습니다") from exc

    if not isinstance(parsed, dict):
        raise WebInputError(".build 파일의 최상위 구조는 JSON 객체여야 합니다")
    if not any(
        key in parsed for key in ("passives", "skills", "inventory_slots", "ascendancy")
    ):
        raise WebInputError(
            "PoE 2 Build Planner(.build) 필수 항목(passives, skills, inventory_slots 또는 ascendancy)이 없습니다"
        )

    out: dict[str, Any] = {}
    raw_name = parsed.get("name")
    if raw_name is not None:
        if not isinstance(raw_name, str):
            raise WebInputError(".build의 name 필드는 문자열이어야 합니다")
        out["name"] = raw_name.strip()[:120] or "Imported Build"
    else:
        out["name"] = "Imported Build"

    for str_key in ("ascendancy", "author", "description", "link"):
        if str_key in parsed and parsed[str_key] is not None:
            if not isinstance(parsed[str_key], str):
                raise WebInputError(f".build의 {str_key} 필드는 문자열이어야 합니다")
            out[str_key] = parsed[str_key]

    list_limits = (
        ("passives", _MAX_BUILD_PASSIVES),
        ("skills", _MAX_BUILD_SKILLS),
        ("inventory_slots", _MAX_BUILD_SLOTS),
    )
    for key, max_len in list_limits:
        val = parsed.get(key)
        if val is None:
            continue
        if not isinstance(val, list):
            raise WebInputError(f".build의 {key} 필드는 배열이어야 합니다")
        if len(val) > max_len:
            raise WebInputTooLarge(
                f".build의 {key} 항목 수가 최대 허용치({max_len}개)를 초과했습니다"
            )
        out[key] = val

    return out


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
