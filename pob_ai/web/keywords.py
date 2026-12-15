"""PoE2 tooltip definitions, nested references and stat-backed automatic links."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from stat import S_ISREG
from typing import Any

from pob_ai.games import GameId

from .keyword_aliases import apply_keyword_aliases, has_stat_keyword_rows
from .keyword_definitions import (
    KeywordDefinition,
    add_korean,
    is_valid_keyword_id,
    parse_repoe_keywords,
    strip_dangling_links,
)
from .localization_io import (
    DEFAULT_I18N_CACHE,
    KEYWORD_PAGES,
    PARTIAL_FRESH_SECONDS,
    fetch_json as fetch_source_json,
    fetch_keyword_page,
    is_fresh,
    publish_snapshot,
    read_snapshot,
)
from .localization_local import LocalInputs, discover_local_inputs

_LOG = logging.getLogger(__name__)
_FORMAT_VERSION = 5
_REPOE = "https://repoe-fork.github.io/poe2"
_BASE = "repoe-keywords"
_KOREAN = "poe2db-ko-keywords"
_STATS = "repoe-stat-translations"
_LOCAL_KEYWORDS = "local-extract-keywords"
_LOCAL_STATS = "local-extract-csd"
_MAX_KEYWORDS_BYTES = 16 * 1024 * 1024
_STAT_FILES = (
    "stat_descriptions",
    "passive_skill_stat_descriptions",
    "gem_stat_descriptions",
    "skill_stat_descriptions",
    "active_skill_gem_stat_descriptions",
)


class KeywordsUnavailableError(RuntimeError):
    """A requested keyword snapshot could not be built or published."""


def _string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _valid_data(data: dict[str, Any]) -> bool:
    entries = data.get("keywords")
    ambiguous = data.get("ambiguousAliasesKo")
    return (
        data.get("game") == "poe2"
        and type(data.get("updatedAt")) is int
        and _string_list(data.get("sources"))
        and _BASE in data["sources"]
        and _string_list(data.get("unavailableSources"))
        and isinstance(entries, dict)
        and bool(entries)
        and isinstance(ambiguous, dict)
        and all(
            alias
            and _string_list(ids)
            and len(set(ids)) >= 2
            and set(ids) <= entries.keys()
            for alias, ids in ambiguous.items()
        )
        and all(
            isinstance(row, dict)
            and row.get("id") == key
            and all(
                isinstance(row.get(field), str)
                for field in ("termEn", "termKo", "definitionEn", "definitionKo")
            )
            and row["termEn"]
            and row["definitionEn"]
            and _string_list(row.get("aliasesEn"))
            and _string_list(row.get("aliasesKo"))
            and type(row.get("autoMatch")) is bool
            for key, row in entries.items()
        )
    )


def _stat_regular_file(path: Path) -> os.stat_result | None:
    """정규 파일의 stat 정보를 읽고, 접근할 수 없으면 None을 반환한다."""
    try:
        stat = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        _LOG.warning(
            "로컬 키워드 파일을 확인할 수 없습니다 (%s): %s", path.name, error.strerror
        )
        return None
    return stat if S_ISREG(stat.st_mode) else None


def _local_keywords_path(local_inputs: LocalInputs) -> Path | None:
    """PoE2 클라이언트 옆에 추출된 keywords_ko.json 경로가 있으면 반환한다."""
    candidates: list[Path] = []
    if local_inputs.export is not None:
        candidates.append(local_inputs.export.parent / "keywords_ko.json")
    if local_inputs.archive is not None:
        root = (
            local_inputs.archive.parent.parent
            if local_inputs.archive.name.casefold() == "_.index.bin"
            else local_inputs.archive.parent
        )
        candidates.append(root / "pob-ai-i18n" / "keywords_ko.json")
    for candidate in dict.fromkeys(candidates):
        if _stat_regular_file(candidate) is not None:
            return candidate
    return None


def _keywords_fingerprint(
    local_inputs: LocalInputs, keywords_path: Path | None
) -> list[list[int | str]]:
    """아카이브와 선택적 로컬 키워드 파일 메타데이터를 결합해 캐시 핑거프린트를 만든다."""
    fingerprint = local_inputs.fingerprint(include_export=False)
    if (
        keywords_path is not None
        and (stat := _stat_regular_file(keywords_path)) is not None
    ):
        fingerprint.append(
            [str(keywords_path.absolute()), stat.st_mtime_ns, stat.st_size]
        )
    return fingerprint


def _load_local_keywords(
    local_inputs: LocalInputs, keywords_path: Path | None
) -> tuple[dict[str, KeywordDefinition], list[dict[str, Any]] | None] | None:
    """클라이언트 아카이브보다 최신이며 스키마가 유효한 로컬 키워드 사전을 읽는다."""
    if keywords_path is None:
        return None
    stat = _stat_regular_file(keywords_path)
    if stat is None:
        return None
    if not local_inputs.explicit_export and local_inputs.archive is not None:
        archive_stat = _stat_regular_file(local_inputs.archive)
        if archive_stat is not None and stat.st_mtime_ns < archive_stat.st_mtime_ns:
            _LOG.info(
                "클라이언트 아카이브보다 오래된 로컬 PoE2 키워드 파일을 무시합니다"
            )
            return None
    if stat.st_size > _MAX_KEYWORDS_BYTES:
        _LOG.warning("로컬 PoE2 키워드 파일 크기가 상한(16 MiB)을 초과해 무시합니다")
        return None
    try:
        payload = json.loads(keywords_path.read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        _LOG.warning("로컬 PoE2 키워드 파일을 파싱할 수 없습니다: %s", error)
        return None
    if (
        not isinstance(payload, dict)
        or (payload.get("game"), payload.get("lang")) != ("poe2", "ko")
        or not isinstance(raw_keywords := payload.get("keywords"), dict)
    ):
        _LOG.warning("로컬 PoE2 키워드 파일 스키마가 올바르지 않아 무시합니다")
        return None
    parsed: dict[str, KeywordDefinition] = {}
    for keyword_id, row in raw_keywords.items():
        if (
            not isinstance(keyword_id, str)
            or not is_valid_keyword_id(keyword_id)
            or not isinstance(row, dict)
        ):
            continue
        term_en = row.get("termEn")
        def_en = row.get("definitionEn")
        if not (
            isinstance(term_en, str)
            and term_en.strip()
            and isinstance(def_en, str)
            and def_en.strip()
        ):
            continue
        term_ko = row.get("termKo")
        def_ko = row.get("definitionKo")
        parsed[keyword_id] = {
            "id": keyword_id,
            "termEn": term_en.strip(),
            "termKo": term_ko.strip() if isinstance(term_ko, str) else "",
            "definitionEn": def_en.replace("\r\n", "\n").replace("\r", "\n").strip(),
            "definitionKo": (
                def_ko.replace("\r\n", "\n").replace("\r", "\n").strip()
                if isinstance(def_ko, str)
                else ""
            ),
        }
    stats = payload.get("keywordStats")
    if "keywordStats" in payload and not has_stat_keyword_rows(stats):
        raise KeywordsUnavailableError("추출된 CSD 키워드 링크를 읽을 수 없습니다.")
    return (parsed, stats) if parsed else None


def _merge_local_keywords(
    definitions: dict[str, KeywordDefinition],
    local_keywords: dict[str, KeywordDefinition] | None,
) -> bool:
    """로컬 1.0.0 키워드 용어/설명을 우선 반영하고 신규 키워드를 병합한다."""
    if not local_keywords:
        return False
    merged = False
    for keyword_id, local_row in local_keywords.items():
        existing = definitions.get(keyword_id)
        if existing is None:
            definitions[keyword_id] = dict(local_row)
            merged = True
            continue
        updated_row: KeywordDefinition = {
            **existing,
            "termEn": local_row["termEn"],
            "definitionEn": local_row["definitionEn"],
            "termKo": local_row["termKo"] or existing["termKo"],
            "definitionKo": local_row["definitionKo"] or existing["definitionKo"],
        }
        definitions[keyword_id] = updated_row
        merged = True
    if merged:
        for row in definitions.values():
            row["definitionEn"] = strip_dangling_links(row["definitionEn"], definitions)
            if row["definitionKo"]:
                row["definitionKo"] = strip_dangling_links(
                    row["definitionKo"], definitions
                )
    return merged


class KeywordCatalog:
    def __init__(
        self,
        cache_dir: Path = DEFAULT_I18N_CACHE,
        *,
        fetch_json: Callable[[str], Any] = fetch_source_json,
        fetch_html: Callable[[str], str] = fetch_keyword_page,
    ) -> None:
        self._path = cache_dir / "poe2_keywords.json"
        self._fetch_json = fetch_json
        self._fetch_html = fetch_html
        self._lock = threading.Lock()
        self._retry: tuple[list[list[int | str]], float, dict[str, Any]] | None = None

    def read_cached_snapshot(self) -> dict[str, Any]:
        """Read the last published PoE2 keyword snapshot for an offline export."""
        snapshot = read_snapshot(self._path, _FORMAT_VERSION)
        if snapshot is None or not _valid_data(snapshot["data"]):
            raise KeywordsUnavailableError(
                f"Missing or incompatible PoE2 keyword cache: {self._path}"
            )
        return snapshot

    def _localized(
        self, rows: dict[str, KeywordDefinition]
    ) -> dict[str, KeywordDefinition]:
        en, ko = KEYWORD_PAGES
        return add_korean(rows, self._fetch_html(en), self._fetch_html(ko))

    def _refresh(
        self,
        local_keywords: dict[str, KeywordDefinition] | None = None,
        client_stats: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        definitions = parse_repoe_keywords(
            self._fetch_json(f"{_REPOE}/keywords.min.json")
        )
        sources = [_BASE]
        unavailable: list[str] = []
        stat_payloads = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            localized = pool.submit(self._localized, definitions)
            stat_files = {
                name: pool.submit(
                    self._fetch_json, f"{_REPOE}/stat_translations/{name}.min.json"
                )
                for name in (_STAT_FILES if client_stats is None else ())
            }
            try:
                definitions = localized.result()
            except (ValueError, OSError):
                unavailable.append(_KOREAN)
            else:
                sources.append(_KOREAN)
            for name, future in stat_files.items():
                try:
                    payload = future.result()
                    if has_stat_keyword_rows(payload):
                        stat_payloads.append(payload)
                        continue
                except (ValueError, OSError):
                    pass
                unavailable.append(f"{_STATS}/{name}")
        if client_stats is not None:
            stat_payloads.append(client_stats)
            sources.append(_LOCAL_STATS)
        elif stat_payloads:
            sources.append(_STATS)
        if _merge_local_keywords(definitions, local_keywords):
            sources.append(_LOCAL_KEYWORDS)
        entries = {key: dict(row) for key, row in definitions.items()}
        ambiguous_korean = apply_keyword_aliases(entries, stat_payloads)
        return {
            "game": "poe2",
            "updatedAt": int(time.time()),
            "sources": sources,
            "unavailableSources": unavailable,
            "keywords": entries,
            "ambiguousAliasesKo": ambiguous_korean,
        }

    def get(self, game: GameId, *, refresh: bool = False) -> dict[str, Any]:
        if game == "poe1":
            return {
                "game": game,
                "updatedAt": int(time.time()),
                "sources": [],
                "unavailableSources": [],
                "keywords": {},
            }
        with self._lock:
            local_inputs = discover_local_inputs(game)
            keywords_path = _local_keywords_path(local_inputs)
            fingerprint = _keywords_fingerprint(local_inputs, keywords_path)
            if not refresh and self._retry:
                previous_patch, retry_at, result = self._retry
                if previous_patch == fingerprint and time.monotonic() < retry_at:
                    return result
            snapshot = read_snapshot(self._path, _FORMAT_VERSION)
            old = (
                snapshot["data"] if snapshot and _valid_data(snapshot["data"]) else None
            )
            if (
                not refresh
                and snapshot
                and old
                and snapshot["localFingerprint"] == fingerprint
                and is_fresh(old)
            ):
                return old
            local_keywords, client_stats = _load_local_keywords(
                local_inputs, keywords_path
            ) or (None, None)
            try:
                data = self._refresh(local_keywords, client_stats)
            except (ValueError, OSError) as exc:
                if old is None:
                    raise KeywordsUnavailableError(
                        "PoE2 용어 원본을 읽을 수 없습니다"
                    ) from exc
                failed = [_BASE]
            else:
                failed = data["unavailableSources"]
                # 로컬 1.0.0 공식 키워드가 병합된 경우에는 poe2db가 응답하지 않아도 신버전 사전을 우선 게시한다
                effective_failed = (
                    set(failed) - {_KOREAN}
                    if _LOCAL_KEYWORDS in data["sources"]
                    else set(failed)
                )
                # Keep a coherent, more complete dictionary during an upstream outage.
                if old is None or not effective_failed > set(old["unavailableSources"]):
                    try:
                        publish_snapshot(self._path, _FORMAT_VERSION, fingerprint, data)
                    except OSError as exc:
                        raise KeywordsUnavailableError(
                            "PoE2 용어 캐시를 저장할 수 없습니다"
                        ) from exc
                    self._retry = None
                    return data
            result = {
                **old,
                "unavailableSources": list(
                    dict.fromkeys([*old["unavailableSources"], *failed])
                ),
                "stale": True,
            }
            self._retry = (
                fingerprint,
                time.monotonic() + PARTIAL_FRESH_SECONDS,
                result,
            )
            return result
