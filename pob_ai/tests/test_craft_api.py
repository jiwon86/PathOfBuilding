"""Exercise the craft API with a small rules bundle and a real equipped PoE2 item."""

from collections.abc import Iterator
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.web import create_app, economy_service
from pob_ai.web.craft_api import CraftRulesStore
from pob_ai.web.http_policy import PublicCacheHeaders

from .test_compare_slots import _artwork
from .test_db_seo import _make_dist
from .test_economy_lookup import market_site

_SAMPLES = Path(__file__).parent / "locales" / "ko"
_RULES = "/api/craft/poe2/rules"
_HYBRID = "LocalIncreasedPhysicalDamagePercentAndAccuracyRating8"


def _line(en: str, ko: str, *ranges: tuple[int, int]) -> dict[str, Any]:
    return {"en": en, "ko": ko, "ranges": ranges, "decimals": [0] * len(ranges)}


def _base(name: str, ko: str, kind: str, level: int) -> dict[str, Any]:
    jewellery = kind in ("Amulet", "Ring", "Belt")
    return {
        "id": name.lower().replace(" ", "-"),
        "name": name,
        "pobName": name,
        "nameKo": ko,
        "itemClass": kind,
        "slotGroup": kind if jewellery else "Weapon",
        "augmentTypes": [] if jewellery else ["weapon", "bow"],
        "equipSlots": (
            ["Ring 1", "Ring 2"]
            if kind == "Ring"
            else [kind]
            if jewellery
            else ["Weapon 1"]
        ),
        "tags": ["default", kind.lower()],
        "allowedRarities": ["NORMAL", "MAGIC", "RARE"],
        "reqLevel": level,
        "maxQuality": 20,
        "maxSockets": 0 if jewellery else 4,
        "implicits": [],
    }


def _mod(
    key: str,
    name: str,
    ko: str,
    side: str,
    tier: int,
    *lines: dict[str, Any],
    domain: str = "item",
) -> dict[str, Any]:
    return {
        "id": key,
        "domain": domain,
        "affixType": side,
        "group": key,
        "families": [key],
        "tier": tier,
        "totalTiers": 8,
        "level": 1,
        "name": name,
        "nameKo": ko,
        "tags": [],
        "spawnWeights": [["default", 1]],
        "essenceOnly": False,
        "lines": lines,
    }


def _material(key: str, name: str) -> dict[str, str]:
    return {"id": key, "name": name, "economyName": name}


@pytest.fixture
def rules_dir(tmp_path: Path) -> Path:
    ruby = _base("Ruby Ring", "루비 반지", "Ring", 8)
    fire = "+{0}% to Fire Resistance"
    fire_ko = "화염 저항 +{0}%"
    ruby["implicits"] = [{"id": "ruby-fire", "lines": [_line(fire, fire_ko, (20, 30))]}]
    rules = {
        "schemaVersion": 1,
        "game": "poe2",
        "clientVersion": "1.0.0",
        "weightModel": "binary_equal",
        "bases": [
            ruby,
            _base("Stellar Amulet", "별의 목걸이", "Amulet", 12),
            _base("Crude Bow", "조잡한 활", "Bow", 1),
            _base("Warmonger Bow", "전쟁광 활", "Bow", 77),
            _base("Thawing Charm", "해동 호신부", "Charm", 12),
            _base("Lesser Life Flask", "하급 생명력 플라스크", "Flask", 1),
        ],
        "mods": [
            *[
                {
                    **_mod(
                        prefix + "FlaskChanceRechargeOnKill1",
                        "of the Medic",
                        "의무병",
                        "Suffix",
                        1,
                        _line(
                            "{0}% Chance to gain a charge when you kill an enemy",
                            "적 처치 시 {0}%의 확률로 충전 1 획득",
                            (21, 25),
                        ),
                        domain=domain,
                    ),
                    "clientId": "FlaskChanceRechargeOnKill1",
                }
                for domain, prefix in (("flask", ""), ("charm", "charm:"))
            ],
            {
                **_mod(
                    "EssenceBow",
                    "Essence",
                    "에센스",
                    "Prefix",
                    1,
                    _line("+{0} to maximum Life", "생명력 최대치 +{0}", (30, 39)),
                ),
                "essenceOnly": True,
                "spawnWeights": [["default", 0]],
            },
            {
                **_mod(
                    "FlaskChargeGeneration5",
                    "Replenishing",
                    "보충의",
                    "Suffix",
                    1,
                    {
                        "en": "Flasks gain {0} charges per Second",
                        "ranges": [[0.57, 0.62]],
                        "decimals": [2],
                        "rolls": [{"stat": 0, "divide": 60, "decimals": 2}],
                    },
                ),
                "spawnWeights": [["bow", 0], ["default", 1]],
            },
            _mod(
                "SinglePhysicalDamage",
                "Heavy",
                "무거운",
                "Prefix",
                7,
                _line(
                    "{0}% increased Physical Damage", "물리 피해 {0}% 증가", (71, 80)
                ),
            ),
            _mod(
                "IncreasedLife3",
                "Sanguine",
                "혈액 과다의",
                "Prefix",
                6,
                _line("+{0} to maximum Life", "생명력 최대치 +{0}", (30, 39)),
            ),
            _mod(
                "FireResist4",
                "of the Kiln",
                "가마",
                "Suffix",
                5,
                _line(fire, fire_ko, (21, 25)),
            ),
            _mod(
                "ColdResist4",
                "of the Yeti",
                "설인",
                "Suffix",
                5,
                _line("+{0}% to Cold Resistance", "냉기 저항 +{0}%", (21, 25)),
            ),
            _mod(
                "AddedPhysicalDamage2",
                "Burnished",
                "윤이 나는",
                "Prefix",
                8,
                _line(
                    "Adds {0} to {1} Physical Damage to Attacks",
                    "공격 시 물리 피해 {0}~{1} 추가",
                    (2, 3),
                    (4, 6),
                ),
            ),
            _mod(
                _HYBRID,
                "Dictator's",
                "독재자의",
                "Prefix",
                1,
                _line(
                    "{0}% increased Physical Damage", "물리 피해 {0}% 증가", (75, 79)
                ),
                _line("+{0} to Accuracy Rating", "정확도 +{0}", (175, 200)),
            ),
            _mod(
                "LocalIncreasedPhysicalDamagePercent4",
                "Vicious",
                "악랄한",
                "Prefix",
                5,
                _line(
                    "{0}% increased Physical Damage", "물리 피해 {0}% 증가", (85, 109)
                ),
            ),
            _mod(
                "LocalIncreasedPhysicalDamagePercent8",
                "Merciless",
                "무자비한",
                "Prefix",
                1,
                _line(
                    "{0}% increased Physical Damage", "물리 피해 {0}% 증가", (170, 179)
                ),
            ),
            _mod(
                "LocalIncreasedAccuracy6",
                "Steady",
                "정확한",
                "Prefix",
                3,
                _line("+{0} to Accuracy Rating", "정확도 +{0}", (168, 236)),
            ),
            _mod(
                "DesecratedFire",
                "Desecrated",
                "모독된",
                "Prefix",
                1,
                _line(
                    "Adds {0} to {1} Fire Damage",
                    "화염 피해 {0}~{1} 추가",
                    (55, 65),
                    (90, 110),
                ),
                domain="desecrated",
            ),
            {
                **_mod(
                    "GenesisTreeRingMaximumElementalInfusion",
                    "of Amplification",
                    "- 증폭",
                    "Suffix",
                    1,
                    _line(
                        "+1 to maximum number of Elemental Infusions",
                        "원소 주입 최대치 +1",
                    ),
                    domain="desecrated",
                ),
                "spawnWeights": [
                    ["amulet", 0],
                    ["belt", 0],
                    ["breach_desecration", 1],
                    ["default", 0],
                ],
            },
            {
                **_mod(
                    "GenesisTreeAmuletColdDamageAsPortionOfDamage",
                    "Tul's",
                    "툴의",
                    "Prefix",
                    1,
                    _line(
                        "Gain {0}% of Physical Damage as Extra Cold Damage",
                        "물리 피해의 {0}%를 추가 냉기 피해로 획득",
                        (10, 20),
                    ),
                    domain="desecrated",
                ),
                "spawnWeights": [
                    ["ring", 0],
                    ["belt", 0],
                    ["breach_desecration", 1],
                    ["default", 0],
                ],
            },
        ],
        "currencies": [
            _material("chaos", "Chaos Orb"),
            _material("missing", "Unknown Orb"),
        ],
        "omens": [_material("whittle", "Omen of Whittling")],
        "essences": [
            {
                **_material("haste", "Essence of Haste"),
                "guaranteedModsByClass": {"Bow": "EssenceBow"},
            }
        ],
        "socketables": [
            {
                **_material("glacial", "Greater Glacial Rune"),
                "kind": "rune",
                "statsBySlot": {
                    "weapon": {
                        "en": ["Adds 9 to 15 Cold Damage"],
                        "ko": ["냉기 피해 9~15 추가"],
                    }
                },
            }
        ],
    }
    (tmp_path / "poe2.json.gz").write_bytes(gzip.compress(json.dumps(rules).encode()))
    return tmp_path


@pytest.fixture
def client(rules_dir: Path) -> Iterator[TestClient]:
    app = create_app(
        craft_rules_dir=rules_dir,
        session_store_dir=rules_dir / "sessions",
        engine_factory=lambda game: Engine(game=game, workers=1),
        item_assets=_artwork(rules_dir),
        ui_dist_dir=_make_dist(rules_dir),
    )
    with TestClient(PublicCacheHeaders(app)) as client:
        yield client


def _import(client: TestClient, text: str) -> dict[str, Any]:
    response = client.post("/api/craft/import", json={"game": "poe2", "text": text})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["ok"] and result["confidence"] in {"exact", "ambiguous"}
    return result


def test_rules_gzip_cache_and_absent_bundle(client: TestClient) -> None:
    response = client.get(_RULES, headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200
    assert response.headers["content-encoding"] == "gzip"
    assert "public" in response.headers["cache-control"]
    assert response.json()["weightModel"] == "binary_equal"
    etag = response.headers["etag"]
    cached = client.get(_RULES, headers={"If-None-Match": etag})
    assert cached.status_code == 304 and not cached.content
    assert client.get("/api/craft/poe1/rules").status_code == 404


def test_installed_poe2_rules_and_bilingual_clipboard(tmp_path: Path) -> None:
    """Exercise the exact bundle shipped with the server, including its stat templates."""
    app = create_app(session_store_dir=tmp_path / "sessions")
    with TestClient(app) as client:
        response = client.get(_RULES)
        assert response.status_code == 200, response.text[:200]
        rules = response.json()
        ruby = next(base for base in rules["bases"] if base["pobName"] == "Ruby Ring")
        assert rules["game"] == "poe2" and rules["weightModel"] == "binary_equal"
        for suffix in (".txt", ".en.txt"):
            raw = (_SAMPLES / f"poe2-rare-ring-advanced{suffix}").read_text(
                encoding="utf-8"
            )
            result = _import(client, raw)
            assert result["confidence"] == "exact", result["warnings"]
            item = result["item"]
            assert item["baseId"] == ruby["id"] and not item["lockedLines"]
            assert item["implicits"][0]["linesEn"] == ["+29% to Fire Resistance"]
            assert {m["modId"]: m["values"] for m in item["mods"]} == {
                "IncreasedLife3": [37],
                "FireResist4": [23],
            }
            bow = _import(
                client,
                (_SAMPLES / f"poe2-rare-bow-runes{suffix}").read_text(encoding="utf-8"),
            )
            assert bow["item"]["runes"] == [
                "greater-glacial-rune",
                "lesser-body-rune",
                None,
            ]
            assert not bow["item"]["lockedLines"]

        # Single description blocks can span multiple physical lines. The English
        # dagger places the value on the second line and the Korean on the first.
        for raw in (
            "Rarity: Normal\nBloodletting Dagger\nItem Level: 81\n{ Implicit Modifier }\n"
            "Ambushing Hits with this Weapon inflict Corrupted Blood on\n"
            "Hit equal to 29(21-37)% of Damage dealt",
            "희귀도: 일반\n출혈 과다 단검\n아이템 레벨: 81\n{ 고정 속성 }\n"
            "이 무기의 매복 명중이 준 피해의 29(21-37)%와 동일한\n타락한 피를 명중 시 유발",
        ):
            item = _import(client, raw)["item"]
            assert item["implicits"][0]["values"] == [[29]]
            assert not item["lockedLines"]
        focus = _import(
            client,
            """Rarity: RARE
Twig
Twig Focus
Item Level: 81
{ Desecrated Suffix Modifier "of Kurgal" (Tier: 1) }
20(15-25)% chance when collecting an Elemental Infusion to gain an
additional Elemental Infusion of the same type""",
        )
        (mod,) = focus["item"]["mods"]
        assert mod["desecrated"] and mod["values"] == [20]

        # Three different resistance variants share the same name on the clipboard.
        armour = _import(
            client,
            """Rarity: Normal
Runeforged Shrouded Mail
Item Level: 82
{ Implicit Modifier }
+24(20-25)% to Cold Resistance""",
        )
        assert (
            armour["item"]["implicits"][0]["modId"]
            == "BodyArmourImplicitColdResistance1"
        )
        sceptre = _import(
            client,
            """Rarity: Normal
Shrine Sceptre
Item Level: 82
Grants Skill: Level 12 Purity of Fire""",
        )
        variant = next(
            b
            for b in rules["bases"]
            if b["pobName"] == "Shrine Sceptre (Purity of Fire)"
        )
        assert sceptre["item"]["baseId"] == variant["id"]
        assert (
            sceptre["item"]["lockedLines"][0]["line"]
            == "Grants Skill: Level 12 Purity of Fire"
        )


def test_warping_runes_enable_only_their_own_equipment_affixes(tmp_path: Path) -> None:
    gloves = "Rarity: Rare\nTest\nTorn Gloves\nSockets: S\nItem Level: 82\n"
    line = "28(20-34)% increased Ignite Magnitude"
    affix = '{ Prefix Modifier "Katla\'s" (Tier: 2) }\n' + line
    with TestClient(create_app(session_store_dir=tmp_path / "sessions")) as client:
        for raw in (
            gloves + "Can roll Decay modifiers (rune)\n" + affix,
            "희귀도: 희귀\n장갑\n찢긴 장갑\n홈: S\n아이템 레벨: 82\n"
            "{ 룬 속성 }\n부패 속성 부여 가능\n"
            "결속됨: 플레이어에게 적용되는 비-피해 상태 이상 효과 25% 감소\n"
            "{ 접두어 속성 부여 }\n점화 강도 28(20-34)% 증가",
            gloves
            + "Rune 1: Katla's Gloom\nPrefix: {range:0.57}DecayInfluenceIgniteMagnitude1",
        ):
            result = _import(client, raw)
            assert result["confidence"] == "exact", result["warnings"]
            item = result["item"]
            assert item["runes"] == ["katlas-gloom"] and not item["lockedLines"]
            (mod,) = item["mods"]
            assert mod["modId"] == "DecayInfluenceIgniteMagnitude1"
            assert mod["values"] == [28] and mod["affixType"] == "Prefix"

        # Reuse the same cached base after Katla's Gloom. Other gloves stay untagged.
        for marker in ("", "Can roll Marksman modifiers (rune)\n"):
            result = _import(client, gloves + marker + affix)
            assert result["confidence"] == "ambiguous"
            assert not result["item"]["mods"]
            assert result["item"]["lockedLines"][0]["line"] == line

        wrong = _import(
            client,
            gloves.replace("Torn Gloves", "Warmonger Bow")
            + "Rune 1: Katla's Gloom\n"
            + affix,
        )["item"]
        assert wrong["runes"] == [None] and not wrong["mods"]
        assert [line["line"] for line in wrong["lockedLines"]] == [
            "Rune 1: Katla's Gloom",
            line,
        ]

        serle = _import(
            client,
            gloves + "+1 Suffix Modifier allowed (rune)\n"
            "{suffix}+22% to Fire Resistance\n{suffix}+23% to Cold Resistance\n"
            "{suffix}+24% to Lightning Resistance\n{suffix}+17% to Chaos Resistance",
        )["item"]
        assert serle["runes"] == ["serles-triumph"] and not serle["lockedLines"]
        assert [m["affixType"] for m in serle["mods"]] == ["Suffix"] * 4


def test_warping_and_ordinary_glove_tiers_are_independent() -> None:
    rules = CraftRulesStore().load("poe2")
    assert rules is not None
    gloves = (
        "Rarity: Rare\nTest\nTorn Gloves\nItem Level: 82\n"
        "Can roll Marksman modifiers (rune)\n"
    )
    for header, roll, expected in (
        ('"of Ruin" (Tier: 1)', "32(30-34)", "CriticalStrikeChance5"),
        ('"of the Hunt" (Tier: 3)', "20(16-21)", "MarksmanInfluenceCriticalHitChance1"),
    ):
        raw = (
            gloves
            + f"{{ Suffix Modifier {header} }}\n{roll}% increased Critical Hit Chance"
        )
        result = rules.import_item(raw)
        assert result["confidence"] == "exact", result["warnings"]
        assert [m["modId"] for m in result["item"]["mods"]] == [expected]
    ambiguous = "32% increased Critical Hit Chance"
    item = rules.import_item(gloves + ambiguous)["item"]
    assert not item["mods"] and item["lockedLines"][0]["line"] == ambiguous


def test_warping_rage_delay_recognizes_singular_roll() -> None:
    rules = CraftRulesStore().load("poe2")
    assert rules is not None
    raw = (
        "Rarity: Rare\nTest\nRusted Greathelm\nItem Level: 82\n"
        "Can roll Berserking modifiers (rune)\n"
        '{ Suffix Modifier "of the Berserker" (Tier: 2) }\n'
        "Inherent Rage loss starts 1 second later"
    )
    result = rules.import_item(raw)
    assert result["confidence"] == "exact"
    (mod,) = result["item"]["mods"]
    assert mod["modId"] == "BerserkInfluenceRageLossDelay1" and mod["values"] == [1]


def test_equipped_rune_tags_apply_to_native_affix_ids() -> None:
    rules = CraftRulesStore().load("poe2")
    assert rules is not None
    raw = (
        "Rarity: Rare\nTest\nTorn Gloves\nItem Level: 82\n"
        "Prefix: {range:1}DecayInfluenceIgniteMagnitude1"
    )
    item = rules.import_item(
        raw, equipped={"runes": ["Katla's Gloom"], "runeSockets": 1}
    )["item"]
    assert item["runes"] == ["katlas-gloom"] and not item["lockedLines"]
    assert item["mods"][0]["values"] == [34]
    missing = rules.import_item(raw)["item"]
    assert not missing["mods"]
    assert missing["lockedLines"][0]["line"] == raw.splitlines()[-1]


def test_invalid_bundle_is_not_mistaken_for_bad_input_or_absent_game(
    client: TestClient, rules_dir: Path
) -> None:
    (rules_dir / "poe2.json.gz").write_bytes(gzip.compress(b'{"schemaVersion": 2}'))
    for url in (_RULES, "/api/craft/poe2/economy"):
        assert client.get(url).status_code == 503
    assert (
        client.post(
            "/api/craft/import",
            json={"game": "poe2", "text": "Rarity: Normal\nCrude Bow"},
        ).status_code
        == 503
    )


def test_material_prices_use_rules_ids_and_skip_missing_quotes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    with market_site(monkeypatch):
        response = client.get(
            "/api/craft/poe2/economy", params={"league": "Trial League"}
        )
    assert response.status_code == 200, response.text
    data = response.json()
    assert (data["game"], data["league"]) == ("poe2", "Trial League")
    assert data["updatedAt"] and data["divineToExalted"] == 100
    assert data["prices"] == {
        "chaos": {"divine": 0.04, "exalted": 4},
        "whittle": {"divine": 0.07, "exalted": 7},
        "haste": {"divine": 0.07, "exalted": 7},
    }


def test_duplicate_exalted_quotes_leave_prices_unavailable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    with market_site(monkeypatch) as site:
        site.currency = {
            "core": {"primary": "divine", "rates": {"chaos": 25}},
            "items": [{"id": "exalted", "name": "Exalted Orb"}],
            "lines": [
                {"id": "exalted", "primaryValue": 0.01},
                {"id": "exalted", "primaryValue": 0.5},
            ],
        }
        response = client.get("/api/craft/poe2/economy")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["divineToExalted"] is None and data["updatedAt"] is None
    assert data["prices"] == {}


def test_advanced_import_preserves_implicit_and_explicit_rolls(
    client: TestClient,
) -> None:
    for ext in (".txt", ".en.txt"):
        raw = (_SAMPLES / f"poe2-rare-ring-advanced{ext}").read_text(encoding="utf-8")
        result = _import(client, raw)
        item = result["item"]
        assert result["confidence"] == "exact" and not result["warnings"]
        assert (item["baseId"], item["rarity"], item["itemLevel"]) == (
            "ruby-ring",
            "RARE",
            83,
        )
        assert item["implicits"][0]["linesEn"] == ["+29% to Fire Resistance"]
        assert item["implicits"][0]["linesKo"] == ["화염 저항 +29%"]
        assert {mod["modId"]: mod["values"] for mod in item["mods"]} == {
            "IncreasedLife3": [37],
            "FireResist4": [23],
        }


def test_normal_magic_and_basic_copy_imports(client: TestClient) -> None:
    for raw in (
        "아이템 종류: 활\n아이템 희귀도: 일반\n상급 조잡한 활\n--------\n퀄리티: +12%",
        "Item Class: Bows\nRarity: Normal\nSuperior Crude Bow\n--------\nQuality: +12%",
    ):
        normal = _import(client, raw)
        item = normal["item"]
        assert item["baseId"] == "crude-bow" and item["rarity"] == "NORMAL"
        assert item["quality"] == 12
        assert item["itemLevel"] == 82 and normal["warnings"]
    for ext in (".txt", ".en.txt"):
        magic = _import(
            client, (_SAMPLES / f"poe2-magic-ring{ext}").read_text(encoding="utf-8")
        )
        assert magic["item"]["rarity"] == "MAGIC"
        assert magic["item"]["mods"][0]["values"] == [37]
    basic = _import(
        client, (_SAMPLES / "poe2-rare-ring-normal.txt").read_text(encoding="utf-8")
    )
    assert basic["item"]["corrupted"]
    assert basic["confidence"] == "ambiguous"
    assert any("Ctrl+C" in warning and "고급 설명" in warning for warning in basic["warnings"])


@pytest.mark.parametrize(
    "raw",
    [
        "Item Class: Bows\nRarity: Rare\nSample Bow\nWarmonger Bow\n--------\n"
        "Sockets: S S S\nItem Level: 81\n--------\n"
        """{ Fractured Prefix Modifier "Dictator's" (Tier: 1) }\n"""
        "75(75-79)% increased Physical Damage\n+200(175-200) to Accuracy Rating\n"
        "{ Desecrated Prefix Modifier }\nAdds 59(55-65) to 97(90-110) Fire Damage",
        "아이템 종류: 활\n희귀도: 희귀\n고통 주문\n전쟁광 활\n--------\n"
        "홈: S S S\n아이템 레벨: 81\n--------\n"
        '{ 분열된 접두어 속성 부여 "독재자의" (등급: 1) }\n'
        "물리 피해 75(75-79)% 증가\n정확도 +200(175-200)\n"
        "{ 모독된 접두어 속성 부여 }\n화염 피해 59(55-65)~97(90-110) 추가",
    ],
    ids=["en", "ko"],
)
def test_locked_lines_and_independent_rolls(client: TestClient, raw: str) -> None:
    result = _import(client, raw + "\n--------\nAn unknown modifier")
    item = result["item"]
    assert item["sockets"] == 3
    mods = {mod["modId"]: mod for mod in item["mods"]}
    assert mods[_HYBRID]["fractured"] and mods[_HYBRID]["values"] == [75, 200]
    assert mods[_HYBRID]["affixType"] == "Prefix"
    assert mods["DesecratedFire"]["desecrated"]
    assert mods["DesecratedFire"]["values"] == [59, 97]
    assert item["lockedLines"][0]["line"] == "An unknown modifier"
    assert result["warnings"]


def test_pob_raw_import_keeps_runes_and_distinct_roll_fractions(
    client: TestClient,
) -> None:
    raw = """Rarity: RARE
Sample Band
Ruby Ring
Crafted: true
Prefix: {fractured}{range:1,0}AddedPhysicalDamage2
Item Level: 83
Implicits: 1
{range:0.9}+(20-30)% to Fire Resistance
{fractured}Adds 3 to 4 Physical Damage to Attacks"""
    item = _import(client, raw)["item"]
    assert item["implicits"][0]["linesEn"] == ["+29% to Fire Resistance"]
    (mod,) = item["mods"]
    assert mod["fractured"] and mod["values"] == [3, 4]
    bow = _import(
        client,
        "Rarity: RARE\nSample Bow\nWarmonger Bow\nItem Level: 81\nSockets: S S\n"
        "Rune: Greater Glacial Rune\nRune: None\nImplicits: 1\n"
        "{enchant}{rune}Adds 9 to 15 Cold Damage",
    )["item"]
    assert bow["sockets"] == 2 and bow["runes"][0] in {
        "glacial",
        "Greater Glacial Rune",
    }
    assert not bow["implicits"] and not bow["mods"]


def test_unique_is_not_offered_for_crafting(client: TestClient) -> None:
    raw = (_SAMPLES / "poe2-unique-amulet.en.txt").read_text(encoding="utf-8")
    response = client.post("/api/craft/import", json={"game": "poe2", "text": raw})
    assert response.status_code == 422
    assert response.json()["code"] == "unsupported_craft_item"


def test_pob_base_id_special_mod_and_quality_type_survive_import(
    client: TestClient,
) -> None:
    result = _import(
        client,
        """Rarity: RARE
Old Title
Old Base Name
Base Type Id: ruby-ring
LevelReq: 85
Quality (Life Modifiers): +14%
Implicits: 0
{fractured}{unknown}+37 to maximum Life
{tags:life}{range:0.5}+(30-39) to maximum Life""",
    )
    item = result["item"]
    assert item["itemLevel"] == 85 and item["baseId"] == "ruby-ring"
    assert item["quality"] == 14
    assert [m["values"] for m in item["mods"]] == [[35]]
    assert item["lockedLines"][-1]["fractured"] and result["warnings"]


def test_shared_native_mod_uses_the_equipped_base_domain(client: TestClient) -> None:
    for name, prefix in (("Thawing Charm", "charm:"), ("Lesser Life Flask", "")):
        result = _import(
            client,
            f"""Rarity: MAGIC
{name}
Item Level: 60
Crafted: true
Suffix: {{range:0.5}}FlaskChanceRechargeOnKill1
Implicits: 0
{{suffix}}23% Chance to gain a charge when you kill an enemy""",
        )
        assert not result["item"]["lockedLines"]
        (mod,) = result["item"]["mods"]
        assert mod["modId"] == prefix + "FlaskChanceRechargeOnKill1"
        assert mod["values"] == [23]


def test_invalid_import_request_and_missing_rules(client: TestClient) -> None:
    api = "/api/craft/import"
    raw = "Rarity: Normal\nRuby Ring"
    assert client.post(api, json={"game": "poe1", "text": raw}).status_code == 404
    assert client.post(api, json={"game": "poe2", "text": " "}).status_code == 400
    assert (
        client.post(api, json={"game": "poe2", "text": "x" * 65536}).status_code == 413
    )
    for stat in (
        "Item Level: 0",
        "Item Level: 9999",
        "{range:nan}+(30-39) to maximum Life",
    ):
        response = client.post(api, json={"game": "poe2", "text": raw + "\n" + stat})
        assert response.status_code == 422


def test_basic_copy_cannot_claim_half_an_ambiguous_hybrid(client: TestClient) -> None:
    text = "Rarity: Rare\nSample Bow\nWarmonger Bow\nItem Level: 83\n"
    lines = ["76% increased Physical Damage", "+180 to Accuracy Rating"]
    result = _import(client, text + "\n".join(lines))
    assert result["confidence"] == "ambiguous"
    assert not result["item"]["mods"]
    assert [entry["line"] for entry in result["item"]["lockedLines"]] == lines
    assert any("Ctrl+C" in warning and "고급 설명" in warning for warning in result["warnings"])


def test_first_matching_weight_and_displayed_decimal_rolls(client: TestClient) -> None:
    line = "Flasks gain 0.58(0.57-0.62) charges per Second"
    item = _import(client, f"Rarity: MAGIC\nRuby Ring\nItem Level: 82\n{line}")["item"]
    assert item["mods"][0]["values"] == [0.58]
    bow = _import(client, f"Rarity: MAGIC\nCrude Bow\nItem Level: 82\n{line}")["item"]
    assert not bow["mods"] and bow["lockedLines"][0]["line"] == line
    raw = """Rarity: RARE
Sample Ring
Ruby Ring
Item Level: 82
{tags:life}{range:0.5}+(30-39) to maximum Life
{fractured}{range:1,0}Adds (2-3) to (4-6) Physical Damage to Attacks"""
    assert [mod["values"] for mod in _import(client, raw)["item"]["mods"]] == [
        [35],
        [3, 4],
    ]


def test_numbered_socket_does_not_hide_unmapped_effects(client: TestClient) -> None:
    item = _import(
        client,
        """Rarity: RARE
Sample Bow
Warmonger Bow
Item Level: 82
Sockets: S S
Rune 2: Greater Glacial Rune
Implicits: 2
{enchant}{rune}Adds 9 to 15 Cold Damage
{rune}Unknown rune effect""",
    )["item"]
    assert item["runes"] == [None, "glacial"]
    assert [entry["line"] for entry in item["lockedLines"]] == [
        "{rune}Unknown rune effect"
    ]


def test_combined_pob_stats_do_not_add_two_extra_prefixes(client: TestClient) -> None:
    # The native engine combines 76% and 97% into a single 173% display line.
    result = _import(
        client,
        f"""Rarity: RARE
Sample Bow
Warmonger Bow
Item Level: 83
Crafted: true
Prefix: {{range:0.2}}{_HYBRID}
Prefix: {{range:0.5}}LocalIncreasedPhysicalDamagePercent4
Prefix: None
Implicits: 0
{{tags:physical_damage,damage,physical,attack}}{{prefix}}173% increased Physical Damage
{{tags:physical_damage,damage,physical,attack}}{{prefix}}+180 to Accuracy Rating
{{custom}}+180 to Accuracy Rating""",
    )
    item = result["item"]
    assert [(m["modId"], m["values"]) for m in item["mods"]] == [
        (_HYBRID, [76, 180]),
        ("LocalIncreasedPhysicalDamagePercent4", [97]),
    ]
    assert [lck["line"] for lck in item["lockedLines"]] == [
        "{custom}+180 to Accuracy Rating"
    ]


def test_rune_inferred_by_equipment_effect_and_unknown_rune_preserved(
    client: TestClient,
) -> None:
    result = _import(
        client,
        """아이템 희귀도: 일반
조잡한 활
홈: S S
아이템 레벨: 82
--------
{ 룬 속성 }
냉기 피해 9~15 추가
미식별 효과""",
    )
    assert result["item"]["runes"] == ["glacial", None]
    assert result["item"]["lockedLines"][0]["line"] == "미식별 효과"


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)
def test_import_slot_uses_native_roll_without_editing_the_build(
    client: TestClient,
) -> None:
    session = client.post("/api/sessions/new", json={"game": "poe2", "level": 90})
    assert session.status_code == 201, session.text
    url = f"/api/sessions/{session.json()['sessionId']}"
    endpoint = url + "/items/craft/import-slot"
    slot = {"slot": "Ring 1"}
    assert client.post(endpoint, json=slot).status_code == 400
    craft = {
        "base": "Ruby Ring",
        "rarity": "RARE",
        "itemLevel": 83,
        "prefixes": [{"mod": "IncreasedLife3", "range": 1}],
    }
    equipped = client.post(url + "/items/equip", json={**slot, "craft": craft})
    assert equipped.status_code == 200, equipped.text
    before = client.get(url + "/export").json()["xml"]
    response = client.post(endpoint, json=slot)
    assert response.status_code == 200, response.text
    result = response.json()
    assert (
        result["slot"] == "Ring 1"
        and result["revision"] == equipped.json()["history"]["revision"]
    )
    assert result["item"]["baseId"] == "ruby-ring"
    (mod,) = result["item"]["mods"]
    assert mod["modId"] == "IncreasedLife3" and mod["values"] == [39]
    assert client.get(url + "/export").json()["xml"] == before


def test_craft_landing_page_has_localized_server_content(client: TestClient) -> None:
    for lang, title in (
        ("en", "Crafting Manager"),
        ("ko", "크래프팅 매니저"),
        ("ja", "クラフトマネージャー"),
    ):
        page = client.get("/craft", params={"lang": lang})
        assert page.status_code == 200
        assert f"<h1>PoE 2 {title}</h1>" in page.text


def test_craft_pageview_accepts_only_the_public_section(client: TestClient) -> None:
    headers = {"Origin": "http://testserver", "X-PoB-Pageview": "1"}
    url = "/api/metrics/pageview"
    assert client.post(url, json={"page": "craft"}, headers=headers).status_code == 204
    assert (
        client.post(url, json={"page": "craft/private"}, headers=headers).status_code
        == 400
    )


def test_craft_icons_are_static_assets_outside_the_spa(tmp_path: Path) -> None:
    dist = _make_dist(tmp_path)
    icons = dist / "craft" / "poe2" / "icons"
    icons.mkdir(parents=True)
    (icons / "chaos.webp").write_bytes(b"webp-static-response")
    app = create_app(ui_dist_dir=dist, session_store_dir=tmp_path / "sessions")
    with TestClient(PublicCacheHeaders(app)) as client:
        response = client.get("/craft/poe2/icons/chaos.webp")
        assert response.headers["content-type"] == "image/webp"
        assert response.content == b"webp-static-response"
        assert "public" in response.headers["cache-control"]
        assert client.get("/craft/poe2/icons/missing.webp").status_code == 404


def test_desecrated_pob_raw_and_ko_clipboard_preserve_flag(client: TestClient) -> None:
    # PoB 원문의 {desecrated} 및 Prefix: {desecrated} 표식은 심연·일반 접사 모두 훼손 상태를 유지한다.
    pob_raw = """Rarity: RARE
Sample Bow
Warmonger Bow
Item Level: 81
Crafted: true
Prefix: {desecrated}{range:0.5}IncreasedLife3
Implicits: 0
{desecrated}Adds 59 to 97 Fire Damage"""
    pob_item = _import(client, pob_raw)["item"]
    assert not pob_item["lockedLines"]
    pob_mods = {mod["modId"]: mod for mod in pob_item["mods"]}
    assert pob_mods["DesecratedFire"]["desecrated"] is True
    assert pob_mods["DesecratedFire"]["values"] == [59, 97]
    assert pob_mods["IncreasedLife3"]["desecrated"] is True
    assert pob_mods["IncreasedLife3"]["values"] == [35]

    # 인게임 한국어 Ctrl+C의 (훼손됨) / (훼손) 표식도 훼손 상태를 보존한다.
    for mark in ("(훼손됨)", "(훼손)"):
        ko_raw = (
            "아이템 종류: 활\n아이템 희귀도: 희귀\n샘플 활\n전쟁광 활\n--------\n"
            f"아이템 레벨: 81\n--------\n화염 피해 59~97 추가 {mark}\n"
            f"생명력 최대치 +37 {mark}"
        )
        ko_item = _import(client, ko_raw)["item"]
        assert not ko_item["lockedLines"]
        ko_mods = {mod["modId"]: mod for mod in ko_item["mods"]}
        assert ko_mods["DesecratedFire"]["desecrated"] is True
        assert ko_mods["DesecratedFire"]["values"] == [59, 97]
        assert ko_mods["IncreasedLife3"]["desecrated"] is True
        assert ko_mods["IncreasedLife3"]["values"] == [37]


def test_unrevealed_desecrated_placeholder_lines_preserved_without_corrupting_mods(
    client: TestClient,
) -> None:
    # 미공개 훼손 자리 표시자 줄은 크래시·누락 없이 desecrated=True 잠금 줄로 보존된다.
    en_raw = (
        "Item Class: Rings\nRarity: Rare\nSample Ring\nRuby Ring\n--------\n"
        "Item Level: 83\n--------\n"
        '{ Prefix Modifier "Sanguine" (Tier: 6) }\n'
        "+37(30-39) to maximum Life\n"
        "Desecrated Suffix\n"
        "Desecrated Modifier\n"
        "Unrevealed"
    )
    en_result = _import(client, en_raw)
    en_item = en_result["item"]
    assert [m["modId"] for m in en_item["mods"]] == ["IncreasedLife3"]
    assert en_item["lockedLines"] == [
        {
            "line": "Desecrated Suffix",
            "fractured": False,
            "desecrated": True,
            "affixType": "Suffix",
        },
        {
            "line": "Desecrated Modifier",
            "fractured": False,
            "desecrated": True,
            "affixType": None,
        },
        {
            "line": "Unrevealed",
            "fractured": False,
            "desecrated": True,
            "affixType": None,
        },
    ]

    ko_raw = (
        "아이템 종류: 반지\n아이템 희귀도: 희귀\n샘플 반지\n루비 반지\n--------\n"
        "아이템 레벨: 83\n--------\n"
        "{ 훼손된 접두어 속성 부여 }\n"
        "훼손된 속성\n"
        "{ 훼손된 속성 }\n"
        "드러나지 않은 훼손된 속성"
    )
    ko_item = _import(client, ko_raw)["item"]
    assert not ko_item["mods"]
    assert ko_item["lockedLines"] == [
        {
            "line": "훼손된 속성",
            "fractured": False,
            "desecrated": True,
            "affixType": "Prefix",
        },
        {
            "line": "드러나지 않은 훼손된 속성",
            "fractured": False,
            "desecrated": True,
            "affixType": None,
        },
    ]


def test_breach_desecration_mods_resolve_on_matching_jewellery_only(
    client: TestClient,
) -> None:
    # 뒤바뀐 빗장뼈(breach_desecration) 속성은 대응 장신구 베이스에서만 정상 매칭된다.
    ring_raw = (
        "Item Class: Rings\nRarity: Rare\nBreach Band\nRuby Ring\n--------\n"
        "Item Level: 83\n--------\n"
        '{ Desecrated Suffix Modifier "of Amplification" (Tier: 1) }\n'
        "+1 to maximum number of Elemental Infusions"
    )
    ring_res = _import(client, ring_raw)
    assert ring_res["confidence"] == "exact" and not ring_res["item"]["lockedLines"]
    (ring_mod,) = ring_res["item"]["mods"]
    assert ring_mod["modId"] == "GenesisTreeRingMaximumElementalInfusion"
    assert ring_mod["desecrated"] is True

    amulet_raw = (
        "아이템 종류: 목걸이\n아이템 희귀도: 희귀\n균열 목걸이\n별의 목걸이\n--------\n"
        "아이템 레벨: 83\n--------\n"
        '{ 훼손된 접두어 속성 부여 "툴의" (등급: 1) }\n'
        "물리 피해의 16(10-20)%를 추가 냉기 피해로 획득"
    )
    amulet_res = _import(client, amulet_raw)
    assert amulet_res["confidence"] == "exact" and not amulet_res["item"]["lockedLines"]
    (amulet_mod,) = amulet_res["item"]["mods"]
    assert amulet_mod["modId"] == "GenesisTreeAmuletColdDamageAsPortionOfDamage"
    assert amulet_mod["values"] == [16] and amulet_mod["desecrated"] is True

    # 반지에는 목걸이 전용 균열 훼손 속성이, 활에는 장신구 균열 훼손 속성이 허용되지 않는다.
    wrong_ring = _import(
        client,
        "Rarity: RARE\nWrong Ring\nRuby Ring\nItem Level: 83\n"
        "{desecrated}Gain 16% of Physical Damage as Extra Cold Damage",
    )["item"]
    assert not wrong_ring["mods"] and len(wrong_ring["lockedLines"]) == 1

    wrong_bow = _import(
        client,
        "Rarity: RARE\nWrong Bow\nWarmonger Bow\nItem Level: 83\n"
        "{desecrated}+1 to maximum number of Elemental Infusions",
    )["item"]
    assert not wrong_bow["mods"] and len(wrong_bow["lockedLines"]) == 1


def test_economy_lookup_maps_desecration_bones_and_omens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 훼손 뼈(Abyss 거래소 분류)와 훼손 징조(Ritual 거래소 분류) 시세를 함께 조회한다.
    rules = {
        "schemaVersion": 1,
        "game": "poe2",
        "clientVersion": "1.0.0",
        "weightModel": "binary_equal",
        "bases": [_base("Ruby Ring", "루비 반지", "Ring", 8)],
        "mods": [],
        "currencies": [
            {**_material("chaos", "Chaos Orb"), "kind": "chaos"},
            {**_material("preserved-jawbone", "Preserved Jawbone"), "kind": "desecrate"},
            {
                **_material("altered-collarbone", "Altered Collarbone"),
                "kind": "desecrate",
            },
            {**_material("preserved-cranium", "Preserved Cranium"), "kind": "desecrate"},
        ],
        "omens": [
            _material("omen-of-abyssal-echoes", "Omen of Abyssal Echoes"),
            _material("omen-of-sinistral-necromancy", "Omen of Sinistral Necromancy"),
            _material("omen-of-putrefaction", "Omen of Putrefaction"),
        ],
        "essences": [],
        "socketables": [],
    }
    (tmp_path / "poe2.json.gz").write_bytes(gzip.compress(json.dumps(rules).encode()))

    payloads: dict[str, object] = {
        "leagues": [{"id": "Trial League"}],
        "Currency": {
            "core": {
                "primary": "divine",
                "rates": {"chaos": 25, "exalted": 100},
                "items": [{"id": "chaos", "name": "Chaos Orb"}],
            },
            "lines": [{"id": "chaos", "primaryValue": 0.04}],
        },
        "Abyss": {
            "core": {"primary": "divine", "rates": {"chaos": 25, "exalted": 100}},
            "items": [
                {"id": "preserved-jawbone", "name": "Preserved Jawbone"},
                {"id": "altered-collarbone", "name": "Altered Collarbone"},
                {"id": "preserved-cranium", "name": "Preserved Cranium"},
            ],
            "lines": [
                {"id": "preserved-jawbone", "primaryValue": 0.02},
                {"id": "altered-collarbone", "primaryValue": 0.6},
                {"id": "preserved-cranium", "primaryValue": 0.15},
            ],
        },
        "Ritual": {
            "core": {"primary": "divine", "rates": {"chaos": 25, "exalted": 100}},
            "items": [
                {"id": "omen-of-abyssal-echoes", "name": "Omen of Abyssal Echoes"},
                {
                    "id": "omen-of-sinistral-necromancy",
                    "name": "Omen of Sinistral Necromancy",
                },
                {"id": "omen-of-putrefaction", "name": "Omen of Putrefaction"},
            ],
            "lines": [
                {"id": "omen-of-abyssal-echoes", "primaryValue": 2.8},
                {"id": "omen-of-sinistral-necromancy", "primaryValue": 0.35},
                {"id": "omen-of-putrefaction", "primaryValue": 0.16},
            ],
        },
    }
    requested_paths: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            requested_paths.append(self.path)
            category = parse_qs(urlsplit(self.path).query).get("type", ["leagues"])[0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(payloads.get(category, {"lines": []})).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        monkeypatch.setattr(
            economy_service, "_ORIGIN", f"http://127.0.0.1:{server.server_port}"
        )
        monkeypatch.setattr(economy_service, "time", lambda: 1_800_000_000)
        try:
            app = create_app(
                craft_rules_dir=tmp_path,
                session_store_dir=tmp_path / "sessions",
                engine_factory=lambda game: Engine(game=game, workers=1),
                item_assets=_artwork(tmp_path),
                ui_dist_dir=_make_dist(tmp_path),
            )
            with TestClient(app) as local_client:
                response = local_client.get(
                    "/api/craft/poe2/economy", params={"league": "Trial League"}
                )
        finally:
            server.shutdown()
            thread.join()

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["divineToExalted"] == 100
    assert (
        "/poe2/api/economy/exchange/current/overview?league=Trial+League&type=Abyss"
        in requested_paths
    )
    assert (
        "/poe2/api/economy/exchange/current/overview?league=Trial+League&type=Ritual"
        in requested_paths
    )
    assert data["prices"] == {
        "chaos": {"divine": 0.04, "exalted": 4.0},
        "preserved-jawbone": {"divine": 0.02, "exalted": 2.0},
        "altered-collarbone": {"divine": 0.6, "exalted": 60.0},
        "preserved-cranium": {"divine": 0.15, "exalted": 15.0},
        "omen-of-abyssal-echoes": {"divine": 2.8, "exalted": 280.0},
        "omen-of-sinistral-necromancy": {"divine": 0.35, "exalted": 35.0},
        "omen-of-putrefaction": {"divine": 0.16, "exalted": 16.0},
    }
