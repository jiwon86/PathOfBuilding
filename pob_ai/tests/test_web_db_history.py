"""도감 버전 이력(스냅샷 보관·비교·PoB 변형 이력)과 상세 SQLite·단일 적재 회귀 테스트."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
import copy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import threading
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.games import GameId
from pob_ai.web import db_history
from pob_ai.web.build_db_bundle import (
    GameSections,
    _evaluate_client_overlay_policy,
    _gem_tooltip_from_snapshot,
    _load_client_gem_diff,
    _write_gzip_artifact,
    build_bundles,
    load_game_sections,
    write_game_bundle,
)
from pob_ai.web.db_diff import (
    SnapshotMismatchError,
    build_patch_payload,
    diff_entity,
    diff_lines,
    diff_snapshots,
    entry_direction,
)
from pob_ai.web.db_history import (
    HistoryArchiveError,
    backfill_snapshot,
    capture_snapshot,
    encode_snapshot,
    load_archive,
    migrate_snapshot_format,
    pob_variant_history,
    project_snapshot,
    read_snapshot,
)
from pob_ai.web.db_store import (
    LOCAL_DB_BUNDLE_DIR,
    DbStore,
    DbUnavailableError,
    EncodedDbBlob,
    InvalidDbIdError,
)
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR as DEFAULT_I18N_BUNDLE_DIR
from pob_ai.web.i18n_bundle import I18nBundle
from pob_ai.web.server import create_app
from pob_ai.web.sessions import has_poe2_checkout

_GAMES: list[GameId] = ["poe1", "poe2"] if has_poe2_checkout() else ["poe1"]
_POB = {"pob_version": "2.69.1", "tree_version": "3_30", "source_revision": "a" * 40}


def _is_current_bundle(directory: Path, game: str) -> bool:
    path = directory / game / "manifest.json"
    if not path.is_file():
        return False
    manifest = json.loads(path.read_bytes())
    return "detailsSqlite" in manifest.get("files", {}) and isinstance(
        manifest.get("exportErrors"), list
    )


@pytest.fixture(scope="module")
def db_bundle_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """현재 형식(details.sqlite·exportErrors)으로 빌드된 로컬 번들을 쓰고, 없으면 한 번 빌드한다."""
    if all(_is_current_bundle(LOCAL_DB_BUNDLE_DIR, game) for game in _GAMES):
        return LOCAL_DB_BUNDLE_DIR
    out = tmp_path_factory.mktemp("db_bundle_v2")
    build_bundles(out, games=_GAMES, include_icons=False)
    return out


def _forbid_engine(game: str) -> Any:
    raise AssertionError(f"정적 도감 조회 중 Lua 엔진이 기동되어서는 안 됩니다: {game}")


def _current_content(sections: GameSections) -> dict[str, Any]:
    return project_snapshot(
        sections.game,
        items=sections.details["items"],
        gems=sections.details["gems"],
        socketables=sections.details["socketables"],
        tree_layout=sections.tree_layout,
    )


def _shift_numbers(line: str, delta: int) -> str:
    return re.sub(r"\d+", lambda m: str(max(1, int(m.group()) + delta)), line)


def _previous_patch(
    content: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, tuple[str, str]]]:
    """현재 스냅샷에서 거꾸로 '지난 패치'를 만든다. 지난 패치→현재가 방향별로 한 건씩 바뀌게 한다."""
    old = copy.deepcopy(content)
    categories = old["categories"]
    life = re.compile(r"^\+(?:\d+|\(\d+-\d+\)) to maximum Life$")
    item_id, position = next(
        (item_id, index)
        for item_id, entity in sorted(categories["items"].items())
        if not item_id.startswith("base--")
        for index, line in enumerate(entity["lines"].get("explicits", []))
        if life.fullmatch(line) and min(int(n) for n in re.findall(r"\d+", line)) > 10
    )
    explicits = categories["items"][item_id]["lines"]["explicits"]
    explicits[position] = _shift_numbers(explicits[position], -10)
    fireball = categories["gems"]["fireball"]["fields"]
    cost = int(str(fireball["levels.20.cost"]).split()[0])
    fireball["levels.20.cost"] = f"{cost - 5} Mana"
    node_id = next(
        node_id
        for node_id, entity in sorted(categories["passives"].items())
        if entity["lines"]
    )
    categories["passives"][node_id]["lines"]["stats"] = ["Test Rework Placeholder"]
    added_id = sorted(categories["socketables"])[0]
    del categories["socketables"][added_id]
    categories["items"]["retired-test-unique"] = {
        "name": "Retired Test Unique",
        "fields": {},
        "lines": {"explicits": ["+10 to maximum Life"]},
    }
    expected = {
        "buff": ("items", item_id),
        "nerf": ("gems", "fireball"),
        "adjusted": ("passives", node_id),
        "added": ("socketables", added_id),
        "removed": ("items", "retired-test-unique"),
    }
    return old, expected


@pytest.fixture(scope="module")
def patched_bundle(
    db_bundle_dir: Path, tmp_path_factory: pytest.TempPathFactory
) -> dict[str, Any]:
    """'지난 패치' 스냅샷과 현재 스냅샷 두 개가 보관된 PoE1 번들(엔진 없이 기존 번들에서 다시 쓴다)."""
    root = tmp_path_factory.mktemp("db_history_patch")
    history_dir = root / "history"
    sections = load_game_sections(db_bundle_dir, "poe1")
    old, expected = _previous_patch(_current_content(sections))
    previous = capture_snapshot(
        history_dir, "poe1", old, captured_at=1_000, label="Previous", **_POB
    )
    manifest = write_game_bundle(
        sections,
        root / "bundle",
        history_dir=history_dir,
        capture_history=True,
        captured_at=2_000,
    )
    current_id = manifest["history"]["currentSnapshotId"]
    assert current_id == "poe1-2.69.1-3_30-r2"
    return {
        "dir": root / "bundle",
        "history_dir": history_dir,
        "from": previous.meta["snapshotId"],
        "to": current_id,
        "expected": expected,
    }


# ---------------------------------------------------------------------------
# 비교 엔진: 극성이 분명할 때만 buff/nerf, 나머지는 adjusted
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after", "direction"),
    [
        ("+50 to maximum Life", "+80 to maximum Life", "buff"),
        ("+(50-60) to maximum Life", "+(40-50) to maximum Life", "nerf"),
        ("+(10-16) to all Attributes", "+20 to all Attributes", "buff"),
        ("-10% to Fire Resistance", "-20% to Fire Resistance", "nerf"),
        ("20% reduced Mana Cost of Skills", "10% reduced Mana Cost of Skills", "nerf"),
        (
            "10% increased Mana Cost of Skills",
            "20% increased Mana Cost of Skills",
            "nerf",
        ),
        ("10% less Damage taken", "15% less Damage taken", "buff"),
        ("10% increased Flask Charges used", "5% increased Flask Charges used", "buff"),
        ("10% increased Attack Speed", "5% increased Attack Speed", "nerf"),
        ("Adds 10 to 20 Fire Damage", "Adds 12 to 18 Fire Damage", "adjusted"),
        ("Adds 10 to 20 Fire Damage", "Adds 12 to 24 Fire Damage", "buff"),
        (
            "Enemies take 10% increased Damage",
            "Enemies take 15% increased Damage",
            "adjusted",
        ),
        (
            "10% of Physical Damage taken as Fire Damage",
            "12% of Physical Damage taken as Fire Damage",
            "adjusted",
        ),
        # 지난 패치 젬 문구에서 확인한 오판들: 저주 수치, 페널티 감소, 자신이 받는 피해,
        # 수치 뒤가 아닌 "less", 간격·분모, 부정문, 전환 비율은 극성이 다르거나 정할 수 없다.
        (
            "Curse inflicts -18% to Chaos Resistance",
            "Curse inflicts -35% to Chaos Resistance",
            "adjusted",
        ),
        (
            "80% reduced Movement Speed Penalty from",
            "100% reduced Movement Speed Penalty from",
            "buff",
        ),
        (
            "Minions from Supported Skills take 30% of their maximum Life as Fire Damage per second",
            "Minions from Supported Skills take 10% of their maximum Life as Fire Damage per second",
            "buff",
        ),
        (
            "Can target Minions with 27 Life or less",
            "Can target Minions with 30 Life or less",
            "buff",
        ),
        (
            "Supported Skills deal 50% less Damage with Hits",
            "Supported Skills deal 30% less Damage with Hits",
            "buff",
        ),
        (
            "Consumes a Power Charge every 2 seconds to",
            "Consumes a Power Charge every 1.5 seconds to",
            "adjusted",
        ),
        (
            "2.55 second duration between gaining Ghost Shrouds",
            "5.1 second duration between gaining Ghost Shrouds",
            "adjusted",
        ),
        ("per 3 of your Strength", "per 1 of your Strength", "adjusted"),
        (
            "First 2 minions summoned have no base spirit reservation",
            "First 3 minions summoned have no base spirit reservation",
            "adjusted",
        ),
        (
            "Converts 60% of Physical Damage to Fire Damage",
            "Converts 80% of Physical Damage to Fire Damage",
            "adjusted",
        ),
    ],
)
def test_modified_line_direction(before: str, after: str, direction: str) -> None:
    [change] = diff_lines("explicits", [before], [after])
    assert change["kind"] == "modified"
    assert (change["before"], change["after"]) == (before, after)
    assert change["direction"] == direction


def test_line_numeric_summary_and_lone_lines() -> None:
    [life] = diff_lines("explicits", ["+50 to maximum Life"], ["+80 to maximum Life"])
    assert (life["numericDelta"], life["numericPct"]) == (30, 60.0)
    [ranged] = diff_lines(
        "implicits",
        ["(9-12)% increased Spell Damage"],
        ["(10-14)% increased Spell Damage"],
    )
    assert (ranged["numericDelta"], ranged["numericPct"]) == (1.5, 14.29)

    kept = ["+30 to maximum Life"]
    assert diff_lines("explicits", kept, [*kept, "+20% to Fire Resistance"]) == [
        {
            "field": "explicits",
            "kind": "added",
            "after": "+20% to Fire Resistance",
            "direction": "buff",
        }
    ]
    assert diff_lines("explicits", [*kept, "+20% to Fire Resistance"], kept) == [
        {
            "field": "explicits",
            "kind": "removed",
            "before": "+20% to Fire Resistance",
            "direction": "nerf",
        }
    ]
    [cost] = diff_lines("explicits", [], ["10% increased Mana Cost of Skills"])
    assert cost["direction"] == "nerf"
    # 숫자 없는 줄이나 같은 필드에서 빠지고 들어온 줄(문구 리워크)은 방향을 판정하지 않는다.
    reworded = diff_lines(
        "explicits",
        ["Cannot be Frozen", "+20 to maximum Life"],
        ["Cannot be Ignited", "+20 to maximum Life"],
    )
    assert [(c["kind"], c["direction"]) for c in reworded] == [
        ("removed", "adjusted"),
        ("added", "adjusted"),
    ]
    # 같은 줄이 순서만 바뀌면 변경이 아니다.
    assert diff_lines("explicits", ["A 1", "B 2"], ["B 2", "A 1"]) == []


def test_entity_direction_requires_one_polarity() -> None:
    before = {
        "name": "X",
        "fields": {"requirements.level": 40, "properties.armour": 100},
        "lines": {},
    }
    stronger = {
        "name": "X",
        "fields": {"requirements.level": 30, "properties.armour": 120},
        "lines": {},
    }
    mixed = {
        "name": "X",
        "fields": {"requirements.level": 50, "properties.armour": 120},
        "lines": {},
    }
    assert entry_direction(diff_entity(before, stronger)) == "buff"
    assert entry_direction(diff_entity(stronger, before)) == "nerf"
    assert entry_direction(diff_entity(before, mixed)) == "adjusted"
    assert entry_direction(diff_entity(before, before)) is None
    gem_old = {
        "name": "G",
        "fields": {"levels.20.cost": "20 Mana", "levels.20.level": 20},
        "lines": {},
    }
    gem_new = {
        "name": "G",
        "fields": {"levels.20.cost": "24 Mana", "levels.20.level": 20},
        "lines": {},
    }
    [change] = diff_entity(gem_old, gem_new)
    assert (change["field"], change["direction"], change["numericDelta"]) == (
        "levels.20.cost",
        "nerf",
        4,
    )


def test_requirement_and_count_fields_have_no_percentage() -> None:
    """요구치·레벨·개수 필드는 차이만 적는다(1 → 60이 +5,900%로 보이면 안 된다). 크기 필드는 백분율을 둔다."""
    before = {
        "requirements.level": 8,
        "requirements.str": 10,
        "levels.20.reqLevel": 1,
        "levels.20.storedUses": 3,
        "slots.helmet.levelReq": 1,
        "defaultLevel": 1,
        "gemSockets": 6,
        "runeSockets": 1,
        "properties.armour": 100,
        "levels.20.cost": "20 Mana",
    }
    after = {
        "requirements.level": 52,
        "requirements.str": 20,
        "levels.20.reqLevel": 60,
        "levels.20.storedUses": 1,
        "slots.helmet.levelReq": 60,
        "defaultLevel": 20,
        "gemSockets": 0,
        "runeSockets": 2,
        "properties.armour": 150,
        "levels.20.cost": "30 Mana",
    }
    changes = diff_entity(
        {"name": "X", "fields": before, "lines": {}},
        {"name": "X", "fields": after, "lines": {}},
    )
    assert {change["field"]: change["numericDelta"] for change in changes} == {
        "requirements.level": 44,
        "requirements.str": 10,
        "levels.20.reqLevel": 59,
        "levels.20.storedUses": -2,
        "slots.helmet.levelReq": 59,
        "defaultLevel": 19,
        "gemSockets": -6,
        "runeSockets": 1,
        "properties.armour": 50,
        "levels.20.cost": 10,
    }
    assert {
        change["field"]: change["numericPct"]
        for change in changes
        if "numericPct" in change
    } == {"properties.armour": 50.0, "levels.20.cost": 50.0}


def test_unit_rewrites_and_zero_values_are_not_changes() -> None:
    """옛 PoB가 적지 않던 0과 미터 단위로 바뀐 표기는 같은 값이므로 변경이 아니다."""
    assert (
        diff_lines(
            "levels.30.primary",
            ["+2 to Melee Strike Range"],
            ["+0.2 metres to Melee Strike Range"],
        )
        == []
    )
    # 단위가 바뀌면서 값도 달라졌다면 변경으로 남는다.
    assert (
        diff_lines(
            "levels.30.primary",
            ["+2 to Melee Strike Range"],
            ["+0.3 metres to Melee Strike Range"],
        )
        != []
    )

    def entity(**fields: Any) -> dict[str, Any]:
        return {"name": "X", "fields": fields, "lines": {}}

    assert diff_entity(entity(**{"requirements.level": 0}), entity()) == []
    assert diff_entity(entity(), entity(**{"levels.20.cost": "0 Mana"})) == []
    [level] = diff_entity(entity(**{"requirements.level": 5}), entity())
    assert (level["field"], level["kind"]) == ("requirements.level", "removed")
    [cost] = diff_entity(
        entity(**{"levels.20.cost": "0 Mana"}),
        entity(**{"levels.20.cost": "4 Mana"}),
    )
    assert cost["direction"] == "nerf"


def test_gem_levels_compare_like_with_like() -> None:
    """젬은 두 버전에 모두 있는 레벨만 비교하고, 한 레벨의 능력치 묶음 사이로 옮겨진 줄은 따라간다."""
    before: dict[str, Any] = {
        "name": "G",
        "fields": {"levels.1.cost": "10 Mana", "levels.20.cost": "20 Mana"},
        "lines": {
            "levels.20.stats.Arrow": [
                "200% increased Critical Damage Bonus",
                "Deals 10 to 20 Fire Damage",
            ],
            "levels.20.stats.Explosion": ["Explosion radius is 2 metres"],
        },
    }
    # 최고 레벨이 20 → 30으로 바뀌면 레벨 20과 30의 값은 같은 레벨끼리의 변경이 아니다.
    longer = {
        "name": "G",
        "fields": {"levels.1.cost": "8 Mana", "levels.30.cost": "30 Mana"},
        "lines": {"levels.30.primary": ["Explosion radius is 3 metres"]},
    }
    [cost] = diff_entity(before, longer)
    assert (cost["field"], cost["direction"]) == ("levels.1.cost", "buff")

    # 묶음 이름이 바뀌거나("Arrow" → "Projectile") 쪼개져 옮겨진 줄은 같은 문구면 변경이 아니고,
    # 수치가 달라졌으면 새 묶음 이름으로 수치 변경 한 건이 된다.
    regrouped: dict[str, Any] = {
        "name": "G",
        "fields": {"levels.1.cost": "10 Mana", "levels.20.cost": "20 Mana"},
        "lines": {
            "levels.20.stats.Projectile": ["200% increased Critical Damage Bonus"],
            "levels.20.stats.Wall": ["Deals 12 to 24 Fire Damage"],
            "levels.20.stats.Explosion": ["Explosion radius is 2.4 metres"],
        },
    }
    changes = diff_entity(before, regrouped)
    assert [(c["field"], c["kind"], c["direction"]) for c in changes] == [
        ("levels.20.stats.Explosion", "modified", "buff"),
        ("levels.20.stats.Wall", "modified", "buff"),
    ]
    assert entry_direction(changes) == "buff"

    # 한 레벨에서 줄이 빠지고 다른 줄이 들어왔다면 묶음이 달라도 문구 리워크다.
    reworked = {
        **regrouped,
        "lines": {
            **before["lines"],
            "levels.20.stats.Arrow": ["Deals 10 to 20 Fire Damage"],
            "levels.20.stats.Bolt": ["Fires 3 Projectiles"],
        },
    }
    assert [
        (c["field"], c["kind"], c["direction"]) for c in diff_entity(before, reworked)
    ] == [
        ("levels.20.stats.Arrow", "removed", "adjusted"),
        ("levels.20.stats.Bolt", "added", "adjusted"),
    ]

    # 레벨 묶음이 아닌 필드(아이템 고유 속성과 추가 속성)는 서로 맞추지 않는다.
    item_old = {"name": "I", "fields": {}, "lines": {"implicits": ["+10 to Strength"]}}
    item_new = {"name": "I", "fields": {}, "lines": {"explicits": ["+10 to Strength"]}}
    assert [c["kind"] for c in diff_entity(item_old, item_new)] == ["added", "removed"]


def test_description_text_does_not_set_direction() -> None:
    """설명 문구는 수치 변경의 방향을 흐리지 않고, 설명만 바뀌면 adjusted다."""
    before: dict[str, Any] = {
        "name": "G",
        "fields": {"description": "Fires a bolt.", "levels.20.cost": "20 Mana"},
        "lines": {},
    }
    cheaper = {
        "name": "G",
        "fields": {
            "description": "Fires a bolt that chains.",
            "levels.20.cost": "16 Mana",
        },
        "lines": {},
    }
    assert entry_direction(diff_entity(before, cheaper)) == "buff"
    reworded = {
        **before,
        "fields": {**before["fields"], "description": "Fires an arc."},
    }
    assert entry_direction(diff_entity(before, reworded)) == "adjusted"


def test_snapshot_diff_on_real_data(db_bundle_dir: Path) -> None:
    """실제 번들의 스냅샷에서 만든 '지난 패치'와 비교하면 방향별로 정확히 한 건씩 나온다."""
    content = _current_content(load_game_sections(db_bundle_dir, "poe1"))
    assert diff_snapshots(content, copy.deepcopy(content))["entries"] == []
    old, expected = _previous_patch(content)
    diff = diff_snapshots(old, content)
    assert diff["counts"] == {
        "buff": 1,
        "nerf": 1,
        "adjusted": 1,
        "added": 1,
        "removed": 1,
    }
    found = {
        entry["direction"]: (entry["category"], entry["id"])
        for entry in diff["entries"]
    }
    assert found == expected

    # 새 스냅샷에만 있는 필드(스냅샷 형식 확장)는 바뀐 것으로 세지 않는다.
    extended = copy.deepcopy(content)
    for entity in extended["categories"]["gems"].values():
        entity["fields"]["newMetric"] = 1
    assert diff_snapshots(content, extended)["entries"] == []

    other_game = {**copy.deepcopy(content), "game": "poe2"}
    with pytest.raises(SnapshotMismatchError):
        diff_snapshots(content, other_game)


def test_patch_payload_labels_every_entry() -> None:
    """비교 항목마다 한국어 이름·아이콘·구분 필드를 붙인다.

    인덱스 행이 있으면 그 행의 값을, 행이 없는 패시브와 사라진 항목은 번들 이름표의 한국어 이름을
    쓴다. 패시브는 스냅샷의 노드 종류(kind)와 전직(ascendancy)을 싣는다.
    """

    def entity(name: str, fields: dict[str, Any], *stats: str) -> dict[str, Any]:
        return {"name": name, "fields": fields, "lines": {"stats": list(stats)}}

    def snapshot(**categories: dict[str, Any]) -> dict[str, Any]:
        return {"schemaVersion": 1, "game": "poe2", "categories": categories}

    before = snapshot(
        items={
            "kaoms-heart": entity("Kaom's Heart", {"requirements.level": 8}),
            "base--ascetic-garb": entity("Ascetic Garb", {"requirements.dex": 10}),
        },
        gems={"fireball": entity("Fireball", {"levels.20.cost": "10 Mana"})},
        passives={
            "101": entity("Heavy Blade", {"type": "Notable"}, "+10 to Strength"),
            "202": entity("Retired Keystone", {"type": "Keystone"}, "Old effect"),
        },
    )
    after = snapshot(
        items={"kaoms-heart": entity("Kaom's Heart", {"requirements.level": 52})},
        gems={"fireball": entity("Fireball", {"levels.20.cost": "12 Mana"})},
        passives={
            "101": entity("Heavy Blade", {"type": "Notable"}, "+20 to Strength"),
            "303": entity(
                "Fresh Ascendancy Node",
                {"type": "Notable", "ascendancy": "Infernalist"},
                "+5 to Strength",
            ),
        },
    )
    rows = {
        ("items", "kaoms-heart"): {
            "id": "kaoms-heart",
            "name": "Kaom's Heart",
            "nameKo": "유니크 한글명",
            "iconUrl": "/icons/kaom.png",
            "kind": "unique",
            "itemType": "Body Armour",
            "reqLevel": 52,
        },
        ("gems", "fireball"): {
            "id": "fireball",
            "name": "Fireball",
            "nameKo": "젬 한글명",
            "iconUrl": "/icons/fireball.png",
            "support": False,
            "color": "int",
            "tier": 1,
            "reqLevel": 1,
        },
    }
    names_ko = {
        "items": {"Ascetic Garb": "사라진 베이스 한글명"},
        "passives": {
            "Heavy Blade": "패시브 한글명",
            "Retired Keystone": "사라진 키스톤 한글명",
        },
    }
    payload = build_patch_payload(
        "poe2",
        from_meta={"snapshotId": "a", "label": "A"},
        to_meta={"snapshotId": "b", "label": "B"},
        diff=diff_snapshots(before, after),
        index_rows=rows,
        names_ko=names_ko,
    )
    labels = {
        (entry["category"], entry["id"]): {
            key: value
            for key, value in entry.items()
            if key not in ("category", "id", "changes")
        }
        for entry in payload["entries"]
    }
    assert labels == {
        ("items", "kaoms-heart"): {
            "name": "Kaom's Heart",
            "nameKo": "유니크 한글명",
            "iconUrl": "/icons/kaom.png",
            "kind": "unique",
            "itemType": "Body Armour",
            "direction": "nerf",
        },
        ("items", "base--ascetic-garb"): {
            "name": "Ascetic Garb",
            "nameKo": "사라진 베이스 한글명",
            "iconUrl": None,
            "direction": "removed",
        },
        ("gems", "fireball"): {
            "name": "Fireball",
            "nameKo": "젬 한글명",
            "iconUrl": "/icons/fireball.png",
            "support": False,
            "color": "int",
            "tier": 1,
            "direction": "nerf",
        },
        ("passives", "101"): {
            "name": "Heavy Blade",
            "nameKo": "패시브 한글명",
            "iconUrl": None,
            "kind": "Notable",
            "direction": "buff",
        },
        ("passives", "202"): {
            "name": "Retired Keystone",
            "nameKo": "사라진 키스톤 한글명",
            "iconUrl": None,
            "kind": "Keystone",
            "direction": "removed",
        },
        ("passives", "303"): {
            "name": "Fresh Ascendancy Node",
            "nameKo": None,
            "iconUrl": None,
            "kind": "Notable",
            "ascendancy": "Infernalist",
            "direction": "added",
        },
    }


# ---------------------------------------------------------------------------
# 보관소: 캡처 멱등성, 개정 ID, 무결성
# ---------------------------------------------------------------------------


def test_capture_is_idempotent_and_revisions_changed_content(
    db_bundle_dir: Path, tmp_path: Path
) -> None:
    content = _current_content(load_game_sections(db_bundle_dir, "poe1"))
    history_dir = tmp_path / "history"
    first = capture_snapshot(history_dir, "poe1", content, captured_at=100, **_POB)
    assert first.created
    assert first.meta["snapshotId"] == "poe1-2.69.1-3_30"
    assert first.meta["label"] == "PoE1 3.30 · PoB 2.69.1"
    assert first.meta["counts"]["passives"] > 1000
    archive_bytes = (history_dir / "poe1" / "manifest.json").read_bytes()

    # 버전 메타데이터만 다르고 내용이 같으면 아무것도 쓰지 않는다.
    again = capture_snapshot(
        history_dir,
        "poe1",
        copy.deepcopy(content),
        pob_version="2.70.0",
        tree_version="3_31",
        source_revision="b" * 40,
        captured_at=200,
    )
    assert not again.created
    assert again.meta == first.meta
    assert (history_dir / "poe1" / "manifest.json").read_bytes() == archive_bytes
    assert sorted(p.name for p in (history_dir / "poe1").glob("*.json.gz")) == [
        first.meta["file"]
    ]

    changed, _ = _previous_patch(content)
    second = capture_snapshot(history_dir, "poe1", changed, captured_at=300, **_POB)
    assert second.created
    assert second.meta["snapshotId"] == "poe1-2.69.1-3_30-r2"
    assert second.meta["label"].endswith("(r2)")
    assert [m["snapshotId"] for m in load_archive(history_dir, "poe1")] == [
        "poe1-2.69.1-3_30",
        "poe1-2.69.1-3_30-r2",
    ]
    assert read_snapshot(history_dir / "poe1", second.meta, "poe1") == changed

    with pytest.raises(HistoryArchiveError, match="이릅니다"):
        capture_snapshot(history_dir, "poe1", content, captured_at=250, **_POB)
    with pytest.raises(HistoryArchiveError, match="sourceRevision"):
        capture_snapshot(
            history_dir,
            "poe1",
            content,
            pob_version="2.69.1",
            tree_version="3_30",
            source_revision=None,
        )

    # 보관된 파일이 바뀌면 조용히 읽지 않고 실패한다.
    path = history_dir / "poe1" / second.meta["file"]
    raw = bytearray(gzip.decompress(path.read_bytes()))
    raw[50] ^= 1
    path.write_bytes(gzip.compress(bytes(raw)))
    with pytest.raises(HistoryArchiveError, match="무결성"):
        read_snapshot(history_dir / "poe1", second.meta, "poe1")


def test_backfill_inserts_past_snapshots_in_time_order(
    db_bundle_dir: Path, tmp_path: Path
) -> None:
    """지난 릴리즈 태그 스냅샷은 capturedAt 자리에 끼우고, 같은 내용이나 같은 커밋은 다시 쓰지 않는다."""
    content = _current_content(load_game_sections(db_bundle_dir, "poe1"))
    history_dir = tmp_path / "history"
    current = capture_snapshot(history_dir, "poe1", content, captured_at=500, **_POB)
    past, _ = _previous_patch(content)
    oldest = {
        "pob_version": "2.60.0",
        "tree_version": "3_28",
        "source_revision": "c" * 40,
    }
    first = backfill_snapshot(history_dir, "poe1", past, captured_at=100, **oldest)
    assert first.created
    assert first.meta["snapshotId"] == "poe1-2.60.0-3_28"
    assert first.meta["label"] == "PoE1 3.28 · PoB 2.60.0"
    assert read_snapshot(history_dir / "poe1", first.meta, "poe1") == past

    middle_content = copy.deepcopy(past)
    middle_content["categories"]["items"].pop(
        min(middle_content["categories"]["items"])
    )
    middle = {
        "pob_version": "2.65.0",
        "tree_version": "3_29",
        "source_revision": "d" * 40,
    }
    second = backfill_snapshot(
        history_dir, "poe1", middle_content, captured_at=300, **middle
    )
    assert [m["snapshotId"] for m in load_archive(history_dir, "poe1")] == [
        "poe1-2.60.0-3_28",
        "poe1-2.65.0-3_29",
        current.meta["snapshotId"],
    ]
    assert second.meta["capturedAt"] == 300

    # 보관소 어디에든 같은 내용이 있거나 같은 커밋을 다시 넣으면 아무것도 쓰지 않는다.
    archive_bytes = (history_dir / "poe1" / "manifest.json").read_bytes()
    again = backfill_snapshot(
        history_dir, "poe1", copy.deepcopy(past), captured_at=100, **oldest
    )
    assert (again.created, again.meta) == (False, first.meta)
    newer_copy = backfill_snapshot(
        history_dir,
        "poe1",
        copy.deepcopy(content),
        captured_at=50,
        pob_version="2.50.0",
        tree_version="3_27",
        source_revision="e" * 40,
    )
    assert (newer_copy.created, newer_copy.meta) == (False, current.meta)
    assert (history_dir / "poe1" / "manifest.json").read_bytes() == archive_bytes

    # 같은 커밋이 다른 내용이면(스냅샷 형식이 바뀐 것) 하나를 고르지 않고 실패한다.
    unseen = copy.deepcopy(past)
    unseen["categories"]["items"].pop(max(unseen["categories"]["items"]))
    with pytest.raises(HistoryArchiveError, match="다른 내용"):
        backfill_snapshot(history_dir, "poe1", unseen, captured_at=100, **oldest)
    with pytest.raises(HistoryArchiveError, match="capturedAt"):
        backfill_snapshot(
            history_dir,
            "poe1",
            unseen,
            captured_at=True,
            pob_version="2.61.0",
            tree_version="3_28",
            source_revision="f" * 40,
        )


def _gem_detail(name: str, quality: str, alt_quality: str | None) -> dict[str, Any]:
    tooltip: dict[str, Any] = {"name": name, "qualityStats": [{"text": quality}]}
    if alt_quality is not None:
        tooltip["altQualityStats"] = [{"text": alt_quality, "altQuality": True}]
    return {
        "id": name.lower(),
        "name": name,
        "defaultLevel": 20,
        "levelTable": [{"level": 20, "reqLevel": 90, "cost": "10 Mana"}],
        "tooltip": tooltip,
    }


def test_format_migration_adds_only_new_format_paths_in_place(tmp_path: Path) -> None:
    """altQuality가 없던 형식으로 보관된 스냅샷은 같은 커밋 재추출본으로 제자리에서 바뀐다.

    ID·라벨·캡처 시각·순서는 그대로고, 형식 추가 경로 밖의 값이나 버전이 다르면 아무것도 쓰지 않는다.
    """
    current = project_snapshot(
        "poe2",
        items={},
        gems={
            "spark": _gem_detail(
                "Spark", "Fires +4 Projectiles", "+20% to Critical Damage Bonus"
            ),
            "fireball": _gem_detail("Fireball", "+10% to Ignite Magnitude", None),
        },
        socketables={},
        tree_layout={"nodes": []},
    )
    gems = current["categories"]["gems"]
    assert gems["spark"]["lines"]["altQuality"] == ["+20% to Critical Damage Bonus"]
    # 형식이 넓어지기 전에 보관된 모습: 같은 내용에서 altQuality 줄만 없다.
    old = copy.deepcopy(current)
    del old["categories"]["gems"]["spark"]["lines"]["altQuality"]

    history_dir = tmp_path / "history"
    game_dir = history_dir / "poe2"
    version = {
        "pob_version": "0.24.0",
        "tree_version": "0_5",
        "source_revision": "b" * 40,
    }
    older = copy.deepcopy(old)
    older["categories"]["gems"]["fireball"]["fields"]["levels.20.cost"] = "12 Mana"
    capture_snapshot(
        history_dir,
        "poe2",
        older,
        captured_at=100,
        pob_version="0.15.0",
        tree_version="0_4",
        source_revision="a" * 40,
    )
    target = capture_snapshot(
        history_dir, "poe2", old, captured_at=200, label="PoE2 0.5", **version
    ).meta
    newer = copy.deepcopy(current)
    newer["categories"]["gems"]["spark"]["fields"]["levels.20.cost"] = "8 Mana"
    capture_snapshot(
        history_dir,
        "poe2",
        newer,
        captured_at=300,
        pob_version="0.24.0",
        tree_version="1_0",
        source_revision="c" * 40,
    )
    ids = [meta["snapshotId"] for meta in load_archive(history_dir, "poe2")]
    assert ids == ["poe2-0.15.0-0_4", "poe2-0.24.0-0_5", "poe2-0.24.0-1_0"]

    def files() -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted(game_dir.iterdir())}

    def migrate(content: dict[str, Any], **overrides: str) -> Any:
        return migrate_snapshot_format(
            history_dir,
            "poe2",
            overrides.pop("snapshot_id", target["snapshotId"]),
            content,
            **{**version, **overrides},
        )

    before = files()
    changed = copy.deepcopy(current)
    changed["categories"]["gems"]["fireball"]["lines"]["quality"] = [
        "+12% to Ignite Magnitude"
    ]
    with pytest.raises(
        HistoryArchiveError, match="경로 밖.*gems/fireball lines.quality"
    ):
        migrate(changed)
    extra_path = copy.deepcopy(current)
    extra_path["categories"]["gems"]["spark"]["lines"]["levels.20.stats.Base"] = [
        "Deals 1 to 2 Lightning Damage"
    ]
    with pytest.raises(HistoryArchiveError, match="gems/spark lines.levels.20.stats"):
        migrate(extra_path)
    extra_gem = copy.deepcopy(current)
    extra_gem["categories"]["gems"]["arc"] = copy.deepcopy(gems["spark"])
    with pytest.raises(HistoryArchiveError, match="gems/arc 추가"):
        migrate(extra_gem)
    with pytest.raises(HistoryArchiveError, match="sourceRevision"):
        migrate(current, source_revision="d" * 40)
    with pytest.raises(HistoryArchiveError, match="treeVersion"):
        migrate(current, tree_version="1_0")
    with pytest.raises(HistoryArchiveError, match="없습니다"):
        migrate(current, snapshot_id="poe2-9.9.9-9_9")
    assert files() == before

    result = migrate(current)
    raw = encode_snapshot(current)
    assert result.migrated
    assert result.added == {"gems.lines.altQuality": 1}
    assert result.meta == {
        **target,
        "sha256": sha256(raw).hexdigest(),
        "bytes": len(raw),
    }
    metas = load_archive(history_dir, "poe2")
    assert [meta["snapshotId"] for meta in metas] == ids
    assert metas[1] == result.meta
    assert read_snapshot(game_dir, result.meta, "poe2") == current
    after = files()
    assert {name for name in after if after[name] != before[name]} == {
        target["file"],
        "manifest.json",
    }

    # 같은 내용으로 다시 하면 아무것도 쓰지 않는다.
    again = migrate(copy.deepcopy(current))
    assert (again.migrated, again.meta, again.added) == (False, result.meta, {})
    # 이미 새 형식인 스냅샷에서 추가 퀄리티 값이 다르면 형식 이전이 아니라 내용 변경이다.
    altered = copy.deepcopy(current)
    altered["categories"]["gems"]["spark"]["lines"]["altQuality"] = [
        "+30% to Critical Damage Bonus"
    ]
    with pytest.raises(
        HistoryArchiveError, match="이미 새 형식.*gems/spark lines.altQuality"
    ):
        migrate(altered)
    assert files() == after


def test_capture_cli_reads_a_built_bundle(
    db_bundle_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    history_dir = tmp_path / "history"
    args = [
        "capture",
        "--bundle-dir",
        str(db_bundle_dir),
        "--history-dir",
        str(history_dir),
        "--games",
        "poe1",
    ]
    assert db_history.main(args) == 0
    assert "[poe1] captured poe1-" in capsys.readouterr().out
    assert db_history.main(args) == 0
    assert "[poe1] unchanged poe1-" in capsys.readouterr().out
    [meta] = load_archive(history_dir, "poe1")
    manifest = json.loads((db_bundle_dir / "poe1" / "manifest.json").read_bytes())
    assert meta["sha256"] == manifest["history"]["currentSha256"]
    assert meta["sourceRevision"] == manifest["sourceRevision"]


# ---------------------------------------------------------------------------
# PoB 레거시 변형 이력
# ---------------------------------------------------------------------------


def test_pob_variant_history_follows_patch_order(db_bundle_dir: Path) -> None:
    store = DbStore(db_bundle_dir)
    index = json.loads(store.get_index_blob("poe1").raw)
    rows = {row["id"]: row for row in index["items"]}
    assert rows["abberaths-horn"]["hasLegacyHistory"] is True
    horn = json.loads(store.get_detail_blob("poe1", "items", "abberaths-horn").raw)  # type: ignore[union-attr]
    legacy = [entry for entry in horn["history"] if entry["source"] == "pob_variant"]
    # 최신 변경이 먼저 온다. 가장 오래된 두 변경은 지난 패치의 기록이라 바뀌지 않는다.
    assert [
        (e["fromLabel"], e["toLabel"], e["fromVersion"], e["toVersion"])
        for e in legacy[-2:]
    ] == [
        ("Pre 3.21.0", "Pre 3.29.0", "2.3.0", "3.21.0"),
        ("Pre 2.3.0", "Pre 3.21.0", "", "2.3.0"),
    ]
    oldest = legacy[-1]
    assert oldest["direction"] == "buff"
    assert oldest["capturedAt"] is None
    assert oldest["changes"] == [
        {
            "field": "implicits",
            "kind": "modified",
            "before": "(9-12)% increased Spell Damage",
            "after": "(10-14)% increased Spell Damage",
            "direction": "buff",
            "numericDelta": 1.5,
            "numericPct": 14.29,
        }
    ]
    # 3.21.0의 고유 옵션 교체는 문구 리워크라 방향을 정하지 않는다.
    assert legacy[-2]["direction"] == "adjusted"

    # 연대순이 아닌 변형(선택지·복합 라벨)은 이력으로 보여주지 않는다.
    for item_id, reason in (
        ("rathpith-globe", "compound_label"),
        ("auls-uprising", "no_current"),
    ):
        detail = json.loads(store.get_detail_blob("poe1", "items", item_id).raw)  # type: ignore[union-attr]
        assert pob_variant_history(detail).skipped == reason
        assert "hasLegacyHistory" not in rows[item_id]
        assert all(
            entry["source"] != "pob_variant" for entry in detail.get("history", [])
        )

    manifest = json.loads((db_bundle_dir / "poe1" / "manifest.json").read_bytes())
    assert manifest["history"]["legacy"]["items"] == sum(
        1 for row in index["items"] if row.get("hasLegacyHistory")
    )
    if has_poe2_checkout():
        poe2_rows = {
            row["id"]: row
            for row in json.loads(store.get_index_blob("poe2").raw)["items"]
        }
        assert poe2_rows["ab-aeterno"]["hasLegacyHistory"] is True


# ---------------------------------------------------------------------------
# 번들·API: 인덱스 확장, /history, /diff, 워커 0
# ---------------------------------------------------------------------------


def test_bundle_history_summary_follows_the_archive(db_bundle_dir: Path) -> None:
    """최근 변경 표시는 보관소 마지막 두 스냅샷의 비교이고, 스냅샷이 하나뿐이면 없다.

    지난 패치를 소급 백필한 게임은 상세 이력에 패치 구간마다 한 건씩 최신순으로 쌓인다.
    """
    store = DbStore(db_bundle_dir)
    for game in _GAMES:
        metas = store.snapshot_metas(game)
        ids = [meta["snapshotId"] for meta in metas]
        index = json.loads(store.get_index_blob(game).raw)
        history = json.loads(store.get_history_blob(game).raw)
        assert index["historyMeta"]["snapshotCount"] == len(ids)
        assert index["historyMeta"]["latestSnapshotId"] == ids[-1]
        assert [m["snapshotId"] for m in history["snapshots"]] == ids
        if len(ids) == 1:
            assert index["historyMeta"]["latestDiffCounts"] is None
            assert history["latestDiff"] is None
            assert not any(
                "latestChange" in row
                for category in ("items", "gems", "socketables")
                for row in index[category]
            )
        else:
            latest = history["latestDiff"]
            assert (latest["fromSnapshotId"], latest["toSnapshotId"]) == (
                ids[-2],
                ids[-1],
            )
            assert index["historyMeta"]["latestDiffCounts"] == latest["counts"]
            spark = json.loads(store.get_detail_blob(game, "gems", "spark").raw)  # type: ignore[union-attr]
            spans = [
                (ids.index(entry["fromSnapshotId"]), ids.index(entry["toSnapshotId"]))
                for entry in spark["history"]
                if entry["source"] == "snapshot"
            ]
            assert len(spans) >= 2
            assert all(end == start + 1 for start, end in spans)
            assert spans == sorted(spans, reverse=True)
        # 목록 행 요약: 유니크는 고유 옵션 2줄까지, 방어구는 방어 유형, 젬은 설명 한 줄.
        unique = next(
            row
            for row in index["items"]
            if row["kind"] == "unique" and row.get("summaryLines")
        )
        assert 1 <= len(unique["summaryLines"]) <= 2
        assert {row.get("defenceType") for row in index["items"]} >= {
            "ar",
            "ev",
            "es",
            "ar_ev",
            None,
        }
        # 수호는 다른 방어 속성이 없을 때만 유형이다: 방어도+수호 방패는 방어도로 걸러진다.
        defence = {row["id"]: row.get("defenceType") for row in index["items"]}
        assert defence["svalinn"] == "ar"
        pure_ward = (
            "cadigans-crown" if game == "poe1" else "base--runefathers-grasping-mail"
        )
        assert defence[pure_ward] == "ward"
        fireball_row = next(row for row in index["gems"] if row["id"] == "fireball")
        fireball = json.loads(store.get_detail_blob(game, "gems", "fireball").raw)  # type: ignore[union-attr]
        assert (
            fireball_row["summaryLine"]
            == fireball["tooltip"]["description"].split("\n")[0]
        )


def _version_bundle(root: Path, *versions: str) -> list[str]:
    """스냅샷마다 젬을 하나씩 추가해 비교 구간에 따라 건수가 달라지는 번들을 만든다."""
    sections = GameSections(
        game="poe1",
        pob_version=_POB["pob_version"],
        tree_version=_POB["tree_version"],
        source_revision=_POB["source_revision"],
        tree_stamp=[],
        source_tag="pob",
        overlays=[],
        export_errors=[],
        index={"items": [], "gems": [], "socketables": []},
        details={"items": {}, "gems": {}, "socketables": {}},
        tree_layout={"nodes": []},
    )
    archive = root / "archive"
    for i, version in enumerate(versions, start=1):
        sections.tree_version = version
        name = f"gem{i}"
        sections.index["gems"].append({"id": name, "name": name})
        sections.details["gems"][name] = _gem_detail(name, "+10% to Damage", None)
        capture_snapshot(
            archive,
            "poe1",
            _current_content(sections),
            captured_at=i,
            pob_version=sections.pob_version,
            tree_version=version,
            source_revision=sections.source_revision,
        )
    manifest = write_game_bundle(sections, root, history_dir=archive)
    return [meta["snapshotId"] for meta in manifest["history"]["snapshots"]]


def _remove_history_summaries(root: Path) -> bytes:
    """요약을 싣기 전 형식으로 이력과 매니페스트의 무결성 정보를 함께 바꾼다."""
    path = root / "poe1" / "history.json.gz"
    manifest_path = path.with_name("manifest.json")
    manifest = json.loads(manifest_path.read_bytes())
    history = json.loads(gzip.decompress(path.read_bytes()))
    history.pop("snapshotChangeSummaries", None)
    history.pop("defaultComparison", None)
    manifest["files"]["history"] = _write_gzip_artifact(path, history)
    manifest_path.write_bytes(json.dumps(manifest).encode())
    return path.read_bytes()


@pytest.mark.parametrize("versions", [(), ("3_30",)])
def test_history_without_a_comparison_pair(
    tmp_path: Path, versions: tuple[str, ...]
) -> None:
    _version_bundle(tmp_path, *versions)
    history = json.loads(DbStore(tmp_path).get_history_blob("poe1").raw)
    assert history["snapshotChangeSummaries"] == {}
    assert history["defaultComparison"] is None


def test_single_game_version_compares_each_revision(tmp_path: Path) -> None:
    first, middle, latest = _version_bundle(tmp_path, "3_30", "3.30", "3_30")
    history = json.loads(DbStore(tmp_path).get_history_blob("poe1").raw)
    summaries = history["snapshotChangeSummaries"]
    assert {key: value["fromSnapshotId"] for key, value in summaries.items()} == {
        middle: first,
        latest: middle,
    }
    assert history["defaultComparison"] == {
        "fromSnapshotId": middle,
        "toSnapshotId": latest,
    }


def test_history_compares_latest_snapshots_per_game_version(tmp_path: Path) -> None:
    # 3.29가 먼저 등장해도 버전별 마지막 스냅샷의 캡처 시각으로 비교 순서를 정한다.
    _, first, middle, previous, latest = _version_bundle(
        tmp_path, "3.29", "3_28", "3_29", "3.30", "3_30"
    )
    store = _CountingStore(tmp_path)
    blob = store.get_history_blob("poe1")
    assert blob.gzipped == (tmp_path / "poe1" / "history.json.gz").read_bytes()
    assert store.reads == {"history.json.gz": 1}
    history = json.loads(blob.raw)
    assert history["latestDiff"]["fromSnapshotId"] == previous
    assert history["defaultComparison"] == {
        "fromSnapshotId": middle,
        "toSnapshotId": latest,
    }
    summaries = history["snapshotChangeSummaries"]
    assert set(summaries) == {middle, latest}
    assert summaries[middle]["fromSnapshotId"] == first
    assert summaries[latest] == {
        "fromSnapshotId": middle,
        "fromGameVersion": "3.29",
        "toGameVersion": "3.30",
        "total": 2,
        "byCategory": {"items": 0, "gems": 2, "passives": 0, "socketables": 0},
        "byDirection": {"buff": 0, "nerf": 0, "adjusted": 0, "added": 2, "removed": 0},
    }

    _remove_history_summaries(tmp_path)
    legacy = _CountingStore(tmp_path)
    blobs = _together(4, lambda _: legacy.get_history_blob("poe1"))
    restored = legacy.get_history_blob("poe1")
    assert all(result == restored for result in blobs)
    assert json.loads(restored.raw) == history
    assert gzip.decompress(restored.gzipped) == restored.raw
    assert restored.etag == sha256(restored.raw).hexdigest()[:24]
    assert legacy.reads["history.json.gz"] == 1
    for snapshot_id in (first, middle, latest):
        assert legacy.reads[f"{snapshot_id}.json.gz"] == 1


def test_legacy_history_keeps_original_payload_only_if_snapshot_missing(
    tmp_path: Path,
) -> None:
    first, _, _ = _version_bundle(tmp_path, "3_28", "3_29", "3_30")
    original = _remove_history_summaries(tmp_path)
    snapshot = tmp_path / "poe1" / "history" / f"{first}.json.gz"
    snapshot.unlink()
    assert DbStore(tmp_path).get_history_blob("poe1").gzipped == original
    snapshot.write_bytes(gzip.compress(b"{}"))
    with pytest.raises(DbUnavailableError, match="무결성"):
        DbStore(tmp_path).get_history_blob("poe1")


def test_history_and_diff_endpoints_use_zero_workers(
    patched_bundle: dict[str, Any], tmp_path: Path
) -> None:
    app = create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=patched_bundle["dir"],
        public_mode=True,
    )
    expected = patched_bundle["expected"]
    from_id, to_id = patched_bundle["from"], patched_bundle["to"]
    with TestClient(app) as client:
        res = client.get("/api/db/poe1/history")
        assert res.status_code == 200
        assert res.headers.get("etag")
        assert "public, max-age=300" in res.headers["cache-control"]
        history = res.json()
        assert [m["snapshotId"] for m in history["snapshots"]] == [from_id, to_id]
        assert history["currentSnapshotId"] == to_id
        latest = history["latestDiff"]
        assert (latest["fromSnapshotId"], latest["toSnapshotId"]) == (from_id, to_id)
        assert (latest["fromLabel"], latest["toLabel"]) == (
            "Previous",
            "PoE1 3.30 · PoB 2.69.1 (r2)",
        )
        assert latest["counts"] == {
            "buff": 1,
            "nerf": 1,
            "adjusted": 1,
            "added": 1,
            "removed": 1,
        }
        assert history["defaultComparison"] == {
            "fromSnapshotId": from_id,
            "toSnapshotId": to_id,
        }
        assert history["snapshotChangeSummaries"] == {
            to_id: {
                "fromSnapshotId": from_id,
                "fromGameVersion": "3.30",
                "toGameVersion": "3.30",
                "total": 5,
                "byCategory": {"items": 2, "gems": 1, "passives": 1, "socketables": 1},
                "byDirection": latest["counts"],
            }
        }
        by_direction = {e["direction"]: e for e in latest["entries"]}
        assert {
            d: (e["category"], e["id"]) for d, e in by_direction.items()
        } == expected

        index = client.get("/api/db/poe1/index").json()
        fireball_row = next(row for row in index["gems"] if row["id"] == "fireball")
        assert by_direction["nerf"]["name"] == "Fireball"
        assert by_direction["nerf"]["nameKo"] == fireball_row["nameKo"]
        assert by_direction["nerf"]["iconUrl"] == fireball_row["iconUrl"]
        assert by_direction["removed"]["nameKo"] is None
        assert index["historyMeta"] == {
            "snapshotCount": 2,
            "latestSnapshotId": to_id,
            "latestLabel": "PoE1 3.30 · PoB 2.69.1 (r2)",
            "latestCapturedAt": 2_000,
            "latestDiffCounts": latest["counts"],
            "currentSnapshotId": to_id,
        }
        rows = {
            (c, r["id"]): r for c in ("items", "gems", "socketables") for r in index[c]
        }
        assert rows[expected["buff"]]["latestChange"] == "buff"
        assert rows[expected["nerf"]]["latestChange"] == "nerf"
        assert rows[expected["added"]]["latestChange"] == "added"
        assert sum(1 for r in rows.values() if r.get("latestChange")) == 3

        # 인덱스 행이 있는 항목은 행의 구분 필드를 그대로 싣는다(동명 항목 구분).
        for entry in latest["entries"]:
            row = rows.get((entry["category"], entry["id"]))
            if row is not None:
                for key in ("kind", "itemType", "support", "color", "tier"):
                    assert entry.get(key) == row.get(key), (entry["id"], key)
        assert (by_direction["buff"]["kind"], by_direction["nerf"]["support"]) == (
            "unique",
            False,
        )
        # 행이 없는 패시브는 공식 한국어 사전의 노드 이름과 스냅샷의 노드 종류를 싣는다.
        passive = by_direction["adjusted"]
        dictionary = json.loads(I18nBundle(DEFAULT_I18N_BUNDLE_DIR).body("poe1", "ko"))
        assert passive["nameKo"] == dictionary["nodeNames"][passive["name"]]
        snapshot = read_snapshot(
            patched_bundle["history_dir"] / "poe1",
            load_archive(patched_bundle["history_dir"], "poe1")[-1],
            "poe1",
        )
        node = snapshot["categories"]["passives"][passive["id"]]
        assert passive["kind"] == node["fields"]["type"]
        assert passive["iconUrl"] is None

        # 상세 이력: 스냅샷 변경이 먼저, 그 뒤에 PoB 변형 이력.
        item_category, item_id = expected["buff"]
        detail = client.get(f"/api/db/poe1/{item_category}/{item_id}").json()
        first = detail["history"][0]
        assert first["source"] == "snapshot"
        assert (
            first["fromSnapshotId"],
            first["toSnapshotId"],
            first["capturedAt"],
        ) == (from_id, to_id, 2_000)
        assert first["direction"] == "buff"
        [change] = first["changes"]
        assert change["kind"] == "modified" and change["numericDelta"] == 10
        sources = [entry["source"] for entry in detail["history"]]
        assert sources == sorted(sources, key=lambda source: source != "snapshot")
        gem = client.get("/api/db/poe1/gems/fireball").json()
        assert gem["history"][0]["changes"][0]["field"] == "levels.20.cost"

        diff = client.get("/api/db/poe1/diff", params={"from": from_id, "to": to_id})
        assert diff.status_code == 200
        assert "public, max-age=300" in diff.headers["cache-control"]
        assert diff.json() == latest
        assert (
            client.get(
                "/api/db/poe1/diff",
                params={"from": from_id, "to": to_id},
                headers={"If-None-Match": diff.headers["etag"]},
            ).status_code
            == 304
        )
        reverse = client.get(
            "/api/db/poe1/diff", params={"from": to_id, "to": from_id}
        ).json()
        flipped = {e["direction"]: (e["category"], e["id"]) for e in reverse["entries"]}
        assert flipped == {
            "nerf": expected["buff"],
            "buff": expected["nerf"],
            "adjusted": expected["adjusted"],
            "removed": expected["added"],
            "added": expected["removed"],
        }

        assert (
            client.get("/api/db/poe1/diff", params={"from": from_id}).status_code == 400
        )
        assert (
            client.get(
                "/api/db/poe1/diff", params={"from": "BAD", "to": to_id}
            ).status_code
            == 400
        )
        assert (
            client.get(
                "/api/db/poe1/diff", params={"from": to_id, "to": to_id}
            ).status_code
            == 400
        )
        assert (
            client.get(
                "/api/db/poe1/diff", params={"from": "poe1-9.9.9-9_99", "to": to_id}
            ).status_code
            == 404
        )
        assert client.get("/api/db/poe3/history").status_code == 400


def test_missing_bundle_history_is_unavailable(tmp_path: Path) -> None:
    app = create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=tmp_path / "no_bundle",
        public_mode=True,
    )
    with TestClient(app) as client:
        assert client.get("/api/db/poe1/history").status_code == 503
        assert (
            client.get("/api/db/poe1/diff", params={"from": "a", "to": "b"}).status_code
            == 503
        )


def test_diff_requires_the_bundled_names_table(
    patched_bundle: dict[str, Any], tmp_path: Path
) -> None:
    """한국어 이름표(diffNamesKo)가 없는 옛 번들은 패시브·사라진 항목의 이름을 비운 채 응답하지 않는다."""
    bundle = tmp_path / "bundle"
    shutil.copytree(patched_bundle["dir"] / "poe1", bundle / "poe1")
    manifest_path = bundle / "poe1" / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    del manifest["files"]["diffNamesKo"]
    manifest_path.write_bytes(json.dumps(manifest).encode("utf-8"))
    from_id, to_id = patched_bundle["from"], patched_bundle["to"]
    with pytest.raises(DbUnavailableError, match="다시 빌드"):
        DbStore(bundle).get_diff_blob("poe1", from_id, to_id)

    app = create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=bundle,
        public_mode=True,
    )
    with TestClient(app) as client:
        assert client.get("/api/db/poe1/history").status_code == 200
        assert (
            client.get(
                "/api/db/poe1/diff", params={"from": from_id, "to": to_id}
            ).status_code
            == 503
        )


# ---------------------------------------------------------------------------
# 상세 SQLite와 동시 콜드 적재
# ---------------------------------------------------------------------------


def _copy_game(source: Path, target: Path, game: str = "poe1") -> Path:
    shutil.copytree(source / game, target / game)
    return target


def _without_sqlite(source: Path, target: Path) -> Path:
    """details.sqlite 도입 전 번들처럼 매니페스트와 파일에서 SQLite를 뺀다."""
    _copy_game(source, target)
    manifest_path = target / "poe1" / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    del manifest["files"]["detailsSqlite"]
    manifest_path.write_bytes(json.dumps(manifest).encode("utf-8"))
    (target / "poe1" / "details.sqlite").unlink()
    return target


def test_details_sqlite_serves_single_ids(db_bundle_dir: Path, tmp_path: Path) -> None:
    legacy = DbStore(_without_sqlite(db_bundle_dir, tmp_path / "legacy"))
    reference = legacy.get_detail_blob("poe1", "items", "abberaths-horn")
    assert reference is not None

    # SQLite 경로는 카테고리 JSON 전체를 읽지 않는다: 파일이 없어도 한 건을 돌려준다.
    bundle = _copy_game(db_bundle_dir, tmp_path / "sqlite")
    (bundle / "poe1" / "items.json.gz").unlink()
    store = DbStore(bundle)
    blob = store.get_detail_blob("poe1", "items", "abberaths-horn")
    assert blob is not None
    assert (blob.raw, blob.etag) == (reference.raw, reference.etag)
    assert blob.etag == sha256(blob.raw).hexdigest()[:24]
    assert gzip.decompress(blob.gzipped) == blob.raw
    assert store.get_detail_blob("poe1", "items", "does-not-exist") is None
    with pytest.raises(InvalidDbIdError):
        store.get_detail_blob("poe1", "items", "../etc/passwd")

    # 손상된 SQLite는 JSON으로 넘어가지 않고 실패를 알린다.
    broken = _copy_game(db_bundle_dir, tmp_path / "broken")
    path = broken / "poe1" / "details.sqlite"
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    path.write_bytes(bytes(data))
    with pytest.raises(DbUnavailableError, match="무결성"):
        DbStore(broken).get_detail_blob("poe1", "items", "abberaths-horn")


class _CountingStore(DbStore):
    """실제 읽기를 그대로 하면서 파일을 몇 번 읽었는지 센다."""

    def __init__(self, bundle_dir: Path) -> None:
        super().__init__(bundle_dir)
        self.reads: Counter[str] = Counter()
        self._reads_lock = threading.Lock()

    def _count(self, name: str) -> None:
        with self._reads_lock:
            self.reads[name] += 1

    def _read_gzip_file(
        self, game: Any, file_key: str, filename: str
    ) -> tuple[bytes, bytes]:
        self._count(filename)
        return super()._read_gzip_file(game, file_key, filename)

    def _open_details_db(self, game: Any, meta: Any) -> Any:
        self._count("details.sqlite")
        return super()._open_details_db(game, meta)

    def _read_snapshot(self, game: Any, meta: dict[str, Any]) -> dict[str, Any]:
        self._count(str(meta["file"]))
        return super()._read_snapshot(game, meta)


def _together(
    count: int, call: Callable[[int], EncodedDbBlob | None]
) -> list[EncodedDbBlob | None]:
    barrier = threading.Barrier(count)
    results: list[EncodedDbBlob | None] = [None] * count
    errors: list[BaseException] = []

    def run(position: int) -> None:
        barrier.wait()
        try:
            results[position] = call(position)
        except BaseException as exc:  # noqa: BLE001 - 스레드 실패를 본 스레드에서 다시 확인한다
            errors.append(exc)

    threads = [
        threading.Thread(target=run, args=(position,)) for position in range(count)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=300)
    assert not errors, errors
    return results


def test_cold_loads_are_single_flight(
    db_bundle_dir: Path, patched_bundle: dict[str, Any], tmp_path: Path
) -> None:
    gem_ids = [
        row["id"]
        for row in json.loads(DbStore(db_bundle_dir).get_index_blob("poe1").raw)["gems"]
    ][:8]

    legacy = _CountingStore(_without_sqlite(db_bundle_dir, tmp_path / "legacy"))
    blobs = _together(
        8, lambda position: legacy.get_detail_blob("poe1", "gems", gem_ids[position])
    )
    assert all(blobs)
    assert legacy.reads["gems.json.gz"] == 1

    current = _CountingStore(db_bundle_dir)
    blobs = _together(
        8, lambda position: current.get_detail_blob("poe1", "gems", gem_ids[position])
    )
    assert all(blobs)
    assert current.reads["details.sqlite"] == 1
    assert current.reads["gems.json.gz"] == 0

    diffing = _CountingStore(patched_bundle["dir"])
    from_id, to_id = patched_bundle["from"], patched_bundle["to"]
    blobs = _together(8, lambda _: diffing.get_diff_blob("poe1", from_id, to_id))
    assert len({blob.etag for blob in blobs if blob is not None}) == 1
    assert diffing.reads[f"{from_id}.json.gz"] == 1
    assert diffing.reads[f"{to_id}.json.gz"] == 1


# ---------------------------------------------------------------------------
# Lua 추출: 건너뛴 항목을 버리지 않고 보고한다
# ---------------------------------------------------------------------------


def test_db_exports_report_skipped_entries(engine: Engine, db_bundle_dir: Path) -> None:
    exported = engine.call("db.export_socketables")
    assert exported["socketables"]
    assert exported["errors"] == []
    for game in _GAMES:
        manifest = json.loads((db_bundle_dir / game / "manifest.json").read_bytes())
        assert isinstance(manifest["exportErrors"], list)
        for error in manifest["exportErrors"]:
            assert set(error) == {"category", "kind", "name", "message"}


def test_gem_snapshot_preserves_quality_and_gemling_alt_quality() -> None:
    """젬 스냅샷 투영·복원 시 일반 퀄리티와 젬링 리저네어 추가 퀄리티가 모두 보존된다."""
    detail: dict[str, Any] = {
        "id": "spark",
        "name": "Spark",
        "defaultLevel": 20,
        "levelTable": [{"level": 20, "reqLevel": 90}],
        "tooltip": {
            "name": "Spark",
            "description": "Launches sparks",
            "qualityStats": [{"text": "Fires +4 Projectiles"}],
            "altQualityStats": [
                {"text": "+20% to Critical Damage Bonus", "altQuality": True}
            ],
        },
        "levelTooltips": {
            "20": {
                "name": "Spark",
                "statSets": [
                    {
                        "label": "Base",
                        "stats": [{"text": "Deals 10 to 200 Lightning Damage"}],
                    }
                ],
                "qualityStats": [{"text": "Fires +4 Projectiles"}],
                "altQualityStats": [
                    {"text": "+20% to Critical Damage Bonus", "altQuality": True}
                ],
            }
        },
    }
    projected = db_history.project_gem(detail)
    assert projected["lines"]["quality"] == ["Fires +4 Projectiles"]
    assert projected["lines"]["altQuality"] == ["+20% to Critical Damage Bonus"]

    _, levels, restored = _gem_tooltip_from_snapshot(detail["tooltip"], projected)
    assert levels == [20]
    tt = restored["20"]
    assert tt["qualityStats"] == [{"text": "Fires +4 Projectiles"}]
    assert tt["altQualityStats"] == [
        {"text": "+20% to Critical Damage Bonus", "altQuality": True}
    ]


def test_client_overlay_policy_auto_retires_when_pob_catches_up(tmp_path: Path) -> None:
    """공식 PoB가 overlayPolicy.retiresAtPobVersion에 도달하면 클라이언트 오버레이가 자동 승격(비활성화)된다."""
    policy = {
        "basePobRevision": "5" * 40,
        "basePobVersion": "0.24.0",
        "targetGameVersion": "1.0.0",
        "retiresAtPobVersion": "0.25.0",
    }
    active, reason, drift = _evaluate_client_overlay_policy(
        policy, current_pob_version="0.24.0", current_source_revision="5" * 40
    )
    assert active is True and reason is None and drift is None

    active_drift, reason_drift, drift_msg = _evaluate_client_overlay_policy(
        policy, current_pob_version="0.24.0", current_source_revision="6" * 40
    )
    assert active_drift is True and reason_drift is None and drift_msg is not None

    retired, retire_reason, _ = _evaluate_client_overlay_policy(
        policy, current_pob_version="0.25.0", current_source_revision="7" * 40
    )
    assert retired is False and retire_reason is not None

    with pytest.raises(ValueError, match="overlayPolicy"):
        _evaluate_client_overlay_policy(
            "invalid", current_pob_version="0.24.0", current_source_revision=None
        )

    poe2_hist = tmp_path / "poe2"
    poe2_hist.mkdir(parents=True)
    payload = {
        "schemaVersion": 1,
        "game": "poe2",
        "fromVersion": "0.5",
        "toVersion": "1.0.0",
        "fromLabel": "PoE2 0.5",
        "toLabel": "PoE2 1.0.0 (클라이언트 실측)",
        "fromSnapshotId": "poe2-0.24.0-0_5",
        "toSnapshotId": "client-1.0.0",
        "overlayPolicy": policy,
        "entries": [
            {
                "id": "spark",
                "name": "Spark",
                "direction": "buff",
                "changes": [
                    {
                        "field": "levels.20.cost",
                        "before": "50 Mana",
                        "after": "40 Mana",
                        "direction": "buff",
                    }
                ],
            }
        ],
    }
    (poe2_hist / "client_gems_1_0.json.gz").write_bytes(
        gzip.compress(json.dumps(payload).encode("utf-8"))
    )

    rows_active = {"gems": {"spark": {"id": "spark", "name": "Spark"}}}
    details_active: dict[str, dict[str, Any]] = {"gems": {"spark": {"id": "spark"}}}
    diff_active, retired_active = _load_client_gem_diff(
        tmp_path,
        "poe2",
        rows_active,
        details_active,
        current_pob_version="0.24.0",
        current_source_revision="5" * 40,
    )
    assert diff_active is not None and not retired_active
    assert details_active["gems"]["spark"]["history"][0]["source"] == "client_ggpk"

    rows_retired = {"gems": {"spark": {"id": "spark", "name": "Spark"}}}
    details_retired: dict[str, dict[str, Any]] = {"gems": {"spark": {"id": "spark"}}}
    diff_retired, retired_list = _load_client_gem_diff(
        tmp_path,
        "poe2",
        rows_retired,
        details_retired,
        current_pob_version="0.25.0",
        current_source_revision="7" * 40,
    )
    assert diff_retired is None
    assert len(retired_list) == 1
    assert retired_list[0]["file"] == "client_gems_1_0.json.gz"
    assert "history" not in details_retired["gems"]["spark"]


def test_client_gem_diff_follows_the_patch_diff_contract(tmp_path: Path) -> None:
    """클라이언트 젬 비교 항목도 스냅샷 비교와 같은 구분 필드를 싣고, 저장된 파일에 남은
    횟수·요구치 백분율은 내지 않는다(차이는 그대로)."""
    stored_uses = {
        "field": "levels.20.storedUses",
        "kind": "modified",
        "before": 3,
        "after": 6,
        "direction": "buff",
        "numericDelta": 3,
        "numericPct": 100.0,
    }
    cost = {
        "field": "levels.20.cost",
        "kind": "modified",
        "before": "50 Mana",
        "after": "40 Mana",
        "direction": "buff",
        "numericDelta": -10,
        "numericPct": -20.0,
    }
    payload = {
        "schemaVersion": 1,
        "game": "poe2",
        "fromVersion": "0.5",
        "toVersion": "1.0.0",
        "fromSnapshotId": "poe2-0.24.0-0_5",
        "toSnapshotId": "client-1.0.0",
        "entries": [
            {
                "id": "gas-grenade",
                "name": "Gas Grenade",
                "direction": "buff",
                "changes": [stored_uses, cost],
            }
        ],
    }
    (tmp_path / "poe2").mkdir()
    (tmp_path / "poe2" / "client_gems_1_0.json.gz").write_bytes(
        gzip.compress(json.dumps(payload).encode("utf-8"))
    )
    row = {
        "id": "gas-grenade",
        "name": "Gas Grenade",
        "nameKo": "젬 한글명",
        "iconUrl": "/icons/gas-grenade.png",
        "support": False,
        "color": "dex",
        "tier": 3,
        "reqLevel": 1,
    }
    details: dict[str, dict[str, Any]] = {
        "gems": {"gas-grenade": {"id": "gas-grenade"}}
    }
    diff, retired = _load_client_gem_diff(
        tmp_path, "poe2", {"gems": {"gas-grenade": row}}, details
    )
    assert diff is not None and retired == []
    count_only = {
        key: value for key, value in stored_uses.items() if key != "numericPct"
    }
    assert diff["entries"] == [
        {
            "category": "gems",
            "id": "gas-grenade",
            "name": "Gas Grenade",
            "nameKo": "젬 한글명",
            "iconUrl": "/icons/gas-grenade.png",
            "support": False,
            "color": "dex",
            "tier": 3,
            "direction": "buff",
            "changes": [count_only, cost],
        }
    ]
    assert details["gems"]["gas-grenade"]["history"][0]["changes"] == [count_only, cost]
