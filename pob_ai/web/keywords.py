"""PoE2 tooltip definitions, nested references and stat-backed automatic links."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from pob_ai.games import GameId

from .keyword_aliases import apply_keyword_aliases, has_stat_keyword_rows
from .keyword_definitions import KeywordDefinition, add_korean, parse_repoe_keywords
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
from .localization_local import discover_local_inputs

_FORMAT_VERSION = 5
_REPOE = "https://repoe-fork.github.io/poe2"
_BASE = "repoe-keywords"
_KOREAN = "poe2db-ko-keywords"
_STATS = "repoe-stat-translations"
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

    def _refresh(self) -> dict[str, Any]:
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
                for name in _STAT_FILES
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
        if stat_payloads:
            sources.append(_STATS)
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
            fingerprint = discover_local_inputs(game).fingerprint(include_export=False)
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
            try:
                data = self._refresh()
            except (ValueError, OSError) as exc:
                if old is None:
                    raise KeywordsUnavailableError(
                        "PoE2 용어 원본을 읽을 수 없습니다"
                    ) from exc
                failed = [_BASE]
            else:
                failed = data["unavailableSources"]
                # Keep a coherent, more complete dictionary during an upstream outage.
                if old is None or not set(failed) > set(old["unavailableSources"]):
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
