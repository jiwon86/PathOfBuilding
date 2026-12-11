"""유니크 아이템 서사(Flavour Text) 조회 번들 로더."""

from __future__ import annotations

from functools import lru_cache
import gzip
import json
from pathlib import Path
from typing import Any

from pob_ai.games import GameId


DEFAULT_FLAVOUR_BUNDLE = (
    Path(__file__).resolve().parent / "data" / "unique_flavour.json.gz"
)


@lru_cache(maxsize=1)
def _load_bundle() -> dict[str, dict[str, dict[str, list[str]]]]:
    """패키지에 내장된 유니크 서사 번들을 1회 로드해 메모리에 보관한다."""
    if not DEFAULT_FLAVOUR_BUNDLE.is_file():
        return {"poe1": {}, "poe2": {}}
    raw = gzip.decompress(DEFAULT_FLAVOUR_BUNDLE.read_bytes()).decode("utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        return {"poe1": {}, "poe2": {}}
    return {
        "poe1": data.get("poe1") if isinstance(data.get("poe1"), dict) else {},
        "poe2": data.get("poe2") if isinstance(data.get("poe2"), dict) else {},
    }


def lookup_unique_flavour(
    game: GameId, item: dict[str, Any]
) -> tuple[list[str], list[str] | None] | None:
    """유니크/유물 아이템에 대응하는 (영문 서사 줄 목록, 공식 한국어 서사 줄 목록)을 반환한다."""
    rarity = str(item.get("rarity") or "").strip().lower()
    title = str(item.get("title") or "").strip()
    name = str(item.get("name") or "").strip()
    base = str(item.get("baseName") or item.get("base") or "").strip()
    is_unique = rarity in ("unique", "relic") or (not rarity and bool(title) and bool(base))
    if not is_unique:
        return None
    table = _load_bundle().get(game, {})
    if not table:
        return None
    entry = table.get(title) or table.get(name)
    if entry is None:
        return None
    en = entry.get("en")
    if not en:
        return None
    ko = entry.get("ko")
    return list(en), (list(ko) if ko else None)
