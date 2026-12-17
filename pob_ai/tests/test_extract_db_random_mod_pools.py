"""클라이언트 전용 무작위 옵션 풀 추출: 스탯 설명 렌더링, 풀 범위 검사, 커밋된 JSON."""

from __future__ import annotations

from copy import deepcopy
import json
from typing import Any

import pytest

from pob_ai.scripts import extract_db_random_mod_pools as pools
from pob_ai.scripts.ggpk_runtime import discover_client_archive
from pob_ai.web import db_item_mod_pools
from pob_ai.web.db_store import DbStore


def _variant(prefix: str, suffix: str, text: str) -> dict[str, Any]:
    return {"prefix": prefix, "suffix": suffix, "text": text, "multiline": False}


# 1.0 클라이언트 stat_descriptions.csd의 블록을 그대로 옮겼다.
_IGNITE_ON_SELF = {
    "statIds": ["ignite_effect_on_self_+%"],
    "langs": {
        "English": [
            _variant(
                "1|#",
                "",
                "{0}% increased [BuffMagnitude|Magnitude] of [Ignite|Ignite] on you",
            ),
            _variant(
                "#|-1",
                "negate 1 canonical_line",
                "{0}% reduced [BuffMagnitude|Magnitude] of [Ignite|Ignite] on you",
            ),
        ],
        "Korean": [
            _variant(
                "1|#",
                "",
                "플레이어에게 적용되는 [Ignite|점화]의 [BuffEffect|효과] {0}% 증가",
            ),
            _variant(
                "#|-1",
                "negate 1 canonical_line",
                "플레이어에게 적용되는 [Ignite|점화]의 [BuffEffect|효과] {0}% 감소",
            ),
        ],
        "Japanese": [
            _variant(
                "1|#",
                "",
                "プレイヤーに対する[Ignite|発火]の[BuffMagnitude|強度]が{0}%増加する",
            ),
            _variant(
                "#|-1",
                "negate 1 canonical_line",
                "プレイヤーに対する[Ignite|発火]の[BuffMagnitude|強度]が{0}%減少する",
            ),
        ],
    },
}
_LESSER_AFFINITY = {
    "statIds": ["unique_jewel_conquerors_demand_lesser_affinity_selection"],
    "langs": {
        "English": [_variant("#", "lesser_affinity 1", "Grants {0}")],
        "Korean": [_variant("#", "lesser_affinity 1", "{0} 부여")],
        "Japanese": [_variant("#", "lesser_affinity 1", "{0}を付与する")],
    },
}
# PoE 1 Metadata/StatDescriptions/stat_descriptions.csd: 색인 함수가 인자를 하나 더 받는다.
_RANDOM_SUPPORT = {
    "statIds": ["local_random_support_gem_level", "local_random_support_gem_index"],
    "langs": {
        "English": [
            _variant(
                "# #",
                "display_indexable_support 2 1",
                "Socketed Gems are Supported by Level {0} {1}",
            )
        ],
        "Korean": [
            _variant(
                "# #",
                "display_indexable_support 2 1",
                "장착된 젬에 {0}레벨 {1} 보조 효과 적용",
            )
        ],
        "Japanese": [
            _variant(
                "# #",
                "display_indexable_support 2 1",
                "ソケットされたジェムはレベル{0}{1}によりサポートされる",
            )
        ],
    },
}
_NAMES = {
    7: {
        "en": "Lesser Molten Affinity",
        "ko": "하위 용암 친화력",
        "ja": "火のアフィニティ",
    },
    172: {"en": "Hallow", "ko": "거룩함", "ja": "聖別"},
}


def _texts(*blocks: dict[str, Any]) -> pools.StatTexts:
    def name(value: int, code: str) -> str:
        return _NAMES[value][code]

    lookups = {"lesser_affinity": name, "display_indexable_support": name}
    return pools.StatTexts([{"blocks": list(blocks)}], lookups)


def _lines(
    texts: pools.StatTexts, stats: list[tuple[str, Any]]
) -> dict[str, list[str]]:
    return {code: texts.lines(stats, code) for code in pools.LANGS}


def test_description_variant_follows_the_value_and_negates_ranges() -> None:
    texts = _texts(_IGNITE_ON_SELF)
    assert _lines(texts, [("ignite_effect_on_self_+%", (-20, -20))]) == {
        "en": ["20% reduced Magnitude of Ignite on you"],
        "ko": ["플레이어에게 적용되는 점화의 효과 20% 감소"],
        "ja": ["プレイヤーに対する発火の強度が20%減少する"],
    }
    assert texts.lines([("ignite_effect_on_self_+%", (-30, -20))], "en") == [
        "(20-30)% reduced Magnitude of Ignite on you"
    ]
    assert texts.lines([("ignite_effect_on_self_+%", (15, 15))], "en") == [
        "15% increased Magnitude of Ignite on you"
    ]


def test_index_functions_name_the_rolled_row_in_each_language() -> None:
    affinity = _lines(
        _texts(_LESSER_AFFINITY),
        [("unique_jewel_conquerors_demand_lesser_affinity_selection", (7, 7))],
    )
    assert affinity["ko"] == ["하위 용암 친화력 부여"]
    assert affinity["ja"] == ["火のアフィニティを付与する"]
    # PoE 1 색인 함수 뒤의 숫자 인자는 이름 조회에 쓰이지 않는다.
    support = _lines(
        _texts(_RANDOM_SUPPORT),
        [
            ("local_random_support_gem_level", (1, 10)),
            ("local_random_support_gem_index", (172, 172)),
        ],
    )
    assert support == {
        "en": ["Socketed Gems are Supported by Level (1-10) Hallow"],
        "ko": ["장착된 젬에 (1-10)레벨 거룩함 보조 효과 적용"],
        "ja": ["ソケットされたジェムはレベル(1-10)聖別によりサポートされる"],
    }


def test_missing_or_unreadable_descriptions_fail_loudly() -> None:
    texts = _texts(_LESSER_AFFINITY, _IGNITE_ON_SELF)
    # 일반 설명이 없는 것으로 확인된 스탯만 Id로 보여 준다.
    assert texts.lines([("hits_ignore_enemy_fire_resistance", (1, 1))], "en") == [
        "hits_ignore_enemy_fire_resistance"
    ]
    with pytest.raises(pools.PoolError, match="스탯 설명이 없습니다"):
        texts.lines([("hits_ignore_enemy_cold_resistance", (1, 1))], "en")
    with pytest.raises(pools.PoolError, match="범위 값은"):
        texts.lines(
            [("unique_jewel_conquerors_demand_lesser_affinity_selection", (1, 19))],
            "en",
        )
    unknown = deepcopy(_IGNITE_ON_SELF)
    unknown["langs"]["English"][0]["suffix"] = "mystery_function 1"
    with pytest.raises(pools.PoolError, match="모르는 설명 함수"):
        _texts(unknown).lines([("ignite_effect_on_self_+%", (5, 5))], "en")
    with pytest.raises(pools.PoolError, match="두 번"):
        texts.lines(
            [
                ("ignite_effect_on_self_+%", (5, 5)),
                ("ignite_effect_on_self_+%", (6, 6)),
            ],
            "en",
        )


def test_pool_ranges_must_match_the_rolled_index_range() -> None:
    def mod(key: str, index: tuple[int, int]) -> dict[str, Any]:
        return {"id": key, "stats": [("index", index), ("level", (1, 10))]}

    assert pools._same_ranges(
        [mod("a", (1, 3)), mod("b", (1, 3))], ("index", "level"), "x"
    ) == [
        (1, 3),
        (1, 10),
    ]
    with pytest.raises(pools.PoolError, match="하나가 아닙니다"):
        pools._same_ranges(
            [mod("a", (1, 3)), mod("b", (1, 4))], ("index", "level"), "x"
        )
    assert pools._pool_indices({1: 0, 2: 0, 3: 0}, (2, 3), "x") == [2, 3]
    with pytest.raises(pools.PoolError, match="표에 없는 번호"):
        pools._pool_indices({1: 0, 3: 0}, (1, 3), "x")
    pools._check_full_range([("a", (1, 3))], [1, 2, 3], "x")
    with pytest.raises(pools.PoolError, match="색인 범위"):
        pools._check_full_range([("a", (1, 2))], [1, 2, 3], "x")
    with pytest.raises(pools.PoolError, match="빈틈"):
        pools._check_full_range([("a", (1, 3))], [1, 3], "x")


def _pool_file() -> dict[str, Any]:
    return json.loads(pools.DEFAULT_OUT.read_text(encoding="utf-8"))


def test_validation_rejects_duplicate_ids_and_untranslated_lines() -> None:
    data = _pool_file()
    pools.validate(data)
    (group, *_) = data["poe2"]["mageblood"]
    duplicated = deepcopy(data)
    duplicated["poe2"]["mageblood"].append(deepcopy(group))
    with pytest.raises(pools.PoolError, match="그룹 형식"):
        pools.validate(duplicated)
    repeated = deepcopy(data)
    options = repeated["poe2"]["mageblood"][0]["options"]
    options.append(deepcopy(options[0]))
    with pytest.raises(pools.PoolError, match="옵션 id 중복"):
        pools.validate(repeated)
    untranslated = deepcopy(data)
    untranslated["poe1"]["pearl-of-tsoatha"][0]["options"][0]["linesJa"] = []
    with pytest.raises(pools.PoolError, match="linesJa"):
        pools.validate(untranslated)


def test_committed_pools_are_read_by_the_db_and_keep_the_agreed_groups() -> None:
    data = _pool_file()
    groups = {
        game: {item: [g["id"] for g in found] for item, found in items.items()}
        for game, items in data.items()
    }
    assert groups == {
        "poe2": {
            "pale-sovereigns-demand": [
                "lesser-affinity",
                "moderate-affinity",
                "greater-affinity",
            ],
            "mageblood": ["modifiers"],
            "flesh-crucible": ["keystone"],
        },
        "poe1": {
            "forbidden-shako": ["low", "high"],
            "replica-forbidden-shako": ["low", "high"],
            "replica-dragonfangs-flight": ["group-1"],
            "pearl-of-tsoatha": ["modifiers"],
        },
    }
    for game in ("poe1", "poe2"):
        assert db_item_mod_pools._client_pools(game) == data[game]
    lines = [
        line
        for items in data.values()
        for found in items.values()
        for group in found
        for option in group["options"]
        for field in ("lines", "linesKo", "linesJa")
        for line in option[field]
    ]
    # 렌더링 표식이 남은 줄이 없고, Id로 보여 주는 스탯은 확인된 것뿐이다.
    assert not [line for line in lines if any(c in line for c in "{}[]<>")]
    assert {line for line in lines if " " not in line and "_" in line} == set(
        pools.UNDESCRIBED_STATS
    )


@pytest.mark.skipif(
    not (DbStore().has_game("poe1") and DbStore().has_game("poe2")),
    reason="requires the published DB bundles",
)
def test_every_pool_belongs_to_a_unique_in_the_db() -> None:
    store = DbStore()
    for game, items in _pool_file().items():
        index = json.loads(store.get_index_blob(game).raw)
        uniques = {row["id"] for row in index["items"] if row.get("kind") == "unique"}
        assert set(items) <= uniques, game


@pytest.mark.slow
@pytest.mark.skipif(
    discover_client_archive("poe1") is None or discover_client_archive("poe2") is None,
    reason="Local PoE 1 and PoE 2 client archives required",
)
def test_installed_clients_reproduce_the_committed_pools() -> None:
    extracted = {
        "poe2": pools.extract_poe2(discover_client_archive("poe2")),
        "poe1": pools.extract_poe1(discover_client_archive("poe1")),
    }
    assert json.loads(json.dumps(extracted)) == _pool_file()
