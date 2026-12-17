"""PoE 2 crafting catalogue, release overlay and optional live installation checks."""

from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess

import pytest

from pob_ai.scripts.ggpk_runtime import (
    discover_client_archive,
    read_json,
    read_json_with_digest,
)
from pob_ai.scripts.sync_client_mods import (
    EXTRACTOR,
    OVERLAY_POLICY,
    coin_names_pack,
    compare_catalogues,
    main,
    overlay_mods,
    write_release_overlay,
)


@pytest.fixture(scope="module")
def pilot_inputs():
    def mod(key, level, generation, stat, values, spawn, weights):
        return {
            "Id": key,
            "Name": key,
            "Level": level,
            "GenerationType": generation,
            "Domain": 1,
            "Stat1": stat,
            "Stat1Value": values,
            "ModType": stat,
            "Families": [stat],
            "Tags": [],
            "ImplicitTags": [],
            "SpawnWeight_Tags": spawn,
            "SpawnWeight_Values": weights,
            "GenerationWeight_Tags": [2, 0],
            "GenerationWeight_Values": [50, 100],
        }

    tables = {
        "ItemClasses": [{"Id": "Two Hand Mace"}, {"Id": "Body Armour"}],
        "BaseItemTypes": [
            {
                "Id": "club",
                "Name": "Club",
                "ItemClass": 0,
                "ModDomain": 1,
                "InheritsFrom": "clubTemplate",
                "DropLevel": 7,
                "Tags": [],
                "Implicit_Mods": [],
            },
            {
                "Id": "coat",
                "Name": "Coat",
                "ItemClass": 1,
                "ModDomain": 1,
                "InheritsFrom": "root",
                "DropLevel": 1,
                "Tags": [3],
                "Implicit_Mods": [],
            },
        ],
        "Tags": [
            {"Id": k} for k in ("default", "mace", "two_hand_weapon", "body_armour")
        ],
        "Stats": [{"Id": "power"}, {"Id": "guard"}],
        "ModType": [{"Name": "Power"}, {"Name": "Guard"}],
        "ModFamily": [{"Id": "Power"}, {"Id": "Guard"}],
        "Mods": [
            mod("Power1", 1, 1, 0, [3, 5], [1, 0], [8, 0]),
            mod("Power2", 40, 1, 0, [8, 9], [1, 0], [8, 0]),
            mod("Guard", 1, 2, 1, [4, 4], [1, 0], [0, 12]),
        ],
        "AttributeRequirements": [
            {"BaseItemType": 0, "ReqStr": 12, "ReqDex": 0, "ReqInt": 0}
        ],
        "WeaponTypes": [
            {
                "BaseItemType": 0,
                "Speed": 800,
                "CritChance": 500,
                "RangeMax": 15,
                "DamageMin": 4,
                "DamageMax": 9,
            }
        ],
        "ArmourTypes": [
            {
                "BaseItemType": 1,
                "Armour": 5,
                "EnergyShield": 0,
                "Evasion": 0,
                "Ward": 0,
                "IncreasedMovementSpeed": -500,
            }
        ],
    }
    csd = (
        'description\n1 power\n1\n# "{0:+d} to [Power|Power]"\nlang "Korean"\n1\n# "힘 {0:+d}"\n'
        'description\n2 guard disable_guard\n2\n# 1|# "Disabled"\n# 0 "{0} Guard"\n'
    )
    return tables, csd


def extract_fixture(tables, csd):
    driver = """
        import fs from 'node:fs';
        const {buildPilot, inheritedTags} = await import(process.argv[1]);
        const {tables, csd} = JSON.parse(fs.readFileSync(0, 'utf8'));
        const templates = new Map();
        const sources = { 'root.it': 'extends "nothing"\\ntag = "default"\\ntag = "legacy"',
            'clubTemplate.it': 'extends "root"\\nremove_tag = "legacy"\\ntag = "mace"\\ntag = "two_hand_weapon"' };
        await inheritedTags('clubTemplate', async file => Buffer.from(sources[file]), templates);
        const ko = {BaseItemTypes: new Map([['club','철퇴']]), Mods: new Map()};
        const pack = buildPilot(tables, templates, ko, Buffer.from(csd));
        console.log(JSON.stringify(pack));
    """
    result = subprocess.run(
        ["node", "--input-type=module", "-e", driver, EXTRACTOR.as_uri()],
        input=json.dumps({"tables": tables, "csd": csd}),
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(result.stdout)


@pytest.fixture(scope="module")
def pilot(pilot_inputs):
    return extract_fixture(*pilot_inputs)


def test_extractor_separates_crafting_domains_classes_and_special_jewels(pilot_inputs):
    tables, csd = deepcopy(pilot_inputs)
    classes = ["Staff", "Warstaff", "TrapTool", "Jewel", "LifeFlask", "UtilityFlask"]
    tables["ItemClasses"].extend({"Id": name} for name in classes)
    tags = ["warstaff", "strjewel", "dexjewel", "radius_jewel"]
    tables["Tags"].extend({"Id": name} for name in tags)

    def base(key, kind, domain, *extra_tags):
        return {
            **tables["BaseItemTypes"][1],
            "Id": key,
            "ItemClass": 2 + classes.index(kind),
            "ModDomain": domain,
            "Tags": [4 + tags.index(t) for t in extra_tags],
        }

    tables["BaseItemTypes"].extend(
        [
            base("plain", "Staff", 1),
            base("quarter", "Staff", 1, "warstaff"),
            base("native-quarter", "Warstaff", 1),
            base("trap", "TrapTool", 1),
            base("ruby", "Jewel", 11, "strjewel"),
            base("radius", "Jewel", 11, "strjewel", "radius_jewel"),
            base("mixed", "Jewel", 11, "strjewel", "dexjewel"),
            base("flask", "LifeFlask", 2),
            base("charm", "UtilityFlask", 2),
            {**base("fixed", "Staff", 1), "Unmodifiable": True},
            base("special", "Staff", 41),
        ]
    )
    for key, domain in [("flask-charm", 2), ("ordinary-jewel", 11), ("desecrated", 28)]:
        tables["Mods"].append(
            {
                **tables["Mods"][2],
                "Id": key,
                "Domain": domain,
                "SpawnWeight_Tags": [0],
                "SpawnWeight_Values": [1],
            }
        )
    pack = extract_fixture(tables, csd)
    families = {b["id"]: b["family"] for b in pack["bases"]}
    assert not {"special", "fixed", "radius", "mixed"}.intersection(families)
    assert (
        families["plain"] == "Staff"
        and families["quarter"] == families["native-quarter"] == "Quarterstaff"
    )
    assert families["trap"] == "Trap Tool"
    rows = overlay_mods(pack, {})
    assert rows["flask-charm"]["weights"] == {"Flask": 1, "Charm": 1}
    assert rows["ordinary-jewel"]["weights"] == {"Jewel": 1}
    assert rows["desecrated"]["pool"] == "desecrated"
    assert set(rows["desecrated"]["weights"]) == {
        "Body Armour",
        "Two Hand Mace",
        "Staff",
        "Quarterstaff",
        "Trap Tool",
        "Jewel",
    }


def test_coin_affixes_are_isolated_and_keep_zero_level_and_native_names(pilot_inputs):
    tables, csd = deepcopy(pilot_inputs)
    family = "Prospero's Coin"
    tables["ItemClasses"].append({"Id": "AssassinCoin"})
    tables["BaseItemTypes"].append(
        {
            **tables["BaseItemTypes"][1],
            "Id": "Metadata/Items/AssassinCoins/AssassinCoin1",
            "Name": family,
            "ItemClass": 2,
            "ModDomain": 40,
            "Tags": [],
        }
    )
    for generation, name in [(1, ""), (2, "- Enter the Dark")]:
        tables["Mods"].append(
            {
                **tables["Mods"][0],
                "Id": f"Coin{generation}",
                "Name": name,
                "Domain": 40,
                "GenerationType": generation,
                "Level": 0,
                "SpawnWeight_Tags": [0],
                "SpawnWeight_Values": [1],
            }
        )
    pack = extract_fixture(tables, csd)
    rows = overlay_mods(pack, {})
    assert rows["Coin1"]["affix"] == "" and rows["Coin1"]["type"] == "Prefix"
    assert rows["Coin2"]["affix"] == "- Enter the Dark"
    for key in ("Coin1", "Coin2"):
        assert rows[key]["pool"] == "coin" and rows[key]["level"] == 0
        assert rows[key]["weights"] == {family: 1}
    assert family not in rows["Guard"]["weights"]


def test_coin_names_require_a_translated_suffix_and_preserve_the_original_name(pilot):
    pack = deepcopy(pilot)
    pack["provenance"] = {"sources": [{"path": "Mods.datc64", "sha256": "a" * 64}]}
    prefix, suffix, _ = pack["mods"]
    prefix.update(domain=40, name="")
    suffix.update(
        domain=40, type="Suffix", name="- Enter the Dark", nameKo="- 어둠 속으로"
    )
    pack["mods"].append({**suffix, "id": "untranslated", "nameKo": suffix["name"]})
    names = coin_names_pack(pack)
    assert names["mods"] == {
        suffix["id"]: {"affix": "- Enter the Dark", "affixKo": "- 어둠 속으로"}
    }
    assert names["provenance"]["untranslatedIds"] == ["untranslated"]
    suffix["nameKo"] = None
    with pytest.raises(ValueError, match="Invalid Korean"):
        coin_names_pack(pack)
    suffix["name"] = ""
    with pytest.raises(ValueError, match="Missing English"):
        coin_names_pack(pack)


def test_client_parser_joins_rows_and_preserves_native_order_and_localization(pilot):
    club, coat = pilot["bases"]
    assert club["tags"] == ["default", "mace", "two_hand_weapon"]
    assert "legacy" in coat["tags"]
    assert club["nameKo"] == "철퇴"
    assert club["requirements"] == {"level": 7, "str": 12, "dex": 0, "int": 0}
    pools = pilot["pools"]
    assert pools[club["affixPool"]]["rolls"] == [
        {"modId": "Power1", "spawnWeight": 8, "weight": 4, "tier": 2},
        {"modId": "Power2", "spawnWeight": 8, "weight": 4, "tier": 1},
    ]
    assert pools[coat["affixPool"]]["rolls"] == [
        {"modId": "Guard", "spawnWeight": 12, "weight": 12, "tier": 1}
    ]
    first, _, guard = pilot["mods"]
    assert first["stats"] == [{"id": "power", "min": 3, "max": 5}]
    assert first["minItemLevel"] == 1 and first["families"] == ["Power"]
    descriptions = pilot["statDescriptions"]
    assert descriptions[first["descriptionIds"][0]]["ko"][0]["text"] == "힘 {0:+d}"
    joint = descriptions[guard["descriptionIds"][0]]
    assert joint["statIds"] == ["guard", "disable_guard"]
    assert joint["en"][1]["prefix"] == "# 0" and joint["ko"] == []


def test_comparison_scopes_mods_to_each_base_and_detects_fields_and_ranges(pilot):
    bases = {
        "club": {
            "family": "Two Hand Mace",
            "name": "Club",
            "requirements": {"level": 7, "str": 12, "dex": 0, "int": 0},
            "tags": ["default", "mace", "two_hand_weapon"],
            "component": {
                "AttackRateBase": 1.25,
                "CritChanceBase": 5,
                "Range": 15,
                "PhysicalMin": 4,
                "PhysicalMax": 8,
            },
        },
        "coat": {
            "family": "Body Armour",
            "name": "Coat",
            "requirements": {"level": 1, "str": 0, "dex": 0, "int": 0},
            "tags": ["body_armour", "default", "legacy"],
            "component": {"Armour": 5, "MovementPenalty": 0.05},
        },
    }
    common = {
        "tags": [],
        "implicitTags": [],
        "minItemLevel": 1,
        "generationWeights": [
            {"tag": "two_hand_weapon", "weight": 50},
            {"tag": "default", "weight": 100},
        ],
    }
    mods = {
        "Power1": {
            **common,
            "name": "Power1",
            "group": "Power",
            "type": "Prefix",
            "spawnWeights": [
                {"tag": "mace", "weight": 10},
                {"tag": "default", "weight": 0},
            ],
            "lines": ["+(3-4) to Power"],
        },
        "Guard": {
            **common,
            "name": "Guard",
            "group": "Guard",
            "type": "Suffix",
            "spawnWeights": [
                {"tag": "mace", "weight": 0},
                {"tag": "default", "weight": 12},
            ],
            "lines": ["4 Guard"],
        },
        "WandOnly": {**common, "spawnWeights": [{"tag": "wand", "weight": 10}]},
    }
    coverage = compare_catalogues(pilot, bases, {"item": mods})
    assert coverage["bases"]["fieldDifferences"] == {
        "club": {"PhysicalMax": {"client": 9, "pob": 8}}
    }
    assert (
        coverage["mods"]["clientOnly"] == ["Power2"] and not coverage["mods"]["pobOnly"]
    )
    assert coverage["mods"]["fieldDifferences"]["Power1"]["englishRanges"] == {
        "client": ["+(3-5) to Power"],
        "pob": ["+(3-4) to Power"],
    }
    assert coverage["mods"]["directEnglishRangeCheck"] == {
        "modsCompared": 2,
        "linesCompared": 2,
        "linesDiffered": 1,
    }
    assert coverage["rolls"]["differences"] == {
        "club": {
            "clientOnly": ["Power2"],
            "pobOnly": [],
            "weights": {"Power1": {"client": 4, "pob": 5}},
        },
    }
    assert coverage["localization"]["incompleteModIds"] == ["Guard"]


def test_overlay_aggregates_first_match_weights_and_preserves_only_numeric_changes(
    pilot,
):
    pack = deepcopy(pilot)
    club_pool, coat_pool = pack["pools"]
    coat_pool["tags"].append("str_armour")
    pack["pools"].append(
        {"tags": ["dex_armour"], "rolls": [{"modId": "Power2", "spawnWeight": 3}]}
    )
    pack["bases"].append({"family": "Body Armour", "affixPool": 2})
    pack["pools"].append(
        {"tags": ["default"], "rolls": [{"modId": "Power1", "spawnWeight": 10}]}
    )
    pack["bases"].append({"family": "Two Hand Mace", "affixPool": 3})
    previous = {
        "item": {"Power1": {"minItemLevel": 1, "lines": ["+(3-4) to Power"]}},
        # Previously defined in a different pool is still an existing ModId.
        "jewel": {"Guard": {"minItemLevel": 1, "lines": ["4 Guard (old wording)"]}},
    }
    rows = overlay_mods(pack, previous)
    assert club_pool["rolls"][0]["weight"] == 4
    assert rows["Power1"]["weights"] == {"Two Hand Mace": 10}
    assert rows["Power2"]["weights"] == {"Body Armour": 3, "Two Hand Mace": 8}
    assert rows["Guard"]["weights"] == {"Body Armour": 12}
    assert rows["Power2"]["defences"] == ["ev"] and rows["Guard"]["defences"] == ["ar"]
    assert "defences" not in rows["Power1"]
    assert rows["Power1"]["changedFromPob"] and rows["Power1"]["pobStatsEn"] == [
        "+(3-4) to Power"
    ]
    assert rows["Power1"]["statsEn"] == ["+(3-5) to Power"]
    assert rows["Power1"]["statsKo"] == ["힘 +(3-5)"]
    assert rows["Power2"]["isNewInClient"] and not rows["Power2"]["changedFromPob"]
    assert not rows["Guard"]["isNewInClient"] and not rows["Guard"]["changedFromPob"]
    assert "pobStatsEn" not in rows["Guard"] and "statsKo" not in rows["Guard"]


def test_overlay_omits_incomplete_descriptions_per_language_and_keeps_levels(pilot):
    pack = deepcopy(pilot)
    mod = pack["mods"][0]
    description = pack["statDescriptions"][mod["descriptionIds"][0]]
    description["ko"].insert(0, {"prefix": "!4", "text": "{0} 힘", "suffix": ""})
    previous = {"item": {"Power1": {"minItemLevel": 2, "lines": ["+(3-5) to Power"]}}}
    row = overlay_mods(pack, previous)["Power1"]
    assert row["changedFromPob"] and row["statsEn"] == row["pobStatsEn"]
    assert "statsKo" not in row and row["level"] == 1
    description["ko"].pop(0)
    description["en"][0]["text"] = "{8} damage"
    row = overlay_mods(pack, previous)["Power1"]
    assert "statsEn" not in row and row["statsKo"] == ["힘 +(3-5)"]
    description["en"][0]["text"] = "{0} increased damage"
    description["en"][0]["suffix"] = "divide_by_one_hundred"
    row = overlay_mods(pack, previous)["Power1"]
    assert "statsEn" not in row
    mod["stats"].append({"id": "missing_stat", "min": 1, "max": 2})
    row = overlay_mods(pack, previous)["Power1"]
    assert "statsEn" not in row and "statsKo" not in row
    assert row["weights"] == {"Two Hand Mace": 8}


RELEASE = (
    Path(__file__).resolve().parents[1]
    / "web/data/db_history/poe2/client_affixes_1_0.json.gz"
)


def test_versioned_affix_overlay_matches_its_static_release_contract():
    release = read_json(RELEASE)
    assert RELEASE.stat().st_size <= 500_000
    assert release["schemaVersion"] == 1 and release["game"] == "poe2"
    assert (
        release["targetGameVersion"] == "1.0.0"
        and release["overlayPolicy"] == OVERLAY_POLICY
    )
    rows = release["mods"]
    counts = release["counts"]
    families = {family for row in rows.values() for family in row["weights"]}
    assert counts["itemTypes"] == len(families) == 31
    assert {"Quarterstaff", "Staff", "Trap Tool", "Flask", "Charm"} <= families
    assert {row["pool"] for row in rows.values()} == {
        "item",
        "desecrated",
        "jewel",
        "flask",
        "charm",
    }
    assert counts["modsTotal"] == counts["modsWeighted"] == len(rows)
    assert counts["modsChangedFromPob"] == sum(
        r["changedFromPob"] for r in rows.values()
    )
    assert counts["modsNewInClient"] == sum(r["isNewInClient"] for r in rows.values())
    assert all(
        row["weights"] and set(row["weights"].values()) == {1} for row in rows.values()
    )
    life = rows["IncreasedLife5"]
    assert life["statsEn"] == ["+(60-79) to maximum Life"]
    assert life["pobStatsEn"] == ["+(60-69) to maximum Life"] and life["changedFromPob"]
    assert life["statsKo"] == ["생명력 최대치 +(60-79)"] and life["affixKo"] == "완강한"
    assert "defences" not in life
    assert rows["FlaskExtraCharges3_"]["weights"] == {"Charm": 1, "Flask": 1}
    jewel = rows["AbyssModJewelPrefixAttackDamageEnergyShield"]
    assert jewel["pool"] == "desecrated" and jewel["weights"] == {"Jewel": 1}
    assert not jewel["isNewInClient"]
    for row in rows.values():
        for text in row.get("statsEn", []) + row.get("statsKo", []):
            assert not re.search(r"[{}\[\]#|]|%\d|\\[a-zA-Z]", text)


def test_release_pin_mismatch_preserves_existing_output(tmp_path):
    release = read_json(RELEASE)
    path = tmp_path / "overlay.json.gz"
    path.write_bytes(b"previous release")
    pack = {"provenance": release["provenance"]}
    with pytest.raises(ValueError, match="unmodified pinned PoB"):
        write_release_overlay(
            path, pack, {}, {"revision": "0" * 40, "catalogueFilesModified": False}
        )
    with pytest.raises(ValueError, match="Client source files differ"):
        write_release_overlay(path, {"provenance": {"sources": []}}, {}, {})
    assert path.read_bytes() == b"previous release"


def test_missing_explicit_client_fails_without_a_success_report(tmp_path, capsys):
    assert main(["check", "--client-dir", str(tmp_path / "absent"), "--json"]) == 2
    assert "error" in json.loads(capsys.readouterr().out)


@pytest.mark.skipif(
    discover_client_archive("poe2") is None,
    reason="Local PoE 2 client archive required",
)
def test_installed_client_and_real_pob_catalogue(tmp_path):
    pack_path = tmp_path / "equipment.json.gz"
    report_path = tmp_path / "report.json"
    names_path = tmp_path / "coin_names.json.gz"
    assert (
        main(
            [
                "check",
                "--game",
                "poe2",
                "--pack-out",
                str(pack_path),
                "--report-out",
                str(report_path),
                "--coin-names-out",
                str(names_path),
            ]
        )
        == 0
    )
    pack, digest = read_json_with_digest(pack_path)
    report = read_json(report_path)
    names = read_json(names_path)
    assert names["schemaVersion"] == 1 and names["game"] == "poe2"
    assert names["mods"]["AssassinCoinEnterTheDark1"] == {
        "affix": "- Enter the Dark",
        "affixKo": "- 어둠 속으로",
    }
    assert report["coinNames"]["translated"] == len(names["mods"])
    assert report["coverage"]["families"]["Prospero's Coin"]["sharedMods"] > 0
    assert report["provenance"]["clientExtractionSha256"] == digest
    assert all(len(s["sha256"]) == 64 for s in pack["provenance"]["sources"])
    assert len(report["provenance"]["pob"]["revision"]) == 40
    assert {m["type"] for m in pack["mods"]} == {"Prefix", "Suffix"}
    assert all(
        f["sharedBases"] and f["sharedMods"]
        for f in report["coverage"]["families"].values()
    )
    assert report["coverage"]["localization"]["bilingualBlocks"] > 0
    assert report["coverage"]["mods"]["directEnglishRangeCheck"]["linesCompared"] > 0
