"""Explicit, cached English-to-Korean translations for game tooltips."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from hashlib import sha256
from http.client import HTTPException
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock, Semaphore
import time
from types import MappingProxyType
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, build_opener

_TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
_MAX_TEXTS = 16
_MAX_TEXT_BYTES = 600
_MAX_BATCH_BYTES = 3_600
_MAX_TRANSLATION_BYTES = 1_200
_MAX_RESPONSE_BYTES = 128 * 1024
_MAX_CACHE_ENTRIES = 4_096
_MAX_CACHE_BYTES = 12 * 1024 * 1024
_REQUEST_TIMEOUT = 5.0
_BATCH_TIMEOUT = 20.0
_REQUEST_INTERVAL = 0.2
_PLACEHOLDER = re.compile(r"[+-]?#%?|\{\w+(?::[^{}\r\n]+)?\}|%(?:\d+\$)?[-+0-9.]*[dfs]")
_LINE_BREAK = re.compile(r"\r\n|\r|\n")
_CACHE_KEY = re.compile(r"[0-9a-f]{64}")
_PROVIDER_SLOT = Semaphore(1)
#: How long a batch waits for the batch ahead of it. Tooltips translate a few lines, so the
#: batch ahead usually finishes well inside this and leaves the waiter's lines cached.
_SLOT_WAIT = 4.0
#: Batches that may wait at once. Each waits on a server thread that every other request
#: shares, so the queue is short and a batch beyond it is refused at once.
_WAITING = Semaphore(4)
_next_request_at = 0.0
#: Parsed cache files by path, with the (mtime_ns, size) they were parsed at. Every tooltip
#: hover asks for its lines, and parsing a full cache file took tens of milliseconds.
_parsed_caches: dict[Path, tuple[tuple[int, int], Mapping[str, str]]] = {}
_parsed_caches_lock = Lock()


class TranslationInputError(ValueError):
    """Input exceeds the game-tooltip translation contract."""


class TranslationError(RuntimeError):
    """The translation provider or cache failed."""


class TranslationBusyError(TranslationError):
    """Other batches held the upstream translation service for longer than a batch waits."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def _source_keys(texts: Sequence[str]) -> dict[str, str]:
    if (
        not isinstance(texts, Sequence)
        or isinstance(texts, str)
        or not 1 <= len(texts) <= _MAX_TEXTS
    ):
        raise TranslationInputError(
            f"Provide between 1 and {_MAX_TEXTS} tooltip texts."
        )
    keys = {}
    total_bytes = 0
    for text in texts:
        if not isinstance(text, str) or not text.strip():
            raise TranslationInputError("Each tooltip text must be a nonempty string.")
        try:
            encoded = text.encode("utf-8")
        except UnicodeEncodeError:
            raise TranslationInputError(
                "Each tooltip text must contain valid Unicode."
            ) from None
        if len(encoded) > _MAX_TEXT_BYTES:
            raise TranslationInputError(
                f"Each tooltip text may use up to {_MAX_TEXT_BYTES} UTF-8 bytes."
            )
        total_bytes += len(encoded)
        if total_bytes > _MAX_BATCH_BYTES:
            raise TranslationInputError(
                f"Tooltip texts may use up to {_MAX_BATCH_BYTES} UTF-8 bytes per request."
            )
        keys[text] = sha256(encoded).hexdigest()
    return keys


def _cache_stamp(path: Path) -> tuple[int, int] | None:
    try:
        status = path.stat()
    except FileNotFoundError:
        return None
    except OSError:
        raise TranslationError(
            "The temporary translation cache could not be read."
        ) from None
    return status.st_mtime_ns, status.st_size


def _read_cache(path: Path) -> Mapping[str, str]:
    """The cache file's entries, parsed again only after the file changed."""
    stamp = _cache_stamp(path)
    if stamp is None:
        with _parsed_caches_lock:
            _parsed_caches.pop(path, None)
        return MappingProxyType({})
    with _parsed_caches_lock:
        parsed = _parsed_caches.get(path)
    if parsed is not None and parsed[0] == stamp:
        return parsed[1]
    # Stamped before reading: a write that lands in between leaves a stale stamp, so the next
    # call parses the file again rather than keeping the older entries.
    cache = MappingProxyType(_parse_cache(path))
    with _parsed_caches_lock:
        _parsed_caches[path] = (stamp, cache)
    return cache


def _parse_cache(path: Path) -> dict[str, str]:
    try:
        with path.open("rb") as file:
            raw = file.read(_MAX_CACHE_BYTES + 1)
        if len(raw) > _MAX_CACHE_BYTES:
            raise ValueError("cache exceeds size limit")
        cache = json.loads(raw)
        if (
            not isinstance(cache, dict)
            or len(cache) > _MAX_CACHE_ENTRIES
            or any(
                not _CACHE_KEY.fullmatch(key)
                or not isinstance(value, str)
                or not value.strip()
                or len(value.encode("utf-8")) > _MAX_TRANSLATION_BYTES
                for key, value in cache.items()
            )
        ):
            raise ValueError("invalid cache format")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        raise TranslationError(
            "The temporary translation cache could not be read."
        ) from None
    return cache


def _write_cache(path: Path, cache: Mapping[str, str]) -> None:
    keep = dict(list(cache.items())[-_MAX_CACHE_ENTRIES:])
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            dir=path.parent, suffix=".json", delete=False, mode="w", encoding="utf-8"
        ) as file:
            temporary = Path(file.name)
            json.dump(keep, file, ensure_ascii=False, separators=(",", ":"))
        temporary.replace(path)
    except OSError:
        with _parsed_caches_lock:
            _parsed_caches.pop(path, None)
        raise TranslationError(
            "The temporary translation cache could not be saved."
        ) from None
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
    try:
        status = path.stat()
    except OSError:
        # The file is written; the next read parses it and reports what is wrong with it.
        with _parsed_caches_lock:
            _parsed_caches.pop(path, None)
        return
    with _parsed_caches_lock:
        _parsed_caches[path] = (
            (status.st_mtime_ns, status.st_size),
            MappingProxyType(keep),
        )


@contextmanager
def _provider_slot() -> Iterator[None]:
    """Hold the one provider slot after the batches ahead, or refuse the batch as busy."""
    if not _WAITING.acquire(blocking=False):
        raise TranslationBusyError(
            "The temporary translation service is busy. Try again shortly."
        )
    try:
        acquired = _PROVIDER_SLOT.acquire(timeout=_SLOT_WAIT)
    finally:
        _WAITING.release()
    if not acquired:
        raise TranslationBusyError(
            "The temporary translation service is busy. Try again shortly."
        )
    try:
        yield
    finally:
        _PROVIDER_SLOT.release()


def _translate(text: str, deadline: float) -> str:
    global _next_request_at

    core = text.strip()
    url = (
        _TRANSLATE_URL
        + "?"
        + urlencode({"client": "gtx", "sl": "en", "tl": "ko", "dt": "t", "q": core})
    )
    wait = max(_next_request_at - time.monotonic(), 0.0)
    if time.monotonic() + wait >= deadline:
        raise TranslationError("The temporary translation request timed out.")
    if wait:
        time.sleep(wait)
    _next_request_at = time.monotonic() + _REQUEST_INTERVAL
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TranslationError("The temporary translation request timed out.")

    try:
        with build_opener(_NoRedirect).open(
            url, timeout=min(_REQUEST_TIMEOUT, remaining)
        ) as response:
            raw = response.read(_MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        exc.close()
        raise TranslationError(
            f"The temporary translation service returned HTTP {exc.code}."
        ) from None
    except (OSError, HTTPException):
        raise TranslationError(
            "The temporary translation service could not be reached."
        ) from None

    try:
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise ValueError("provider response exceeds size limit")
        payload = json.loads(raw)
        if (
            not isinstance(payload, list)
            or not payload
            or not isinstance(payload[0], list)
        ):
            raise ValueError("invalid translation segments")
        translated_segments = []
        original_segments = []
        for segment in payload[0]:
            if (
                not isinstance(segment, list)
                or len(segment) < 2
                or not all(isinstance(part, str) for part in segment[:2])
            ):
                raise ValueError("invalid translation segment")
            translated_segments.append(segment[0])
            original_segments.append(segment[1])
        if "".join(original_segments) != core:
            raise ValueError("mismatched provider source text")
        translation = "".join(translated_segments).strip()
        if (
            not translation
            or _LINE_BREAK.findall(translation) != _LINE_BREAK.findall(core)
            or Counter(_PLACEHOLDER.findall(translation))
            != Counter(_PLACEHOLDER.findall(core))
        ):
            raise ValueError("incomplete translation or modified formatting")
        result = (
            text[: len(text) - len(text.lstrip())]
            + translation
            + text[len(text.rstrip()) :]
        )
        if len(result.encode("utf-8")) > _MAX_TRANSLATION_BYTES:
            raise ValueError("translation exceeds size limit")
    except (ValueError, RecursionError):
        raise TranslationError(
            "The temporary translation service returned an incomplete or invalid translation."
        ) from None
    if time.monotonic() >= deadline:
        raise TranslationError("The temporary translation request timed out.")
    return result


def translate_texts(texts: Sequence[str], *, cache_path: Path) -> dict[str, str]:
    """Translate a submitted tooltip batch and publish its disk cache only on success."""
    keys = _source_keys(texts)
    cache = _read_cache(cache_path)
    if all(key in cache for key in keys.values()):
        return {text: cache[key] for text, key in keys.items()}
    with _provider_slot():
        # The batch ahead may have translated these lines while this one waited.
        cache = _read_cache(cache_path)
        deadline = time.monotonic() + _BATCH_TIMEOUT
        missing = {
            key: _translate(text, deadline)
            for text, key in keys.items()
            if key not in cache
        }
        if missing:
            cache = {**cache, **missing}
            _write_cache(cache_path, cache)
        return {text: cache[key] for text, key in keys.items()}
