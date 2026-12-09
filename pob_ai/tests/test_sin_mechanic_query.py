"""Sin recognizes explanatory prompts without intercepting existing build actions."""

from __future__ import annotations

import pytest

from pob_ai.web.sin_mechanic_query import match_mechanics, parse_mechanic_query


_PACK = {
    "game": "poe2",
    "keywords": {
        "Surrounded": {"termEn": "Surrounded", "termKo": "포위"},
        "Shock": {"termEn": "Shock", "termKo": "감전", "aliasesEn": ["Shocks"]},
        "Deflect": {
            "termEn": "Deflect",
            "termKo": "튕겨내기",
            "aliasesEn": ["Deflecting"],
            "aliasesKo": ["굴절"],
        },
        "Armour": {"termEn": "Armour", "termKo": "방어도"},
        "Evasion": {"termEn": "Evasion", "termKo": "회피"},
        "EvasionAlt": {"termEn": "Other Defence", "aliasesEn": ["Evasion"]},
        "EvasionLore": {"termEn": "Ancient Evasion", "termKo": "Evasion"},
        "Freeze": {"termEn": "Freeze", "termKo": "동결"},
        "Frozen": {"termEn": "Frozen", "termKo": "동결된 상태"},
        "MonsterStunDamageIncrease1": {"termEn": "Stun", "termKo": "기절"},
        "Stun": {"termEn": "Stun", "termKo": "기절", "autoMatch": True},
        "HeavyStun": {"termEn": "Heavy Stun", "termKo": "강력 기절"},
        "Attack": {"termEn": "Attack"},
        "AttackAndCastSpeed": {"termEn": "Attack and Cast Speed"},
        "CastSpeed": {"termEn": "Cast Speed"},
        "Strength": {"termEn": "Strength", "termKo": "힘"},
        "AbandonedCityMap": {"termEn": "Abandoned City", "autoMatch": False},
        "SingleLetter": {"termEn": "A", "aliasesEn": ["8"]},
    },
    "ambiguousAliasesKo": {"동결": ["Freeze", "Frozen", "MissingId"]},
}


@pytest.mark.parametrize(
    ("prompt", "ids"),
    [
        ("포위가 뭐야?", ["Surrounded"]),
        ("포위가 무엇", ["Surrounded"]),
        ("포위란 무엇인가요?", ["Surrounded"]),
        ("감전이 뭔지 알려줘", ["Shock"]),
        ("감전 매커니즘 설명해줘", ["Shock"]),
        ("감전 메커니즘", ["Shock"]),
        ("감전에 대해서 설명해 줘.", ["Shock"]),
        ("튕겨내기 어떻게 작동해?", ["Deflect"]),
        ("굴절의 작동 방식", ["Deflect"]),
        ("방어도랑 회피 차이", ["Armour", "Evasion"]),
        ("방어도와 회피의 차이가 뭐야?", ["Armour", "Evasion"]),
        ("포위님이랑 감전 차이", []),
        ("동결은 무엇인가요?", ["Freeze", "Frozen"]),
        ("기절 메커니즘", ["Stun"]),
        ("기절 설명해", ["Stun"]),
        ("기절 설명해요", ["Stun"]),
        ("What is Heavy Stun?", ["HeavyStun"]),
        ("Explain Shock mechanic", ["Shock"]),
        ("Shock mechanics?", ["Shock"]),
        ("Heavy Stun mechanic", ["HeavyStun"]),
        ("Explain Frozen mechanic", ["Frozen"]),
        ("Could you explain the Frozen mechanic please?", ["Frozen"]),
        ("Explain Abandoned City", ["AbandonedCityMap"]),
        ("How does the Deflect work?", ["Deflect"]),
        ("Could you explain Deflecting?", ["Deflect"]),
        ("What does 'Shock' mean?", ["Shock"]),
        ("What is Attack and Cast Speed?", ["AttackAndCastSpeed"]),
        (
            "Difference between Attack and Cast Speed and Evasion",
            ["AttackAndCastSpeed", "Evasion"],
        ),
        ("Armour vs. Evasion", ["Armour", "Evasion"]),
        (
            "Compare Freeze, Frozen, Evasion, Freeze, Heavy Stun",
            ["Freeze", "Frozen", "Evasion"],
        ),
    ],
)
def test_explicit_mechanic_queries_match_actual_targets(
    prompt: str, ids: list[str]
) -> None:
    query = parse_mechanic_query(prompt)
    assert query is not None and query.explicit
    assert match_mechanics(query, _PACK) == ids


@pytest.mark.parametrize(
    ("prompt", "keyword_id"),
    [
        ("포위 어떻게 적용", "Surrounded"),
        ("내 빌드에서 포위가 어떻게 적용돼?", "Surrounded"),
        ("이 빌드에 포위가 적용되나요?", "Surrounded"),
        ("포위 적용 상태 알려줘", "Surrounded"),
        ("How does Shock work on my build?", "Shock"),
        ("What is Shock in my build?", "Shock"),
        ("Is Surrounded active in my build?", "Surrounded"),
        ("Does Surrounded apply in my build?", "Surrounded"),
    ],
)
def test_questions_about_build_mechanics_match_the_subject(
    prompt: str, keyword_id: str
) -> None:
    query = parse_mechanic_query(prompt)
    assert query is not None and query.explicit
    assert match_mechanics(query, _PACK) == [keyword_id]


@pytest.mark.parametrize(
    "prompt",
    [
        "포위 노드 추천해줘",
        "감전 보조 젬 추천",
        "젬링으로 바꿔줘",
        "방어도 올리고 싶어",
        "이 빌드 진단해줘",
        "내 빌드에 포위 적용해줘",
        "이 빌드에서 생존 약점 진단해줘",
        "감전 보조 젬 중 뭘 먼저 올려?",
        "방어도가 부족하다",
        "Recommend shock supports",
        "What is the best way to increase evasion?",
        "How can I improve Evasion?",
        "Please replace the Culling Strike gem.",
        "I like visiting the Abandoned City",
        "Surrounded is common here",
        "A",
        "8",
    ],
)
def test_existing_actions_declarations_and_nonwords_are_not_explanation_prompts(
    prompt: str,
) -> None:
    assert parse_mechanic_query(prompt) is None


@pytest.mark.parametrize(
    ("prompt", "ids"),
    [
        (" HeavyStun ", ["HeavyStun"]),
        ("Ｄｅｆｌｅｃｔｉｎｇ", ["Deflect"]),
        ("eVAsion", ["Evasion"]),
        ("monsterstundamageincrease1", ["MonsterStunDamageIncrease1"]),
        ("Attack and Cast Speed", ["AttackAndCastSpeed"]),
        ("동결", ["Freeze", "Frozen"]),
        ("힘", ["Strength"]),
        ("포위가", []),
        ("내 빌드에 포위", []),
        ("Historical Abandoned City journey", []),
        ("Evasion and Armour", []),
    ],
)
def test_bare_queries_only_match_entire_published_names(
    prompt: str, ids: list[str]
) -> None:
    query = parse_mechanic_query(prompt)
    assert query is not None and not query.explicit
    assert match_mechanics(query, _PACK) == ids


def test_unknown_subject_and_no_subject_remain_distinct_for_dispatch() -> None:
    for prompt in ("매커니즘 설명해줘", "Explain mechanics"):
        query = parse_mechanic_query(prompt)
        assert query is not None and query.explicit and query.subjects == ()
        assert match_mechanics(query, _PACK) == []
    query = parse_mechanic_query("What is Ultra Quantum Damage?")
    assert (
        query is not None
        and query.explicit
        and query.subjects == ("Ultra Quantum Damage",)
    )
    assert match_mechanics(query, _PACK) == []


def test_lookup_only_uses_the_selected_game_pack() -> None:
    poe1 = {
        "game": "poe1",
        "keywords": {
            "Fortification": {"termEn": "Fortification", "termKo": "방어 상승"}
        },
    }
    question = parse_mechanic_query("What is Fortification?")
    assert question is not None
    assert match_mechanics(question, poe1) == ["Fortification"]
    assert match_mechanics(question, _PACK) == []
    question = parse_mechanic_query("포위가 뭐야?")
    assert question is not None
    assert match_mechanics(question, poe1) == []
    assert match_mechanics(question, _PACK) == ["Surrounded"]
