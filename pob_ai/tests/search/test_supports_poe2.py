"""PoE 2의 보조 젬 후보와 사용 조건을 바꾸는 기존 링크를 실제 엔진에서 확인한다."""

import pytest

from pob_ai.engine import Engine
from pob_ai.search import Goal, SupportSearchOptions, search_supports


@pytest.fixture
def archer(poe2_engine: Engine) -> Engine:
    poe2_engine.set_class("Ranger", "Deadeye")
    poe2_engine.set_level(90)
    poe2_engine.equip("Weapon 1", raw="Rarity: NORMAL\nDualstring Bow")
    poe2_engine.equip(
        "Ring 1",
        raw="Rarity: Rare\nLoop\nGold Ring\nImplicits: 0\n+50 to Dexterity",
    )
    poe2_engine.set_skills([{"gems": [{"name": "Lightning Arrow", "level": 1}]}])
    return poe2_engine


@pytest.mark.parametrize(
    ("name", "stat"),
    [
        ("Ballistics", "CombinedDPS"),
        ("Hourglass", "AverageDamage"),
        ("Garukhan's Resolve", "CombinedDPS"),
        ("Hit and Run", "CombinedDPS"),
        ("Zerphi's Infamy", "CombinedDPS"),
    ],
)
def test_unavailable_or_usage_changing_support_is_not_added(
    archer: Engine, name: str, stat: str
) -> None:
    # 단독으로는 점수가 올라가도 획득할 수 없거나 사용 조건을 바꾸는 젬은 자동으로 연결하지 않는다.
    trial = archer.what_if(
        [{"gem": {"group": 1, "index": 2, "name": name}}], stats=[stat]
    )
    assert trial["results"][0]["stats"][stat] > trial["base"]["stats"][stat]
    options = SupportSearchOptions(
        links=2,
        excluded=frozenset(g["name"] for g in archer.gems(support=True)) - {name},
    )
    result = search_supports(archer, Goal({stat: 1}), options)
    assert not result.moves and not result.rejected
    assert len(archer.get_skills()["groups"][0]["gems"]) == 1


@pytest.mark.parametrize("name", ["Hourglass", "Garukhan's Resolve", "Burst Nova"])
def test_existing_usage_condition_is_preserved(archer: Engine, name: str) -> None:
    # Burst Nova는 GrantsCooldown 계통에 속하지 않아도 재사용 대기시간을 추가한다.
    archer.change_gem(1, 2, name)
    result = search_supports(
        archer, Goal({"CombinedDPS": 1}), SupportSearchOptions(links=2)
    )
    assert not result.moves
    assert archer.get_skills()["groups"][0]["gems"][1]["name"] == name


def test_tier_zero_allows_lineage_and_preserves_kept_supports(archer: Engine) -> None:
    archer.change_gem(1, 2, "Ballistics")
    options = SupportSearchOptions(
        links=3,
        kept=frozenset({"Ballistics"}),
        excluded=frozenset(g["name"] for g in archer.gems(support=True))
        - {"Ballistics", "Esh's Radiance"},
    )
    result = search_supports(archer, Goal({"CombinedDPS": 1}), options)
    assert result.fitness > result.fitness_before
    assert [gem["name"] for gem in archer.get_skills()["groups"][0]["gems"]] == [
        "Lightning Arrow",
        "Ballistics",
        "Esh's Radiance",
    ]
