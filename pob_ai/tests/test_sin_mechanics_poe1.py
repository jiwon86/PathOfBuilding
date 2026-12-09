"""Sin resolves bilingual mechanic names against its offline game glossary."""

import pytest

from pob_ai.web.sin_mechanic_query import match_mechanics, parse_mechanic_query
from pob_ai.web.sin_mechanics_poe1 import POE1_MECHANICS, POE2_ONLY_TERMS


@pytest.mark.parametrize(
    ("prompt", "keyword_id", "english", "korean"),
    [
        ("What is Shock?", "Shock", "50% increased damage taken", "받는 피해 50% 증가"),
        (
            "냉각 효과가 뭐야?",
            "Chill",
            "30% reduced action speed",
            "행동 속도 30% 감소",
        ),
        (
            "Explain Armor",
            "Armour",
            "physical damage from hits",
            "적중으로 받는 물리 피해",
        ),
        ("회피 확률 설명해줘", "Evasion", "attacker's Accuracy", "공격자의 정확도"),
        (
            "What is Energy Shield?",
            "EnergyShield",
            "Chaos damage bypasses",
            "카오스 피해",
        ),
        ("주문 억제는 뭐야?", "SpellSuppression", "prevents 40%", "피해의 40%"),
        (
            "Explain Fortify",
            "Fortification",
            "1% less damage",
            "중첩당 적중으로 받는 피해를 1%",
        ),
        ("생명력 흡수 설명해줘", "Leech", "recovery rate cap", "총 회복 속도에 상한"),
        ("What is Spell Block?", "Block", "separate block chances", "막기 확률은 따로"),
        (
            "치명타 피해 배율이 뭐야?",
            "CriticalStrike",
            "scales the damage",
            "치명타로 적중했을 때",
        ),
    ],
)
def test_poe1_definitions_resolve_in_both_languages(
    prompt: str, keyword_id: str, english: str, korean: str
) -> None:
    query = parse_mechanic_query(prompt)
    assert query is not None and query.explicit
    assert match_mechanics(query, dict(POE1_MECHANICS)) == [keyword_id]
    row = POE1_MECHANICS["keywords"][keyword_id]
    assert english in row["definitionEn"]
    assert korean in row["definitionKo"]


@pytest.mark.parametrize(
    ("prompt", "keyword_id"),
    [
        ("포위가 뭐야?", "Surrounded"),
        ("Explain Spirit", "Spirit"),
        ("튕겨내기 설명해줘", "Deflect"),
        ("What is Heavy Stun?", "HeavyStun"),
        ("원소 주입이 뭐야?", "ElementalInfusion"),
        ("접근이 뭐야?", "Presence"),
    ],
)
def test_poe2_scope_terms_are_separate_from_poe1_definitions(
    prompt: str, keyword_id: str
) -> None:
    query = parse_mechanic_query(prompt)
    assert query is not None and query.explicit
    assert match_mechanics(query, dict(POE1_MECHANICS)) == []
    assert match_mechanics(query, dict(POE2_ONLY_TERMS)) == [keyword_id]
