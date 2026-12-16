"""Korean game dictionaries and their on-disk refresh state."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pob_ai.games import GameId

from ._source_names import ascii_aliases
from .localization_io import (
    DEFAULT_I18N_CACHE,
    fetch_json as _fetch_json,
    is_fresh,
    publish_snapshot,
    read_snapshot,
)
from .localization_local import (
    LocalDictionaryError,
    discover_local_inputs,
    valid_trade_bases,
)
from .localization_sources import LocalizationSourceError, build_online_dictionary

_FORMAT_VERSION = 3
_MAP_FIELDS = ("nodesById", "nodeNames", "classes", "gems", "items", "exactStats")


class LocalizationUnavailableError(RuntimeError):
    """A Korean dictionary could not be refreshed or published."""


def character_names(data: dict[str, Any]) -> dict[str, str]:
    """Combine character labels with bloodlines published as passive nodes."""
    names = {
        name: value
        for name, value in data.get("nodeNames", {}).items()
        if name.endswith(" Bloodline") and isinstance(value, str) and value.strip()
    }
    names.update(
        (name, value)
        for name, value in data.get("classes", {}).items()
        if isinstance(value, str) and value.strip()
    )
    return names


def _add_native_names(data: dict[str, Any]) -> None:
    """Index published PoE2 labels under the spellings used by the engine."""
    if data["game"] != "poe2":
        return
    # Kakao's release preview lists these before the bilingual GGPK export:
    # https://poe2.kakaogames.com/fullrelease#classes
    release_classes = {
        "Duelist": "듀얼리스트",
        "Master at Arms": "마스터 앳 암즈",
        "Knight": "나이트",
        "Shadow": "쉐도우",
        "Assassin": "어쌔신",
        "Infiltrator": "인필트레이터",
    }
    if release_classes.keys() - data["classes"].keys():
        for class_name, korean_name in release_classes.items():
            data["classes"].setdefault(class_name, korean_name)
        if "kakao-poe2-fullrelease-classes" not in data["sources"]:
            data["sources"].append("kakao-poe2-fullrelease-classes")

    # Archived trees used the ascendancy's own name for its start node.
    # Release starts can have distinct names (Invoker now starts at Master of the Elements).
    for class_name, korean_name in data["classes"].items():
        data["nodeNames"].setdefault(class_name, korean_name)

    for field in ("gems", "items"):
        data[field].update(ascii_aliases(data[field]))

    # Some skill names only appear in paired grant lines. Both prefixes
    # must identify a single named skill in the two source languages.
    for en, ko in data["exactStats"].items():
        if not en.startswith("Grants Skill: ") or not isinstance(ko, str):
            continue
        name = re.fullmatch(r"Grants Skill: ([^#{}\r\n]+)", en)
        label = re.fullmatch(r"스킬 부여: ([^#{}\r\n]+)", ko)
        if name and label and re.search("[가-힣]", label[1]):
            data["gems"].setdefault(name[1], label[1])


def _dictionary(
    game: GameId, local: dict[str, Any] | None, online: dict[str, Any] | None
) -> dict[str, Any]:
    local = local or {}
    online = online or {}
    # 최신 로컬 클라이언트 추출 데이터가 구버전 온라인 사전 항목을 우선 덮어쓴다
    templates = {
        row["en"]: row
        for source in (online, local)
        for row in source.get("statTemplates", ())
    }
    data = {
        "game": game,
        "lang": "ko",
        "updatedAt": int(time.time()),
        "sources": list(
            dict.fromkeys([*local.get("sources", ()), *online.get("sources", ())])
        ),
        "unavailableSources": online.get("unavailableSources", [])
        if online
        else ["online"],
        **{
            field: {**online.get(field, {}), **local.get(field, {})}
            for field in _MAP_FIELDS
        },
        "statTemplates": list(templates.values()),
    }
    if game == "poe2" and "tradeBases" in local:
        data["tradeBases"] = local["tradeBases"]
    return data


def _read_localization_snapshot(path: Path, game: GameId) -> dict[str, Any] | None:
    cached = read_snapshot(path, _FORMAT_VERSION)
    if cached is None:
        return None
    data = cached.get("data")
    if (
        not isinstance(data, dict)
        or data.get("game") != game
        or data.get("lang") != "ko"
        or type(data.get("updatedAt")) is not int
        or not data.get("sources")
        or not isinstance(data.get("statTemplates"), list)
        or any(not isinstance(data.get(field), dict) for field in _MAP_FIELDS)
        or (game == "poe2" and not valid_trade_bases(data))
    ):
        return None
    _add_native_names(data)
    return cached


def _published(
    path: Path, game: GameId, fingerprint: list[list[int | str]]
) -> dict[str, Any] | None:
    cached = _read_localization_snapshot(path, game)
    if cached is None or cached["localFingerprint"] != fingerprint:
        return None
    return cached["data"]


def _fresh(
    path: Path, game: GameId, fingerprint: list[list[int | str]]
) -> dict[str, Any] | None:
    data = _published(path, game, fingerprint)
    return data if data is not None and is_fresh(data) else None


class LocalizationCatalog:
    """Refresh one Korean dictionary per game at a time, backed by a persistent cache."""

    def __init__(
        self,
        cache_dir: Path = DEFAULT_I18N_CACHE,
        *,
        fetch_json: Callable[[str], Any] = _fetch_json,
    ) -> None:
        self.cache_dir = cache_dir
        self._fetch_json = fetch_json
        self._locks = {game: threading.Lock() for game in ("poe1", "poe2")}
        self._class_names: dict[
            GameId, tuple[list[list[int | str]], tuple[int, int] | None, dict[str, str]]
        ] = {}

    def get(self, game: GameId, *, refresh: bool = False) -> dict[str, Any]:
        path = self.cache_dir / f"{game}_ko.json"
        with self._locks[game]:
            try:
                local_inputs = discover_local_inputs(game)
                fingerprint = local_inputs.fingerprint()
                if (
                    not refresh
                    and (data := _fresh(path, game, fingerprint)) is not None
                ):
                    return data
                local = local_inputs.dictionary()
            except (LocalDictionaryError, OSError) as exc:
                raise LocalizationUnavailableError(
                    "로컬 한국어 사전을 읽을 수 없습니다"
                ) from exc

            try:
                online = build_online_dictionary(game, self._fetch_json)
            except LocalizationSourceError as exc:
                if local is None:
                    raise LocalizationUnavailableError(
                        "온라인 한국어 사전을 갱신할 수 없습니다"
                    ) from exc
                online = None

            data = _dictionary(game, local, online)
            try:
                publish_snapshot(path, _FORMAT_VERSION, fingerprint, data)
            except OSError as exc:
                raise LocalizationUnavailableError(
                    "한국어 사전 캐시를 저장할 수 없습니다"
                ) from exc
            _add_native_names(data)
            return data

    def read_cached_snapshot(self, game: GameId) -> dict[str, Any]:
        """Read the last published snapshot for an offline export."""
        path = self.cache_dir / f"{game}_ko.json"
        cached = _read_localization_snapshot(path, game)
        if cached is None:
            raise LocalizationUnavailableError(
                f"Missing or incompatible Korean cache: {path}"
            )
        return cached

    def cached_class_names(self, game: GameId) -> dict[str, str]:
        """Read published character labels or a local export without refreshing sources."""
        path = self.cache_dir / f"{game}_ko.json"
        inputs = discover_local_inputs(game)
        fingerprint = inputs.fingerprint()
        try:
            stat = path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            stamp = None
        if (cached := self._class_names.get(game)) is not None and cached[:2] == (
            fingerprint,
            stamp,
        ):
            return dict(cached[2])

        data = _published(path, game, fingerprint) if stamp is not None else None
        if data is None:
            try:
                data = inputs.dictionary()
            except (LocalDictionaryError, OSError, RecursionError) as exc:
                raise LocalizationUnavailableError(
                    "로컬 한국어 캐릭터 이름을 읽을 수 없습니다"
                ) from exc
        names = character_names(data or {})
        self._class_names[game] = (fingerprint, stamp, names)
        return dict(names)

    @property
    def translation_cache(self) -> Path:
        return self.cache_dir / "mt_cache_ko.json"
