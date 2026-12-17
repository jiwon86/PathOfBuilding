"""가이드 서버에 한 번씩만 요청하는 MCP용 HTTP 클라이언트."""

from __future__ import annotations

from http.client import HTTPConnection, HTTPException, HTTPSConnection
from ipaddress import ip_address
import json
import os
import re
from typing import Any
from urllib.parse import urlsplit

from pob_ai.engine import MAX_BUILD_INPUT_BYTES

from .toolbox import ToolError

_GUIDE = r"/api/guides/[A-Za-z0-9_-]{8,40}"
_ROUTES = {
    "GET": rf"/api/me/guides|{_GUIDE}(?:/tree-layout/\d+_\d+(?:_\d+)?)?",
    "POST": rf"/api/guides|{_GUIDE}/(?:capture-stage|validate|publish|unpublish)",
    "PUT": rf"{_GUIDE}/draft",
}
_PUBLIC = r"/api/(?:db/poe[12]/index|games/poe[12]/tree-layout|i18n/poe[12]/(?:ko|ja))"
_MAX_RESPONSE = 32 * 1024 * 1024


class GuideError(ToolError):
    """중간에 실패한 단계와 함께 전달할 수 있는 공개 오류 정보."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "guide_error",
        status: int | None = None,
        **extra: Any,
    ) -> None:
        self.details = {"code": code, "message": message, **extra}
        if status is not None:
            self.details["status"] = status
        super().__init__(f"{code}: {message}")


def normalize_pob_input(value: Any) -> dict[str, str]:
    """문자열 단축형은 MCP에서만 허용하고 서버에는 단일 필드를 보낸다."""
    if isinstance(value, str):
        value = value.strip().lstrip("\ufeff")
        key = "xml" if value.startswith("<") else "url" if "://" in value else "code"
        value = {key: value}
    if not isinstance(value, dict) or len(value) != 1:
        raise GuideError(
            "Specify exactly one of code, xml or url.", code="invalid_input"
        )
    key, text = next(iter(value.items()))
    if (
        key not in ("code", "xml", "url")
        or not isinstance(text, str)
        or not text.strip()
    ):
        raise GuideError(
            "Provide one non-empty PoB code, XML or URL.", code="invalid_input"
        )
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        raise GuideError("Expected UTF-8 PoB input.", code="invalid_input") from None
    if size > MAX_BUILD_INPUT_BYTES:
        raise GuideError("PoB input exceeds the import limit.", code="import_too_large")
    return {key: text.strip()}


def _origin() -> tuple[str, str, int]:
    value = os.environ.get("POB_AGENT_URL", "").strip()
    try:
        parsed = urlsplit(value)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        raise GuideError("Invalid POB_AGENT_URL origin.") from None
    if (
        parsed.scheme not in ("https", "http")
        or not host
        or parsed.path not in ("", "/")
        or any(c in value for c in ("@", "#", "?", "\\", "%"))
        or any(c.isspace() or ord(c) < 32 for c in value)
        or port == 0
    ):
        raise GuideError(
            "Set POB_AGENT_URL to a site origin without credentials or a path."
        )
    if parsed.scheme == "http" and host != "localhost":
        try:
            loopback = ip_address(host).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise GuideError("POB_AGENT_URL requires HTTPS outside loopback.")
    return parsed.scheme, host, port or (443 if parsed.scheme == "https" else 80)


def _request(
    origin: tuple[str, str, int],
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    token: str | None = None,
) -> dict[str, Any]:
    scheme, host, port = origin
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        try:
            data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except ValueError:
            raise GuideError(
                "Invalid guide JSON input.", code="invalid_input"
            ) from None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    # 리다이렉트와 쓰기 재시도 없이 설정된 원점으로 한 번만 전송한다.
    connection = HTTPSConnection if scheme == "https" else HTTPConnection
    try:
        conn = connection(host, port, timeout=60)
        try:
            conn.request(method, path, data, headers)
            with conn.getresponse() as response:
                status = response.status
                if 300 <= status < 400:
                    raise GuideError(
                        "Redirect refused.", code="redirect", status=status
                    )
                raw = response.read(_MAX_RESPONSE + 1)
        finally:
            conn.close()
    except (OSError, HTTPException, ValueError):
        raise GuideError(
            "Guide request failed. Check the draft before retrying a write.",
            code="transport_error",
        ) from None
    if len(raw) > _MAX_RESPONSE:
        raise GuideError(
            "Guide response exceeds the size limit.", code="invalid_response"
        )
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        raise GuideError(
            "Expected a JSON response.", code="invalid_response", status=status
        ) from None
    if not isinstance(payload, dict) or (token and token in json.dumps(payload)):
        raise GuideError(
            "Invalid guide response.", code="invalid_response", status=status
        )
    if not 200 <= status < 300:
        code = payload.get("code")
        if not isinstance(code, str) or not re.fullmatch(r"[a-z0-9_]{1,80}", code):
            code = "http_error"
        # 원문 오류나 요청 본문에 인증 정보·빌드 XML이 포함될 수 있다.
        extra = {
            k: payload[k]
            for k in ("currentDraftRev", "brokenLinks", "retryAfter", "field")
            if k in payload
        }
        raise GuideError(
            f"Guide API returned HTTP {status}.", code=code, status=status, **extra
        )
    return payload


def get_public_json(path: str) -> dict[str, Any]:
    if not re.fullmatch(_PUBLIC, path):
        raise GuideError("Unknown public data endpoint.")
    return _request(_origin(), "GET", path)


class GuideClient:
    """개인 토큰은 작성자 전용 가이드 요청에서만 사용한다."""

    def __init__(self) -> None:
        self._origin = _origin()
        self._token = os.environ.get("POB_AGENT_API_KEY", "").strip()
        if not re.fullmatch(r"pob_pat_[A-Za-z0-9_-]{16,120}", self._token):
            raise GuideError(
                "Set POB_AGENT_API_KEY to a guide access token.", code="invalid_token"
            )

    def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if method not in _ROUTES or not re.fullmatch(_ROUTES[method], path):
            raise GuideError("Unsupported guide operation.")
        return _request(self._origin, method, path, body, token=self._token)
