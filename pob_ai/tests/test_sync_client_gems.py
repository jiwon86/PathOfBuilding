"""Regression tests for comparisons between the PoE2 client and a PoB gem export."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from pob_ai.scripts.ggpk_runtime import read_json
from pob_ai.scripts import sync_client_gems as gems


_BASELINE = {
    "game": "poe2",
    "treeVersion": "0_5",
    "pobVersion": "0.24.0",
    "sourceRevision": "a" * 40,
}


def test_alt_quality_uses_pob_export_units_and_requires_the_same_stat_set_scope() -> (
    None
):
    source = """skills["ColdPlayer"] = {
\taltQualityStats = {
\t\t{ "chance_to_not_consume_infusion_%", 2, { 0 } },
\t\t{ "second", 0.5, { 1 } },
\t},
}
"""
    quality = gems.parse_pob_alt_quality(source)
    client = _client_gem("Cold", "Cold", {1: {}})
    effect = client["effects"][0]
    effect["qualityStats"] = [
        {
            "altStats": [
                {"statId": "chance_to_not_consume_infusion_%", "valuePermille": 1000},
                {"statId": "second", "valuePermille": 250},
            ],
            "altApplyToStatSets": [0],
        }
    ]
    result = gems.compare_gems(
        {"game": "poe2", "schemaVersion": 1, "gems": [client]},
        {"cold": _baseline_gem("Cold", {1: {}})},
        [gems.PobIdentity("Cold", False, client["gameId"], "ColdPlayer")],
        _BASELINE,
        pob_alt_quality=quality,
    )
    assert result["coverage"]["altQuality"] == {
        "comparedStats": 1,
        "scopeMismatchStats": 1,
        "changedStats": 1,
        "changedGems": 1,
    }
    change = result["entries"][0]["changes"][0]
    assert (change["field"], change["before"], change["after"]) == (
        "altQuality.chance_to_not_consume_infusion_%",
        2,
        1,
    )
    assert change["atQuality20"] == {"before": 40, "after": 20}
    assert change["statSetIndices"] == [0]


def test_client_only_audit_excludes_known_ids_and_internal_or_ambiguous_rows() -> None:
    def row(native_id: str, name: str) -> dict:
        data = _client_gem(native_id, name, {1: {}})
        data["native"] = {"itemClassId": "Active Skill Gem"}
        data["tags"] = ["Attack"]
        return data

    old = row("Old", "Old renamed")
    new = row("New", "New")
    internal = row("Internal", "Internal")
    internal["internalMarker"] = True
    duplicate = row("Duplicate", "Duplicate")
    candidates = gems.client_only_gems(
        {
            "schemaVersion": 1,
            "game": "poe2",
            "gems": [old, new, internal, duplicate, duplicate],
        },
        [gems.PobIdentity("Old", False, old["gameId"], "OldPlayer")],
        {"New": "새 젬"},
    )
    assert candidates == [
        {
            "gameId": new["gameId"],
            "name": "New",
            "nameKo": "새 젬",
            "isSupport": False,
            "tags": ["Attack"],
        }
    ]


def test_release_selection_requires_acquisition_or_a_new_named_tree_grant() -> None:
    names = [
        "Released",
        "Recipe Only",
        "Note Only",
        "Lineage",
        "Granted",
        "Old Grant",
        "Wrong Node",
    ]
    raw, entries = [], []
    for index, name in enumerate(names):
        support = name == "Lineage"
        gem = _client_gem(name, name, {1: {}}, support=support)
        effect = gem["effects"][0]
        effect.update(
            variantIndex=0, native={"hiddenOnWebsite": True, "isGem": not support}
        )
        craft = name in {"Released", "Recipe Only", "Note Only"}
        gem.update(
            nativeRow=index,
            native={
                "itemClassId": "Support Skill Gem" if support else "Active Skill Gem",
                "craftingLevel": 3 if craft else 0,
                "craftingTypes": ["recipe"] if craft else [],
                "supportGemRows": [{"isLineage": True}] if support else [],
            },
        )
        raw.append(gem)
        entries.append(
            {
                "dropLevel": 65,
                "craftingClasses": ["Future"] if name == "Note Only" else ["Shadow"],
                "variants": [{"effectId": effect["effectId"]}],
            }
        )
    tree = {
        str(i): {
            "fields": {"ascendancy": "Assassin"},
            "lines": {"stats": [f"Grants Skill: {n}"]},
        }
        for i, n in [(14, "Granted"), (15, "Old Grant"), (16, "Other")]
    }
    links = [
        {
            "skillGemRow": i,
            "graphId": i + 10,
            "nodeId": str(i),
            "ascendancy": "Assassin",
        }
        for i in (4, 5, 6)
    ]
    client = {
        "game": "poe2",
        "schemaVersion": 1,
        "gems": raw,
        "playerCatalogue": {
            "entries": entries,
            "grants": links,
            "uncutTiers": [
                {
                    "itemClass": "UncutSkillGemStackable",
                    "item": "Metadata/Items/Gems/Uncut3",
                    "tier": 3,
                }
            ],
        },
    }
    chosen = gems._release_candidates(
        client,
        [],
        {"gems": {}, "passives": tree},
        {"15": tree["15"]},
        {"active": ["Released", "Note Only"], "support": ["Lineage"]},
        {"Shadow"},
    )
    assert {row["name"] for row, *_ in chosen} == {"Released", "Lineage", "Granted"}
    proof = {row["name"]: source for row, _, _, _, source in chosen}
    assert proof["Released"]["craftingClasses"] == ["Shadow"]
    assert proof["Lineage"]["lineageDropLevel"] == 65
    assert proof["Granted"]["grants"][0]["graphId"] == 14


def test_player_gem_stat_descriptions_respect_scope_and_native_units() -> None:
    shared = [
        {
            "statIds": ["hidden"],
            "variants": [{"prefix": "#", "text": "Hidden {0}", "suffix": ""}],
        },
        {
            "statIds": ["low", "high"],
            "variants": [
                {
                    "prefix": "# #",
                    "text": "Deals {0} to {1} [Fire] Damage",
                    "suffix": "",
                }
            ],
        },
    ]
    specific = [
        {"include": "shared"},
        {"statIds": ["hidden"], "variants": []},
        {
            "statIds": ["range"],
            "variants": [
                {"prefix": "# gem_quality", "text": "Quality range {0}", "suffix": ""},
                {
                    "prefix": "!0",
                    "text": "Range {0:+d} metres",
                    "suffix": "divide_by_ten_1dp_if_required 1",
                },
            ],
        },
        {
            "statIds": ["unknown_unit"],
            "variants": [{"prefix": "#", "text": "{0}", "suffix": "unresolved 1"}],
        },
    ]
    desc = gems._PlayerDescriptions(
        {
            "descriptions": {
                "files": {
                    "shared": {"blocks": shared},
                    "specific": {"blocks": specific},
                }
            }
        }
    )
    assert desc.lines(
        "specific", {"range": 5, "low": 3, "high": 7, "hidden": 9, "unknown_unit": 5}
    ) == ["Range +0.5 metres", "Deals 3 to 7 Fire Damage"]
    assert desc.lines("specific", {"range": 5}, quality=True) == ["Quality range 5"]


def test_published_new_gem_catalogue_covers_release_identities_and_levels() -> None:
    pack = read_json(gems.NEW_GEMS_PATH)
    rows = {r["id"]: r for r in pack["gems"]}
    assert len(rows) == len(pack["gems"]) == pack["counts"]["total"]
    assert pack["counts"] == {"total": 153, "active": 71, "support": 82, "fromTree": 15}
    assert gems.NEW_GEMS_PATH.stat().st_size <= 250_000
    assert rows.keys() == pack["provenance"]["gemSources"].keys()
    documented = read_json(gems.RELEASE_ADDITIONS)
    assert {r["name"] for r in rows.values() if not r["fromTree"]} | {
        r["name"] for r in pack["provenance"]["existingReleaseNames"]
    } == set(documented["active"] + documented["support"])
    assert {"hollow-focus", "primal-bounty"}.isdisjoint(rows)
    assert rows["summon-squire"]["nameKo"] == "종자 소환"
    assert rows["assassins-mark"]["fromTree"]
    for row in rows.values():
        assert row["tooltip"] == row["levelTooltips"][str(row["defaultLevel"])]
        assert set(row["availableLevels"]) == {int(k) for k in row["levelTooltips"]}
        assert row["summaryLine"] and row["nameKo"]
        if row["support"]:
            assert row["availableLevels"] == [1]
        assert any(
            s["stats"]
            for t in (row["tooltip"], row["tooltip"].get("secondary") or {})
            for s in t.get("statSets", [])
        )
    trap = rows["fire-trap"]
    assert trap["availableLevels"] == [1, 5, 10, 15, 20]
    assert "Explosion radius is 2.4 metres" in trap["levelTable"][0]["primaryStats"]
    assert trap["levelTooltips"]["1"]["secondary"]["name"] == "Fire Trap"
    stalker = rows["bloodstalker"]["levelTooltips"]
    assert stalker["1"]["statSets"] != stalker["20"]["statSets"]


def test_historical_catalogue_rejects_unreviewed_client_without_replacing_output(
    tmp_path: Path,
) -> None:
    client = tmp_path / "client.json"
    gems.write_json(
        client,
        {
            "playerCatalogue": {
                "capturedAt": 1,
                "descriptions": {"files": {"file": {}}},
            },
            "tables": {"SkillGems": {"path": "SkillGems", "sha256": "0" * 64}},
        },
    )
    out = tmp_path / "release.json.gz"
    original = b"a previously published release"
    out.write_bytes(original)
    with pytest.raises(SystemExit) as exc:
        gems.main(["emit-new-gems", "--client", str(client), "--out", str(out)])
    assert exc.value.code == 1
    assert out.read_bytes() == original


@pytest.fixture
def overlay_comparison() -> tuple[dict, dict]:
    change = {
        "field": "altQuality.sample_stat",
        "kind": "modified",
        "direction": "adjusted",
        "before": 2,
        "after": 1,
        "statSetIndices": [0],
        "atQuality20": {"before": 40, "after": 20},
    }
    entry = {
        "id": "ice-nova",
        "gameId": "Metadata/Items/Gems/IceNova",
        "direction": "adjusted",
        "scope": "observedFields",
        "changes": [change],
    }
    previous = {
        "toVersion": "1.0.0",
        "capturedAt": 42,
        "overlayPolicy": {"basePobRevision": "a" * 40},
        "provenance": {
            "baselineRevision": _BASELINE["sourceRevision"],
            "clientGemContentSha256": gems.CLIENT_GEM_SHA256_1_0,
            "matched": 3,
            "compared": 2,
            "altQuality": {"changedStats": 1},
        },
        "entries": [
            {
                **entry,
                "changes": [{**change, "ko": {"field": "추가 퀄리티"}}],
            }
        ],
    }
    result = {
        "provenance": {
            "clientVersion": "1.0.0",
            "clientExtractionSha256": "a" * 64,
            "baseline": _BASELINE,
        },
        "clientGemContentSha256": "b" * 64,
        "coverage": {
            "matched": 3,
            "comparisonStatuses": {"compared": 2},
            "altQuality": {"changedStats": 1},
        },
        "entries": [entry],
    }
    return result, previous


def test_overlay_accepts_changed_client_digest_with_identical_observations(
    overlay_comparison: tuple[dict, dict],
) -> None:
    result, previous = overlay_comparison
    overlay = gems.make_client_overlay(
        result, previous=previous, base_revision="b" * 40
    )
    assert overlay["entries"] == previous["entries"]
    assert overlay["capturedAt"] == previous["capturedAt"]
    assert overlay["overlayPolicy"] == previous["overlayPolicy"]
    assert overlay["provenance"]["baselineRevision"] == _BASELINE["sourceRevision"]
    assert overlay["provenance"]["clientGemContentSha256"] == "b" * 64
    assert (
        overlay["provenance"]["releaseClientGemContentSha256"]
        == gems.CLIENT_GEM_SHA256_1_0
    )
    assert overlay["provenance"]["clientExtractionSha256"] == "a" * 64


@pytest.mark.parametrize(
    "field,value",
    [
        ("after", 0.5),
        ("direction", "buff"),
        ("statSetIndices", [1]),
        ("atQuality20", {"before": 40, "after": 19}),
        ("addedAttackTimeSeconds", 0.5),
    ],
)
def test_overlay_rejects_changed_observation_contract(
    overlay_comparison: tuple[dict, dict], field: str, value: Any
) -> None:
    result, previous = overlay_comparison
    result["entries"][0]["changes"][0][field] = value
    with pytest.raises(gems.GgpkRuntimeError, match="1개 \\(ice-nova\\)"):
        gems.make_client_overlay(result, previous=previous, base_revision="b" * 40)


def test_overlay_rejects_missing_gem_or_lost_coverage(
    overlay_comparison: tuple[dict, dict],
) -> None:
    result, previous = overlay_comparison
    after = deepcopy(result)
    after["entries"].clear()
    with pytest.raises(gems.GgpkRuntimeError, match="1개 \\(ice-nova\\)"):
        gems.make_client_overlay(after, previous=previous, base_revision="b" * 40)
    result["coverage"]["comparisonStatuses"]["compared"] -= 1
    with pytest.raises(gems.GgpkRuntimeError, match="비교 범위"):
        gems.make_client_overlay(result, previous=previous, base_revision="b" * 40)


def test_attack_time_cache_requires_verified_offset_for_120_byte_rows(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "Content.ggpk"
    archive.write_bytes(b"GGPK")
    stat = archive.stat()
    level_table = {"rowLength": 120, "schemaLength": 120}
    cached = {
        "schemaVersion": 1,
        "archive": {
            "format": "ggpk",
            "size": stat.st_size,
            "lastModifiedUtc": datetime.fromtimestamp(
                stat.st_mtime, timezone.utc
            ).isoformat(),
        },
        "tables": {"GrantedEffectsPerLevel": level_table},
    }
    cache = tmp_path / "raw_poe2_gems.json"
    gems.write_json(cache, cached)
    with pytest.raises(gems.GgpkRuntimeError, match="검사에 필요한 GGPK 런타임"):
        gems._client_raw(archive, tmp_path, setup=False)
    level_table["addedAttackTimeOffset"] = 116
    gems.write_json(cache, cached)
    reading, _ = gems._client_raw(archive, tmp_path, setup=False)
    assert reading == cached


def test_korean_history_keeps_native_values_and_applies_exact_csd_rules() -> None:
    stat = "skill_enemies_affected_by_non_ailment_damage_over_time_life_regeneration_rate_+%"
    time_stat = "support_arcane_surge_base_duration_ms"
    first = {
        "field": f"native.primary.stat.{stat}",
        "before": -50,
        "after": -100,
        "numericDelta": -50,
        "direction": "adjusted",
    }
    second = {
        "field": f"native.primary.stat.{time_stat}",
        "before": 10_000,
        "after": 8_000,
        "numericDelta": -2_000,
    }
    third = {
        "field": "levels.20.costMultiplier",
        "before": 110,
        "after": 120,
        "numericDelta": 10,
    }
    history = {
        "game": "poe2",
        "entries": [{"gameId": "Example", "changes": [first, second, third]}],
    }
    sources = {
        "game": "poe2",
        "localizedHistoryStats": {
            "Example": {
                stat: {
                    "sourcePath": "gem_stat_descriptions.csd",
                    "variants": [
                        {
                            "condition": "1|#",
                            "text": "생명력 재생 속도 {0}% 증가",
                            "suffix": "",
                        },
                        {
                            "condition": "#|-1",
                            "text": "생명력 재생 속도 {0}% 감소",
                            "suffix": "negate 1",
                        },
                    ],
                },
                time_stat: {
                    "sourcePath": "gem_stat_descriptions.csd",
                    "variants": [
                        {
                            "condition": "#",
                            "text": "잘못된 {0}초",
                            "suffix": "unknown_unit 1",
                        }
                    ],
                },
            },
        },
    }

    assert gems.localize_history(history, sources) == {
        "official": 1,
        "nativeWithoutOfficial": 1,
        "structured": 1,
    }
    assert (first["before"], first["after"], first["numericDelta"]) == (-50, -100, -50)
    assert (first["ko"]["before"], first["ko"]["after"]) == (
        "생명력 재생 속도 50% 감소",
        "생명력 재생 속도 100% 감소",
    )
    assert first["ko"]["hideRawDelta"] is True
    assert second["ko"] == {
        "field": "비전 쇄도 지속시간",
        "before": "10초",
        "after": "8초",
        "delta": "-2초",
    }
    assert third["ko"] == {
        "field": "20레벨 소모 배율",
        "before": "110%",
        "after": "120%",
        "delta": "+10%p",
    }


def _client_gem(
    native_id: str,
    name: str,
    levels: dict[int, dict[str, Any]],
    *,
    support: bool = False,
) -> dict[str, Any]:
    return {
        "gameId": f"Metadata/Items/Gems/{native_id}",
        "name": name,
        "isSupport": support,
        "effects": [
            {
                "effectId": f"{native_id}Player",
                "role": "primary",
                "levels": [
                    {"level": level, "fields": fields}
                    for level, fields in levels.items()
                ],
            },
        ],
    }


def _baseline_gem(
    name: str, levels: dict[int, dict[str, Any]], *, support: bool = False
) -> dict[str, Any]:
    return {
        "name": name,
        "support": support,
        "defaultLevel": max(levels),
        "levelTable": [{"level": level, **fields} for level, fields in levels.items()],
    }


def _compare(
    client: list[dict[str, Any]],
    baseline: dict[str, dict[str, Any]],
    identities: tuple[gems.PobIdentity, ...] = (),
) -> dict[str, Any]:
    return gems.compare_gems(
        {"schemaVersion": 1, "game": "poe2", "gems": client},
        baseline,
        list(identities),
        _BASELINE,
    )


def test_named_section_evidence_handles_hyphen_variant_and_unlisted_nerf() -> None:
    baseline = {
        "named": _baseline_gem(
            "Uul-Netol's Support", {1: {"costMultiplier": 100}}, support=True
        ),
        "unlisted": _baseline_gem(
            "Rage III", {1: {"costMultiplier": 100}}, support=True
        ),
    }
    client = [
        _client_gem(
            "Named", "Uul-Netol's Support", {1: {"costMultiplier": 120}}, support=True
        ),
        _client_gem("Unlisted", "Rage III", {1: {"costMultiplier": 120}}, support=True),
    ]
    result = _compare(client, baseline)
    gems.attach_patch_evidence(
        result,
        {
            "sourceUrl": "https://example.com/notes",
            "documentedNames": ["Uul Netol’s Support"],
            "namedBalanceSectionsComplete": True,
        },
    )
    candidates = result["patchEvidence"]["namedSections"]["unlistedNerfCandidates"]
    assert [entry["name"] for entry in candidates] == ["Rage III"]


def test_parse_pob_identities_uses_effective_game_id_from_lua_table() -> None:
    source = """-- Generated PoB Gem data
return {
\t["Metadata/Items/Gems/SkillGemLegacySupport"] = {
\t\tname = "Overwritten Support",
\t\tgemType = "Support",
\t\tgameId = "Metadata/Items/Gems/OverwrittenSupport",
\t\tgrantedEffectId = "OverwrittenSupportPlayer",
\t},
\t["Metadata/Items/Gems/SkillGemLegacySupport"] = {
\t\tname = "Blazing Support",
\t\tgemType = "Support",
\t\tgameId = "Metadata/Items/Gems/SupportGemBlazing",
\t\tgrantedEffectId = "BlazingSupportPlayer",
\t\ttags = {
\t\t\tsupport = true,
\t\t},
\t},
\t["Metadata/Items/Gems/SkillGemBlazing"] = {
\t\tname = "Blazing",
\t\tgemType = "Attack",
\t\tgameId = "Metadata/Items/Gems/SkillGemBlazing",
\t\tgrantedEffectId = "BlazingPlayer",
\t\ttags = {
\t\t\tattack = true,
\t\t},
\t},
}
"""
    identities = {
        (gem.name, gem.support): (gem.game_id, gem.effect_id)
        for gem in gems.parse_pob_identities(source)
    }
    assert identities == {
        ("Blazing Support", True): (
            "Metadata/Items/Gems/SupportGemBlazing",
            "BlazingSupportPlayer",
        ),
        ("Blazing", False): (
            "Metadata/Items/Gems/SkillGemBlazing",
            "BlazingPlayer",
        ),
    }


def test_game_id_keeps_renamed_gem_and_prevents_same_name_collision() -> None:
    renamed = _client_gem("SkillGemOld", "New Name", {1: {"cost": "12 Mana"}})
    collision = _client_gem("SkillGemDifferent", "Old Name", {1: {"cost": "7 Mana"}})
    baseline = {"old-name": _baseline_gem("Old Name", {1: {"cost": "10 Mana"}})}
    identities = (
        gems.PobIdentity(
            "Old Name", False, renamed["gameId"], renamed["effects"][0]["effectId"]
        ),
    )

    result = _compare([collision, renamed], baseline, identities)

    assert [
        (match["pobId"], match["gameId"], match["match"]) for match in result["matches"]
    ] == [("old-name", renamed["gameId"], "gameId")]
    [entry] = result["entries"]
    assert entry["id"] == "old-name"
    assert entry["direction"] == "nerf"
    [change] = entry["changes"]
    assert (change["field"], change["before"], change["after"]) == (
        "levels.1.cost",
        "10 Mana",
        "12 Mana",
    )
    assert change["numericDelta"] == 2


def test_same_name_with_conflicting_native_id_cannot_count_as_rename_or_patch() -> None:
    client = _client_gem("SkillGemNew", "Shared Name", {1: {"cost": "15 Mana"}})
    baseline = {"shared-name": _baseline_gem("Shared Name", {1: {"cost": "8 Mana"}})}
    identities = (
        gems.PobIdentity(
            "Shared Name", False, "Metadata/Items/Gems/SkillGemOld", "OldPlayer"
        ),
    )

    result = _compare([client], baseline, identities)

    assert result["matches"] == []
    assert result["entries"] == []
    assert len(result["unmatchedClient"]) == 1
    assert len(result["unmatchedBaseline"]) == 1


def test_exact_name_fallback_keeps_support_and_active_variants_distinct() -> None:
    active = _client_gem("SkillGemEcho", "Echo", {1: {"cost": "10 Mana"}})
    support = _client_gem(
        "SupportGemEcho", "Echo", {1: {"costMultiplier": 120}}, support=True
    )
    baseline = {
        "echo--active": _baseline_gem("Echo", {1: {"cost": "12 Mana"}}),
        "echo--support": _baseline_gem(
            "Echo", {1: {"costMultiplier": 130}}, support=True
        ),
    }

    result = _compare([support, active], baseline)

    assert {
        (row["pobId"], row["gameId"], row["match"]) for row in result["matches"]
    } == {
        ("echo--active", active["gameId"], "exactName"),
        ("echo--support", support["gameId"], "exactName"),
    }
    assert {(entry["id"], entry["direction"]) for entry in result["entries"]} == {
        ("echo--active", "buff"),
        ("echo--support", "buff"),
    }


def test_ambiguous_names_or_primary_effects_do_not_supply_values() -> None:
    duplicate_a = _client_gem("SkillGemEchoA", "Echo", {1: {"cost": "7 Mana"}})
    duplicate_b = _client_gem("SkillGemEchoB", "Echo", {1: {"cost": "8 Mana"}})
    ambiguous = _client_gem("SkillGemSplit", "Split", {1: {"cost": "9 Mana"}})
    ambiguous["effects"].append(
        {
            "effectId": "AnotherPlayer",
            "role": "primary",
            "levels": [{"level": 1, "fields": {"cost": "11 Mana"}}],
        }
    )
    baseline = {
        "echo": _baseline_gem("Echo", {1: {"cost": "5 Mana"}}),
        "split": _baseline_gem("Split", {1: {"cost": "5 Mana"}}),
    }

    result = _compare([duplicate_a, duplicate_b, ambiguous], baseline)

    assert all(match["pobId"] != "echo" for match in result["matches"])
    assert result["entries"] == []


def test_item_and_tree_skills_do_not_stand_in_for_physical_gems() -> None:
    client = [
        _client_gem("SkillGemEcho", "Echo", {1: {"cost": "11 Mana"}}),
        _client_gem("SkillGemPulse", "Pulse", {1: {"cost": "19 Mana"}}),
    ]
    baseline = {
        "echo": {
            **_baseline_gem("Echo", {1: {"cost": "8 Mana"}}),
            "fromItem": True,
        },
        "pulse": {
            **_baseline_gem("Pulse", {1: {"cost": "12 Mana"}}),
            "fromTree": True,
        },
    }

    result = _compare(client, baseline)

    assert result["matches"] == []
    assert result["entries"] == []


def test_numeric_comparison_uses_matching_units_and_levels_only() -> None:
    client = _client_gem(
        "SkillGemMeasured",
        "Measured",
        {
            1: {"reqLevel": 2, "cost": "12 Life", "attackDamagePct": 125},
            20: {"attackDamagePct": 210, "cooldown": 3, "unsupportedRaw": 999},
            21: {"attackDamagePct": 900},
        },
    )
    baseline = {
        "measured": _baseline_gem(
            "Measured",
            {
                1: {"reqLevel": 2, "cost": "10 Mana", "attackDamagePct": 100},
                20: {"attackDamagePct": 190, "unsupportedRaw": 1},
            },
        ),
    }

    result = _compare([client], baseline)

    [entry] = result["entries"]
    assert entry["direction"] == "buff"
    assert {
        (change["field"], change["before"], change["after"])
        for change in entry["changes"]
    } == {
        ("levels.1.attackDamagePct", 100, 125),
        ("levels.20.attackDamagePct", 190, 210),
    }


def test_rejects_1_0_preview_bundle_as_a_0_5_baseline() -> None:
    client = _client_gem("SkillGemMeasured", "Measured", {1: {"cost": "21 Mana"}})
    detail = _baseline_gem("Measured", {1: {"cost": "12 Mana"}})

    with pytest.raises(ValueError, match="treeVersion 0_5"):
        gems.compare_gems(
            {"schemaVersion": 1, "game": "poe2", "gems": [client]},
            {"measured": detail},
            [],
            {**_BASELINE, "treeVersion": "1_0"},
        )


def test_compares_raw_constants_only_with_matching_stat_and_primary_effect() -> None:
    stat_id = "support_controlled_destruction_spell_damage_+%_final"
    source = f'''skills["SupportGemMeasuredPlayer"] = {{
\tstatSets = {{
\t\t[1] = {{
\t\t\tconstantStats = {{
\t\t\t\t{{ "{stat_id}", 25 }},
\t\t\t}},
\t\t}},
\t\t[2] = {{
\t\t\tconstantStats = {{
\t\t\t\t{{ "{stat_id}", 99 }},
\t\t\t}},
\t\t}},
\t}},
}}
'''
    constants = gems.parse_pob_constants(source)
    client = _client_gem("SupportGemMeasured", "Measured", {1: {}}, support=True)
    effect = client["effects"][0]
    client_source = {"schemaVersion": 1, "game": "poe2", "gems": [client]}
    effect["statSets"] = [
        {
            "role": "primary",
            "constantStats": [
                {"statId": stat_id, "value": 30},
                {"statId": "unmapped_support_spell_damage", "value": 100},
            ],
        },
        {"role": "secondary", "constantStats": [{"statId": stat_id, "value": 200}]},
    ]
    identity = gems.PobIdentity("Measured", True, client["gameId"], effect["effectId"])
    baseline = {"measured": _baseline_gem("Measured", {1: {}}, support=True)}

    result = gems.compare_gems(
        client_source, baseline, [identity], _BASELINE, pob_constants=constants
    )

    [entry] = result["entries"]
    [change] = entry["changes"]
    assert entry["direction"] == "buff"
    assert (change["field"], change["before"], change["after"]) == (
        f"native.primary.stat.{stat_id}",
        25,
        30,
    )
    assert change["numericDelta"] == 5

    effect["effectId"] = "ReplacementEffectPlayer"

    changed_effect = gems.compare_gems(
        client_source, baseline, [identity], _BASELINE, pob_constants=constants
    )

    assert changed_effect["entries"] == []
    assert changed_effect["matches"][0]["comparisonStatus"] == "primaryEffectChanged"


@pytest.mark.parametrize(
    ("rendered_stats", "expected"),
    [
        (
            ["Deals 10 to 20 Lightning Damage"],
            {"minimum": (10, 12), "maximum": (20, 25)},
        ),
        (["Deals 10 to 20 Lightning Damage per second"], {}),
        (["Deals 10 to 20 Lightning Damage", "Deals 4 to 9 Lightning Damage"], {}),
    ],
    ids=["simple-hit", "damage-over-time", "ambiguous-element"],
)
def test_spell_hit_bounds_require_a_unique_rendered_range_and_native_stat_ids(
    rendered_stats: list[str], expected: dict[str, tuple[int, int]]
) -> None:
    client = _client_gem("SkillGemMeasured", "Measured", {20: {}})
    effect = client["effects"][0]
    effect["levels"][0]["statSets"] = [
        {
            "role": "primary",
            "resolvedStats": [
                {"statId": "spell_minimum_base_lightning_damage", "value": 12},
                {"statId": "spell_maximum_base_lightning_damage", "value": 25},
                {"statId": "spell_minimum_base_fire_damage", "value": 200},
                {"statId": "spell_maximum_base_fire_damage", "value": 400},
            ],
        },
    ]
    baseline = {
        "measured": _baseline_gem("Measured", {20: {"primaryStats": rendered_stats}})
    }
    identity = gems.PobIdentity("Measured", False, client["gameId"], effect["effectId"])

    result = _compare([client], baseline, (identity,))

    if expected:
        [entry] = result["entries"]
        assert entry["direction"] == "buff"
        assert {
            change["field"]: (change["before"], change["after"])
            for change in entry["changes"]
        } == {
            f"levels.20.stat.spell_{bound}_base_lightning_damage": values
            for bound, values in expected.items()
        }
        assert _compare([client], baseline)["entries"] == []
    else:
        assert result["entries"] == []


def test_increased_base_attack_speed_with_added_attack_time_is_adjusted() -> None:
    client = _client_gem(
        "SkillGemMeasured",
        "Measured",
        {1: {"attackSpeedPct": 100, "addedAttackTime": 0.2}},
    )
    baseline = {"measured": _baseline_gem("Measured", {1: {"attackSpeedPct": 75}})}

    result = _compare([client], baseline)

    [entry] = result["entries"]
    [change] = entry["changes"]
    assert entry["direction"] == change["direction"] == "adjusted"
    assert (change["field"], change["before"], change["after"]) == (
        "levels.1.attackSpeedPct",
        75,
        100,
    )
    assert change["addedAttackTimeSeconds"] == 0.2
