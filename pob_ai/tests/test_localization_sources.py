from typing import Any

import pytest

from pob_ai.games import GameId
from pob_ai.web.localization_sources import (
    LocalizationSourceError,
    build_online_dictionary,
)


def _group(group: str, *entries: dict[str, Any]) -> dict[str, Any]:
    return {"result": [{"id": group, "entries": list(entries)}]}


def _fetch_from(responses: dict[str, Any], url: str) -> Any:
    for suffix, response in responses.items():
        if url.endswith(suffix):
            return response
    raise ValueError("source unavailable")


def test_poe2_uses_stable_trade_ids_and_exported_gem_names() -> None:
    giant = "explicit.stat_2422708892|32349"
    support = "explicit.stat_448592698|42"
    cold_resist = "explicit.stat_4220027924"
    fire_damage = "explicit.stat_709508406"
    crit = "explicit.stat_710000000"
    responses = {
        "www.pathofexile.com/api/trade2/data/stats": _group(
            "explicit",
            {
                "id": giant,
                "text": "Passives in Radius of Giant's Blood can be Allocated",
            },
            {"id": support, "text": "+# to Level of all Shockchain Arrow Skills"},
            {"id": cold_resist, "text": "+#% to Cold Resistance"},
            {"id": fire_damage, "text": "Adds # to # Fire Damage"},
            {"id": crit, "text": "Always Critically Strikes."},
        ),
        "poe.kakaogames.com/api/trade2/data/stats": _group(
            "explicit",
            {"id": fire_damage, "text": "화염 피해 #~# 추가"},
            {"id": cold_resist, "text": "냉기 저항 +#%"},
            {"id": support, "text": "모든 감전연쇄 화살 스킬 레벨 +#"},
            {"id": giant, "text": "반경 거인의 피 내 패시브 스킬 할당 가능"},
            {"id": crit, "text": "항상 치명타."},
        ),
        "www.pathofexile.com/api/trade2/data/static": _group(
            "Currency", {"id": "divine", "text": "Divine Orb"}
        ),
        "poe.kakaogames.com/api/trade2/data/static": _group(
            "Currency", {"id": "divine", "text": "신성한 오브"}
        ),
        "www.pathofexile.com/api/trade2/data/items": _group(
            "gem", {"type": "Spark"}, {"type": "Fireball"}
        ),
        "poe.kakaogames.com/api/trade2/data/items": _group(
            "gem", {"type": "화염구"}, {"type": "전기불꽃"}
        ),
        "/poe2/dict/gems.json": {"전기불꽃": "Spark"},
        "/poe2/dict/gem-descriptions.json": {
            "[Lightning|번개]를 발사합니다.\n적을 감전시킵니다.": [
                "Fires [Lightning|lightning].\r\nShocks enemies.",
                "Casts lightning.\nShocks enemies.",
            ],
        },
        "/poe2/dict/gem-labels.json": {
            "재빠른 재장전": "Nimble Reload",
            "기존 스탯을 덮어쓰지 않는 번역": "always   critically strikes",
        },
        "/poe2/dict/items.json": {
            "이전 이름": "Divine Orb",
            "진홍색 목걸이": "Crimson Amulet",
        },
        "/poe2/classes.json": {
            "classes": [
                {
                    "name": {"en": "Sorceress", "kr": "소서리스"},
                    "ascendancies": [{"name": {"en": "Stormweaver", "kr": "스톰위버"}}],
                }
            ],
        },
    }

    result = build_online_dictionary("poe2", lambda url: _fetch_from(responses, url))

    assert result["sources"] == ["kakao-trade2", "poe-game-data-ko"]
    assert {
        "poe-game-data-ko/passives",
        "poe-game-data-ko/dict/uniques",
        "poe-game-data-ko/dict/stats",
    } <= set(result["unavailableSources"])
    assert result["gems"] == {"Spark": "전기불꽃"}
    assert result["items"] == {
        "Divine Orb": "신성한 오브",
        "Crimson Amulet": "진홍색 목걸이",
    }
    assert result["classes"]["Stormweaver"] == "스톰위버"
    assert result["nodesById"] == {
        "32349": {"name": "거인의 피", "en": "Giant's Blood"}
    }
    assert result["statTemplates"] == [
        {
            "en": "+# to Level of all Shockchain Arrow Skills",
            "ko": "모든 감전연쇄 화살 스킬 레벨 +#",
        },
        {"en": "+#% to Cold Resistance", "ko": "냉기 저항 +#%"},
    ]
    assert result["exactStats"] == {
        "Passives in Radius of Giant's Blood can be Allocated": "반경 거인의 피 내 패시브 스킬 할당 가능",
        "Always Critically Strikes.": "항상 치명타.",
        "Fires lightning. Shocks enemies.": "번개를 발사합니다.\n적을 감전시킵니다.",
        "Casts lightning. Shocks enemies.": "번개를 발사합니다.\n적을 감전시킵니다.",
        "Nimble Reload": "재빠른 재장전",
    }


def test_poe1_reuses_gem_exports_for_paired_active_and_support_text() -> None:
    en_url = "https://repoe-fork.github.io/gems.min.json"
    ko_url = "https://repoe-fork.github.io/Korean/gems.min.json"
    responses = {
        en_url: {
            "Storm": {
                "display_name": "Storm",
                "active_skill": {"id": "storm", "description": "Unleashes a storm."},
            },
            "TestStorm": {
                "base_item": {"experience_type": "GemProgressionPlayTest"},
                "active_skill": {
                    "id": "test_storm",
                    "description": "Unleashes a storm.",
                },
            },
            "Chorus": {
                "display_name": "Chorus Support",
                "is_support": True,
                "support_gem": {
                    "support_text": "Supports skills that hit.\nCannot support minions."
                },
            },
            "Replaced": {"active_skill": {"id": "old", "description": "Old skill."}},
        },
        ko_url: {
            "Chorus": {
                "display_name": "합창 보조",
                "is_support": True,
                "support_gem": {
                    "support_text": "적중하는 스킬에 적용됩니다.\n소환수를 보조할 수 없습니다."
                },
            },
            "Storm": {
                "display_name": "폭풍",
                "active_skill": {"id": "storm", "description": "폭풍을 일으킵니다."},
            },
            "TestStorm": {
                "active_skill": {
                    "id": "test_storm",
                    "description": "시험용 폭풍을 일으킵니다.",
                },
            },
            "Replaced": {"active_skill": {"id": "new", "description": "새로운 스킬."}},
        },
    }
    fetched: list[str] = []

    def fetch(url: str) -> Any:
        fetched.append(url)
        return _fetch_from(responses, url)

    result = build_online_dictionary("poe1", fetch)

    assert fetched.count(en_url) == fetched.count(ko_url) == 1
    assert result["sources"] == ["repoe-korean"]
    assert result["gems"] == {"Storm": "폭풍", "Chorus Support": "합창 보조"}
    assert result["exactStats"] == {
        "Unleashes a storm.": "폭풍을 일으킵니다.",
        "Supports skills that hit. Cannot support minions.": "적중하는 스킬에 적용됩니다.\n소환수를 보조할 수 없습니다.",
    }


def test_poe1_rejects_changed_tree_ids_and_preserves_reordered_stat_slots() -> None:
    tree = "/passive_skill_trees/Default.min.json"
    stats = "/stat_translations.min.json"

    def rule(text: str) -> dict[str, Any]:
        return {
            "condition": [{}, {}],
            "format": ["#", "#"],
            "index_handlers": [[], []],
            "string": text,
        }

    responses = {
        "repoe-fork.github.io" + tree: {
            "passives": {
                "6": {"hash": 6, "id": "twin_terrors1030", "name": "Twin Terrors"},
                "7": {"hash": 7, "id": "old_passive", "name": "Old Passive"},
            }
        },
        "repoe-fork.github.io/Korean" + tree: {
            "passives": {
                "7": {"hash": 7, "id": "new_passive", "name": "신규 패시브"},
                "6": {"hash": 6, "id": "twin_terrors1030", "name": "쌍수의 공포"},
            }
        },
        "repoe-fork.github.io" + stats: [
            {
                "ids": ["fire_min", "fire_max"],
                "English": [rule("Adds {0} to {1} Fire Damage")],
            },
            {
                "ids": ["cold_min", "cold_max"],
                "English": [rule("Adds {0} to {1} Cold Damage")],
            },
        ],
        "repoe-fork.github.io/Korean" + stats: [
            {
                "ids": ["cold_min", "cold_max"],
                "Korean": [rule("냉기 피해 {1}~{0} 추가")],
            },
            {
                "ids": ["fire_min", "fire_max"],
                "Korean": [rule("화염 피해 {0}~{1} 추가")],
            },
        ],
    }

    result = build_online_dictionary("poe1", lambda url: _fetch_from(responses, url))

    assert result["sources"] == ["repoe-korean"]
    assert result["nodesById"] == {"6": {"name": "쌍수의 공포", "en": "Twin Terrors"}}
    assert result["statTemplates"] == [
        {"en": "Adds # to # Fire Damage", "ko": "화염 피해 #~# 추가"},
        {"en": "Adds # to # Cold Damage", "ko": "냉기 피해 {1}~{0} 추가"},
    ]


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_exported_stats_keep_numeric_identity_across_order_and_lines(
    game: GameId,
) -> None:
    def export(file: str) -> str:
        return f"/poe-game-data/master/{game}/{file}.json"

    trap = "#% increased Movement Speed for # seconds on Throwing a Trap"
    responses = {
        export("dict/stats"): {
            "덫 투척 시 #초 동안 이동 속도 #% 증가": "{1}% increased Movement Speed for {0} seconds on Throwing a Trap",
            "방어도 +#": "+{0} to Armour",
            "화염 피해 #~# 추가": "Adds {0} to {1} Fire Damage",
            "에너지 보호막 #\n#초 동안 피해 #% 증가": "Gain {0} Energy Shield\n{2}% increased Damage for {1} seconds",
            "에너지 보호막 +#": "Gain {0} Energy Shield",
            "#초 이상 변신 후\n비전 쇄도 획득": "Gain Arcane Surge after\nShapeshifting for at least {0} seconds",
            "반복된 # 및 #": "Repeated {0} and {0}",
            "건너뛴 # 및 #": "Skipped {0} and {2}",
            "수치 누락 # 및 #": "Missing {0}",
            "모호한 공격력 #% 증가": "{0}% increased Hit Damage",
            "모호한 적중 피해 #% 증가": "{0}% increased Hit Damage",
        },
        export("stat-variants"): {
            "공격 속도 +#%": ["+{0}% Attack Speed", "+{0}% increased Attack Speed"],
        },
        export("stats-extra"): {"항상 치명타": "Always Critically Strikes"},
        export("composed"): {"인화성 부여": "Applies Flammability"},
        export("dict/currency"): {
            "지혜의 두루마리": ["Scroll of Wisdom", "Wisdom Scroll"]
        },
        export("dict/gems"): {"전기불꽃": "Spark"},
        export("dict/items"): {"짧은 활": "Short Bow"},
        export("dict/uniques"): {"황금테": "Goldrim"},
    }
    if game == "poe2":
        responses[export("dict/augment-stats")] = {
            "무도 무기: 화염 피해 #~# 추가": "Martial Weapon: Adds {0} to {1} Fire Damage",
        }
        responses[export("skill-stat-variants")] = {
            "치명타 확률 #% 증가": ["{0}% increased Critical Hit Chance"]
        }

    result = build_online_dictionary(game, lambda url: _fetch_from(responses, url))
    templates = {row["en"]: row["ko"] for row in result["statTemplates"]}

    assert result["sources"] == ["poe-game-data-ko"]
    assert templates[trap] == "덫 투척 시 {1}초 동안 이동 속도 {0}% 증가"
    assert templates["+# to Armour"] == "방어도 +#"
    assert templates["Adds # to # Fire Damage"] == "화염 피해 #~# 추가"
    assert templates["Gain # Energy Shield\n#% increased Damage for # seconds"] == (
        "에너지 보호막 {0}\n{2}초 동안 피해 {1}% 증가"
    )
    assert templates["#% increased Damage for # seconds"] == "{1}초 동안 피해 {0}% 증가"
    assert templates["Gain # Energy Shield"] == "에너지 보호막 +#"
    assert templates[
        "Gain Arcane Surge after\nShapeshifting for at least # seconds"
    ] == ("#초 이상 변신 후\n비전 쇄도 획득")
    assert "Gain Arcane Surge after" not in result["exactStats"]
    assert "Shapeshifting for at least # seconds" not in templates
    assert {
        "Repeated # and #",
        "Skipped # and #",
        "Missing #",
        "#% increased Hit Damage",
    }.isdisjoint(templates)
    assert (
        templates["+#% Attack Speed"]
        == templates["+#% increased Attack Speed"]
        == "공격 속도 +#%"
    )
    assert result["exactStats"] == {
        "Always Critically Strikes": "항상 치명타",
        "Applies Flammability": "인화성 부여",
    }
    assert result["items"] == {
        "Short Bow": "짧은 활",
        "Goldrim": "황금테",
        "Scroll of Wisdom": "지혜의 두루마리",
        "Wisdom Scroll": "지혜의 두루마리",
    }
    assert result["gems"] == {"Spark": "전기불꽃"}
    if game == "poe2":
        assert (
            templates["Martial Weapon: Adds # to # Fire Damage"]
            == "무도 무기: 화염 피해 #~# 추가"
        )
        assert templates["#% increased Critical Hit Chance"] == "치명타 확률 #% 증가"


def test_dictionary_fails_when_no_source_provides_a_pair() -> None:
    with pytest.raises(LocalizationSourceError, match="No Korean localization source"):
        build_online_dictionary("poe2", lambda url: _fetch_from({}, url))
