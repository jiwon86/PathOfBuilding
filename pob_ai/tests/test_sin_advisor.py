"""The advisor's HTTP cards use the live engine and the ordinary editor routes."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.diagnose import combat_configuration_hints
from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.validate import damage_stat
from pob_ai.web import create_app
from pob_ai.web.item_assets import ItemAssets
from pob_ai.web.keywords import KeywordCatalog
from pob_ai.web.sin_advisor import advise
from pob_ai.web.sin_tree import node_recommendations

HAS_POE2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()


def _glossary(cache: Path) -> KeywordCatalog:
    rows = {
        "Surrounded": (
            "Surrounded",
            "포위",
            "Checks nearby enemy count.",
            "주위의 적 수를 확인합니다.",
        ),
        "Presence": ("Presence", "접근", "An area around you.", "주변의 영역입니다."),
        "Rune": ("Rune", "룬", "Socketed in equipment.", "장비에 장착합니다."),
        "MetaGem": ("Meta Gem", "메타 젬", "Holds skills.", "스킬을 연결합니다."),
        "Freeze": ("Freeze", "동결", "Freeze accumulates.", "동결이 축적됩니다."),
        "Frozen": (
            "Frozen",
            "동결",
            "Affected by [Freeze].",
            "동결의 영향을 받습니다.",
        ),
        "CriticalWeakness": (
            "Critical Weakness",
            "치명타 약화",
            "A debuff.",
            "디버프입니다.",
        ),
        "SupportGemRequirements": (
            "Support Gem Requirements",
            "보조 젬 요구사항",
            "Requirements.",
            "요구사항입니다.",
        ),
        "WeaponSetPassiveSkillPoints": (
            "Weapon Set Passive Skill Points",
            "무기 세트 패시브 스킬 포인트",
            "Points assigned to a weapon set.",
            "무기 세트에 할당하는 포인트입니다.",
        ),
        "CurrencyMaximumItemLevel": (
            "Maximum Item Level",
            "최대 아이템 레벨",
            "An item level limit.",
            "아이템의 레벨 제한입니다.",
        ),
    }

    def source(url: str) -> Any:
        if url.endswith("/keywords.min.json"):
            return {
                key: {"term": row[0], "definition": row[2]} for key, row in rows.items()
            }
        return [
            {
                "ids": ["example"],
                "English": [{"string": "[Surrounded] [Presence] [Frozen] [Freeze]"}],
            }
        ]

    def page(url: str) -> str:
        ko = "/kr/" in url
        cards = []
        for key, (en, korean, definition, translated) in rows.items():
            body = translated if ko else definition
            if key == "Frozen":
                link = '<span class="KeywordPopups" data-hover="?s=freeze">'
                body = (
                    (link + "동결</span>의 영향을 받습니다.")
                    if ko
                    else ("Affected by " + link + "Freeze</span>.")
                )
            cards.append(
                f'<a class="strong fontinSmallCaps" href="{key}">{korean if ko else en}</a><div class="fontinRegular">{body}</div>'
            )
        return "".join(cards)

    return KeywordCatalog(cache, fetch_json=source, fetch_html=page)


@pytest.fixture
def advisor_client(tmp_path: Path) -> Iterator[TestClient]:
    def catalogue(url: str, _limit: int) -> bytes:
        names = (
            "Arc",
            "Spark",
            "Jade Amulet",
            "Lightning Penetration Support",
            "Considered Casting",
            "Considered Casting II",
            "Considered Casting III",
        )
        body = {
            name: {
                "name": name,
                "release_state": "released",
                "visual_identity": {"dds_file": f"Art/2DItems/Test/{name}.dds"},
            }
            for name in names
        }
        assert url.endswith(("base_items.min.json", "uniques.min.json")), url
        return json.dumps(body).encode()

    assets = ItemAssets(cache_dir=tmp_path, fetch_bytes=catalogue)
    with TestClient(
        create_app(item_assets=assets, keywords=_glossary(tmp_path / "keywords"))
    ) as client:
        yield client


def _start(
    client: TestClient, game: str, class_name: str, skill: str
) -> tuple[str, dict[str, Any]]:
    res = client.post(
        "/api/sessions/new",
        json={
            "game": game,
            "className": class_name,
            "level": 90,
            "mainSkill": {"gems": [{"name": skill}]},
        },
    )
    assert res.status_code == 201, res.text
    route = f"/api/sessions/{res.json()['sessionId']}"
    config = client.put(
        route + "/config", json={"customMods": "+200 to all Attributes"}
    )
    assert config.status_code == 200, config.text
    return route, config.json()


def _ask(client: TestClient, route: str, prompt: str, **options: Any) -> dict[str, Any]:
    res = client.post(route + "/sin/ask", json={"prompt": prompt, **options})
    assert res.status_code == 200, res.text
    assert res.headers["cache-control"] == "no-store"
    payload = res.json()
    assert len(payload["followups"]) == 3
    assert all("_gain" not in card for card in payload["recommendations"])
    return payload


def _assert_applied_delta(
    card: dict[str, Any], before: dict[str, Any], after: dict[str, Any]
) -> None:
    before_stats, after_stats = before["stats"], after["stats"]
    for field, metric in (
        ("dpsDeltaPct", damage_stat(before_stats)),
        ("ehpDeltaPct", "TotalEHP"),
    ):
        if card[field] is not None:
            gain = (after_stats[metric] / before_stats[metric] - 1) * 100
            assert card[field] == pytest.approx(gain, abs=0.04)


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 checkout required")
def test_mechanic_cards_explain_the_game_and_track_only_the_current_build(
    advisor_client: TestClient,
    poe2_engine: Engine,
) -> None:
    poe2_engine.set_class("Ranger", "Deadeye")
    poe2_engine.set_level(90)
    poe2_engine.equip("Weapon 1", raw="Rarity: NORMAL\nDualstring Bow")
    poe2_engine.equip(
        "Helmet",
        raw="Rarity: Rare\nTest Hood\nViper Cap\n--------\nRequire 3 fewer enemies to be Surrounded",
    )
    poe2_engine.equip(
        "Body Armour",
        craft={"base": "Iron Cuirass", "itemLevel": 80},
        runes=["Legacy of Bramblejack"],
    )
    poe2_engine.set_skills(
        [{"gems": [{"name": "Lightning Arrow"}, {"name": "Defy II"}]}]
    )
    node = next(
        n for n in poe2_engine.nodes(types=["Notable"]) if n["name"] == "Paranoia"
    )
    poe2_engine.allocate(node["id"])
    code = poe2_engine.export_code()

    client = advisor_client
    imported = client.post("/api/sessions/import", json={"game": "poe2", "code": code})
    assert imported.status_code == 201, imported.text
    route = "/api/sessions/" + imported.json()["sessionId"]
    original = client.get(route + "/export").json()["xml"]
    answer = _ask(client, route, "포위가 뭐야?")
    assert answer["intent"] == "mechanic"
    (card,) = answer["recommendations"]
    assert (card["kind"], card["keywordId"], card["title"], card["titleEn"]) == (
        "mechanic",
        "Surrounded",
        "포위",
        "Surrounded",
    )
    assert (
        "3미터 범위 내에 적이 5마리 이상" in card["subtitle"]
        and "포위" in card["subtitle"]
        and card["definitionLang"] == "ko"
    )
    assert card["canApply"] is False and card["applyPayload"] == {
        "type": "open_tab",
        "tab": "config",
    }
    for actual in (
        "필요한 적 수 2",
        "3.6m",
        "미적용",
        "Paranoia",
        "장비 2개",
        "Iron Cuirass",
        "장착 스킬·보조 1개 (Defy II)",
    ):
        assert actual in card["buildContext"]
    related = _ask(client, route, answer["followups"][0])
    assert related["recommendations"][0]["keywordId"] == "Presence"
    frozen = _ask(client, route, "동결이 뭐야?")
    assert [c["keywordId"] for c in frozen["recommendations"]] == ["Freeze", "Frozen"]
    assert (
        "동결" in frozen["recommendations"][1]["subtitle"]
        and frozen["recommendations"][1]["definitionLang"] == "ko"
    )
    assert (
        _ask(client, route, "Explain Frozen mechanic")["recommendations"][0][
            "definitionLang"
        ]
        == "en"
    )
    for name, keyword_id in (
        ("Critical Weakness", "CriticalWeakness"),
        ("룬이 뭐야?", "Rune"),
        ("Explain Meta Gem", "MetaGem"),
        ("보조 젬 요구사항", "SupportGemRequirements"),
        ("무기 세트 패시브 스킬 포인트", "WeaponSetPassiveSkillPoints"),
        ("최대 아이템 레벨", "CurrencyMaximumItemLevel"),
    ):
        exact = _ask(client, route, name)
        assert exact["intent"] == "mechanic"
        assert [c["keywordId"] for c in exact["recommendations"]] == [keyword_id]
    assert client.get(route + "/export").json()["xml"] == original
    assert (
        client.put(
            route + "/config", json={"values": {"conditionSurrounded": True}}
        ).status_code
        == 200
    )
    assert (
        "수동 포위 설정 적용 중"
        in _ask(client, route, "포위?")["recommendations"][0]["buildContext"]
    )


def test_poe1_mechanic_answers_use_the_current_game_and_never_load_poe2(
    witch: Engine,
) -> None:
    def forbidden_glossary() -> dict[str, Any]:
        raise AssertionError("PoE1 must not request the PoE2 glossary")

    original = witch.save_xml()

    def ask(text: str) -> dict[str, Any]:
        return advise(witch, text, "ko", "auto", load_keywords=forbidden_glossary)

    answer = ask("포위가 뭐야?")
    assert answer["intent"] == "mechanic" and "PoE 2 전용" in answer["reply"]
    assert answer["recommendations"] == []
    shared = ask("주문 피해 억제 설명")
    (card,) = shared["recommendations"]
    assert card["keywordId"] == "SpellSuppression"
    assert "40%" in card["subtitle"] and "억제" in card["buildContext"]
    mixed = ask("방어도랑 튕겨내기 차이")
    assert "PoE 2 전용" in mixed["reply"]
    assert [entry["keywordId"] for entry in mixed["recommendations"]] == ["Armour"]
    unknown = ask("없는용어가 뭐야?")
    assert unknown["recommendations"] == [] and "PoE 1 용어집" in unknown["reply"]
    assert witch.save_xml() == original


def test_advisor_rejects_invalid_questions_before_opening_a_session(
    advisor_client: TestClient,
) -> None:
    route = "/api/sessions/missing/sin/ask"
    invalid_bodies: tuple[object, ...] = (
        [],
        {"prompt": "  "},
        {"prompt": 7},
        {"prompt": "a" * 1001},
        {"prompt": "What now?", "lang": "xx"},
        {"prompt": "What now?", "focus": []},
        {"prompt": "/cadence", "intervalSec": True},
        {"prompt": "/cadence", "intervalSec": 0},
        {"prompt": "/cadence", "intervalSec": "4"},
        {"prompt": "/cadence", "intervalSec": 10**400},
        {"prompt": "Hi", "source": "other"},
        {"prompt": "Hi", "previousCards": [{"id": "missing fields"}]},
        {
            "prompt": "Hi",
            "previousCards": [{"id": "a", "kind": "node", "title": "X"}] * 2,
        },
        {
            "prompt": "Hi",
            "previousCards": [
                {"id": str(n), "kind": "node", "title": "X"} for n in range(13)
            ],
        },
    )
    for body in invalid_bodies:
        assert advisor_client.post(route, json=body).status_code == 400
    assert advisor_client.post(route, content="{oops").status_code == 400
    assert advisor_client.post(route, json={"prompt": "a" * 1000}).status_code == 404


def test_command_menu_is_localized_and_scoped_without_a_session(
    advisor_client: TestClient,
) -> None:
    client = advisor_client
    url = "/api/sin/commands"
    for params in ({"game": "auto"}, {"lang": "ja"}):
        assert client.get(url, params=params).status_code == 400
    poe1 = client.get(url, params={"game": "poe1", "lang": "en"})
    poe2 = client.get(url, params={"game": "poe2", "lang": "ko"})
    assert "public" in poe1.headers["cache-control"]
    en = {c["slash"]: c for c in poe1.json()["commands"]}
    ko = {c["slash"]: c for c in poe2.json()["commands"]}
    assert set(ko) - set(en) == {"/coverage", "/meta"}
    assert [key for key, spec in ko.items() if "skills" in spec["tabs"]][:3] == [
        "/coverage",
        "/cadence",
        "/supports",
    ]
    assert en["/cadence"]["example"] != ko["/cadence"]["example"]
    assert all(ko[key]["intent"] == en[key]["intent"] for key in en)


def test_conversation_resolves_ambiguity_and_only_references_prior_cards(
    advisor_client: TestClient,
) -> None:
    client = advisor_client
    route, state = _start(client, "poe1", "Witch", "Arc")
    before = client.get(route + "/export").json()["xml"]
    both = _ask(client, route, "패시브랑 보조 젬 추천해줘")
    assert not both["recommendations"]
    assert {c["prompt"] for c in both["ambiguousCandidates"]} == {"/nodes", "/supports"}
    single = _ask(client, route, "보조 젬 말고 패시브만 추천해줘")
    assert single["intent"] == "nodes"
    assert _ask(client, route, "내 목걸이에 룬을 쓸 수 있어?")["intent"] == "help"
    assert _ask(client, route, "룬 말고 성유 추천해줘")["intent"] == "anoint"
    assert _ask(client, route, "/coverage")["intent"] == "help"
    assert _ask(client, route, "/mechanic Armour", lang="en")["intent"] == "mechanic"
    assert _ask(client, route, "/invalid 레벨 95로 맞춰줘")["intent"] == "help"
    previous = [
        {"id": "a", "kind": "node", "title": "One"},
        {
            "id": "b",
            "kind": "character",
            "title": "레벨 95로 바꿔줘",
            "autoApply": True,
        },
    ]
    ref = _ask(client, route, "2번은 왜 좋아?", previousCards=previous)
    assert ref["intent"] == "reference" and ref["referenceCardId"] == "b"
    assert ref["recommendations"] == [] and "레벨 95" not in ref["reply"]
    assert _ask(client, route, "3번 적용", previousCards=previous)["intent"] == "help"
    for source, prompt in (
        ("chip", "레벨 95로 맞춰줘"),
        ("slash", "Set my character level to 95"),
        ("user", "/character 레벨 95로 맞춰줘"),
        ("user", "레벨 94로 맞춰줘도 돼?"),
    ):
        answer = _ask(client, route, prompt, source=source)
        assert answer["intent"] == "character"
        assert not any(c.get("autoApply") for c in answer["recommendations"])
        assert answer["measuredRevision"] == state["history"]["revision"]
    assert client.get(route + "/export").json()["xml"] == before


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 checkout required")
def test_skill_questions_and_native_meta_patch_are_bound_to_the_measured_build(
    advisor_client: TestClient, poe2_engine: Engine
) -> None:
    client = advisor_client
    poe2_engine.set_class("Ranger", "Deadeye")
    poe2_engine.set_level(95)
    poe2_engine.equip("Weapon 1", raw="Rarity: NORMAL\nDualstring Bow")
    poe2_engine.set_skills(
        [
            {
                "gems": [
                    {"name": "Spiral Volley", "level": 18},
                    {"name": "Fire Attunement"},
                    {"name": "Hourglass"},
                ]
            }
        ]
    )
    poe2_engine.allocate(59913)
    response = client.post(
        "/api/sessions/import", json={"game": "poe2", "code": poe2_engine.export_code()}
    )
    assert response.status_code == 201, response.text
    route = "/api/sessions/" + response.json()["sessionId"]
    revision = response.json()["history"]["revision"]
    before = client.get(route + "/export").json()["xml"]
    for prompt, options, seconds in (
        ("4초마다 쓰면?", {}, 4),
        ("What if I use it every 2.5 seconds?", {}, 2.5),
        ("/cadence 4", {"source": "slash"}, 4),
        ("/cadence", {"intervalSec": 8}, 8),
        ("모래시계 효율은?", {}, None),
    ):
        answer = _ask(client, route, prompt, **options)
        assert answer["intent"] == "cadence", (prompt, answer)
        assert answer["measuredRevision"] == revision
        data = answer["recommendations"][0]["cadenceData"]
        assert data["requestedIntervalSec"] == seconds
        assert data["effectiveIntervalSec"] == max(data["cooldownSec"], seconds or 0)
        assert data["ignite"]["maxUptime"] < 1
    for prompt in ("/cadence 0", "/cadence -2", "4초마다 쓰면? 8초마다 쓰면?"):
        assert _ask(client, route, prompt)["intent"] == "help"
    coverage = _ask(client, route, "내 스킬 뻥딜이야?")
    assert coverage["intent"] == "coverage"
    assert coverage["recommendations"][0]["coverageData"]["skill"] == "Spiral Volley"
    meta = _ask(client, route, "/meta", source="chip")
    assert client.get(route + "/export").json()["xml"] == before
    card = next(c for c in meta["recommendations"] if c["title"] == "Sniper's Mark")
    patch = {**card["applyPayload"], "expectedRevision": meta["measuredRevision"]}
    assert patch["support"] is False and patch["expectedRevision"] == revision
    applied = client.patch(route + "/skills/gem", json=patch)
    assert applied.status_code == 200, applied.text
    group = applied.json()["skills"]["groups"][patch["group"] - 1]
    assert group["gems"][patch["index"] - 1]["name"] == card["title"]
    stale = client.patch(route + "/skills/gem", json=patch)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_revision"


@pytest.mark.parametrize(
    ("game", "class_name", "skill"),
    [
        ("poe1", "Witch", "Arc"),
        pytest.param(
            "poe2",
            "Sorceress",
            "Spark",
            marks=pytest.mark.skipif(not HAS_POE2, reason="PoB2 checkout required"),
        ),
    ],
)
def test_advisor_overview_measures_nodes_and_supports_without_editing_the_build(
    advisor_client: TestClient,
    game: str,
    class_name: str,
    skill: str,
) -> None:
    client = advisor_client
    route, original = _start(client, game, class_name, skill)
    export = client.get(route + "/export").json()["xml"]

    payload = _ask(client, route, "지금 딜을 어떻게 올릴까?")
    assert (payload["intent"], payload["goal"]) == ("overview", "dps")
    assert "EHP(유효체력)" in payload["reply"]
    metric = damage_stat(original["stats"])
    assert payload["summary"]["damage"] == pytest.approx(original["stats"][metric])
    assert payload["summary"]["ehp"] == pytest.approx(original["stats"]["TotalEHP"])
    cards = payload["recommendations"]
    node = next(card for card in cards if card["kind"] == "node")
    support = next(card for card in cards if card["kind"] == "support")
    assert node["canApply"] and support["canApply"]
    for card in (node, support):
        assert card["evidence"]["sources"] and card["evidence"]["limitations"]
        assert "_gain" not in card
    assert client.get(route + "/export").json()["xml"] == export

    patch = support["applyPayload"]
    assert patch["type"] == "patch_gem" and patch["group"] == 1 and patch["index"] == 2
    result = client.patch(route + "/skills/gem", json=patch)
    assert result.status_code == 200, result.text
    assert result.json()["skills"]["groups"][0]["gems"][1]["supported"] is True
    _assert_applied_delta(support, original, result.json())
    assert (
        client.patch(
            route + "/skills/gem", json={"group": 1, "index": 2, "name": None}
        ).status_code
        == 200
    )

    result = client.post(route + "/tree/allocate", json=node["applyPayload"])
    assert result.status_code == 200, result.text
    acquired = set(result.json()["tree"]["allocatedIds"]) - set(
        original["tree"]["allocatedIds"]
    )
    assert acquired == set(node["pathIds"])
    _assert_applied_delta(node, original, result.json())


def test_advisor_keeps_a_keystone_even_if_refunding_it_raises_dps(
    witch: Engine,
) -> None:
    bond = next(
        node["id"]
        for node in witch.nodes(types=["Keystone"])
        if node["name"] == "Ancestral Bond"
    )
    witch.allocate(bond)
    comparison = witch.what_if([{"removeNodes": [bond]}], stats=["CombinedDPS"])
    assert (
        comparison["results"][0]["stats"]["CombinedDPS"]
        > comparison["base"]["stats"]["CombinedDPS"]
    )

    cards = node_recommendations(witch, "dps", "en", limit=100)
    assert not any(
        card["applyPayload"] == {"type": "deallocate_node", "nodeId": bond}
        for card in cards
    )


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 checkout required")
def test_advisor_protects_allocated_ascendancy_notables_and_keeps_legal_edits(
    poe2_engine: Engine,
) -> None:
    poe2_engine.set_class("Sorceress", "Stormweaver")
    poe2_engine.set_level(90)
    poe2_engine.set_skills([{"gems": [{"name": "Spark"}]}])
    poe2_engine.set_config({"conditionEnemyShocked": True, "ShockStacks": 1})
    ascendancy = {
        node["name"]: node["id"] for node in poe2_engine.nodes(ascendancy="Stormweaver")
    }
    strike_twice = ascendancy["Strike Twice"]
    apocalypse = next(
        node["id"]
        for node in poe2_engine.nodes(types=["Notable"])
        if node["name"] == "Apocalypse"
    )
    poe2_engine.allocate(strike_twice)
    poe2_engine.allocate(apocalypse)
    original = poe2_engine.save_xml()

    comparison = poe2_engine.what_if(
        [{"removeNodes": [strike_twice]}], stats=["CombinedDPS"]
    )
    assert (
        comparison["results"][0]["stats"]["CombinedDPS"]
        > comparison["base"]["stats"]["CombinedDPS"]
    )

    cards = node_recommendations(poe2_engine, "dps", "en", limit=100)
    moves = {(card["applyPayload"]["type"], card["nodeId"]) for card in cards}
    assert ("deallocate_node", strike_twice) not in moves
    assert ("deallocate_node", apocalypse) in moves
    assert ("allocate_node", ascendancy["Constant Gale"]) in moves
    assert poe2_engine.save_xml() == original


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 checkout required")
def test_advisor_does_not_trade_mana_recoup_for_more_life_regen(
    poe2_engine: Engine,
) -> None:
    poe2_engine.set_class("Sorceress", "Stormweaver")
    poe2_engine.set_level(94)
    poe2_engine.set_skills([{"gems": [{"name": "Spark"}]}])
    poe2_engine.set_config({}, custom_mods="Regenerate 100 Life per second")
    adverse_growth = next(
        node["id"]
        for node in poe2_engine.nodes(types=["Notable"])
        if node["name"] == "Adverse Growth"
    )
    poe2_engine.allocate(adverse_growth)

    comparison = poe2_engine.what_if(
        [{"removeNodes": [adverse_growth]}],
        stats=["LifeRegenRecovery", "ManaRecoup"],
    )
    before = comparison["base"]["stats"]
    after = comparison["results"][0]["stats"]
    assert after["LifeRegenRecovery"] > before["LifeRegenRecovery"]
    assert after["ManaRecoup"] < before["ManaRecoup"]

    cards = node_recommendations(poe2_engine, "sustain", "en", limit=100)
    assert not any(
        card["applyPayload"] == {"type": "deallocate_node", "nodeId": adverse_growth}
        for card in cards
    )


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 checkout required")
def test_advisor_does_not_refund_a_passive_with_a_dormant_combat_condition(
    poe2_engine: Engine,
) -> None:
    poe2_engine.set_class("Sorceress", "Stormweaver")
    poe2_engine.set_level(94)
    poe2_engine.set_skills([{"gems": [{"name": "Spark"}]}])
    poe2_engine.set_config({"conditionFullLife": True})
    barrage = next(
        node["id"]
        for node in poe2_engine.nodes(types=["Notable"])
        if node["name"] == "Final Barrage"
    )
    poe2_engine.allocate(barrage)

    low_life = {"conditionFullLife": False, "conditionLowLife": True}
    comparison = poe2_engine.what_if(
        [
            {"removeNodes": [barrage]},
            {"config": low_life},
            {"config": low_life, "removeNodes": [barrage]},
        ],
        stats=["CombinedDPS"],
    )
    refunded, low, low_refunded = (
        result["stats"]["CombinedDPS"] for result in comparison["results"]
    )
    assert refunded > comparison["base"]["stats"]["CombinedDPS"]
    assert low_refunded < low

    cards = node_recommendations(poe2_engine, "dps", "en", limit=100)
    assert not any(
        card["applyPayload"] == {"type": "deallocate_node", "nodeId": barrage}
        for card in cards
    )


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 checkout required")
def test_advisor_explains_inactive_native_shock_stacks(
    advisor_client: TestClient,
    poe2_engine: Engine,
) -> None:
    poe2_engine.set_class("Sorceress", "Stormweaver")
    poe2_engine.set_level(90)
    poe2_engine.set_skills([{"gems": [{"name": "Spark", "level": 1}]}])
    assert combat_configuration_hints(poe2_engine) == []
    strike_twice = next(
        node["id"]
        for node in poe2_engine.nodes(ascendancy="Stormweaver", types=["Notable"])
        if node["name"] == "Strike Twice"
    )
    poe2_engine.allocate(strike_twice)
    # The native count can say two even though no shock is applied to the target.
    poe2_engine.set_config({"ShockStacks": 2})
    code = poe2_engine.export_code()

    client = advisor_client
    imported = client.post("/api/sessions/import", json={"game": "poe2", "code": code})
    assert imported.status_code == 201, imported.text
    baseline = imported.json()
    route = f"/api/sessions/{baseline['sessionId']}"
    xml = client.get(route + "/export").json()["xml"]

    answer = _ask(client, route, "빌드 약점 진단해 줘")
    card = next(
        card
        for card in answer["recommendations"]
        if card["title"] == "감전 중첩 전투 설정"
    )
    assert "감전 0중첩" in card["subtitle"] and "실제로" in card["subtitle"]
    assert not card["canApply"] and card["applyPayload"] == {
        "type": "open_tab",
        "tab": "config",
    }

    diagnosis = client.get(route + "/diagnose")
    assert diagnosis.status_code == 200, diagnosis.text
    (hint,) = diagnosis.json()["configuration_hints"]
    assert hint["current_stacks"] == 0 and hint["compared_stacks"] == 2
    assert client.get(route + "/export").json()["xml"] == xml
    comparison = _ask(client, route, "/config", source="slash", lang="ko")
    offered = next(
        c for c in comparison["recommendations"] if c["title"] == card["title"]
    )
    assert offered["canApply"] and not offered.get("autoApply")
    assert offered["applyPayload"] == {
        "type": "patch_config",
        "values": hint["test_config"],
    }
    assert client.get(route + "/export").json()["xml"] == xml
    next_state = client.put(
        route + "/config",
        json={
            "values": offered["applyPayload"]["values"],
            "expectedRevision": comparison["measuredRevision"],
        },
    )
    assert next_state.status_code == 200, next_state.text
    metric = hint["damage_stat"]
    actual_gain = next_state.json()["stats"][metric] / baseline["stats"][metric] - 1
    assert hint["damage_gain"] == pytest.approx(actual_gain)
    assert all(
        row["title"] != card["title"]
        for row in _ask(client, route, "빌드 약점 진단해 줘")["recommendations"]
    )


@pytest.mark.parametrize(
    ("game", "class_name", "skill"),
    [
        ("poe1", "Witch", "Arc"),
        pytest.param(
            "poe2",
            "Sorceress",
            "Spark",
            marks=pytest.mark.skipif(not HAS_POE2, reason="PoB2 checkout required"),
        ),
    ],
)
def test_advisor_diagnoses_and_applies_the_measured_anoint(
    advisor_client: TestClient,
    game: str,
    class_name: str,
    skill: str,
) -> None:
    client = advisor_client
    route, _ = _start(client, game, class_name, skill)
    audit = _ask(client, route, "Diagnose my damage and defence")
    assert (audit["intent"], audit["goal"]) == ("diagnose", "balanced")
    assert audit["summary"]["cautionCount"]
    assert all(
        card["kind"] == "insight" and not card["canApply"]
        for card in audit["recommendations"]
    )
    assert any(card["severity"] == "info" for card in audit["recommendations"])
    sustain = _ask(client, route, "마나 회복에 맞는 보조 젬은?")
    assert (sustain["intent"], sustain["goal"]) == ("supports", "sustain")
    assert not _ask(client, route, "Which amulet anoint?")["recommendations"]
    assert (
        client.post(
            route + "/items/equip",
            json={"slot": "Amulet", "anoint": "Heart of Thunder"},
        ).status_code
        == 400
    )

    raw = "Rarity: RARE\nTest Amulet\nAmber Amulet\nImplicits: 0\n+31 to maximum Life"
    equipped = client.post(route + "/items/equip", json={"slot": "Amulet", "raw": raw})
    assert equipped.status_code == 200, equipped.text
    before = equipped.json()
    payload = _ask(client, route, "화력 성유 추천", lang="en", focus="ehp")
    assert (payload["intent"], payload["goal"], payload["mood"]) == (
        "anoint",
        "ehp",
        "recommend",
    )
    assert payload["reply"].startswith("With your current settings")
    card = payload["recommendations"][0]
    assert card["kind"] == "anoint" and card["canApply"]
    result = client.post(route + "/items/equip", json=card["applyPayload"])
    assert result.status_code == 200, result.text
    _assert_applied_delta(card, before, result.json())
    item = client.get(route + "/items/Amulet").json()["slot"]["item"]
    assert item["anoints"] == [card["title"]]
    assert "+31 to maximum Life" in item["raw"]
