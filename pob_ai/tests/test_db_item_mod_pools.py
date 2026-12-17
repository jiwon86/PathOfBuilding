"""고유 아이템 선택지의 분류, 상세 번들 저장과 주얼 동기화."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from pob_ai.web import db_item_mod_pools
from pob_ai.web.build_db_bundle import (
    GameSections,
    _build_items_section,
    _build_socketables_section,
    load_game_sections,
    write_game_bundle,
)
from pob_ai.web.db_item_mod_pools import pob_mod_pools
from pob_ai.web.db_store import DbCategory, DbStore


def test_patch_history_and_runeforging_alone_are_not_choices() -> None:
    raw = """Base Variant: Regular Base
Base Variant: Runeforged
Variant: Pre.3.19.0
Variant: 0.2.0f
Variant: Current
{base:2}{variant:1}Old
{variant:2,3}New"""
    assert pob_mod_pools({"id": "plain", "item": {"raw": raw}}, {}) == []


def test_mixed_history_preserves_variant_ids_and_only_matching_previews() -> None:
    raw = """Variant: Life (Pre 0.4.0)
Variant: Life
Variant: Spirit
Variant: Pre 0.4.0
Variant: Current
Variant: Everything (QoL Test Variant)
Has Alt Variant: true
Has Alt Variant Two: true
Has Alt Variant Three: true
{variant:1}Old life
{tags:life}{variant:2,28}{range:0.5}Life amount
{variant:2,3}Shared
{variant:4}Old defence
{variant:5}Defence
{variant:6}Test only"""
    detail = {
        "id": "morior-invictus",
        "item": {"raw": raw},
        "variants": [{"index": 2, "label": "Life"}, {"index": 3, "label": "Other"}],
    }
    (group,) = pob_mod_pools(detail, {})
    assert group["slotRange"] == "3"
    old, life, spirit = group["options"]
    assert old["legacy"] and "variantIndex" not in old
    assert life["variantIndex"] == 2 and life["id"] == "v:2"
    assert life["lines"] == ["Life amount", "Shared"]
    assert spirit["lines"] == ["Shared"] and "variantIndex" not in spirit


def test_shared_group_uses_current_version_and_base_with_separate_legacy() -> None:
    raw = """Version: Pre 3.0.0
Version: Current
Base Variant: Runeforged
Base Variant: Regular Base
Variant: Speed
Variant: Armour
{variant:1}Base name
Implicits: 2
{variant:1}{group:1,2}{version:1}Old speed
{group:1,2}{variant:1}{base:2}{version:2}Speed
{variant:1}{base:1}Crafted effect
{version:1}{variant:2}{group:1,2}Old armour"""
    (group,) = pob_mod_pools({"id": "eyes-of-the-greatwolf", "item": {"raw": raw}}, {})
    assert (group["id"], group["slotRange"]) == ("group-1-2", "2")
    speed, armour = group["options"]
    assert speed["lines"] == ["Speed"] and not speed["legacy"]
    assert armour["lines"] == ["Old armour"] and armour["legacy"]


def test_engine_lines_and_effect_labels_take_precedence_over_incomplete_raw() -> None:
    raw = "Variant: Andvarius 1\n{variant:1}First"
    (pool,) = pob_mod_pools(
        {"id": "loreweave", "item": {"raw": raw}},
        {"variantLines": {"Andvarius 1": ["First", "Second"]}},
    )
    assert pool["options"][0]["lines"] == ["First", "Second"]
    raw = """Variant: Level: 2 Cold, 1 Fire, 3 Lightning
{variant:1}+1 to Level of all Fire Skills
{variant:1}+1 to Level of all Cold Skills
{variant:1}+2 to Level of all Lightning Skills"""
    (pool,) = pob_mod_pools({"id": "sunsplinter", "item": {"raw": raw}}, {})
    assert pool["options"][0]["label"] == "Level: 1 Fire, 1 Cold, 2 Lightning"


def test_client_replaces_one_group_and_jewel_survives_rebuild(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "client.json"
    monkeypatch.setattr(db_item_mod_pools, "_CLIENT_DATA", path)
    raw = "Variant: First\nVariant: Old (Pre 3.11)\n{variant:1}First\n{variant:2}Old"
    jewel: dict[str, Any] = {
        "title": "Test Jewel",
        "name": "Test Jewel",
        "item": {"raw": raw, "type": "Jewel"},
        "kind": "jewel",
        "subKind": "unique",
        "specialModPools": [
            {
                "id": "prefix",
                "slotRange": "1",
                "options": [
                    {
                        "id": "crafted",
                        "label": "Mod",
                        "tags": ["one"],
                        "lines": ["Mod", "Extra"],
                    }
                ],
            }
        ],
    }
    items, item_details = _build_items_section(
        "poe1", {"uniques": [jewel]}, items_ko={}, artwork=None, overlay={}
    )
    sockets, socket_details = _build_socketables_section(
        "poe1", {"socketables": [jewel]}, items_ko={}, artwork=None, overlay={}
    )
    sections = GameSections(
        game="poe1",
        pob_version="2.69.1",
        tree_version="3_30",
        tree_stamp=[],
        source_revision=None,
        source_tag="pob",
        overlays=[],
        export_errors=[],
        index={"items": items, "gems": [], "socketables": sockets},
        details={"items": item_details, "gems": {}, "socketables": socket_details},
        tree_layout={"nodes": []},
    )
    write_game_bundle(sections, tmp_path, history_dir=None)
    assert items[0]["modPoolCount"] == sockets[0]["modPoolCount"] == 2
    client = {
        "id": "modifiers",
        "titleEn": "Pool",
        "titleKo": "옵션",
        "titleJa": "モッド",
        "slotRange": "1",
        "source": "client_ggpk",
        "options": [
            {"id": "a", "label": "A", "lines": ["A"], "linesKo": ["가"]},
            {"id": "b", "label": "B", "lines": ["B"]},
        ],
    }
    path.write_text(json.dumps({"poe1": {"test-jewel": [client]}}), encoding="utf-8")
    out = tmp_path / "rebuilt"
    write_game_bundle(load_game_sections(tmp_path, "poe1"), out, history_dir=None)
    store = DbStore(out)
    index = json.loads(store.get_index_blob("poe1").raw)
    entries: list[tuple[DbCategory, str]] = [
        ("items", "test-jewel"),
        ("socketables", "jewel--test-jewel"),
    ]
    for category, key in entries:
        assert index[category][0]["modPoolCount"] == 3
        blob = store.get_detail_blob("poe1", category, key)
        assert blob is not None
        table = json.loads(
            gzip.decompress((out / "poe1" / f"{category}.json.gz").read_bytes())
        )
        assert json.loads(blob.raw) == table[key]
        replaced, prefix = table[key]["modPools"]
        assert replaced == client
        assert prefix["source"] == "pob_special"
        assert prefix["options"][0]["lines"] == ["Mod", "Extra"]

    # 클라이언트에서 보충이 끝나면 원래 변형과 엔진 전용 옵션을 다시 함께 제공한다.
    path.write_text('{"poe1": {}}', encoding="utf-8")
    restored = load_game_sections(out, "poe1")
    write_game_bundle(restored, tmp_path / "restored", history_dir=None)
    assert restored.index["items"][0]["modPoolCount"] == 2
    assert restored.index["socketables"][0]["modPoolCount"] == 2
    assert (
        restored.details["items"]["test-jewel"]["modPools"]
        == item_details["test-jewel"]["modPools"]
    )
