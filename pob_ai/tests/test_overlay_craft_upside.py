"""Clipboard identity, native affix eligibility and trade comparison targets."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.web import create_app
from pob_ai.web.db_store import DbStore
from pob_ai.web.item_clipboard_normalizer import (
    AffixItem,
    ClipboardAffix,
    ItemClipboardNormalizer,
)
from pob_ai.web.overlay_craft_upside import craft_candidates

from .test_economy_lookup import market_site

_ROUTE = "/api/overlay/craft-candidates"
_WEB_ROUTE = "/api/items/craft-candidates"
_REQUEST = {
    "game": "poe2",
    "league": "Standard",
    "lang": "ko",
    "raw": """아이템 종류: 반지
희귀도: 희귀
죽음의 매듭
루비 반지
--------
아이템 레벨: 83
--------
{ 고정 속성 }
화염 저항 +29(20-30)%
--------
{ 접두어 속성 "혈액 과다의" (등급: 6) — 생명력 }
생명력 최대치 +37(30-39)
{ 접미어 속성 "가마" (등급: 5) — 화염, 저항 }
화염 저항 +23(21-25)%""",
}


@pytest.mark.skipif(
    not DbStore().has_game("poe2")
    or not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires published PoE2 data and the native engine",
)
def test_native_candidates_use_real_item_without_a_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        market_site(monkeypatch) as market,
        TestClient(create_app(session_store_dir=tmp_path)) as client,
    ):
        response = client.post(_ROUTE, json=_REQUEST)
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        data = response.json()
        assert data["eligible"] and data["baseTypeEn"] == "Ruby Ring"
        assert data["openPrefixes"] == data["openSuffixes"] == 2
        assert data["materialCost"]["league"] == "Standard"
        assert data["materialCost"]["currency"] == "exalted"
        assert data["materialCost"]["amount"] == 1
        assert data["currencyRates"]["league"] == "Standard"
        assert data["currencyRates"]["ratesToDivine"]["exalted"] == 0.01
        assert "sessionId" not in data and "raw" not in data
        assert data["synergyTag"] == "defence"
        assert data["synergyLabelKo"] and data["synergyLabelEn"]
        assert data["candidates"] == data["allCandidates"][:3]
        assert len(data["allCandidates"]) == 24
        target = data["candidates"][0]
        assert target["templateEn"] == "+#% to Chaos Resistance"
        assert target["minValue"] == 24 and target["statId"] is None
        web = client.post(
            _WEB_ROUTE, headers={"Origin": "http://testserver"}, json=_REQUEST
        )
        assert web.status_code == 200 and web.json() == data
        assert len(market.requests) == 2
        market.failed = "Currency"
        market.now += 1801
        offline = client.post(_ROUTE, json=_REQUEST)
        assert offline.status_code == 200
        held = offline.json()
        assert held["eligible"] and held["candidates"] == data["candidates"]
        assert not held["currencyRates"]["available"] and held["currencyRates"]["stale"]
        assert held["currencyRates"]["ratesToDivine"] == {}
        for raw in (
            _REQUEST["raw"] + "\n--------\n타락",
            _REQUEST["raw"].split("{")[0],
        ):
            rejected = client.post(_ROUTE, json={**_REQUEST, "raw": raw}).json()
            assert not rejected["eligible"] and rejected["unsupportedReason"]
            assert "currencyRates" not in rejected
            assert rejected["materialCost"] is None and rejected["candidates"] == []
            assert rejected["allCandidates"] == []
            assert rejected["synergyTag"] is None
            assert rejected["synergyLabelKo"] is rejected["synergyLabelEn"] is None


def test_candidate_route_rejects_browser_and_limits_native_input(
    tmp_path: Path,
) -> None:
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        for headers in ({"Origin": "http://testserver"}, {"Sec-Fetch-Site": "none"}):
            assert (
                client.post(_ROUTE, headers=headers, json=_REQUEST).status_code == 403
            )
        invalid: list[dict[str, Any]] = [
            {"league": ""},
            {"raw": []},
            {"statId": "fake"},
            {"lang": 0},
        ]
        for fields in invalid:
            assert client.post(_ROUTE, json={**_REQUEST, **fields}).status_code == 400
        assert (
            client.post(_ROUTE, json={**_REQUEST, "raw": "x" * 8200}).status_code == 413
        )
        for _ in range(5):
            result = client.post(_ROUTE, json={**_REQUEST, "game": "poe1"}).json()
            assert not result["eligible"] and result["unsupportedReason"]
        limited = client.post(_ROUTE, json=_REQUEST)
        assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
        assert limited.json()["code"] == "craft_candidates_rate_limited"


def test_web_candidate_route_enforces_same_origin(tmp_path: Path) -> None:
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        # Origin 헤더 누락·외부 출처는 403으로 차단한다.
        assert client.post(_WEB_ROUTE, json=_REQUEST).status_code == 403
        assert (
            client.post(
                _WEB_ROUTE,
                headers={"Origin": "https://evil.example"},
                json=_REQUEST,
            ).status_code
            == 403
        )
        # 동일 출처(http://testserver)에서는 정상 응답한다.
        resp = client.post(
            _WEB_ROUTE,
            headers={"Origin": "http://testserver"},
            json={**_REQUEST, "game": "poe1"},
        )
        assert resp.status_code == 200
        assert resp.json()["eligible"] is False
        assert resp.json()["allCandidates"] == []


_LIFE = ClipboardAffix(
    "Prefix",
    "Sanguine",
    6,
    ("+37(30-39) to maximum Life",),
    frozenset({"IncreasedLife3"}),
)
_FIRE = ClipboardAffix(
    "Suffix",
    "of the Kiln",
    5,
    ("+23(21-25)% to Fire Resistance",),
    frozenset({"FireResist4"}),
)
_RING = AffixItem(
    "Ruby Ring", "Ring", 83, (_LIFE, _FIRE), ("+29(20-30)% to Fire Resistance",)
)


def _read(engine: Engine, item: AffixItem) -> dict[str, Any]:
    return craft_candidates(
        engine=engine, game="poe2", league="Standard", item=item, lang="en"
    )


@pytest.mark.parametrize(
    ("item", "tag", "first"),
    [
        (_RING, "defence", "ChaosResistance"),
        (
            AffixItem(
                "Jade Amulet",
                "Amulet",
                83,
                (
                    ClipboardAffix(
                        "Prefix",
                        "Countess'",
                        None,
                        ("+49(47-50) to Spirit",),
                        frozenset({"IncreasedSpirit5"}),
                    ),
                ),
                ("+12(10-15) to Dexterity",),
            ),
            "caster",
            "GlobalIncreaseSpellSkillGemLevel",
        ),
        (
            AffixItem(
                "Jade Amulet",
                "Amulet",
                83,
                (
                    ClipboardAffix(
                        "Prefix",
                        "Ranger's",
                        None,
                        ("+400(347-450) to Accuracy Rating",),
                        frozenset({"IncreasedAccuracy8"}),
                    ),
                ),
                ("+12(10-15) to Dexterity",),
            ),
            "attack",
            "GlobalIncreaseMeleeSkillGemLevel",
        ),
        (
            replace(
                _RING,
                affixes=(
                    ClipboardAffix(
                        "Prefix",
                        "Azure",
                        None,
                        ("+28(25-34) to maximum Mana",),
                        frozenset({"IncreasedMana3"}),
                    ),
                    ClipboardAffix(
                        "Prefix",
                        "Puppeteer's",
                        None,
                        ("Minions deal 30(28-31)% increased Damage",),
                        frozenset({"MinionDamage8"}),
                    ),
                ),
            ),
            "minion",
            "MinionAttackSpeedAndCastSpeed",
        ),
    ],
)
def test_verified_explicit_affixes_rank_all_comparable_options(
    poe2_engine: Engine, item: AffixItem, tag: str, first: str
) -> None:
    result = _read(poe2_engine, item)
    assert result["eligible"] and result["synergyTag"] == tag
    assert result["synergyLabelKo"] and result["synergyLabelEn"]
    options = result["allCandidates"]
    assert len(options) == 24 and options[:3] == result["candidates"]
    assert options[0]["group"] == first
    assert len({o["templateEn"] for o in options}) == len(options)
    assert len({o["id"] for o in options}) == len(options)
    for option in options:
        assert option["templateEn"].count("#") == 1
        assert option["scope"] == "explicit"
        assert 0 < option["minValue"] <= option["maxValue"]
        assert option["group"] not in {
            "BaseSpirit",
            "AllAttributes",
            "CriticalStrikeChance",
            "RemnantPickupRadiusIncrease",
            "RemnantGrantEffectTwiceChance",
            "SpellManaCostEfficiency",
        }
        if item.kind == "Amulet":
            assert option["group"] != "Dexterity"
    if tag == "caster":
        assert options[0]["minValue"] == options[0]["maxValue"] == 3
    if tag == "minion":
        assert all(o["group"] not in {"MinionDamage", "IncreasedMana"} for o in options)


def test_available_mods_fit_the_same_ring_and_keep_absolute_tiers(
    poe2_engine: Engine,
) -> None:
    original = poe2_engine.save_xml()
    result = _read(poe2_engine, replace(_RING, item_level=40))
    assert result["eligible"] and result["unsupportedReason"] is None
    assert result["materialCost"]["league"] == "Standard"
    assert (result["openPrefixes"], result["openSuffixes"]) == (2, 2)
    options = result["candidates"]
    assert len(options) == 3
    assert options[0] == {
        "id": "ChaosResist2",
        "group": "ChaosResistance",
        "side": "suffix",
        "tier": 5,
        "tierCount": 6,
        "requiredLevel": 30,
        "scope": "explicit",
        "templateEn": "+#% to Chaos Resistance",
        "minValue": 8,
        "maxValue": 11,
        "unitSuffix": "%",
        "labelKo": "카오스 저항",
        "labelEn": "Chaos Resistance",
        "statId": None,
    }
    assert options == result["allCandidates"][:3]
    assert 3 < len(result["allCandidates"]) <= 24
    for option in result["allCandidates"]:
        assert option["group"] not in ("IncreasedLife", "FireResistance")
        assert option["requiredLevel"] <= 40
        craft: dict[str, list[dict[str, Any]]] = {
            "prefixes": [{"mod": "IncreasedLife3"}],
            "suffixes": [{"mod": "FireResist4"}],
        }
        side = option["side"] + "es"
        craft[side].append({"mod": option["id"], "range": 0})
        checked = poe2_engine.affixes(
            {"base": "Ruby Ring", "itemLevel": 40, **craft}, slot="Ring 1"
        )
        assert checked[side]["used"] == 2 and not checked["item"]["unsupportedLines"]
        line = option["templateEn"].replace("#", str(option["minValue"]))
        assert line in checked["item"]["explicits"]
    assert poe2_engine.save_xml() == original


def test_full_prefixes_exclude_a_matching_rarity_suffix_and_implicit(
    poe2_engine: Engine,
) -> None:
    mana = ClipboardAffix(
        "Prefix",
        "Azure",
        None,
        ("+28(25-34) to maximum Mana",),
        frozenset({"IncreasedMana3"}),
    )
    rarity = ClipboardAffix(
        "Prefix",
        "Magpie's",
        None,
        ("9(8-11)% increased Rarity of Items found",),
        frozenset({"ItemFoundRarityIncreasePrefix1"}),
    )
    hybrid = ClipboardAffix(
        "Suffix",
        "of the Hearth",
        1,
        ("20(18-22)% increased Mana Regeneration Rate", "15% increased Light Radius"),
        frozenset({"LightRadiusAndManaRegeneration3"}),
    )
    item = replace(_RING, affixes=(_LIFE, mana, rarity, hybrid))
    result = _read(poe2_engine, item)
    assert result["eligible"]
    assert (result["openPrefixes"], result["openSuffixes"]) == (0, 2)
    assert result["synergyTag"] == "caster"
    assert [mod["group"] for mod in result["candidates"]] == [
        "GlobalIncreaseSpellSkillGemLevel",
        "SpellCriticalStrikeChance",
        "SpellCriticalStrikeMultiplier",
    ]
    assert all(mod["side"] == "suffix" for mod in result["allCandidates"])
    assert all(
        mod["group"]
        not in {"ItemFoundRarityIncrease", "FireResistance", "ManaRegeneration"}
        for mod in result["allCandidates"]
    )
    cold = replace(
        _FIRE,
        name="of the Yeti",
        lines=("+23(21-25)% to Cold Resistance",),
        mod_ids=frozenset({"ColdResist4"}),
    )
    full = _read(poe2_engine, replace(item, affixes=(*item.affixes, _FIRE, cold)))
    assert not full["eligible"] and not full["candidates"]
    assert full["allCandidates"] == [] and full["synergyTag"] is None
    assert full["prefixUsed"] == full["suffixUsed"] == 3
    assert full["openPrefixes"] == full["openSuffixes"] == 0


def test_inconsistent_advanced_evidence_never_offers_a_candidate(
    poe2_engine: Engine,
) -> None:
    for item in (
        replace(_RING, implicit_lines=()),
        replace(_RING, item_level=35),
        replace(_RING, affixes=(_LIFE, _LIFE)),
        replace(_RING, affixes=(replace(_LIFE, side="Suffix"),)),
        replace(_RING, affixes=(replace(_LIFE, tier=1),)),
        *(
            replace(
                _RING, affixes=(replace(_LIFE, lines=(value + " to maximum Life",)),)
            )
            for value in ("+40(30-39)", "+37(20-39)", "-37(30-39)", "+37", "+(30-39)")
        ),
    ):
        result = _read(poe2_engine, item)
        assert not result["eligible"] and result["unsupportedReason"]
        assert result["candidates"] == []


@pytest.mark.skipif(not DbStore().has_game("poe2"), reason="requires published PoE2 DB")
def test_belt_header_shared_by_life_and_flask_mods_uses_the_actual_stat(
    poe2_engine: Engine,
) -> None:
    item = ItemClipboardNormalizer().normalize_affix_item(
        "poe2",
        """Item Class: Belts
Rarity: Rare
Storm Coil
Heavy Belt
--------
Item Level: 83
--------
{ Implicit Modifier }
Has 2(1-3) Charm Slots
25(20-30)% increased Stun Threshold
--------
{ Prefix Modifier "Fecund" (Tier: 1) }
+165(160-179) to maximum Life""",
    )
    assert item is not None
    result = _read(poe2_engine, item)
    assert result["eligible"] and result["prefixUsed"] == 1
    assert all(mod["group"] != "IncreasedLife" for mod in result["allCandidates"])
    assert any(
        mod["group"] == "BeltIncreasedCharmChargesGained"
        for mod in result["allCandidates"]
    )
    gain = next(
        mod
        for mod in result["allCandidates"]
        if mod["group"] == "AllFlaskChargeGeneration"
    )
    assert (gain["minValue"], gain["maxValue"], gain["unitSuffix"]) == (0.57, 0.62, "")
