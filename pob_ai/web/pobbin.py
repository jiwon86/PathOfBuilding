"""외부 PoB 공유 URL(pobb.in·Maxroll·poe.ninja·pob.codes·Pastebin 등) 조회 및 PoB/.build 입력 해석 유틸리티."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any
from urllib.parse import urljoin, urlsplit
import zlib

import httpx

from pob_ai.engine import MAX_BUILD_INPUT_BYTES, BuildInputTooLarge, decode_build
from pob_ai.games import GameId, GameSelection

# SSRF 방지를 위해 공개 PoB 공유 사이트의 표준 엔드포인트만 허용한다.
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
_POBBIN_USER_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_POBBIN_USER_BUILD_RE = re.compile(r"^[A-Za-z0-9_-]{2,64}$")
_POBBIN_RESERVED_SEGMENTS = frozenset(
    {
        "about",
        "api",
        "assets",
        "auth",
        "builds",
        "docs",
        "faq",
        "help",
        "login",
        "logout",
        "pob",
        "privacy",
        "profile",
        "raw",
        "register",
        "search",
        "settings",
        "signup",
        "static",
        "terms",
        "u",
        "user",
        "users",
    }
)
_PASTEBIN_ID_RE = re.compile(r"^[A-Za-z0-9]{4,32}$")
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 2
_MAX_UPSTREAM_RETRIES = 1
_UPSTREAM_RETRY_DELAY = 0.25
_MAX_FETCH_BYTES = 2 * 1024 * 1024
_MAX_BUILD_PASSIVES = 1000
_MAX_BUILD_SKILLS = 64
_MAX_BUILD_SLOTS = 64
_PUBLIC_PARAM_VALUES = {
    "provider": _EXTERNAL_BUILD_HOSTS,
    "kind": frozenset({"character", "list", "format"}),
    "expected": frozenset({"poe1", "poe2"}),
    "detected": frozenset({"poe1", "poe2"}),
    "detailCode": frozenset({"invalid_utf8"}),
}


class WebInputError(ValueError):
    """사용자 PoB 입력(URL·공유코드·XML·.build)이 유효하지 않을 때 발생한다."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "invalid_input",
        status_code: int = 400,
        params: dict[str, str | int] | None = None,
    ) -> None:
        super().__init__(message)
        self.public_message = message
        self.code = code
        self.status_code = status_code
        self.params = {
            key: value
            for key, value in (params or {}).items()
            if (isinstance(value, str) and value in _PUBLIC_PARAM_VALUES.get(key, ()))
            or (key == "upstreamStatus" and type(value) is int and 100 <= value <= 599)
        }


class WebInputTooLarge(WebInputError):
    """PoB 입력이 허용 바이트 수를 넘었다."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="import_too_large", status_code=413)


def _provider_name(host: str) -> str:
    return "poe.ninja" if host == "poe2.ninja" else host


def _invalid_provider_url(
    provider: str, message: str, *, kind: str = "format"
) -> WebInputError:
    return WebInputError(
        message,
        code="invalid_provider_url",
        params={"provider": _provider_name(provider), "kind": kind},
    )


def _validate_build_id(
    build_id: str, *, pattern: re.Pattern[str] = _ALLOWED_ID_RE, provider: str
) -> str:
    if not pattern.match(build_id):
        raise _invalid_provider_url(provider, f"유효하지 않은 {provider} 빌드 ID입니다")
    return build_id


def _resolve_pobbin_path(path: str) -> tuple[str, str]:
    """pobb.in 경로를 검증하고 (정규화 ID, raw 다운로드 URL)을 반환한다."""
    segments = [seg for seg in path.split("/") if seg]
    if "//" in path or any(
        seg in (".", "..") or "\\" in seg or "\x00" in seg for seg in segments
    ):
        raise _invalid_provider_url("pobb.in", "유효하지 않은 URL 경로입니다")

    # /u/<username>/<id> 및 /u/<username>/<id>/raw 형식 지원
    if (
        len(segments) in (3, 4)
        and segments[0].lower() == "u"
        and (len(segments) == 3 or segments[3].lower() == "raw")
    ):
        username = segments[1]
        bid = segments[2]
        if (
            not _POBBIN_USER_RE.fullmatch(username)
            or not _POBBIN_USER_BUILD_RE.fullmatch(bid)
            or bid.lower() == "raw"
        ):
            raise _invalid_provider_url(
                "pobb.in", "유효하지 않은 pobb.in 사용자 빌드 주소입니다"
            )
        return f"u/{username}/{bid}", f"https://pobb.in/u/{username}/{bid}/raw"

    # /pob/<id> 및 /pob/<id>/raw 별칭 형식 지원
    if (
        len(segments) in (2, 3)
        and segments[0].lower() == "pob"
        and (len(segments) == 2 or segments[2].lower() == "raw")
    ):
        if segments[1].lower() in _POBBIN_RESERVED_SEGMENTS:
            raise _invalid_provider_url("pobb.in", "유효하지 않은 pobb.in 빌드 ID입니다")
        bid = _validate_build_id(segments[1], pattern=_POBBIN_ID_RE, provider="pobb.in")
        return bid, f"https://pobb.in/{bid}/raw"

    # /<id> 및 /<id>/raw 표준 형식 지원 (비빌드 예약 경로는 선차단)
    if len(segments) in (1, 2) and (len(segments) == 1 or segments[1].lower() == "raw"):
        if segments[0].lower() in _POBBIN_RESERVED_SEGMENTS:
            raise _invalid_provider_url(
                "pobb.in",
                "pobb.in 링크는 https://pobb.in/<ID> 또는 https://pobb.in/u/<사용자>/<ID> 형식이어야 합니다.",
            )
        bid = _validate_build_id(segments[0], pattern=_POBBIN_ID_RE, provider="pobb.in")
        return bid, f"https://pobb.in/{bid}/raw"

    raise _invalid_provider_url(
        "pobb.in",
        "pobb.in 링크는 https://pobb.in/<ID> 또는 https://pobb.in/u/<사용자>/<ID> 형식이어야 합니다.",
    )


def parse_pobbin_id(url: str) -> str:
    """pobb.in URL에서 빌드 ID를 검증·추출한다."""
    host, path = _external_build_address(url)
    if host != "pobb.in":
        raise WebInputError("pobb.in URL을 입력해 주세요", code="unsupported_url_host")
    build_key, _ = _resolve_pobbin_path(path)
    return build_key


def _external_build_address(url: str) -> tuple[str, str]:
    cleaned = url.strip()
    if not cleaned or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise WebInputError(
            "외부 빌드 URL 형식이 올바르지 않습니다", code="unsupported_url_host"
        )
    try:
        parsed = urlsplit(cleaned)
    except ValueError as exc:
        raise WebInputError(
            "외부 빌드 URL 형식이 올바르지 않습니다", code="unsupported_url_host"
        ) from exc
    # PoB 데스크톱 공유 프로토콜(pob://, pob2://)이 허용 호스트를 감싼 경우도 정규화해 수용한다.
    if parsed.scheme not in ("http", "https", "pob", "pob2"):
        raise WebInputError(
            "외부 빌드 URL은 http 또는 https 형식이어야 합니다",
            code="unsupported_url_host",
        )
    if "@" in parsed.netloc or ":" in parsed.netloc:
        raise WebInputError(
            "포트나 인증 정보가 포함된 URL은 허용되지 않습니다",
            code="unsupported_url_host",
        )
    host = parsed.netloc.lower().removeprefix("www.")
    if host not in _EXTERNAL_BUILD_HOSTS:
        raise WebInputError(
            "지원하는 외부 URL은 pobb.in, maxroll.gg(/poe2/pob, /poe/pob), poe.ninja, pob.codes, poe2db.tw, poedb.tw, pastebin.com, rentry.co 입니다.",
            code="unsupported_url_host",
        )
    return host, parsed.path


def external_build_provider(url: str) -> str | None:
    """잘못된 공유 경로도 입력 주소 대신 허용된 제공자 이름만 기록한다."""
    try:
        host, _ = _external_build_address(url)
    except WebInputError:
        return None
    return _provider_name(host)


def resolve_external_build_url(url: str) -> tuple[str, str]:
    """허용된 외부 PoB 공유 URL을 검증하고 (제공자, raw 다운로드 URL)을 반환한다."""
    host, path = _external_build_address(url)
    segments = [seg for seg in path.split("/") if seg]
    if any(seg in (".", "..") or "\\" in seg or "\x00" in seg for seg in segments):
        raise _invalid_provider_url(host, "유효하지 않은 URL 경로입니다")

    if host == "pobb.in":
        _, raw_url = _resolve_pobbin_path(path)
        return "pobb.in", raw_url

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
                "Maxroll 페이지에서 PoB 코드를 복사하거나 'Export Build Planner (.build)' 파일을 내려받아 첨부해 주세요.",
                code="unsupported_guide_url",
                params={"provider": host},
            )
        raise _invalid_provider_url(
            host,
            "Maxroll 링크는 https://maxroll.gg/poe2/pob/... 또는 https://maxroll.gg/poe/pob/... 형식이어야 합니다.",
        )

    if host == "mobalytics.gg":
        raise WebInputError(
            "Mobalytics 가이드 URL은 독자 포맷이라 직접 열 수 없습니다. "
            "가이드 내 pobb.in/PoB 코드를 붙여넣거나 'Download Build File (.build)' 파일을 첨부해 주세요.",
            code="unsupported_guide_url",
            params={"provider": host},
        )

    if host in ("poe.ninja", "poe2.ninja"):
        game_seg = "poe2" if host == "poe2.ninja" else "poe1"
        if segments and segments[0].lower() in ("poe1", "poe2"):
            game_seg = segments.pop(0).lower()
        lower_segments = [seg.lower() for seg in segments]
        if lower_segments[:1] == ["builds"]:
            if len(lower_segments) >= 5 and lower_segments[2] == "character":
                raise _invalid_provider_url(
                    host,
                    "poe.ninja 캐릭터 주소입니다. 해당 페이지에서 PoB 공유 링크 또는 내보내기 코드를 복사해 붙여넣어 주세요.",
                    kind="character",
                )
            raise _invalid_provider_url(
                host,
                "poe.ninja 빌드 목록 주소입니다. 원하는 캐릭터 페이지에서 PoB 공유 링크 또는 내보내기 코드를 복사해 붙여넣어 주세요.",
                kind="list",
            )
        # /poe2/profile/<account>/<league>/character/<name> 및 /poe1/profile/... 캐릭터 프로필 주소 분류
        if lower_segments[:1] == ["profile"] and len(lower_segments) >= 2:
            raise _invalid_provider_url(
                host,
                "poe.ninja 캐릭터 주소입니다. 해당 페이지에서 PoB 공유 링크 또는 내보내기 코드를 복사해 붙여넣어 주세요.",
                kind="character",
            )
        # /pob/ 또는 /pob/raw/ 뒤에는 단일 공유 ID만 허용한다(/pob/raw/overview/code 등 캐릭터 내보내기 경로 차단 유지).
        if lower_segments[:2] == ["pob", "raw"]:
            segments.pop(1)
            lower_segments.pop(1)
        if (
            "//" in path
            or len(segments) != 2
            or lower_segments[0] != "pob"
            or not _ALLOWED_ID_RE.fullmatch(segments[1])
        ):
            raise _invalid_provider_url(
                host,
                "poe.ninja 링크는 .../poe2/pob/<ID> 또는 .../poe1/pob/<ID> 형식이어야 합니다.",
            )
        return "poe.ninja", f"https://poe.ninja/{game_seg}/pob/raw/{segments[1]}"

    if host == "pob.codes":
        if len(segments) >= 2 and segments[0] == "b":
            bid = _validate_build_id(segments[1], provider="pob.codes")
            return "pob.codes", f"https://api.pob.codes/{bid}/raw"
        raise _invalid_provider_url(
            host, "pob.codes 링크는 https://pob.codes/b/<ID> 형식이어야 합니다."
        )

    if host == "poe2db.tw":
        if len(segments) >= 2 and segments[0] == "pob":
            bid = _validate_build_id(segments[1], provider="poe2db.tw")
            return "poe2db.tw", f"https://poe2db.tw/pob/{bid}/raw"
        raise _invalid_provider_url(
            host, "poe2db.tw 링크는 https://poe2db.tw/pob/<ID> 형식이어야 합니다."
        )

    if host == "poedb.tw":
        if len(segments) >= 2 and segments[0] == "pob":
            bid = _validate_build_id(segments[1], provider="poedb.tw")
            return "poedb.tw", f"https://poedb.tw/pob/{bid}/raw"
        raise _invalid_provider_url(
            host, "poedb.tw 링크는 https://poedb.tw/pob/<ID> 형식이어야 합니다."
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
            raise _invalid_provider_url(
                host, "유효한 Pastebin 링크(https://pastebin.com/<ID>)가 아닙니다"
            )
        return "pastebin.com", f"https://pastebin.com/raw/{bid}"

    if host == "rentry.co":
        if len(segments) >= 2 and segments[0] == "paste":
            bid = _validate_build_id(segments[1], provider="rentry.co")
        elif len(segments) == 1:
            bid = _validate_build_id(segments[0], provider="rentry.co")
        else:
            raise _invalid_provider_url(
                host, "유효한 Rentry 링크(https://rentry.co/<ID>)가 아닙니다"
            )
        return "rentry.co", f"https://rentry.co/paste/{bid}/raw"

    raise WebInputError(
        "지원되지 않는 외부 빌드 URL입니다", code="unsupported_url_host"
    )


def _upstream_fetch_failed(
    provider: str,
    message: str,
    *,
    upstream_status: int | None = None,
    timeout: bool = False,
) -> WebInputError:
    params: dict[str, str | int] = {"provider": provider}
    if upstream_status is not None:
        params["upstreamStatus"] = upstream_status
    return WebInputError(
        message,
        code="upstream_fetch_failed",
        status_code=504 if timeout else 502,
        params=params,
    )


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
            if not dec.eof or dec.unused_data:
                raise _upstream_fetch_failed(
                    provider, f"{provider} gzip 응답이 올바르지 않습니다"
                )
            data = out + rest
        except zlib.error as exc:
            raise _upstream_fetch_failed(
                provider, f"{provider} gzip 응답을 해제하지 못했습니다"
            ) from exc
    else:
        raise _upstream_fetch_failed(
            provider, f"{provider} 응답의 압축 형식을 지원하지 않습니다"
        )

    try:
        text = data.decode("utf-8-sig").strip()
    except UnicodeDecodeError as exc:
        raise _upstream_fetch_failed(
            provider, f"{provider} 응답을 UTF-8 빌드 코드로 읽을 수 없습니다"
        ) from exc

    # Maxroll PoB API 등 JSON 문자열 래핑('"eNr..."') 응답을 언래핑한다.
    if text.startswith(('"', "{")):
        try:
            obj = json.loads(text)
        except (ValueError, RecursionError) as exc:
            raise _upstream_fetch_failed(
                provider, f"{provider}의 JSON 응답을 읽을 수 없습니다"
            ) from exc
        if isinstance(obj, str):
            text = obj.strip()
        elif isinstance(obj, dict) and not any(
            k in obj for k in ("passives", "skills", "inventory_slots", "ascendancy")
        ):
            for key in ("pobCode", "code", "xml"):
                val = obj.get(key)
                if isinstance(val, str) and val.strip():
                    text = val.strip()
                    break

    if not text:
        raise _upstream_fetch_failed(
            provider, f"{provider}에서 빈 빌드 코드가 반환되었습니다"
        )
    return text


def _safe_redirect_url(current_url: str, location: str | None) -> str | None:
    """SSRF를 방지하면서 동일 허용 호스트로의 리다이렉트 대상만 안전하게 해석한다."""
    if not isinstance(location, str):
        return None
    loc = location.strip()
    if not loc or any(ch.isspace() or ord(ch) < 32 for ch in loc):
        return None
    try:
        base = urlsplit(current_url)
        target_url = urljoin(current_url, loc)
        target = urlsplit(target_url)
    except ValueError:
        return None
    if target.scheme != base.scheme or "@" in target.netloc:
        return None
    base_netloc = base.netloc.lower()
    target_netloc = target.netloc.lower()
    if ":" in base_netloc:
        if target_netloc != base_netloc:
            return None
    else:
        if ":" in target_netloc:
            return None
        if target_netloc.removeprefix("www.") != base_netloc.removeprefix("www."):
            return None
    raw_segments = [seg for seg in target.path.split("/") if seg]
    if any(
        seg in (".", "..") or "\\" in seg or "\x00" in seg for seg in raw_segments
    ):
        return None
    return target_url


async def fetch_pobbin_code(url: str, *, timeout: float = 12.0) -> str:
    """허용된 외부 PoB 공유 엔드포인트에서 빌드 코드/XML/.build 텍스트를 안전하게 가져온다."""
    provider, raw_url = resolve_external_build_url(url)
    can_retry = timeout > 0

    for attempt in range(_MAX_UPSTREAM_RETRIES + 1):
        raw_bytes = bytearray()
        encoding = "identity"
        retry_needed = False
        try:
            async with httpx.AsyncClient(
                follow_redirects=False,
                timeout=timeout,
                headers={
                    "User-Agent": "pob-ai-web/1.0",
                    "Accept-Encoding": "identity, gzip",
                },
            ) as client:
                current_url = raw_url
                redirects = 0
                while True:
                    async with client.stream("GET", current_url) as response:
                        status = response.status_code
                        if status in _REDIRECT_STATUS_CODES:
                            next_url = _safe_redirect_url(
                                current_url, response.headers.get("location")
                            )
                            if next_url is not None and redirects < _MAX_REDIRECTS:
                                current_url = next_url
                                redirects += 1
                                continue
                            raise _upstream_fetch_failed(
                                provider,
                                f"{provider} 응답 오류(HTTP {status}). "
                                "공개된 빌드 링크인지 확인하세요",
                                upstream_status=status,
                            )
                        if status == 429:
                            raise WebInputError(
                                "외부 빌드 제공처 요청 한도에 도달했습니다. 잠시 후 다시 시도해 주세요",
                                code="upstream_rate_limited",
                                status_code=503,
                                params={"provider": provider, "upstreamStatus": 429},
                            )
                        if 500 <= status <= 599:
                            if can_retry and attempt < _MAX_UPSTREAM_RETRIES:
                                retry_needed = True
                                break
                            raise _upstream_fetch_failed(
                                provider,
                                f"{provider} 응답 오류(HTTP {status}). "
                                "공개된 빌드 링크인지 확인하세요",
                                upstream_status=status,
                            )
                        if status != 200:
                            # 4xx 응답은 재시도하지 않고 즉시 오류를 반환한다.
                            raise _upstream_fetch_failed(
                                provider,
                                f"{provider} 응답 오류(HTTP {status}). "
                                "공개된 빌드 링크인지 확인하세요",
                                upstream_status=status,
                            )
                        encoding = (
                            response.headers.get("content-encoding", "identity")
                            .strip()
                            .lower()
                        )
                        if encoding not in ("", "identity", "gzip"):
                            raise _upstream_fetch_failed(
                                provider,
                                f"{provider} 응답의 압축 형식을 지원하지 않습니다",
                            )
                        async for chunk in response.aiter_raw():
                            if len(chunk) > _MAX_FETCH_BYTES - len(raw_bytes):
                                raise WebInputTooLarge(
                                    f"{provider} 응답이 최대 크기({_MAX_FETCH_BYTES:,}바이트)를 초과했습니다"
                                )
                            raw_bytes.extend(chunk)
                        break
        except httpx.TimeoutException as exc:
            if can_retry and attempt < _MAX_UPSTREAM_RETRIES:
                await asyncio.sleep(_UPSTREAM_RETRY_DELAY)
                continue
            raise _upstream_fetch_failed(
                provider,
                f"{provider}에서 빌드를 가져오는 도중 시간이 초과되었습니다",
                timeout=True,
            ) from exc
        except httpx.HTTPError as exc:
            if can_retry and attempt < _MAX_UPSTREAM_RETRIES:
                await asyncio.sleep(_UPSTREAM_RETRY_DELAY)
                continue
            raise _upstream_fetch_failed(
                provider, f"{provider}에서 빌드를 가져오지 못했습니다"
            ) from exc

        if retry_needed:
            await asyncio.sleep(_UPSTREAM_RETRY_DELAY)
            continue
        return _decode_fetched_payload(bytes(raw_bytes), encoding, provider)

    raise _upstream_fetch_failed(provider, f"{provider}에서 빌드를 가져오지 못했습니다")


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


def _invalid_build_file(message: str) -> WebInputError:
    return WebInputError(message, code="invalid_build_file")


def parse_poe2_build_planner_json(text: str) -> dict[str, Any]:
    """PoE 2 인게임 `.build` JSON을 검증·정규화해 엔진 전달용 딕셔너리를 반환한다."""
    try:
        parsed = json.loads(text.strip())
    except (ValueError, RecursionError) as exc:
        raise _invalid_build_file(
            ".build 파일을 유효한 JSON으로 읽을 수 없습니다"
        ) from exc

    if not isinstance(parsed, dict):
        raise _invalid_build_file(".build 파일의 최상위 구조는 JSON 객체여야 합니다")
    if not any(
        key in parsed for key in ("passives", "skills", "inventory_slots", "ascendancy")
    ):
        raise _invalid_build_file(
            "PoE 2 Build Planner(.build) 필수 항목(passives, skills, inventory_slots 또는 ascendancy)이 없습니다"
        )

    out: dict[str, Any] = {}
    raw_name = parsed.get("name")
    if raw_name is not None:
        if not isinstance(raw_name, str):
            raise _invalid_build_file(".build의 name 필드는 문자열이어야 합니다")
        out["name"] = raw_name.strip()[:120] or "Imported Build"
    else:
        out["name"] = "Imported Build"

    for str_key in ("ascendancy", "author", "description", "link"):
        if str_key in parsed and parsed[str_key] is not None:
            if not isinstance(parsed[str_key], str):
                raise _invalid_build_file(
                    f".build의 {str_key} 필드는 문자열이어야 합니다"
                )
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
            raise _invalid_build_file(f".build의 {key} 필드는 배열이어야 합니다")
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
        raise WebInputTooLarge(
            f"빌드 입력 또는 압축 해제한 XML이 최대 크기({MAX_BUILD_INPUT_BYTES:,}바이트)를 초과했습니다"
        ) from exc
    except ValueError as exc:
        # 엔진 예외에는 원본 XML의 버전 속성 등이 포함될 수 있다.
        source = text.lstrip().removeprefix("\ufeff").lstrip()
        if source.startswith(("<", "{", "[")) or (
            isinstance(exc.__cause__, (UnicodeEncodeError, UnicodeDecodeError))
            and exc.__cause__.encoding == "utf-8"
        ):
            raise _invalid_build_file(
                "빌드 파일을 읽을 수 없습니다. UTF-8 형식의 PoB XML 또는 PoE 2 .build 파일인지 확인해 주세요."
            ) from exc
        raise WebInputError(
            "PoB 공유 코드가 올바르지 않습니다. 코드 전체를 복사해 다시 붙여넣어 주세요.",
            code="invalid_share_code",
        ) from exc

    if game != "auto" and detected != game:
        raise WebInputError(
            "선택한 게임과 입력 빌드의 게임이 일치하지 않습니다",
            code="game_mismatch",
            params={"expected": game, "detected": detected},
        )
    return detected, xml_text
