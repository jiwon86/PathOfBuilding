"""Equipment pilot parser and comparison contracts, plus optional live installation coverage."""

import json
import subprocess

import pytest

from pob_ai.scripts.ggpk_runtime import (
    discover_client_archive,
    read_json,
    read_json_with_digest,
)
from pob_ai.scripts.sync_client_mods import EXTRACTOR, compare_catalogues, main


@pytest.fixture(scope="module")
def pilot():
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
                "InheritsFrom": "clubTemplate",
                "DropLevel": 7,
                "Tags": [],
                "Implicit_Mods": [],
            },
            {
                "Id": "coat",
                "Name": "Coat",
                "ItemClass": 1,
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
        console.log(JSON.stringify({families:['Two Hand Mace','Body Armour'], ...pack}));
    """
    result = subprocess.run(
        ["node", "--input-type=module", "-e", driver, EXTRACTOR.as_uri()],
        input=json.dumps({"tables": tables, "csd": csd}),
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(result.stdout)


def test_client_parser_joins_rows_and_preserves_native_order_and_localization(pilot):
    club, coat = pilot["bases"]
    assert club["tags"] == ["default", "mace", "two_hand_weapon"]
    assert "legacy" in coat["tags"]
    assert club["nameKo"] == "철퇴"
    assert club["requirements"] == {"level": 7, "str": 12, "dex": 0, "int": 0}
    pools = pilot["pools"]
    assert pools[club["affixPool"]]["rolls"] == [
        {"modId": "Power1", "weight": 4, "tier": 2},
        {"modId": "Power2", "weight": 4, "tier": 1},
    ]
    assert pools[coat["affixPool"]]["rolls"] == [
        {"modId": "Guard", "weight": 12, "tier": 1}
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
    coverage = compare_catalogues(pilot, bases, mods)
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
            ]
        )
        == 0
    )
    pack, digest = read_json_with_digest(pack_path)
    report = read_json(report_path)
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
