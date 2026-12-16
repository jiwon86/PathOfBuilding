"""PoE 2 1.0 클라이언트 부여 스킬 팩의 출처와 툴팁 계약."""

from hashlib import sha256
from pathlib import Path

import pytest

from pob_ai.scripts import sync_client_granted_skills as sync
from pob_ai.scripts.ggpk_runtime import json_bytes, read_json


def test_grants_match_release_tree_and_item_sources_without_new_alias_rows() -> None:
    pack = read_json(sync.PACK_PATH)
    proof = pack["provenance"]
    rows = {row["id"]: row for row in pack["gems"]}
    assert len(rows) == len(pack["gems"]) == 14
    assert rows.keys() == proof["gemSources"].keys()
    assert pack["counts"] == {"total": 14, "fromTree": 9, "fromItem": 5}
    assert pack["lookupAliases"] == {
        "requiem": ["Compose Requiem"],
        "skeletal-warrior": ["Skeletal Warrior Minion"],
    }
    assert pack["lookupAliases"].keys() == proof["aliasSources"].keys()
    assert rows.keys().isdisjoint(pack["lookupAliases"])
    assert rows.keys().isdisjoint(
        r["id"] for r in read_json(sync.NEW_GEMS_PATH)["gems"]
    )
    for key, row in rows.items():
        source = proof["gemSources"][key]
        assert row["fromTree"] != row["fromItem"]
        if row["fromTree"]:
            (grant,) = source["grants"]
            assert grant["graphId"] == sync.TREE_GRANTS[row["effectId"]]
            assert grant["skillGemRow"] == source["skillGemRow"]
        else:
            assert source["itemInherentSkills"] or source["modGrantedSkills"]
    assert proof["gemSources"]["his-dark-horizon"]["modGrantedSkills"] == [
        "UniqueKulemakHisDarkHorizon_1"
    ]
    assert (
        sha256(json_bytes(proof["nativeTables"], sort_keys=True)).hexdigest()
        == sync.TABLES_SHA256
    )
    assert (
        sha256(json_bytes(proof["statDescriptionFiles"], sort_keys=True)).hexdigest()
        == sync.CSD_SHA256
    )


def test_localized_granted_tooltips_keep_player_levels_and_djinn_icons() -> None:
    pack = read_json(sync.PACK_PATH)
    rows = {row["id"]: row for row in pack["gems"]}
    command_icons = set()
    for key, row in rows.items():
        assert row["support"] is False
        assert row["availableLevels"] == [1, 5, 10, 15, 20]
        assert [r["level"] for r in row["levelTable"]] == list(range(1, 21))
        assert row["tooltip"] == row["levelTooltips"]["20"]
        for level in row["availableLevels"]:
            tip = row["levelTooltips"][str(level)]
            assert tip["level"] == level
            assert tip["isGem"] is False and tip["gemType"] == "Granted Skill"
            assert tip["tagString"] == row["tagString"]
            for suffix in ("", "Ko", "Ja"):
                assert tip["name" + suffix] == row["name" + suffix]
                assert tip["description" + suffix]
        if row["effectId"].startswith("Command"):
            assert row["fromTree"]
            assert row["iconEffectId"] != row["effectId"]
            assert all(r["castTime"] == 0.4 for r in row["levelTable"])
            assert "{0}" not in row["name"]
            command_icons.add(pack["provenance"]["gemSources"][key]["icon"])
    assert len(command_icons) == 8
    assert all("Djinn" in icon for icon in command_icons)
    navira = rows["naviras-fracturing"]
    assert navira["iconEffectId"] == "ChilledGroundBurstWaterDjinn"
    assert navira["tooltip"]["descriptionKo"].startswith("나비라에게 명령")
    assert navira["tooltip"]["nameJa"] == "ナヴィラの破砕"
    assert navira["levelTable"][0]["cost"] == "3 Mana"
    assert navira["tooltip"]["properties"]["cost"] == "35 Mana"
    horizon = rows["his-dark-horizon"]["tooltip"]
    assert horizon["description"].startswith("DNT-UNUSED ")
    assert horizon["properties"]["cooldown"] == 3
    assert horizon["properties"]["castTime"] == 0.6


def test_generator_cannot_replace_another_history_pack(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        sync.main(["--archive", str(tmp_path), "--out", str(sync.NEW_GEMS_PATH)])
    assert exc.value.code == 2
