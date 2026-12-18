"""Constructed clipboard samples using the published Korean translations."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.games import GameId
from pob_ai.web.db_store import DbStore, DbUnavailableError
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, BundleKind, I18nBundle
from pob_ai.web.item_clipboard_normalizer import (
    ItemClipboardNormalizer,
    is_official_item_clipboard,
)

_RARE = """아이템 종류: 반지
희귀도: 희귀
죽음의 매듭
루비 반지
--------
아이템 레벨: 83
--------
화염 저항 +29% (implicit)
--------
생명력 최대치 +37
냉기 저항 +23%"""
_ADVANCED = _RARE.replace(
    "화염 저항 +29% (implicit)", "{ 고정 속성 }\n화염 저항 +29(20-30)%"
).replace(
    "생명력 최대치 +37\n냉기 저항 +23%",
    '{ 접두어 속성 "혈액 과다의" (등급: 6) — 생명력 }\n생명력 최대치 +37(30-39)\n'
    '{ 접미어 속성 "가마" (등급: 5) — 화염, 저항 }\n화염 저항 +23(21-25)%',
)
_NEEDS_INDEX = pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)


@pytest.fixture(scope="module")
def normalizer() -> ItemClipboardNormalizer:
    return ItemClipboardNormalizer(I18nBundle(DEFAULT_BUNDLE_DIR))


_OFFICIAL_RARE = _RARE.replace("희귀도:", "아이템 희귀도:")


@pytest.mark.parametrize(
    "raw",
    [
        _OFFICIAL_RARE,
        _ADVANCED.replace("희귀도:", "아이템 희귀도:"),
        "아이템 착용 불가. 아이템 효과 미적용\n--------\n" + _OFFICIAL_RARE,
        "아이템 종류: 쇠뇌\n아이템 희귀도: 희귀\n아이템 착용 불가. 아이템 효과 미적용\n"
        "--------\n적의 중심부\n거추장스러운 석궁\n--------\n물리 피해: 44-171 (augmented)",
        "\r\nItem Class: Crossbows\r\n\r\nRarity: Rare\r\n"
        "You cannot use this item. Its stats will be ignored.\r\n"
        "--------\r\nFoe Core\r\nCumbrous Crossbow\r\n--------\r\nItem Level: 64",
        "アイテムクラス: 指輪\nレアリティ: レア\n--------\n"
        "このアイテムを使用できません。アイテムの効果は無視されます\n--------\n"
        "破滅の輪\nルビーの指輪\n--------\n最大ライフ +37",
        "アイテムクラス：鎧\nレアリティ：ノーマル\n上質な 衣\n装備条件：レベル 48",
        "Item Class: Rings\nRarity: Unique\nRuby Ring\n--------\nUnidentified",
        "Item Class: Rings\nRarity: Normal\nTwo-Stone Ring\nRequirements:\nLevel: 20",
        "Item Class: Bows\nRarity: Normal\nCrude Bow\nRequires: Level 15, 25 Dex (unmet)",
        "Item Class: Rings\nRarity: Magic\nSanguine Ruby Ring\nItem Level: 83",
        "아이템 종류: 목걸이\n아이템 희귀도: 고유\n기적의 별\n담청색 목걸이\n요구 사항: 레벨 55",
        "아이템 종류: 스킬 젬\n아이템 희귀도: 젬\n얼음 폭발\n--------\n레벨: 20",
        "Item Class: Stackable Currency\nRarity: Currency\nChaos Orb\n--------\nStack Size: 1/20",
    ],
)
def test_official_item_clipboard_accepts_client_structure(raw: str) -> None:
    assert is_official_item_clipboard(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "오늘 할 일\n--------\n일반 메모",
        "생명력 최대치 +37",
        "Rarity: Rare\nOld Band\nIron Ring\n--------\nItem Level: 80",
        "Item Class: Rings\nRarity: Rare\nOld Band\n--------\nItem Level: 80",
        "Item Class: Rings\nRarity: Normal\nIron Ring",
        "Item Class: Rings\nRarity: Normal\nIron Ring\n--------",
        "Item Class: Rings\nRarity: Normal\nIron Ring\nRequirements: call me later",
        "Item Class: Rings\nRarity: Normal\nIron Ring\nRequires: Level 1 and more text",
        "Item Class: Rings\nRarity: Normal\nIron Ring\nItem Level: 80 and more text",
        "Item Class: Meeting Notes\nRarity: Normal\nToday\n--------\nReminder",
        "アイテム種類: 指輪\nレアリティ: ノーマル\nルビーの指輪\n--------\nアイテムレベル: 80",
        _RARE,
        _OFFICIAL_RARE.replace("아이템 종류", "아이템 클래스"),
        _OFFICIAL_RARE.replace("아이템 희귀도: 희귀", "Rarity: Rare"),
        _OFFICIAL_RARE.replace("아이템 종류: 반지", "아이템 종류: Rings"),
        _OFFICIAL_RARE.replace("희귀도: 희귀", "희귀도: 희귀 아이템 설명"),
        _OFFICIAL_RARE.replace("희귀도: 희귀", "희귀도: 젬"),
        _OFFICIAL_RARE.replace("죽음의 매듭", "메모: 회의 일정"),
        _OFFICIAL_RARE.replace("루비 반지", "--------"),
        _OFFICIAL_RARE.replace("루비 반지", "아이템 희귀도: 희귀"),
        _OFFICIAL_RARE.replace("--------", "----"),
        "아이템 희귀도: 희귀\n" + _OFFICIAL_RARE,
        "아이템 착용 불가. 아이템 효과 미적용 추가 설명\n--------\n" + _OFFICIAL_RARE,
        _OFFICIAL_RARE + "\nアイテムクラス: 指輪",
        _OFFICIAL_RARE + "\n희귀도: 희귀",
        _OFFICIAL_RARE + "\n" + _OFFICIAL_RARE,
    ],
)
def test_official_item_clipboard_excludes_fragments_and_other_text(raw: str) -> None:
    assert not is_official_item_clipboard(raw)


def test_english_is_unchanged(normalizer: ItemClipboardNormalizer) -> None:
    raw = "Rarity: RARE\r\nOld Band\r\nIron Ring\r\n+10 to maximum Life\r\n"
    result = normalizer.normalize("poe2", raw)
    assert result["detectedLang"] == "en"
    assert result["status"] == "ok"
    assert result["normalizedRaw"] == raw
    assert [line["original"] for line in result["lines"]] == raw.splitlines()
    assert not result["unresolvedLines"]


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_normal_copy(normalizer: ItemClipboardNormalizer, game: GameId) -> None:
    raw = (
        _RARE.replace(
            "아이템 레벨:", "요구 사항:\n레벨: 48\n민첩: 23\n--------\n아이템 레벨:"
        )
        + "\n--------\n타락"
    )
    result = normalizer.normalize(game, raw)
    assert result["detectedLang"] == "ko"
    assert result["status"] == "ok"
    assert "copyMode" not in result and "blockCategory" not in result
    requires = (
        "Requires: Level 48, 23 Dex"
        if game == "poe2"
        else "Requirements:\nLevel: 48\nDex: 23"
    )
    assert result["normalizedRaw"] == (
        "Item Class: Rings\nRarity: Rare\nRare Item\nRuby Ring\n--------\n"
        f"{requires}\n--------\nItem Level: 83\n--------\n"
        "+29% to Fire Resistance (implicit)\n--------\n+37 to maximum Life\n"
        "+23% to Cold Resistance\n--------\nCorrupted"
    )
    assert [row["original"] for row in result["lines"]] == raw.splitlines()
    assert all(row["statId"] is None for row in result["lines"])
    assert not result["unresolvedLines"]


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("header", "name", "english", "slot"),
    [
        (
            "아이템 종류：갑옷\n아이템 희귀도 : 희귀",
            "가죽 조끼",
            "Leather Vest",
            "Body Armour",
        ),
        (
            "Item Class : Amulets\nRarity：Rare",
            "담청색 목걸이",
            "Azure Amulet",
            "Amulet",
        ),
        (
            "아이템 착용 불가. 아이템 효과 미적용\n--------\n아이템 종류: 목걸이\n아이템 희귀도: 희귀",
            "담청색 목걸이",
            "Azure Amulet",
            "Amulet",
        ),
    ],
    ids=["body-armour", "mixed-amulet", "warning"],
)
def test_poe2_localized_clipboard_headers(
    normalizer: ItemClipboardNormalizer,
    poe2_engine: Engine,
    header: str,
    name: str,
    english: str,
    slot: str,
) -> None:
    raw = f"{header}\n죽음의 매듭\n{name}\n--------\n아이템 레벨: 70"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok", result["unresolvedLines"]
    assert [line["original"] for line in result["lines"]] == raw.splitlines()
    item = poe2_engine.preview_item(result["normalizedRaw"], slot)["item"]
    assert item["baseName"] == english and item["rarity"] == "RARE"
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and trade["baseTypeEn"] == english


@_NEEDS_INDEX
def test_poe2_superior_normal_weapon(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    raw = "아이템 종류: 활\n아이템 희귀도: 일반\n상급 조잡한 활\n--------\n퀄리티: +12%"
    for base in ("상급 조잡한 활", "Superior Crude Bow"):
        text = raw.replace("상급 조잡한 활", base)
        result = normalizer.normalize("poe2", text)
        assert result["status"] == "ok", result["unresolvedLines"]
        item = poe2_engine.preview_item(result["normalizedRaw"], "Weapon 1")["item"]
        assert item["baseName"] == "Crude Bow" and item["quality"] == 12
        trade = normalizer.normalize_trade("poe2", text)
        assert trade and trade["baseTypeEn"] == "Crude Bow"
    for base in ("상급 상급 조잡한 활", "상급 미등록 활", "상급 담청색 목걸이"):
        text = raw.replace("상급 조잡한 활", base)
        assert normalizer.normalize("poe2", text)["status"] == "blocked"
        assert normalizer.normalize_trade("poe2", text) is None


@_NEEDS_INDEX
def test_advanced_copy(normalizer: ItemClipboardNormalizer) -> None:
    result = normalizer.normalize("poe2", _ADVANCED)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith(
        "{ Implicit Modifier }\n+29(20-30)% to Fire Resistance\n--------\n"
        '{ Prefix Modifier "Sanguine" (Tier: 6) }\n+37(30-39) to maximum Life\n'
        '{ Suffix Modifier "of the Kiln" (Tier: 5) }\n+23(21-25)% to Fire Resistance'
    )
    mismatch = _ADVANCED.replace("생명력 최대치 +37(30-39)", "마나 최대치 +37(30-39)")
    assert normalizer.normalize("poe2", mismatch)["status"] == "blocked"


_HYBRID = (
    '\n{ 접미어 속성 부여 "- 난로" — 자원, 마나 }\n'
    "마나 재생 속도 20(18-22)% 증가\n시야 반경 15% 증가"
)


@_NEEDS_INDEX
def test_affix_item_groups_verified_english_and_korean_rolls(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = _ADVANCED + _HYBRID
    item = normalizer.normalize_affix_item(
        "poe2", raw + "\n--------\n메모: ~price 3 chaos"
    )
    assert item is not None
    native = normalizer.normalize("poe2", raw)["normalizedRaw"]
    assert normalizer.normalize_affix_item("poe2", native) == item
    assert (item.base_type_en, item.kind, item.item_level) == ("Ruby Ring", "Ring", 83)
    assert item.implicit_lines == ("+29(20-30)% to Fire Resistance",)
    assert [(a.side, a.name, a.tier, a.mod_ids) for a in item.affixes] == [
        ("Prefix", "Sanguine", 6, {"IncreasedLife3"}),
        ("Suffix", "of the Kiln", 5, {"FireResist4"}),
        ("Suffix", "of the Hearth", None, {"LightRadiusAndManaRegeneration3"}),
    ]
    assert item.affixes[0].lines == ("+37(30-39) to maximum Life",)
    assert item.affixes[2].lines == (
        "20(18-22)% increased Mana Regeneration Rate",
        "15% increased Light Radius",
    )


@_NEEDS_INDEX
def test_affix_item_rejects_incomplete_or_special_copies(
    normalizer: ItemClipboardNormalizer,
) -> None:
    assert normalizer.normalize_affix_item("poe1", _ADVANCED) is None
    for raw in (
        "",
        _RARE,
        _ADVANCED.replace("희귀도: 희귀", "희귀도: 고유"),
        _ADVANCED.replace("루비 반지", "쌍보석 반지"),
        _ADVANCED.replace("아이템 레벨: 83", ""),
        _ADVANCED.replace("아이템 레벨: 83", "아이템 레벨: 101"),
        _ADVANCED.replace("혈액 과다의", "알 수 없는 접사"),
        _ADVANCED.replace("— 생명력", "— 마나"),
        _ADVANCED.replace("등급: 6", "등급: 0"),
        _ADVANCED.replace("접두어", "분열된 접두어"),
        _ADVANCED.replace("접두어", "제작된 접두어"),
        _ADVANCED.replace("접두어", "훼손된 접두어"),
        _ADVANCED + " (crafted)",
        _ADVANCED + "\n--------\n타락",
        _ADVANCED + "\n--------\nMirrored",
        _ADVANCED + "\n--------\nUnidentified",
        _ADVANCED + "\n--------\n마나 최대치 +20",
        _ADVANCED + "\n--------\n마나 최대치 +20 (룬)",
        _ADVANCED + _HYBRID.rsplit("\n", 1)[0],
        _ADVANCED + _HYBRID + "\n시야 반경 15% 증가",
    ):
        assert normalizer.normalize_affix_item("poe2", raw) is None, raw


def test_affix_item_requires_the_static_mod_catalog(tmp_path: Path) -> None:
    normalizer = ItemClipboardNormalizer(db_store=DbStore(tmp_path))
    with pytest.raises(DbUnavailableError):
        normalizer.normalize_affix_item("poe2", _ADVANCED)


_QUARTERSTAFF = """아이템 종류: 육척봉
희귀도: 희귀
고통 주문
우아한 육척봉
--------
아이템 레벨: 81
--------
{ 분열된 접미어 속성 부여 "- 광휘" (등급: 1) — 공격 }
정확도 +114
시야 반경 10% 증가
{ 모독된 접두어 속성 부여 }
화염 피해 59(55-65)~97(90-110) 추가
--------
공격 속도 27% 증가"""
_CRAFTED_QUARTERSTAFF = _QUARTERSTAFF.split("{", 1)[0] + (
    '{ 제작된 접두어 속성 부여 "번뜩이는" (등급: 5) — 피해, 물리, 공격 }\n'
    "물리 피해 17(13-20)~30(23-34) 추가"
)
_DESECRATED_STAFF = _QUARTERSTAFF.split("{", 1)[0] + (
    '{ 훼손된 접미어 속성 부여 "- 울라만" — 자원, 생명력 }\n'
    "스킬의 마나 소모의 16(15-20)%가 생명력 소모로 전환"
)
_ENCHANTED_STAFF = _QUARTERSTAFF.split("{", 1)[0] + "화염 피해 15~26 추가 (enchant)"


def test_game_specific_clipboard_properties(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = _RARE + ("\n치명타 확률: 7.5% (증가)\n무기 사거리: 1.4미터\n수호: 33")
    assert normalizer.normalize("poe1", raw)["normalizedRaw"].endswith(
        "Critical Strike Chance: 7.5% (augmented)\nWeapon Range: 1.4 metres\nWard: 33"
    )
    extra = (
        "\n원소 피해: 24~48 (화염), 15-30 (cold), 2-55 (번개) (증가)"
        "\n냉기 피해: 5-31 (냉기)\n번개 피해: 1-7 (lightning)"
        "\n재장전 시간: 0.85초 (강화됨)\n호신부 슬롯: 2\n룬 수호: 51"
    )
    assert normalizer.normalize("poe2", raw + extra)["normalizedRaw"].endswith(
        "Critical Hit Chance: 7.5% (augmented)\nWeapon Range: 1.4 metres\nWard: 33\n"
        "Elemental Damage: 24-48 (fire), 15-30 (cold), 2-55 (lightning) (augmented)\n"
        "Cold Damage: 5-31 (cold)\nLightning Damage: 1-7 (lightning)\n"
        "Reload Time: 0.85s (augmented)\nCharm Slots: 2\nRunic Ward: 51"
    )
    assert normalizer.normalize("poe1", _RARE + extra)["status"] == "blocked"
    for invalid in (
        "화염 피해: 9-12 (cold)",
        "냉기 피해: 2-3 (기타)",
        "원소 피해: 1-4 (fire), 28-64 (chaos)",
        "냉기 피해: 28-64 (카오스)",
        "카오스 피해: 28-64 (cold)",
        "재장전 시간: 2ms",
        "무기 범위: 2 (unmet)",
        "치명타 명중 확률: 7%\n치명타 확률: 6%",
        "알 수 없는 속성: 25",
        "아이템 레벨: 60 (augmented)",
    ):
        assert (
            normalizer.normalize("poe2", _RARE + "\n" + invalid)["status"] == "blocked"
        )


@_NEEDS_INDEX
def test_poe2_chaos_damage_is_a_weapon_property(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    bow = "아이템 종류: 활\n희귀도: 고유\n전도성 균열\n광신도 활\n--------\n"
    for damage in ("28-64 (chaos)", "28~64 (카오스)"):
        raw = bow + f"카오스 피해: {damage}\n--------\n아이템 레벨: 83"
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok"
        assert "Chaos Damage: 28-64 (chaos)" in result["normalizedRaw"].splitlines()
        trade = normalizer.normalize_trade("poe2", raw)
        assert trade and not trade["unresolvedLines"] and not trade["lines"]
    item = poe2_engine.preview_item(result["normalizedRaw"], "Weapon 1")["item"]
    assert item["title"] == "Voltaxic Rift"
    assert not item["unsupportedLines"]
    poe1 = normalizer.normalize("poe1", _RARE + "\n카오스 피해: 28-64 (chaos)")
    assert poe1["status"] == "blocked"


def test_augmented_requirements(normalizer: ItemClipboardNormalizer) -> None:
    for section in (
        "요구 사항: 레벨 58, 192 (augmented) (unmet) 민첩, 77 (증가) 지능",
        "요구 사항:\n레벨: 58\n민첩: 192 (강화됨) (미충족)\n지능: 77 (augmented)",
    ):
        item = normalizer.normalize("poe2", _RARE + "\n--------\n" + section)
        assert item["normalizedRaw"].endswith("Requires: Level 58, 192 Dex, 77 Int")


@_NEEDS_INDEX
def test_granted_skill_disambiguates_only_matching_bases(
    normalizer: ItemClipboardNormalizer,
) -> None:
    base = "아이템 종류: 셉터\n희귀도: 일반\n성소 셉터\n--------\n아이템 레벨: 60\n--------\n"
    for skill in (
        "스킬 부여: 10레벨 얼음의 순수함",
        "스킬 부여: 레벨 10 얼음의 순수함",
    ):
        raw = base + skill + "\n--------\n스킬 부여: 10레벨 화염구\n지능 +30"
        result = normalizer.normalize("poe2", raw)
        assert "Shrine Sceptre\n" in result["normalizedRaw"]
        assert result["normalizedRaw"].endswith(
            "Grants Skill: Level 10 Purity of Ice\n--------\nGrants Skill: Level 10 Fireball\n+30 to Intelligence"
        )
        trade = normalizer.normalize_trade("poe2", raw)
        assert trade and [line["scope"] for line in trade["lines"]] == [
            "implicit",
            "explicit",
            "explicit",
        ]
    for invalid in (
        "스킬 부여: 10레벨 미등록",
        "스킬 부여: 10레벨 얼음의 순수함\n스킬 부여: 12레벨 불의 순수함",
    ):
        assert normalizer.normalize_trade("poe2", base + invalid) is None
    trap = normalizer.normalize_trade(
        "poe2",
        "아이템 종류: 함정 도구\n희귀도: 일반\n항아리 덫\n--------\n스킬 부여: 파편 덫",
    )
    assert trap and trap["itemClassEn"] == "Traps" and not trap["unresolvedLines"]
    assert trap["lines"][0]["english"] == "Grants Skill: Shrapnel Trap"
    assert trap["lines"][0]["scope"] == "implicit"


@_NEEDS_INDEX
def test_base_requirements_need_positive_evidence(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = (
        "아이템 종류: 쇠뇌\n희귀도: 희귀\n희망\n팽팽한 석궁\n--------\n요구 사항: 레벨 "
    )
    for requires, expected in [
        ("5", "Tense Crossbow"),
        ("20", "Tense Crossbow"),
        ("45", "Taut Crossbow"),
        ("60, 45 힘, 45 민첩", "Taut Crossbow"),
        ("45, 9 힘, 9 민첩", "Tense Crossbow"),
    ]:
        result = normalizer.normalize("poe2", raw + requires)
        assert result["status"] == "ok" and result["lines"][3]["normalized"] == expected
    for requires in (
        "3",
        "60",
        "5 (augmented)",
        "45, 45 힘, 9 민첩",
        "5\n레벨 요구사항 감소 +40",
        "5\n미지의 효과",
    ):
        assert normalizer.normalize_trade("poe2", raw + requires) is None
    assert (
        normalizer.normalize_trade(
            "poe2", raw.replace("요구 사항: 레벨 ", "아이템 레벨: ") + "45"
        )
        is None
    )
    shield = normalizer.normalize_trade(
        "poe2",
        "희귀도: 일반\n방벽 거대 방패\n--------\n요구 사항:\n레벨: 16\n--------\n스킬 부여: 방패 올리기",
    )
    assert shield and shield["baseTypeEn"] == "Barricade Tower Shield"
    assert shield["lines"][0]["english"] == "Grants Skill: Raise Shield"


@_NEEDS_INDEX
def test_augments_require_sockets_and_independent_scopes(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = (
        _QUARTERSTAFF.split("{", 1)[0]
        + "홈: S S\n--------\n물리 피해 20% 증가 (룬)\n결속됨: 완전히 파괴된 방어구의 효과 20% 증가 (룬)\n--------\n물리 피해 25% 증가"
    )
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["runeLines"] == [
        "20% increased Physical Damage",
        "Bonded: 20% increased effect of Fully Broken Armour",
    ]
    assert (
        normalizer.normalize("poe2", raw.replace("홈: S S", "홈: R-G"))["status"]
        == "blocked"
    )
    assert (
        normalizer.normalize("poe2", raw + "\n물리 피해 20% 증가 (룬)")["status"]
        == "blocked"
    )
    assert (
        normalizer.normalize("poe2", _RARE + "\n홈: S\n화염 저항 +14% (룬)")["status"]
        == "blocked"
    )
    assert (
        normalizer.normalize("poe1", _RARE + "\n홈: S\n화염 저항 +14% (룬)")["status"]
        == "blocked"
    )


@_NEEDS_INDEX
def test_multiple_rune_rolls_and_bonded_stats(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = (
        "아이템 종류: 활\n희귀도: 희귀\n고통 주문\n전쟁광 활\n--------\n홈: S S S\n"
        "--------\n아이템 레벨: 81\n--------\n냉기 피해 9~15 추가 (룬)\n"
        "물리 공격 피해의 5%를 생명력으로 흡수 (룬)\n"
        "결속됨: 최대 생명력 5% 증가 (룬)\n결속됨: 동결 축적 30% 증가 (룬)"
    )
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["runeLines"] == [
        "Adds 9 to 15 Cold Damage",
        "Leeches 5% of Physical Damage as Life",
        "Bonded: 5% increased maximum Life",
        "Bonded: 30% increased Freeze Buildup",
    ]
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and [s["english"] for s in trade["lines"]] == result["runeLines"]


@_NEEDS_INDEX
def test_rune_rolls_preserve_current_values_for_native_recovery(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = (
        "아이템 종류: 장화\n희귀도: 희귀\n희망\n철제 각반\n--------\n홈: S\n"
        "--------\n아이템 레벨: 83\n--------\n{ 룬 속성 부여 }\n"
        "화염 저항 +14(13-15)%\n결속됨: 생명력 최대치 +20"
    )
    normalized = normalizer.normalize("poe2", raw)["normalizedRaw"]
    trade = normalizer.normalize_trade("poe2", normalized)
    assert trade and not trade["unresolvedLines"]
    assert normalized.endswith("+14% to Fire Resistance\nBonded: +20 to maximum Life")
    assert [s["scope"] for s in trade["lines"]] == ["rune", "rune"]


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("name", "base", "effects"),
    [
        (
            "Robust Rune",
            "전쟁광 활",
            ("힘 +9", "공격 시 물리 피해 6~10 추가", "공격 시 화염 피해 6~10 추가"),
        ),
        (
            "Adept Rune",
            "전쟁광 활",
            ("민첩 +9", "공격 시 물리 피해 6~10 추가", "공격 시 번개 피해 1~16 추가"),
        ),
        (
            "Resolve Rune",
            "전쟁광 활",
            ("지능 +9", "공격 시 물리 피해 6~10 추가", "공격 시 냉기 피해 5~8 추가"),
        ),
        (
            "Greater Rune of Leadership",
            "전쟁광 활",
            (
                "소환수가 자신의 물리 피해의 10%를 추가 번개 피해로 획득",
                "소환수가 주는 피해 20% 증가",
            ),
        ),
        (
            "Desert Rune",
            "잿빛 지팡이",
            ("피해의 14%를 추가 화염 피해로 획득", "점화 강도 30% 증가"),
        ),
        (
            "Wolf Idol",
            "지지자 수갑",
            (
                "플레이어가 유발하는 출혈의 강도 15% 증가",
                "플레이어에게 적용되는 출혈 강도 25% 감소",
            ),
        ),
        (
            "Rune of Liberation",
            "전쟁광 활",
            ("호신부 슬롯 +1개", "호신부가 1초마다 충전 0.25 획득"),
        ),
        (
            "Legacy of Elevore",
            "선대의 티아라",
            ("명중을 튕겨낼 시 무작위 호신부 사용", "호신부가 1초마다 충전 0.5 획득"),
        ),
    ],
)
def test_bonded_rune_effects_match_native_socketables(
    normalizer: ItemClipboardNormalizer,
    poe2_engine: Engine,
    name: str,
    base: str,
    effects: tuple[str, ...],
) -> None:
    raw = f"희귀도: 희귀\n희망\n{base}\n--------\n홈: S\n--------\n"
    raw += " (룬)\n결속됨: ".join(effects) + " (룬)"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok", result["unresolvedLines"]
    item = poe2_engine.preview_item(result["normalizedRaw"])["item"]
    assert item["runes"] == [name]
    assert sorted(result["runeLines"]) == sorted(item["runeModifiers"])
    for text in (raw, result["normalizedRaw"]):
        trade = normalizer.normalize_trade("poe2", text)
        assert trade and not trade["unresolvedLines"]
        assert [s["english"] for s in trade["lines"]] == result["runeLines"]
        assert all(s["scope"] == "rune" for s in trade["lines"])


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("line", "category"),
    [
        ("결속됨: 공격 시 카오스 피해 6~10 추가 (룬)", "unrecognized_mod"),
        ("결속됨: 공격 시 물리 피해 -6~10 추가 (룬)", "unrecognized_mod"),
        ("결속됨: 힘 100당 피해 1% 증가 (룬)", "unrecognized_mod"),
        ("결속됨: 원소 주입 획득 시 12% 확률로 (룬)", "unrecognized_mod"),
        ("결속됨: 공격 시 물리 피해 6~10 추가", "rune_conflict"),
        ("화염 저항 20% (룬)", "ambiguous_mod"),
    ],
)
def test_bonded_rune_requires_a_complete_verified_effect(
    normalizer: ItemClipboardNormalizer, line: str, category: str
) -> None:
    raw = "희귀도: 희귀\n희망\n전쟁광 활\n--------\n홈: S\n--------\n" + line
    result = normalizer.normalize("poe2", raw)
    assert result["normalizedRaw"] is None
    assert result["blockCategory"] == category
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and not trade["lines"] and trade["unresolvedLines"] == [line]


@_NEEDS_INDEX
def test_qualified_headers_keep_native_affix_and_scope(
    normalizer: ItemClipboardNormalizer,
) -> None:
    result = normalizer.normalize("poe2", _QUARTERSTAFF)
    assert result["status"] == "ok"
    assert (
        '{ Fractured Suffix Modifier "of Radiance" (Tier: 1) }'
        in result["normalizedRaw"]
    )
    assert (
        "{ Desecrated Prefix Modifier }\nAdds 59(55-65) to 97(90-110) Fire Damage"
        in result["normalizedRaw"]
    )
    wrong = _QUARTERSTAFF.replace("정확도 +114", "생명력 최대치 +114")
    assert normalizer.normalize("poe2", wrong)["status"] == "blocked"
    conflict = _QUARTERSTAFF.replace("정확도 +114", "정확도 +114 (모독됨)")
    assert normalizer.normalize("poe2", conflict)["status"] == "blocked"
    poe1 = _RARE + "\n{ 모독된 접미어 속성 부여 }\n정확도 +114"
    assert normalizer.normalize("poe1", poe1)["status"] == "blocked"


@_NEEDS_INDEX
def test_crafted_header_keeps_native_rolls_and_trade_scope(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = _CRAFTED_QUARTERSTAFF
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith(
        '{ Crafted Prefix Modifier "Gleaming" (Tier: 5) }\n'
        "Adds 17(13-20) to 30(23-34) Physical Damage"
    )
    for text in (raw, result["normalizedRaw"]):
        trade = normalizer.normalize_trade("poe2", text)
        assert trade is not None and not trade["unresolvedLines"]
        assert trade["lines"] == [
            {
                "original": text.splitlines()[-1],
                "english": "Adds 17 to 30 Physical Damage",
                "templateEn": "Adds # to # Physical Damage",
                "scope": "crafted",
                "statId": None,
            }
        ]
    for invalid in (
        raw + " (분열됨)",
        raw.replace("제작된 접두어", "제작된 고정"),
        raw.replace("물리 피해", "화염 피해"),
    ):
        assert normalizer.normalize("poe2", invalid)["status"] == "blocked"
        trade = normalizer.normalize_trade("poe2", invalid)
        assert trade is not None and not trade["lines"] and trade["unresolvedLines"]


@_NEEDS_INDEX
def test_desecrated_affixes_use_their_own_names_and_effects(
    normalizer: ItemClipboardNormalizer,
) -> None:
    prefix = _QUARTERSTAFF.split("{", 1)[0] + (
        '{ 훼손된 접두어 속성 부여 "아마나무의" — 원소, 화염, 상태 이상 }\n'
        "화염 피해 89(86-99)% 증가\n점화 강도 18(14-23)% 증가"
    )
    for raw, heading, count in (
        (prefix, """{ Desecrated Prefix Modifier "Amanamu's" }""", 2),
        (_DESECRATED_STAFF, '{ Desecrated Suffix Modifier "of Ulaman" }', 1),
    ):
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok" and heading in result["normalizedRaw"]
        for label in ("훼손", "훼손됨", "모독된"):
            alias = normalizer.normalize("poe2", raw.replace("훼손된", label))
            assert alias["normalizedRaw"] == result["normalizedRaw"]
        for text in (raw, result["normalizedRaw"]):
            trade = normalizer.normalize_trade("poe2", text)
            assert trade is not None and not trade["unresolvedLines"]
            assert [line["scope"] for line in trade["lines"]] == ["desecrated"] * count
    for bad in (
        _DESECRATED_STAFF + " (제작됨)",
        _DESECRATED_STAFF.replace("- 울라만", "- 아마나무"),
        _DESECRATED_STAFF.replace("접미어", "고정"),
    ):
        assert normalizer.normalize("poe2", bad)["status"] == "blocked"
        trade = normalizer.normalize_trade("poe2", bad)
        assert trade is not None and not trade["lines"]
    other = "연계 10 이상 소진 시 생명력 최대치의 8(6-12)% 회복"
    mixed = _DESECRATED_STAFF + "\n" + other
    assert normalizer.normalize("poe2", mixed)["status"] == "blocked"
    trade = normalizer.normalize_trade("poe2", mixed)
    assert trade and trade["unresolvedLines"] == [other]
    ordinary = normalizer.normalize("poe2", _DESECRATED_STAFF.replace("훼손된 ", ""))
    assert ordinary["status"] == "partial"
    assert "{ Suffix Modifier }" in ordinary["normalizedRaw"]


@_NEEDS_INDEX
def test_ordinary_crafted_mods_require_a_unique_type_match(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = "희귀도: 희귀\n희귀 활\n포대 활\n--------\n치명타 확률 32% 증가 (제작됨)"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith(
        "32% increased Critical Hit Chance (crafted)"
    )
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade is not None and trade["lines"][0]["scope"] == "crafted"
    belt = normalizer.normalize("poe2", raw.replace("포대 활", "이중 허리띠"))
    assert belt["status"] == "blocked" and belt["lines"][-1]["status"] == "ambiguous"


@_NEEDS_INDEX
def test_elemental_weapon_enchant_does_not_resolve_other_ambiguous_effects(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for ko, en in (("화염", "Fire"), ("냉기", "Cold"), ("번개", "Lightning")):
        raw = _ENCHANTED_STAFF.replace("화염", ko)
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok"
        assert result["normalizedRaw"].endswith(f"Adds 15 to 26 {en} Damage (enchant)")
        trade = normalizer.normalize_trade("poe2", raw)
        assert trade and not trade["unresolvedLines"]
        assert trade["lines"][0]["templateEn"] == f"Adds # to # {en} Damage"
        assert trade["lines"][0]["scope"] == "enchant"
        assert trade["lines"][0]["statId"] is None
    for bad in (
        _RARE + "\n화염 피해 15~26 추가 (enchant)",
        _ENCHANTED_STAFF.replace("화염 피해 15~26 추가", "공격 속도 21% 증가"),
    ):
        result = normalizer.normalize("poe2", bad)
        assert result["status"] == "blocked"
        trade = normalizer.normalize_trade("poe2", bad)
        assert trade is not None and trade["unresolvedLines"] == [bad.splitlines()[-1]]


@_NEEDS_INDEX
def test_poe2_corruption_enhancement_on_equipment(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    for base, tags, effect, english in (
        (
            "우아한 육척봉",
            "공격, 속도",
            "공격 속도 7(6-8)% 증가",
            "7(6-8)% increased Attack Speed",
        ),
        (
            "고드름 지팡이",
            "시전자, 속도",
            "시전 속도 12(10-15)% 증가",
            "12(10-15)% increased Cast Speed",
        ),
        (
            "지지자 레깅스",
            "화염, 저항",
            "화염 저항 +22(20-25)%",
            "+22(20-25)% to Fire Resistance",
        ),
        ("루비 반지", "마나", "마나 최대치 +21(20-25)", "+21(20-25) to maximum Mana"),
    ):
        prefix = f"희귀도: 희귀\n희귀 장비\n{base}\n--------\n"
        raw = prefix + f"{{ 타락 향상 — {tags} }}\n{effect}"
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok"
        assert result["normalizedRaw"].endswith(
            "{ Corruption Enhancement }\n" + english
        )
        for text in (raw, result["normalizedRaw"]):
            trade = normalizer.normalize_trade("poe2", text)
            assert trade and not trade["unresolvedLines"]
            assert [line["scope"] for line in trade["lines"]] == ["enchant"]
        item = poe2_engine.preview_item(result["normalizedRaw"])["item"]
        assert not item["unsupportedLines"] and len(item["enchantModifiers"]) == 1


@_NEEDS_INDEX
def test_basic_corrupted_weapon_speed_needs_matching_roll_and_type(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for base, effect, expected in (
        ("우아한 육척봉", "공격 속도 7% 증가", "7% increased Attack Speed"),
        ("고드름 지팡이", "시전 속도 12% 증가", "12% increased Cast Speed"),
    ):
        raw = f"희귀도: 희귀\n희귀 장비\n{base}\n--------\n{effect} (enchant)"
        assert normalizer.normalize("poe2", raw)["normalizedRaw"].endswith(
            expected + " (enchant)"
        )
        trade = normalizer.normalize_trade("poe2", raw)
        assert trade and trade["lines"][0]["english"] == expected
    for bad in (
        "우아한 육척봉\n--------\n시전 속도 12% 증가 (enchant)",
        "고드름 지팡이\n--------\n공격 속도 7% 증가 (enchant)",
        "고드름 지팡이\n--------\n시전 속도 16% 증가 (enchant)",
        "우아한 육척봉\n--------\n{ 타락 향상 }\n공격 속도 7(1-20)% 증가",
        "루비 반지\n--------\n{ 타락 향상 }\n화염 저항 25%",
        "루비 반지\n--------\n{ 타락 향상 }\n마나 최대치 +21 (implicit)",
        "자수정 호신부\n--------\n{ 타락 향상 }\n마나 최대치 +21",
    ):
        assert (
            normalizer.normalize("poe2", "희귀도: 희귀\n희귀 장비\n" + bad)["status"]
            == "blocked"
        )
    assert (
        normalizer.normalize("poe1", _RARE + "\n{ 타락 향상 }\n마나 최대치 +21")[
            "status"
        ]
        == "blocked"
    )


def test_only_a_final_standalone_stash_price_section_is_omitted(
    normalizer: ItemClipboardNormalizer,
) -> None:
    en = normalizer.normalize("poe2", _RARE)["normalizedRaw"].replace("\n", "\r\n")
    for item, footer in (
        (_RARE, "\n--------\n메모: ~b/o 9 divine"),
        (en, "\r\n--------\r\nNote: ~price 1/2 chaos\r\n"),
        (en, "\n--------\n메모: ~price 2.5 divine"),
    ):
        result = normalizer.normalize("poe2", item + footer)
        assert result["status"] == "ok"
        assert (
            result["normalizedRaw"]
            == normalizer.normalize("poe2", item)["normalizedRaw"]
        )
        assert [line["original"] for line in result["lines"]] == (
            item + footer
        ).splitlines()
        trade = normalizer.normalize_trade("poe2", item + footer)
        assert trade == normalizer.normalize_trade("poe2", item)
    price = "메모: ~b/o 9 divine"
    for invalid in (
        _RARE + "\n" + price,
        _RARE + "\n--------\n" + price + "\n--------\n힘 +12",
        _RARE + "\n--------\n" + price + "\n미확인 효과 +9",
        _RARE + "\n--------\n" + price + " 미확인 효과 +9",
        _RARE + "\n미확인 효과 +9\n--------\n" + price,
        _RARE + "\n--------\nNote: arbitrary text",
    ):
        assert normalizer.normalize("poe2", invalid)["status"] == "blocked"
        trade = normalizer.normalize_trade("poe2", invalid)
        assert trade and trade["unresolvedLines"]


@pytest.mark.parametrize(
    ("item_class", "rarity", "text", "label", "base"),
    [
        ("증강물", "화폐", "숙달 룬", "Augment", "Adept Rune"),
        ("증강물", "일반", "곰 우상", "Augment", "Bear Idol"),
        ("증강물", "화폐", "타카티의 영혼 핵", "Augment", "Soul Core of Tacati"),
        ("중첩 가능 화폐", "화폐", "카오스 오브", "Stackable Currency", "Chaos Orb"),
        (
            "경로석",
            "마법",
            "지옥불의 경로석 (15등급) - 숙적",
            "Waystones",
            "Waystone (Tier 15)",
        ),
        ("서판", "희귀", "죽음의 매듭\n균열 서판", "Tablet", "Breach Tablet"),
        ("Tablet", "Magic", "Challenger's Breach Tablet", "Tablet", "Breach Tablet"),
        ("유물", "마법", "요지부동의 단지 유물", "Relics", "Urn Relic"),
    ],
)
def test_verified_trade_bases_do_not_become_equipment(
    normalizer: ItemClipboardNormalizer,
    item_class: str,
    rarity: str,
    text: str,
    label: str,
    base: str,
) -> None:
    raw = (
        f"아이템 종류: {item_class}\n희귀도: {rarity}\n{text}\n--------\n미확인 효과 +9"
    )
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and trade["baseTypeEn"] == base and trade["itemClassEn"] == label
    assert trade["nameEn"] is None and trade["lines"] == []
    assert trade["unresolvedLines"] == ["미확인 효과 +9"]
    assert normalizer.normalize("poe2", raw)["status"] == "blocked"


@_NEEDS_INDEX
def test_poe2_client_subclasses_keep_their_equipment_types(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    for label, name, english in (
        ("거대 방패", "오래된 거대 방패", "Aged Tower Shield"),
        ("타지", "금빛 타지", "Aureate Targe"),
        ("문양 방패", "검은강철 문양 방패", "Blacksteel Crest Shield"),
    ):
        raw = f"아이템 종류: {label}\n희귀도: 일반\n{name}"
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok"
        item = poe2_engine.preview_item(result["normalizedRaw"], "Weapon 2")["item"]
        assert item["baseName"] == english
        trade = normalizer.normalize_trade("poe2", raw)
        assert trade and trade["baseTypeEn"] == english
    wrong = "아이템 종류: 타지\n희귀도: 일반\n오래된 거대 방패"
    assert normalizer.normalize("poe2", wrong)["status"] == "blocked"
    assert normalizer.normalize_trade("poe2", wrong) is None


@_NEEDS_INDEX
def test_same_name_augments_need_an_exact_requirement(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = "아이템 종류: 증강물\n희귀도: 화폐\n분해의 수호하는 룬\n--------\n"
    for requirements, base in (
        ("요구 사항: 레벨 15", "Warding Rune of Disintegration"),
        ("요구 사항:\n레벨: 30", "Warding Rune of Salvaging"),
    ):
        item = normalizer.normalize_trade("poe2", raw + requirements)
        assert item and item["baseTypeEn"] == base and not item["unresolvedLines"]
    for invalid in (
        "",
        "아이템 레벨: 15",
        "요구 사항: 레벨 16",
        "요구 사항: 레벨 15 (augmented)",
        "요구 사항: 레벨 15\n요구 사항: 레벨 30",
    ):
        item, failure = normalizer.normalize_trade_with_diagnostics(
            "poe2", raw + invalid
        )
        assert item is None and failure and failure["reason"] == "base_ambiguous"


def test_trade_base_requires_a_trusted_class_and_unambiguous_name(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for item_class, rarity, title in [
        ("경로석", "일반", "루비 반지"),
        ("서판", "일반", "숙달 룬"),
        ("경로석", "마법", "가짜 경로석 (15등급)"),
        ("경로석", "마법", "도전자의 경로석 (15등급)"),
        ("증강물", "화폐", "가짜 숙달 룬"),
        ("서판", "고유", "가짜\n균열 서판"),
        ("증강물", "희귀", "가짜\n숙달 룬"),
    ]:
        raw = f"아이템 종류: {item_class}\n희귀도: {rarity}\n{title}"
        assert normalizer.normalize_trade("poe2", raw) is None


@_NEEDS_INDEX
def test_trade_cut_gems_resolve_only_within_their_client_class(
    normalizer: ItemClipboardNormalizer,
) -> None:
    # 운영 trade-normalize 422(unsupported_class): 한국어 스킬·보조 젬 시세 검색이 모두 거절됐다.
    tail = "\n--------\n레벨: 20\n퀄리티: +20%\n--------\n요구 사항: 레벨 90"
    for raw, base, label in (
        (f"아이템 종류: 스킬 젬\n아이템 희귀도: 젬\n얼음 폭발{tail}", "Ice Nova", "Skill Gems"),
        (f"아이템 종류: 보조 젬\n아이템 희귀도: 젬\n근접 전투 I{tail}", "Close Combat I", "Support Gems"),
        ("Item Class: Skill Gems\nRarity: Gem\nIce Nova", "Ice Nova", "Skill Gems"),
        ("Item Class: Support Gems\nRarity: Gem\nClose Combat I", "Close Combat I", "Support Gems"),
    ):
        item, failure = normalizer.normalize_trade_with_diagnostics("poe2", raw)
        assert failure is None, failure
        assert item is not None
        assert (item["rarity"], item["itemClassEn"], item["baseTypeEn"]) == ("gem", label, base)
        # 젬 설명 줄은 검색 옵션이 되지 않는다.
        assert item["lines"] == [] and item["nameEn"] is None

    for raw, reason in (
        # 클래스와 젬 종류가 다르면 이름이 있어도 베이스로 인정하지 않는다.
        ("아이템 종류: 스킬 젬\n아이템 희귀도: 젬\n근접 전투 I", "base_unrecognized"),
        ("아이템 종류: 보조 젬\n아이템 희귀도: 젬\n얼음 폭발", "base_unrecognized"),
        ("아이템 종류: 스킬 젬\n아이템 희귀도: 젬\n없는 젬", "base_unrecognized"),
        ("아이템 종류: 스킬 젬\n아이템 희귀도: 일반\n얼음 폭발", "unsupported_rarity"),
        # 한국어 이름 하나가 두 젬을 가리키면 고르지 않는다(Ice Fragments·Ice Shards, Pin·Pinned).
        ("아이템 종류: 스킬 젬\n아이템 희귀도: 젬\n얼음 파편", "base_ambiguous"),
        ("아이템 종류: 보조 젬\n아이템 희귀도: 젬\n고정", "base_ambiguous"),
    ):
        item, failure = normalizer.normalize_trade_with_diagnostics("poe2", raw)
        assert item is None and failure and failure["reason"] == reason, (raw, failure)


@_NEEDS_INDEX
def test_trade_advanced_ko_and_en_have_same_filters(
    normalizer: ItemClipboardNormalizer,
) -> None:
    trade = normalizer.normalize_trade("poe2", _QUARTERSTAFF)
    assert trade is not None
    assert trade["game"] == "poe2" and trade["rarity"] == "rare"
    assert trade["itemClassEn"] == "Quarterstaves" and trade["nameEn"] is None
    assert trade["baseTypeEn"] == "Graceful Quarterstaff"
    assert trade["unresolvedLines"] == []
    assert [line["scope"] for line in trade["lines"]] == [
        "fractured",
        "fractured",
        "desecrated",
        "explicit",
    ]
    assert trade["lines"][2] == {
        "original": "화염 피해 59(55-65)~97(90-110) 추가",
        "english": "Adds 59 to 97 Fire Damage",
        "templateEn": "Adds # to # Fire Damage",
        "scope": "desecrated",
        "statId": None,
    }
    english = normalizer.normalize("poe2", _QUARTERSTAFF)["normalizedRaw"]
    native = normalizer.normalize_trade("poe2", english)
    assert native is not None and not native["unresolvedLines"]
    for actual, expected in zip(native["lines"], trade["lines"], strict=True):
        assert {**actual, "original": expected["original"]} == expected


@_NEEDS_INDEX
def test_trade_scopes_do_not_change_simulation_safety(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = (
        _RARE
        + "\n화염 저항 +20% (룬)\n마나 최대치 +30 (인챈트)\n힘 10당 무기 피해 7% 증가\n미확인 속성 +33"
    )
    result = normalizer.normalize_trade("poe2", raw)
    assert result is not None
    assert result["unresolvedLines"] == ["미확인 속성 +33"]
    assert [(line["templateEn"], line["scope"]) for line in result["lines"]] == [
        ("+#% to Fire Resistance", "implicit"),
        ("+# to maximum Life", "explicit"),
        ("+#% to Cold Resistance", "explicit"),
        ("+#% to Fire Resistance", "rune"),
        ("+# to maximum Mana", "enchant"),
        ("#% increased Weapon Damage per 10 Strength", "explicit"),
    ]
    assert normalizer.normalize("poe2", raw.split("\n미확인")[0])["status"] == "blocked"
    unique = normalizer.normalize_trade(
        "poe2", "희귀도: 고유\n영원한 응시\n담청색 목걸이\n--------\n마나 최대치 +48"
    )
    assert unique is not None and unique["nameEn"] == "The Everlasting Gaze"
    assert unique["baseTypeEn"] == "Azure Amulet" and unique["itemClassEn"] == "Amulets"
    assert (
        normalizer.normalize_trade("poe2", _RARE.replace("루비 반지", "쌍보석 반지"))
        is None
    )
    assert normalizer.normalize_trade("poe2", " ") is None


def test_trade_poe1_rare_filters_and_uncertain_lines(
    normalizer: ItemClipboardNormalizer,
) -> None:
    trade = normalizer.normalize_trade("poe1", _RARE + "\n화염 저항 -25%")
    assert trade is not None and trade["game"] == "poe1"
    assert trade["baseTypeEn"] == "Ruby Ring" and trade["nameEn"] is None
    assert trade["unresolvedLines"] == ["화염 저항 -25%"]
    assert [line["english"] for line in trade["lines"]] == [
        "+29% to Fire Resistance",
        "+37 to maximum Life",
        "+23% to Cold Resistance",
    ]


@_NEEDS_INDEX
def test_trade_ordinary_marks_and_invalid_sections(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = _QUARTERSTAFF.split("{", 1)[0] + (
        "화염 피해 59~97 추가 (분열됨)\n"
        "1초마다 생명력의 1.5(1.1-1.9)% 재생 (제작됨)\n"
        "{ 모독된 룬 속성 부여 }\n마나 최대치 +30\n"
        "{ 룬 속성 부여 }\n냉기 저항 +14%"
    )
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade is not None
    assert trade["unresolvedLines"] == ["{ 모독된 룬 속성 부여 }", "마나 최대치 +30"]
    assert [(line["english"], line["scope"]) for line in trade["lines"]] == [
        ("Adds 59 to 97 Fire Damage", "fractured"),
        ("Regenerate 1.5% of maximum Life per second", "crafted"),
        ("+14% to Cold Resistance", "rune"),
    ]


def test_partial_only_for_unnecessary_metadata(
    normalizer: ItemClipboardNormalizer,
) -> None:
    label = '{ 접두어 속성 "사전에 없는 접사" (등급: 4) }'
    raw = _RARE.replace("생명력 최대치", label + "\n생명력 최대치")
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "partial"
    assert result["unresolvedLines"] == [label]
    assert "{ Prefix Modifier }\n+37 to maximum Life" in result["normalizedRaw"]
    assert (
        normalizer.normalize("poe2", raw + "\n알 수 없는 효과")["status"] == "blocked"
    )
    assert normalizer.normalize("poe2", _RARE + "\n" + label)["status"] == "blocked"


@_NEEDS_INDEX
def test_implicit_context_identifies_base_and_effect(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = _RARE.replace("루비 반지", "쌍보석 반지")
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "blocked"
    assert result["lines"][3]["status"] == "ambiguous"
    both = raw.replace("화염 저항 +29%", "화염 및 냉기 저항 +14%")
    assert "Two-Stone Ring" in normalizer.normalize("poe2", both)["normalizedRaw"]
    conflicting = both + "\n냉기 및 번개 저항 +16% (implicit)"
    assert normalizer.normalize("poe2", conflicting)["status"] == "blocked"
    iron = _RARE.replace("루비 반지", "철제 반지").replace(
        "화염 저항 +29%", "공격 시 물리 피해 1~4 추가"
    )
    assert (
        "Adds 1 to 4 Physical Damage to Attacks (implicit)"
        in normalizer.normalize("poe2", iron)["normalizedRaw"]
    )
    explicit = normalizer.normalize("poe2", iron.replace(" (implicit)", ""))
    assert (
        explicit["lines"][7]["normalized"] == "Adds 1 to 4 Physical Damage to Attacks"
    )


@_NEEDS_INDEX
def test_poe2_client_wording_preserves_rolls_and_trade_templates(
    normalizer: ItemClipboardNormalizer,
) -> None:
    quiver = "희귀도: 희귀\n희귀 장비\n쌍촉 화살통\n--------\n"
    effect = "일반 정확도 24(20-30)% 증가 (implicit)"
    result = normalizer.normalize("poe2", quiver + effect)
    assert result["normalizedRaw"].endswith(
        "24(20-30)% increased Accuracy Rating (implicit)"
    )
    trade = normalizer.normalize_trade("poe2", quiver + effect)
    assert trade and trade["lines"] == [
        {
            "original": effect,
            "english": "24% increased Accuracy Rating",
            "templateEn": "#% increased Accuracy Rating",
            "scope": "implicit",
            "statId": None,
        }
    ]
    for base, ko, en in (
        (
            "사파이어",
            "소환수 모든 원소 저항 +10%",
            "Minions have +10% to all Elemental Resistances",
        ),
        (
            "루비",
            "소환수 효과 범위 12% 증가",
            "Minions have 12% increased Area of Effect",
        ),
        (
            "에메랄드",
            "피해를 주는 상태 이상의 피해 5%만큼 가속",
            "Damaging Ailments deal damage 5% faster",
        ),
        (
            "에메랄드",
            "덫 투척에 대한 재사용 대기시간 회복 속도 9% 증가",
            "9% increased Cooldown Recovery Rate for throwing Traps",
        ),
        ("조잡한 활", "투사체가 갈라짐", "Projectiles Fork"),
    ):
        raw = f"희귀도: 희귀\n희귀 장비\n{base}\n--------\n{ko}"
        assert normalizer.normalize("poe2", raw)["normalizedRaw"].endswith(en)
    for text in (
        "일반 정확도 #% 증가",
        "일반 정확도 12% 증가 시 발동",
        "치명타 확률 8% 감소",
    ):
        assert normalizer.normalize("poe2", quiver + text)["status"] == "blocked"


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("base", "ko", "en"),
    [
        ("다부진 미트", "시전 속도 9% 증가", "9% increased Cast Speed"),
        ("루비 반지", "공격 속도 9% 증가", "9% increased Attack Speed"),
        (
            "조잡한 활",
            "피해의 20%를 추가 화염 피해로 획득",
            "Gain 20% of Damage as Extra Fire Damage",
        ),
        (
            "합금 석궁",
            "피해의 25%를 추가 번개 피해로 획득",
            "Gain 25% of Damage as Extra Lightning Damage",
        ),
        (
            "생가죽 허리띠",
            "공물 생성 시 38% 확률로 불사의 집정관 획득 (훼손됨)",
            "38% chance to gain Archon of Undeath when you create an Offering (desecrated)",
        ),
        (
            "생가죽 허리띠",
            "지난 8초 이내 냉기 주입을 획득한 경우 냉기 피해 48% 증가 (훼손됨)",
            "48% increased Cold Damage if you've collected a Cold Infusion in the past 8 seconds (desecrated)",
        ),
    ],
)
def test_poe2_special_rolls_disambiguate_basic_rare_copies(
    normalizer: ItemClipboardNormalizer, base: str, ko: str, en: str
) -> None:
    raw = f"희귀도: 희귀\n희귀 장비\n{base}\n--------\n{ko}"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith("\n" + en)
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and trade["lines"][0]["english"] == en.removesuffix(" (desecrated)")


@_NEEDS_INDEX
def test_poe2_special_rolls_need_matching_kind_range_and_marker(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for base, text in (
        ("다부진 미트", "시전 속도 13% 증가"),
        ("다부진 미트", "시전 속도 9(1-20)% 증가"),
        ("루비 반지", "공격 속도 7% 증가 (implicit)"),
        ("조잡한 활", "피해의 25%를 추가 화염 피해로 획득"),
        ("합금 석궁", "피해의 20%를 추가 번개 피해로 획득"),
        ("생가죽 허리띠", "공물 생성 시 38% 확률로 불사의 집정관 획득"),
    ):
        raw = f"희귀도: 희귀\n희귀 장비\n{base}\n--------\n{text}"
        result = normalizer.normalize("poe2", raw)
        assert result["blockCategory"] == "ambiguous_mod"
        assert result["normalizedRaw"] is None


@_NEEDS_INDEX
def test_poe2_vaal_unique_and_unscalable_markers(
    normalizer: ItemClipboardNormalizer,
) -> None:
    unique = "희귀도: 고유\n죽음의 재촉\n에메랄드 반지\n--------\n"
    basic = "생명력 최대치 +210 (mutated) — 변경이 불가능한 값"
    other_order = "생명력 최대치 +210 — 변경이 불가능한 값 (mutated)"
    for effect in (basic, other_order):
        result = normalizer.normalize("poe2", unique + effect)
        assert result["normalizedRaw"].endswith(
            "+210 to maximum Life — Unscalable Value (mutated)"
        )
    advanced = unique + "{ 바알 고유 속성 }\n생명력 최대치 +210(205-221)"
    assert normalizer.normalize("poe2", advanced)["normalizedRaw"].endswith(
        "{ Vaal Unique Modifier }\n+210(205-221) to maximum Life"
    )
    for raw in (
        _RARE + "\n" + basic,
        unique + basic + " — 변경이 불가능한 값",
        unique + "{ 바알 고유 속성 }\n생명력 최대치 +210 (분열됨)",
    ):
        assert normalizer.normalize("poe2", raw)["status"] == "blocked"


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("header", "effect", "expected"),
    [
        (
            "일반\n라멜라 사슬옷",
            "재사용 대기시간 회복 속도 20% 증가 (implicit)",
            "20% increased Cooldown Recovery Rate",
        ),
        (
            "일반\n생물정역학 반지",
            "모든 저항 최대치 +1% (implicit)",
            "+1% to all maximum Resistances",
        ),
        (
            "고유\n페이스브레이커\n다부진 미트",
            "기절 축적 37% 증가",
            "37% increased Stun Buildup",
        ),
        (
            "고유\n깨진 흥\n리넨 싸개",
            "플라스크가 생명력을 회복하지 않음",
            "Flasks do not recover Life",
        ),
        (
            "고유\n노여움의 첨탑\n나선 창",
            "카오스 피해 201~333 추가",
            "Adds 201 to 333 Chaos damage",
        ),
        (
            "고유\n원소포식\n사냥꾼 두건",
            "호신부가 1초마다 충전 0.5 획득",
            "Charms gain 0.5 charges per Second",
        ),
        (
            "고유\n원소포식\n사냥꾼 두건",
            "호신부가 1초마다 충전 1 획득",
            "Charms gain 1 charge per Second",
        ),
        (
            "고유\n모래 폭풍의 얼굴\n사슬 티아라",
            "매초, 접근해 있는 적들에게 20초 동안 치명타 약화 유발",
            "Every second, inflicts Critical Weakness on enemies in your Presence for 20 seconds",
        ),
        (
            "고유\n솔루스 입세\n우수한 얼굴",
            "여러 스킬에 각각의 혈통 보조 젬을 1개 추가 장착 가능",
            "You can Socket an additional copy of each Lineage Support Gem, in different Skills",
        ),
    ],
)
def test_poe2_base_and_unique_use_native_spelling(
    normalizer: ItemClipboardNormalizer, header: str, effect: str, expected: str
) -> None:
    raw = f"희귀도: {header}\n--------\n{effect}"
    result = normalizer.normalize("poe2", raw)
    suffix = " (implicit)" if effect.endswith(" (implicit)") else ""
    assert result["normalizedRaw"].endswith(expected + suffix)
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and trade["lines"][0]["english"] == expected


@_NEEDS_INDEX
def test_poe2_native_spelling_needs_matching_evidence(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for raw in (
        "희귀도: 일반\n루비 반지\n--------\n기절 축적 37% 증가 (implicit)",
        "희귀도: 희귀\n희귀 장비\n황금 불꽃\n--------\n카오스 저항 최대치 +5%",
        "희귀도: 고유\n원소포식\n사냥꾼 두건\n--------\n호신부가 1초마다 충전 2 획득",
        # 'Stack' (1-3) and 'Stacks' (3-5) both cover 3.
        "희귀도: 고유\n잔혹성의 인형\n사슴 뿔 집중구\n--------\n주문으로 치명타 명중 시 치명타 약화 3중첩 적용",
    ):
        assert normalizer.normalize("poe2", raw)["blockCategory"] == "ambiguous_mod"


@_NEEDS_INDEX
def test_ordinary_copy_requires_one_matching_affix(
    normalizer: ItemClipboardNormalizer,
) -> None:
    cast = "시전 속도 14% 증가"
    result = normalizer.normalize("poe2", _RARE + "\n" + cast)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith("\n14% increased Cast Speed")
    for raw in (
        _RARE + "\n" + cast + " (implicit)",
        "희귀도: 희귀\n희귀 허리띠\n이중 허리띠\n--------\n" + cast,
        "희귀도: 희귀\n희귀 석궁\n합금 석궁\n--------\n유탄 스킬의 재사용 횟수 +4회",
        "희귀도: 고유\n죽음의 재촉\n에메랄드 반지\n--------\n화염 저항 25%",
    ):
        blocked = normalizer.normalize("poe2", raw)
        assert blocked["normalizedRaw"] is None
        assert blocked["lines"][-1]["status"] == "ambiguous"
        assert blocked["unresolvedLines"] == [raw.splitlines()[-1]]


_DAGGER = (
    "희귀도: 희귀\n희귀 단검\n출혈 과다 단검\n--------\n아이템 레벨: 83\n--------\n"
)
_BLOOD = "이 무기의 매복 명중이 준 피해의 29(21-37)%와 동일한\n타락한 피를 명중 시 유발"
_BLOOD_EN = (
    "Ambushing Hits with this Weapon inflict Corrupted Blood on\n"
    "Hit equal to 29(21-37)% of Damage dealt"
)
_DAGGER_PREFIXES = (
    '{ 접두어 속성 부여 "잔혹한" }\n물리 피해 140(135-154)% 증가\n'
    '{ 접두어 속성 부여 "독재자의" }\n물리 피해 75(75-79)% 증가\n정확도 +180(175-200)'
)


@_NEEDS_INDEX
@pytest.mark.parametrize("advanced", [False, True])
def test_multiline_implicit_is_one_trade_effect(
    normalizer: ItemClipboardNormalizer, advanced: bool
) -> None:
    effect = _BLOOD if advanced else _BLOOD.replace("(21-37)", "") + " (implicit)"
    raw = _DAGGER + ("{ 고정 속성 부여 }\n" if advanced else "") + effect
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert [line["original"] for line in result["lines"]] == raw.splitlines()
    expected = _BLOOD_EN if advanced else _BLOOD_EN.replace("(21-37)", "")
    if not advanced:
        expected = " (implicit)\n".join(expected.splitlines()) + " (implicit)"
    assert result["normalizedRaw"].endswith(expected)
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and not trade["unresolvedLines"]
    assert len(trade["lines"]) == 1
    line = trade["lines"][0]
    assert line["scope"] == "implicit" and line["original"] == effect
    assert line["english"] == _BLOOD_EN.replace("(21-37)", "")
    english = normalizer.normalize_trade("poe2", result["normalizedRaw"])
    assert english and not english["unresolvedLines"]
    assert len(english["lines"]) == 1
    assert english["lines"][0]["scope"] == "implicit"
    for boundary in ("\n", "--------\n", "{ 접두어 속성 부여 }\n"):
        split = raw.replace("\n타락한 피", "\n" + boundary + "타락한 피")
        assert normalizer.normalize("poe2", split)["status"] == "blocked"


@_NEEDS_INDEX
def test_multiline_effect_reports_the_same_failure_on_each_line(
    normalizer: ItemClipboardNormalizer,
) -> None:
    implicit = _BLOOD + " (implicit)"
    for text, status, category in (
        (implicit + "\n" + implicit, "ambiguous", "ambiguous_mod"),
        (_BLOOD + " (rune)", "unknown", "rune_conflict"),
    ):
        result = normalizer.normalize("poe2", _DAGGER + text)
        assert result["blockCategory"] == category
        first, last = result["lines"][-2:]
        assert first["status"] == last["status"] == status
        assert first["reason"] and first["reason"] == last["reason"]
        assert result["unresolvedLines"] == text.splitlines()[-2:]
        assert result["lines"][2]["status"] == "ok"


@_NEEDS_INDEX
def test_dagger_normal_and_hybrid_copy_equip_together(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    basic = (
        _DAGGER
        + _BLOOD.replace("(21-37)", "")
        + " (implicit)\n--------\n물리 피해 215% 증가\n정확도 +180"
    )
    advanced = (
        _DAGGER + "{ 고정 속성 부여 }\n" + _BLOOD + "\n--------\n" + _DAGGER_PREFIXES
    )
    copied = normalizer.normalize_affix_item("poe2", advanced)
    assert copied and copied.implicit_lines == tuple(_BLOOD_EN.splitlines())
    for slot, text in (("Weapon 1", basic), ("Weapon 2", advanced)):
        raw = normalizer.normalize("poe2", text)["normalizedRaw"]
        assert poe2_engine.preview_item(raw)["candidateSlots"] == [
            "Weapon 1",
            "Weapon 2",
        ]
        assert not poe2_engine.equip(slot, raw=raw)["displaced"]
    ordinary, hybrid = (
        poe2_engine.get_item(slot)["item"] for slot in ("Weapon 1", "Weapon 2")
    )
    assert ordinary["baseName"] == hybrid["baseName"] == "Bloodletting Dagger"
    assert ordinary["properties"] == hybrid["properties"]
    assert hybrid["explicits"][:2] == [
        "140% increased Physical Damage",
        "75% increased Physical Damage",
    ]
    for item in (ordinary, hybrid):
        assert len(item["implicits"]) == 2
        assert "inflict Corrupted Blood" in item["implicits"][0]
        assert item["implicits"][1].startswith("Hit equal to ")


@_NEEDS_INDEX
@pytest.mark.parametrize("base", ["화로 덫", "방화범의 덫"])
def test_poe2_multiline_trap_implicit_uses_full_base_detail(
    normalizer: ItemClipboardNormalizer, base: str
) -> None:
    effect = (
        "플레이어가 유발한 점화가 0.5초 동안 1.5미터 내에 머무르는\n다른 적들에게 확산"
    )
    raw = f"희귀도: 일반\n{base}\n--------\n{effect} (implicit)"
    en = "Ignites you inflict spread to other Enemies that\nstay within 1.5 metres for 0.5 seconds"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith(
        en.replace("\n", " (implicit)\n") + " (implicit)"
    )
    for text in (
        raw,
        result["normalizedRaw"],
        raw.replace(effect + " (implicit)", "{ 고정 속성 }\n" + effect),
    ):
        trade = normalizer.normalize_trade("poe2", text)
        assert trade and len(trade["lines"]) == 1
        assert trade["lines"][0]["english"] == en
        assert trade["lines"][0]["scope"] == "implicit"
    for text in (
        raw.replace(base, "루비 반지"),
        raw.replace(effect, "다른 적들에게 확산"),
    ):
        assert normalizer.normalize("poe2", text)["blockCategory"] == "ambiguous_mod"


def test_multiline_exact_and_reordered_template(
    normalizer: ItemClipboardNormalizer,
) -> None:
    exact = "혼미 축적 유발 불가\n혼미 유발 불가 — 변경이 불가능한 값 (분열됨)"
    result = normalizer.normalize("poe2", _RARE + "\n" + exact)
    assert result["status"] == "ok"
    assert (
        "Cannot inflict Daze — Unscalable Value (fractured)" in result["normalizedRaw"]
    )
    raw = (
        "희귀도: 고유\n키타바의 갈증\n맹신자 투구\n--------\n"
        "스킬 사용 또는 발동을 위해 초기 비용으로 마나 100 이상 소모 시\n"
        "50%의 확률로 장착된 주문 발동, 재사용 대기시간 0.1초"
    )
    result = normalizer.normalize("poe1", raw)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith(
        "50% chance to Trigger Socketed Spells when you Spend at least 100 Mana on an\n"
        "Upfront Cost to Use or Trigger a Skill, with a 0.1 second Cooldown"
    )


@_NEEDS_INDEX
def test_duplicate_stat_requires_distinct_affix_headers(
    normalizer: ItemClipboardNormalizer,
) -> None:
    result = normalizer.normalize("poe2", _DAGGER + _DAGGER_PREFIXES)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].count("increased Physical Damage") == 2
    for text in (
        _DAGGER_PREFIXES + "\n물리 피해 75% 증가",
        _DAGGER_PREFIXES + "\n--------\n물리 피해 75% 증가",
        "물리 피해 140% 증가\n" + _DAGGER_PREFIXES,
    ):
        result = normalizer.normalize("poe2", _DAGGER + text)
        assert (
            result["status"] == "blocked" and result["blockCategory"] == "ambiguous_mod"
        )


@_NEEDS_INDEX
def test_poe2_scoped_equipment_readings(normalizer: ItemClipboardNormalizer) -> None:
    for text, expected in (
        (
            "{ 고정 속성 부여 }\n치명타 확률 22(20-24)% 증가",
            "22(20-24)% increased Critical Hit Chance",
        ),
        ("공격 속도 5% 증가 (implicit)", "5% increased Attack Speed (implicit)"),
        ("명중한 적 하나당 생명력 2 획득", "Grants 2 Life per Enemy Hit"),
    ):
        result = normalizer.normalize("poe2", _DAGGER + text)
        assert result["status"] == "ok" and result["normalizedRaw"].endswith(expected)
    staff = "희귀도: 희귀\n희귀 장비\n고드름 지팡이\n--------\n"
    effect = "피해의 47(40-50)%를 추가 카오스 피해로 획득"
    assert normalizer.normalize("poe2", staff + effect)["status"] == "blocked"
    for text, status in (
        (effect + " (모독)", "ok"),
        ('{ 훼손된 접두어 속성 부여 "사전에 없는 접사" }\n' + effect, "partial"),
    ):
        result = normalizer.normalize("poe2", staff + text)
        assert result["status"] == status
        assert (
            "Gain 47(40-50)% of Damage as Extra Chaos Damage" in result["normalizedRaw"]
        )
        trade = normalizer.normalize_trade("poe2", staff + text)
        assert trade and trade["lines"][0]["scope"] == "desecrated"
    reload = (
        "희귀도: 희귀\n희귀 장비\n합금 석궁\n--------\n"
        '{ 훼손된 접미어 속성 부여 "- 쿠르갈" }\n재장전 속도 19(17-25)% 증가'
    )
    result = normalizer.normalize("poe2", reload)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith("19(17-25)% increased Reload speed")


@_NEEDS_INDEX
def test_poe2_advanced_fixed_rolls_use_current_value(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    for base, header, effect, english in (
        (
            "지지자 레깅스",
            '{ 접두어 속성 부여 "헬리온의"(등급: 1, 레벨: 82) — 속도 }',
            "이동 속도 38(35)% 증가",
            "38% increased Movement Speed",
        ),
        (
            "호박 목걸이",
            '{ 접미어 속성 부여 "- 악령술사"(레벨: 75) }',
            "모든 주문 스킬 레벨 +3(3)",
            "+3 to Level of all Spell Skills",
        ),
        (
            "기원 허리띠",
            "{ 고정 속성 부여 }",
            "호신부 슬롯 1(1)개 보유",
            "Has 1 Charm Slot",
        ),
    ):
        prefix = f"희귀도: 희귀\n희귀 장비\n{base}\n--------\n{header}\n"
        raw = prefix + effect
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok"
        assert result["normalizedRaw"].endswith("\n" + english)
        preview = poe2_engine.preview_item(result["normalizedRaw"])["item"]
        assert not preview["unsupportedLines"]
        for text in (raw, result["normalizedRaw"]):
            trade = normalizer.normalize_trade("poe2", text)
            assert trade and not trade["unresolvedLines"]
            assert trade["lines"][0]["english"] == english
    belt = "희귀도: 희귀\n희귀 장비\n기원 허리띠\n--------\n{ 고정 속성 부여 }\n"
    for malformed in ("1(1)2", "1(1)(1-3)", "1(기타)"):
        bad = belt + f"호신부 슬롯 {malformed}개 보유"
        assert normalizer.normalize("poe2", bad)["status"] == "blocked"


@_NEEDS_INDEX
def test_poe2_crossbow_fixed_counts_require_matching_suffix(
    normalizer: ItemClipboardNormalizer,
) -> None:
    base = "희귀도: 희귀\n희귀 석궁\n합금 석궁\n--------\n"
    for text, expected, wrong in (
        ("볼트 1개 추가 장전", "Loads an additional bolt", "- 격발"),
        (
            "유탄 스킬이 투사체 1개 추가 발사",
            "Grenade Skills Fire an additional Projectile",
            "- 포격",
        ),
    ):
        result = normalizer.normalize("poe2", base + text)
        assert result["status"] == "ok" and result["normalizedRaw"].endswith(expected)
        trade = normalizer.normalize_trade("poe2", base + text)
        assert trade and trade["lines"][0]["english"] == expected
        mismatched = base + f'{{ 접미어 속성 부여 "{wrong}" }}\n' + text
        assert normalizer.normalize("poe2", mismatched)["status"] == "blocked"
        trade = normalizer.normalize_trade("poe2", mismatched)
        assert trade and not trade["lines"]


@_NEEDS_INDEX
def test_grenade_use_count_must_match_the_affix(
    normalizer: ItemClipboardNormalizer,
) -> None:
    base = "희귀도: 희귀\n희귀 석궁\n합금 석궁\n--------\n"
    for count, label, unit in (
        (1, "저장", "Use"),
        (2, "군수품", "Uses"),
        (3, "적축", "Uses"),
    ):
        effect = f"유탄 스킬의 재사용 횟수 +{count}회"
        header = f'{{ 접미어 속성 부여 "- {label}" }}\n'
        for prefix in ("", header):
            raw = base + prefix + effect
            result = normalizer.normalize("poe2", raw)
            assert result["status"] == "ok"
            assert result["normalizedRaw"].endswith(
                f"Grenade Skills have +{count} Cooldown {unit}"
            )
        wrong = base + header + effect.replace(str(count), str(count % 3 + 1))
        assert normalizer.normalize("poe2", wrong)["status"] == "blocked"
        trade = normalizer.normalize_trade("poe2", wrong)
        assert trade and not trade["lines"]


@_NEEDS_INDEX
def test_poe2_charm_display_lines_are_not_modifiers(
    normalizer: ItemClipboardNormalizer,
) -> None:
    display = "4초 지속\n사용 시 충전 40 중 30 소모\n현재 충전량: 40"
    hint = (
        "조건이 충족되면 자동으로 사용됩니다. 허리띠에 장착 중일 때만 충전이 유지됩니다. "
        "우물에서 충전하거나 몬스터를 처치해서 충전할 수 있습니다."
    )
    raw = (
        "아이템 종류: 호신부\n희귀도: 마법\n자수정 호신부 - 외과의사\n--------\n"
        f"{display}\n--------\n요구 사항: 레벨 40\n--------\n아이템 레벨: 83\n--------\n"
        "{ 고정 속성 }\n명중으로 카오스 피해를 받을 때 사용됨\n--------\n"
        '{ 접미어 속성 부여 "- 외과의사" (등급: 1) — 플라스크 }\n'
        f"적 처치 시 33(31-35)%의 확률로 충전 획득\n--------\n{hint}"
    )
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert [
        line["original"] for line in result["lines"] if line["normalized"] == ""
    ] == [*display.splitlines(), hint]
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and [line["scope"] for line in trade["lines"]] == [
        "implicit",
        "explicit",
    ]
    assert normalizer.normalize("poe2", _RARE + "\n4초 지속")["status"] == "blocked"
    assert (
        normalizer.normalize("poe2", raw.replace("4초 지속", "4초 지속 +20%"))["status"]
        == "blocked"
    )


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("base", "header", "roll", "value"),
    [
        ("호박 목걸이", "", "22", "22"),
        ("호박 목걸이", "", "22(20-24)", "22"),
        (
            "포대 활",
            '{ 접미어 속성 부여 "- 재난" (등급: 4) — 공격, 치명타 }\n',
            "29(27-36)",
            "29",
        ),
    ],
)
def test_poe2_short_critical_chance_uses_item_and_affix_context(
    normalizer: ItemClipboardNormalizer, base: str, header: str, roll: str, value: str
) -> None:
    effect = f"치명타 확률 {roll}% 증가"
    raw = f"희귀도: 희귀\n죽음의 매듭\n{base}\n--------\n{header}{effect}"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith(f"\n{roll}% increased Critical Hit Chance")
    assert result["lines"][-1]["original"] == effect
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade is not None and not trade["unresolvedLines"]
    assert trade["lines"] == [
        {
            "original": effect,
            "english": f"{value}% increased Critical Hit Chance",
            "templateEn": "#% increased Critical Hit Chance",
            "scope": "explicit",
            "statId": None,
        }
    ]


@_NEEDS_INDEX
def test_poe2_short_critical_chance_still_requires_one_matching_effect(
    normalizer: ItemClipboardNormalizer,
) -> None:
    belt = "희귀도: 희귀\n희귀 허리띠\n이중 허리띠\n--------\n치명타 확률 22% 증가"
    ambiguous = normalizer.normalize("poe2", belt)
    assert ambiguous["status"] == "blocked"
    assert ambiguous["lines"][-1]["status"] == "ambiguous"
    trade = normalizer.normalize_trade("poe2", belt)
    assert trade is not None and not trade["lines"]
    assert trade["unresolvedLines"] == ["치명타 확률 22% 증가"]
    mismatch = _ADVANCED.replace("화염 저항 +23(21-25)%", "치명타 확률 22% 증가")
    assert normalizer.normalize("poe2", mismatch)["status"] == "blocked"
    flat = normalizer.normalize("poe2", _RARE + "\n치명타 확률 +2%")
    assert flat["normalizedRaw"].endswith("\n+2% to Critical Hit Chance")


@pytest.mark.skipif(
    not DbStore().has_game("poe1"), reason="requires the published PoE1 DB bundle"
)
def test_poe1_critical_chance_keeps_strike_wording(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = "희귀도: 희귀\n희귀 활\n합성궁\n--------\n치명타 확률 29% 증가"
    result = normalizer.normalize("poe1", raw)
    assert result["normalizedRaw"].endswith("\n29% increased Critical Strike Chance")


@_NEEDS_INDEX
def test_ordinary_unique_uses_its_own_explicit_effects(
    normalizer: ItemClipboardNormalizer,
) -> None:
    effect = "\n--------\n물리 공격 피해의 5%를 생명력으로 흡수"
    ring = normalizer.normalize(
        "poe2", "희귀도: 고유\n죽음의 재촉\n에메랄드 반지" + effect
    )
    bow = normalizer.normalize("poe2", "희귀도: 고유\n슬리버텅\n맹신자 활" + effect)
    assert ring["normalizedRaw"].endswith(
        "\nLeech 5% of Physical Attack Damage as Life"
    )
    assert bow["normalizedRaw"].endswith("\nLeeches 5% of Physical Damage as Life")
    new_roll = "희귀도: 고유\n죽음의 재촉\n에메랄드 반지\n--------\n{ Unique Modifier }\n시전 속도 14% 증가"
    assert normalizer.normalize("poe2", new_roll)["normalizedRaw"].endswith(
        "\n14% increased Cast Speed"
    )


# Constructed rolls on a known title/base pair, not Blackgleam's native modifiers.
_MANA_QUIVER = """아이템 종류: 화살통
희귀도: 고유
검은 섬광
불 화살통
--------
아이템 레벨: 81
--------
스킬 부여: 12레벨 마나 폭풍 (최대 레벨 18)
--------
{ 고유 속성 부여 }
물리 공격 피해의 8.9(8-10)%를 마나로 흡수
--------
활 장착 시에만 장착할 수 있습니다."""


@_NEEDS_INDEX
@pytest.mark.parametrize(
    "raw",
    [
        _MANA_QUIVER,
        _MANA_QUIVER.replace("최대 레벨", "Max Level").replace(
            "활 장착 시에만 장착할 수 있습니다.",
            "Can only be equipped if you are wielding a Bow.",
        ),
    ],
    ids=["ko", "mixed"],
)
def test_poe2_quiver_skill_cap_and_footer(
    normalizer: ItemClipboardNormalizer, raw: str
) -> None:
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert [row["original"] for row in result["lines"]] == raw.splitlines()
    assert not result["lines"][-1]["normalized"]
    assert "Grants Skill: Level 18 Mana Tempest\n" in result["normalizedRaw"]
    assert "Leeches 8.9(8-10)% of Physical Damage as Mana" in result["normalizedRaw"]
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and not trade["unresolvedLines"]
    assert trade["lines"][0]["original"] == raw.splitlines()[7]
    assert trade["lines"][1]["english"] == "Leeches 8.9% of Physical Damage as Mana"
    assert [(line["templateEn"], line["statId"]) for line in trade["lines"]] == [
        ("Grants Skill: Level # Mana Tempest", None),
        ("Leeches #% of Physical Damage as Mana", None),
    ]


def test_poe2_native_capped_grant_preserves_other_english_lines(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = (
        "Item Class: Quivers\r\nRarity: Unique\r\nBlackgleam\r\nFire Quiver\r\n--------\r\n"
        "Grants Skill: Level 12 Mana Tempest (Max Level 18)\r\n--------\r\n"
        "Leeches 8.9(8-10)% of Physical Damage as Mana\r\n--------\r\n"
        "Can only be equipped if you are wielding a Bow.\r\n"
    )
    result = normalizer.normalize("poe2", raw)
    assert result["normalizedRaw"] == raw.replace(
        "Level 12 Mana Tempest (Max Level 18)", "Level 18 Mana Tempest"
    )
    assert [line["original"] for line in result["lines"]] == raw.splitlines()
    assert normalizer.normalize("poe1", raw)["normalizedRaw"] == raw


@_NEEDS_INDEX
def test_poe2_quiver_does_not_guess_unknown_skills_or_leech_filters(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for invalid in (
        _MANA_QUIVER.replace("마나 폭풍", "미등록 스킬"),
        _MANA_QUIVER.replace("최대 레벨 18", "최대 레벨 11"),
        _MANA_QUIVER.replace("최대 레벨 18", "최대 레벨 21"),
        _MANA_QUIVER.replace("최대 레벨 18", "최대 레벨 99999"),
        _MANA_QUIVER.replace("최대 레벨 18", "최대 레벨 18, 피해 +5%"),
        _RARE + "\n--------\n활 장착 시에만 장착할 수 있습니다.",
    ):
        assert normalizer.normalize("poe2", invalid)["status"] == "blocked"
    for item, roll in (
        ("희귀도: 고유\n검은 섬광\n불 화살통", "8.9"),
        ("희귀도: 고유\n검은 섬광\n불 화살통", "8.9(8-11)"),
        ("희귀도: 고유\n검은 섬광\n불 화살통", "11(8-10)"),
        ("희귀도: 희귀\n미늘\n불 화살통", "8.9(8-10)"),
        ("희귀도: 고유\n영원한 응시\n담청색 목걸이", "8.9(8-10)"),
    ):
        effect = f"물리 공격 피해의 {roll}%를 마나로 흡수"
        trade = normalizer.normalize_trade("poe2", item + "\n--------\n" + effect)
        assert trade and trade["unresolvedLines"] == [effect]
        assert not trade["lines"]


@_NEEDS_INDEX
def test_poe2_quiver_native_skill_and_leech_roll(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    raw = normalizer.normalize("poe2", _MANA_QUIVER)["normalizedRaw"]
    assert raw
    poe2_engine.set_level(90)
    poe2_engine.equip("Weapon 1", raw="Rarity: NORMAL\nCrude Bow")
    item = poe2_engine.equip("Weapon 2", raw=raw)["item"]
    assert not item["unsupportedLines"]
    # The same quiver grants a lower level until the wearer has enough Intelligence.
    for bonus, expected in ((80, 12), (150, 18)):
        ring = (
            f"Rarity: RARE\nScholar\nRuby Ring\nImplicits: 0\n+{bonus} to Intelligence"
        )
        poe2_engine.equip("Ring 1", raw=ring)
        assert [
            (gem["name"], gem["level"])
            for group in poe2_engine.get_skills()["groups"]
            for gem in group["gems"]
            if gem.get("sourceSlot") == "Weapon 2"
        ] == [("Mana Tempest", expected)]
    equipped = poe2_engine.get_item("Weapon 2")["item"]["raw"]
    assert [
        mod["value"]
        for line in poe2_engine.item_modifiers({"raw": equipped})["lines"]
        for mod in line["modifiers"]
        if mod["name"] == "PhysicalDamageManaLeech"
    ] == pytest.approx([8.9])


@_NEEDS_INDEX
def test_new_unique_needs_a_verified_base_and_complete_effects(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = "아이템 종류: 갑옷\n희귀도: 고유\n사전에 없는 이름\n검투사 방어구\n--------\n{ 고유 속성 부여 }\n방어도 및 회피 143(120-160)% 증가"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "partial"
    assert result["unresolvedLines"] == ["사전에 없는 이름"]
    assert "\nUnique Item\nGladiator Armour\n" in result["normalizedRaw"]
    assert result["normalizedRaw"].endswith(
        "\n143(120-160)% increased Armour and Evasion"
    )
    for invalid in (
        raw.replace("검투사 방어구", "미지의 갑옷"),
        raw.replace("검투사 방어구", "루비 반지"),
        raw.replace("사전에 없는 이름", "영원한 응시"),
        raw.replace("사전에 없는 이름", "요구 사항: 레벨 12"),
        raw.replace("희귀도: 고유", "희귀도: 희귀"),
        raw + "\n{ 고유 속성 부여 }",
        raw + "\n{ 고유 속성 부여 }\n미지원 효과",
        raw + "\n--------\n미지원 효과 42%",
    ):
        assert normalizer.normalize("poe2", invalid)["status"] == "blocked"
    story = "검투사가 마지막으로 걸었던 길에는 아무도 없었다."
    unknown = normalizer.normalize("poe2", raw + "\n--------\n" + story)
    assert unknown["status"] == "partial"
    assert unknown["unresolvedLines"] == ["사전에 없는 이름", story]
    assert story not in unknown["normalizedRaw"]


_GAZE_FLAVOUR = "그들은 자신들이 믿는 것을 보았고,\n그들은 루나리스가 자신들을 버리지 않았다고 믿었다."
_ANVIL_FLAVOUR = "믿음의 모루 위에서 인내를 단련하라."
_ANVIL = "희귀도: 고유\n모루\n혈석 목걸이\n--------\n이동 속도 10% 감소"
_GAZE = "희귀도: 고유\n영원한 응시\n담청색 목걸이\n--------\n마나 최대치 +48"


@_NEEDS_INDEX
def test_unique_flavour_handling_is_limited_to_separate_trailing_prose(
    normalizer: ItemClipboardNormalizer,
) -> None:
    item = "희귀도: 고유\n영원한 응시\n담청색 목걸이\n--------\n{ 고유 속성 부여 }\n마나 최대치 +48"
    raw = item + "\n--------\n" + _GAZE_FLAVOUR
    known = normalizer.normalize("poe2", raw)
    assert known["status"] == "ok"
    assert known["lines"][-1]["original"] == _GAZE_FLAVOUR.splitlines()[-1]
    assert all(not line["normalized"] for line in known["lines"][-2:])
    changed = raw.replace(
        "그들은 자신들이 믿는 것을 보았고,", "새로운 이야기가 시작되었다."
    )
    result = normalizer.normalize("poe2", changed)
    assert result["status"] == "partial"
    assert "새로운 이야기가 시작되었다." in result["unresolvedLines"]
    for unsafe in (
        changed + "\n미확인 효과 4%",
        item + "\n{ 고유 속성 부여 }\n미확인 효과입니다.",
    ):
        assert normalizer.normalize("poe2", unsafe)["status"] == "blocked"


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("item", "flavour", "footer"),
    [
        (_ANVIL, _ANVIL_FLAVOUR, ""),
        (_GAZE, _GAZE_FLAVOUR, "\n--------\n타락"),
    ],
    ids=["anvil", "corrupted-gaze"],
)
def test_poe2_basic_unique_flavour_is_neither_an_effect_nor_a_trade_filter(
    normalizer: ItemClipboardNormalizer, item: str, flavour: str, footer: str
) -> None:
    raw = f"{item}\n--------\n{flavour}{footer}"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    lines = {row["original"]: row["normalized"] for row in result["lines"]}
    assert all(lines[line] == "" for line in flavour.splitlines())
    if footer:
        assert result["normalizedRaw"].endswith("\nCorrupted")
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and not trade["unresolvedLines"]
    assert [row["original"] for row in trade["lines"]] == [item.splitlines()[-1]]


@_NEEDS_INDEX
def test_poe2_basic_unique_only_omits_its_own_separate_flavour(
    normalizer: ItemClipboardNormalizer,
) -> None:
    story = "\n--------\n" + _ANVIL_FLAVOUR
    for raw in (
        _ANVIL + "\n" + _ANVIL_FLAVOUR,
        _ANVIL + "\n--------\n알 수 없는 효과입니다.",
        _ANVIL + story + "\n미확인 효과 4%",
        _ANVIL + story + "\n--------\n미확인 효과 4%",
        _GAZE + story,
    ):
        assert normalizer.normalize("poe2", raw)["status"] == "blocked"


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("base", "effect", "english"),
    [
        (
            "검투사 방어구",
            "방어도 및 회피 15% 증가",
            "15% increased Armour and Evasion",
        ),
        (
            "혈석 목걸이",
            "물리 공격 피해의 3%를 생명력으로 흡수",
            "Leech 3% of Physical Attack Damage as Life",
        ),
        (
            "혈석 목걸이",
            "물리 공격 피해의 2%를 마나로 흡수",
            "Leech 2% of Physical Attack Damage as Mana",
        ),
        ("불 화살통", "피해 20% 증가", "20% increased Damage"),
        ("루비 반지", "피해 30% 증가", "30% increased Damage"),
        (
            "혈석 목걸이",
            "호신부가 1초마다 충전 0.08 획득",
            "Charms gain 0.08 charges per Second",
        ),
        (
            "아코야의 창",
            "카오스 피해 7~12 추가",
            "Adds 7 to 12 Chaos damage",
        ),
        (
            "우아한 육척봉",
            "카오스 피해 16~25 추가",
            "Adds 16 to 25 Chaos damage",
        ),
        ("우아한 육척봉", "명중 시 격노 1 획득", "Grants 1 Rage on Hit"),
        (
            "포대 활",
            "활 공격 시 화살 1개 추가 발사",
            "Bow Attacks fire an additional Arrow",
        ),
        ("합금 석궁", "볼트 1개 추가 장전", "Loads an additional bolt"),
        ("루비", "힘줄 절단 면역", "Immune to Maim"),
        ("에메랄드", "이동 방해 면역", "You cannot be Hindered"),
        ("포대 활", "화염 피해 9~15 추가", "Adds 9 to 15 Fire Damage"),
    ],
)
def test_poe2_corruption_enchant_uses_the_native_modifier(
    normalizer: ItemClipboardNormalizer, base: str, effect: str, english: str
) -> None:
    raw = f"희귀도: 일반\n{base}\n--------\n{effect} (enchant)"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith(english + " (enchant)")
    for text in (raw, result["normalizedRaw"]):
        trade = normalizer.normalize_trade("poe2", text)
        assert trade and not trade["unresolvedLines"]
        assert [(row["scope"], row["english"]) for row in trade["lines"]] == [
            ("enchant", english)
        ]


@_NEEDS_INDEX
def test_poe2_corruption_enchant_requires_matching_base_and_roll(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for base, effect in (
        ("지지자 레깅스", "방어도 및 회피 20% 증가"),
        ("검투사 방어구", "방어도 및 회피 24(15-30)% 증가"),
        ("혈석 목걸이", "물리 공격 피해의 3%를 마나로 흡수"),
        ("혈석 목걸이", "호신부가 1초마다 충전 0.18 획득"),
        ("루비 반지", "피해 31% 증가"),
        ("포대 활", "카오스 피해 16~25 추가"),
        ("포대 활", "카오스 피해 8(7-11)~13 추가"),
        ("우아한 육척봉", "카오스 피해 7~12 추가"),
        ("포대 활", "명중 시 격노 1 획득"),
        ("합금 석궁", "활 공격 시 화살 1개 추가 발사"),
        ("포대 활", "볼트 1개 추가 장전"),
        ("루비 반지", "힘줄 절단 면역"),
    ):
        raw = f"희귀도: 희귀\n희귀 장비\n{base}\n--------\n{{ 타락 향상 }}\n{effect}"
        assert normalizer.normalize("poe2", raw)["blockCategory"] == "ambiguous_mod"
        trade = normalizer.normalize_trade("poe2", raw)
        assert trade and not trade["lines"] and trade["unresolvedLines"] == [effect]


@_NEEDS_INDEX
def test_unique_and_magic_titles(normalizer: ItemClipboardNormalizer) -> None:
    unique = "아이템 종류: 목걸이\n희귀도: 고유\n영원한 응시\n담청색 목걸이\n--------\n마나 최대치 +48"
    assert (
        "The Everlasting Gaze\nAzure Amulet"
        in normalizer.normalize("poe2", unique)["normalizedRaw"]
    )
    assert (
        normalizer.normalize("poe2", unique.replace("담청색", "별의"))["normalizedRaw"]
        is None
    )
    magic = "아이템 종류: 반지\n희귀도: 마법\n혈액 과다의 루비 반지 - 가마\n--------\n생명력 최대치 +37"
    assert (
        "Rarity: Magic\nRuby Ring"
        in normalizer.normalize("poe2", magic)["normalizedRaw"]
    )
    invalid = magic.replace("혈액 과다의 루비 반지 - 가마", "미지의 반지")
    assert normalizer.normalize("poe2", invalid)["status"] == "blocked"


@pytest.mark.skipif(
    not DbStore().has_game("poe1"), reason="requires the published PoE1 DB bundle"
)
@pytest.mark.parametrize(
    ("item_class", "base", "suffix", "wrong_base"),
    [
        ("Life Flasks", "Colossal Life Flask", "of Sealing", "Colossal Mana Flask"),
        ("Jewels", "Viridian Jewel", "of Deadliness", "Cobalt Jewel"),
        ("Jewels", "Cobalt Jewel", "of Enchanting", "Viridian Jewel"),
    ],
)
def test_poe1_magic_flask_and_jewel_titles(
    normalizer: ItemClipboardNormalizer,
    item_class: str,
    base: str,
    suffix: str,
    wrong_base: str,
) -> None:
    raw = f"Item Class: {item_class}\nRarity: Magic\n{base} {suffix}"
    trade = normalizer.normalize_trade("poe1", raw)
    assert trade and not trade["unresolvedLines"]
    assert trade["itemClassEn"] == item_class
    assert trade["baseTypeEn"] == base
    assert trade["rarity"] == "magic"
    assert normalizer.normalize_trade("poe1", raw.replace(base, wrong_base)) is None


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("title", "base", "roll"),
    [
        ("초대형 생명력 플라스크 - 위생병", "Colossal Life Flask", 23),
        ("자수정 호신부 - 외과의사", "Amethyst Charm", 33),
    ],
)
def test_poe2_magic_flask_and_charm_charge_rolls(
    normalizer: ItemClipboardNormalizer, title: str, base: str, roll: int
) -> None:
    raw = f"희귀도: 마법\n{title}\n--------\n적 처치 시 {roll}%의 확률로 충전 획득"
    # The dictionary also has "Charge". The native modifier spells it "charge".
    effect = f"{roll}% Chance to gain a charge when you kill an enemy"
    result = normalizer.normalize("poe2", raw)
    assert result["normalizedRaw"] == f"Rarity: Magic\n{base}\n--------\n{effect}"
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and not trade["unresolvedLines"]
    assert trade["baseTypeEn"] == base
    assert [line["english"] for line in trade["lines"]] == [effect]


@_NEEDS_INDEX
def test_poe2_coin_art_variants_share_a_base(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = "아이템 종류: 동전\n희귀도: 일반\n프로스페로의 동전"
    english = "Item Class: Coin\nRarity: Normal\nProspero's Coin"
    assert normalizer.normalize("poe2", raw)["normalizedRaw"] == english
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and trade["baseTypeEn"] == "Prospero's Coin"
    assert trade == normalizer.normalize_trade("poe2", english)
    assert normalizer.normalize("poe1", raw)["status"] == "blocked"
    wrong = raw.replace("종류: 동전", "종류: 반지")
    assert normalizer.normalize("poe2", wrong)["status"] == "blocked"


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("ko", "en"),
    [
        (
            "최대 생명력 5% 증가\n모든 원소 저항 +11%",
            "5% increased maximum Life\n+11% to all Elemental Resistances",
        ),
        (
            '{ 접두어 속성 부여 "" (등급: 2) — 생명력 }\n최대 생명력 5(3-5)% 증가\n'
            '{ 접미어 속성 부여 "- 석탄 때기" (등급: 1) — 원소, 저항 }\n모든 원소 저항 +11(10-12)%',
            '{ Prefix Modifier "" (Tier: 2) — Life }\n5(3-5)% increased maximum Life\n'
            '{ Suffix Modifier "- Coal Stoker" (Tier: 1) — Elemental, Resistance }\n'
            "+11(10-12)% to all Elemental Resistances",
        ),
    ],
    ids=["basic", "advanced"],
)
def test_poe2_magic_coin_rolls(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine, ko: str, en: str
) -> None:
    poe2_engine.set_class("Shadow", "Assassin")
    poe2_engine.allocate(1053)  # 프로스페로의 칼날
    cases = []
    for raw in (
        "아이템 종류: 동전\n희귀도: 마법\n프로스페로의 동전 - 석탄 때기\n--------\n"
        + ko,
        "Item Class: Coin\nRarity: Magic\nProspero's Coin - Coal Stoker\n--------\n"
        + en,
    ):
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok"
        trade = normalizer.normalize_trade("poe2", raw)
        assert trade and not trade["unresolvedLines"]
        assert (
            trade["itemClassEn"] == "Coin" and trade["baseTypeEn"] == "Prospero's Coin"
        )
        assert [line["english"] for line in trade["lines"]] == [
            "5% increased maximum Life",
            "+11% to all Elemental Resistances",
        ]
        cases.append(
            {"item": {"slot": "Prospero's Coin 1", "raw": result["normalizedRaw"]}}
        )
    report = poe2_engine.what_if(cases, stats=("Life", "FireResist"))
    before = report["base"]["stats"]
    ko_stats, en_stats = (case["stats"] for case in report["results"])
    assert ko_stats == en_stats and ko_stats["Life"] > before["Life"]
    assert ko_stats["FireResist"] - before["FireResist"] == 11


@_NEEDS_INDEX
def test_poe2_coin_coal_stoker_alias_is_title_only(
    normalizer: ItemClipboardNormalizer,
) -> None:
    title = "아이템 종류: 동전\n희귀도: 마법\n프로스페로의 동전 - 석탄 화부\n--------\n"
    raw = title + "모든 원소 저항 +11%"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith(
        "Prospero's Coin\n--------\n+11% to all Elemental Resistances"
    )
    header = '{ 접미어 속성 부여 "- 석탄 화부" }'
    advanced = normalizer.normalize("poe2", title + header + "\n모든 원소 저항 +11%")
    assert advanced["unresolvedLines"] == [header]


@_NEEDS_INDEX
def test_poe2_coin_affixes_require_matching_effects(
    normalizer: ItemClipboardNormalizer,
) -> None:
    title = "아이템 종류: 동전\n희귀도: 마법\n프로스페로의 동전 - 석탄 때기\n--------\n"
    for header, effect in (
        ('{ 접두어 속성 부여 "" (등급: 2) }', "모든 원소 저항 +11(10-12)%"),
        ('{ 접미어 속성 부여 "- 석탄 때기" }', "최대 생명력 5(3-5)% 증가"),
    ):
        result = normalizer.normalize("poe2", title + header + "\n" + effect)
        assert result["status"] == "blocked"
        assert result["unresolvedLines"] == [effect]
    wrong = title.replace("석탄 때기", "가마")
    assert normalizer.normalize_trade("poe2", wrong) is None
    assert (
        normalizer.normalize("poe2", title + "사용 시 생명력 300 회복")["status"]
        == "blocked"
    )
    assert (
        normalizer.normalize("poe2", _ADVANCED.replace("혈액 과다의", ""))["status"]
        == "blocked"
    )


@_NEEDS_INDEX
@pytest.mark.parametrize("advanced", [False, True])
def test_poe2_coin_multiline_suffix(
    normalizer: ItemClipboardNormalizer, advanced: bool
) -> None:
    raw = """아이템 종류: 동전
희귀도: 마법
프로스페로의 동전 - 관통
--------
{ 접미어 속성 부여 "- 관통" }
무기를 사용하여 공격 시 무기 정확도의 10(8-11)%와 동일한
추가 물리 피해 획득"""
    if not advanced:
        raw = raw.replace('{ 접미어 속성 부여 "- 관통" }\n', "").replace("(8-11)", "")
    assert normalizer.normalize("poe2", raw)["status"] == "ok"
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and not trade["unresolvedLines"]
    assert [line["english"] for line in trade["lines"]] == [
        "Attacks using your Weapons have Added Physical Damage equal\n"
        "to 10% of the Accuracy Rating on the Weapon"
    ]


@_NEEDS_INDEX
def test_poe2_magic_affixes_must_match_the_base(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = "Rarity: Magic\nAmethyst Charm of the Surgeon"
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and trade["baseTypeEn"] == "Amethyst Charm"
    for title in (
        "Ruby Ring of the Surgeon",
        "Amethyst Charm of the Kiln",
        "혈액 과다의 초대형 생명력 플라스크 - 위생병",
        "상록의 루비 반지 - 가마",
        "Time-Lost Sapphire of Enchanting",
    ):
        assert normalizer.normalize_trade("poe2", f"Rarity: Magic\n{title}") is None


@_NEEDS_INDEX
def test_poe2_charm_advanced_affix_constrains_the_effect(
    normalizer: ItemClipboardNormalizer,
) -> None:
    header = '{ 접미어 속성 부여 "- 외과의사" (등급: 1) — 플라스크 }'
    raw = f"아이템 종류: 호신부\n희귀도: 마법\n자수정 호신부\n--------\n{header}\n"
    effect = "적 처치 시 33(31-35)%의 확률로 충전 획득"
    result = normalizer.normalize("poe2", raw + effect)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith(
        '{ Suffix Modifier "of the Surgeon" (Tier: 1) }\n'
        "33(31-35)% Chance to gain a charge when you kill an enemy"
    )
    wrong = "사용 시 생명력 300(285-350) 회복"
    mismatch = normalizer.normalize("poe2", raw + wrong)
    assert mismatch["status"] == "blocked"
    assert mismatch["unresolvedLines"] == [wrong]


@_NEEDS_INDEX
def test_poe2_jewel_narrows_an_ambiguous_cast_speed_roll(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = "희귀도: 희귀\n별의 고리\n사파이어\n--------\n시전 속도 3% 증가"
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and not trade["unresolvedLines"]
    assert trade["baseTypeEn"] == "Sapphire"
    assert [line["english"] for line in trade["lines"]] == ["3% increased Cast Speed"]


def test_placeholders_and_literal_numbers(normalizer: ItemClipboardNormalizer) -> None:
    raw = (
        _RARE + "\n연계 7 소모 후 연계 요구사항 3으로 초기화\n힘 10당 무기 피해 7% 증가"
    )
    result = normalizer.normalize("poe2", raw)
    assert result["normalizedRaw"].endswith(
        "Combo requirement resets to 3 after expending 7 Combo\n"
        "7% increased Weapon Damage per 10 Strength"
    )
    assert (
        normalizer.normalize("poe2", raw.replace("힘 10당", "힘 20당"))["status"]
        == "blocked"
    )


@_NEEDS_INDEX
def test_negative_unique_rolls(normalizer: ItemClipboardNormalizer) -> None:
    astramentis = (
        "아이템 종류: 목걸이\n희귀도: 고유\n별의 보석\n별의 목걸이\n--------\n"
        "모든 능력치 +6 (implicit)\n--------\n모든 능력치 +95\n공격 명중 시 받는 물리 피해 -4"
    )
    result = normalizer.normalize("poe2", astramentis)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].endswith(
        "\n-4 Physical Damage taken from Attack Hits"
    )
    queen = "희귀도: 고유\n숲의 여왕\n밀수범 외투\n--------\n화염 저항 -12(-15--10)%"
    assert normalizer.normalize("poe2", queen)["normalizedRaw"].endswith(
        "\n-12(-15--10)% to Fire Resistance"
    )


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_signed_numbers_keep_literal_signs_and_separators(
    normalizer: ItemClipboardNormalizer, game: GameId
) -> None:
    hit = "적중" if game == "poe1" else "명중"
    signed = _RARE + f"\n공격 {hit} 시 받는 물리 피해 -4"
    assert normalizer.normalize(game, signed)["normalizedRaw"].endswith(
        "\n-4 Physical Damage taken from Attack Hits"
    )
    raw = (
        _RARE
        + "\n토템의 카오스 저항 -12%\n골렘이 주는 공격 물리 피해 2(1-3)-4(4-6) 추가"
    )
    assert normalizer.normalize(game, raw)["normalizedRaw"].endswith(
        "Totems lose -12% to Chaos Resistance\nGolems have 2(1-3) to 4(4-6) Added Attack Physical Damage"
    )
    unresolved = normalizer.normalize(game, _RARE + "\n화염 저항 -25%")
    assert unresolved["status"] == "blocked"
    assert unresolved["lines"][-1]["status"] == "ambiguous"


def test_unmet_markers_are_only_requirement_metadata(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = _RARE.replace(
        "아이템 레벨:",
        "요구 사항:\n레벨: 78 (미충족)\n힘: 40 (unmet)\n민첩: 22 (미충족)\n--------\n아이템 레벨:",
    )
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert "Requires: Level 78, 40 Str, 22 Dex\n--------" in result["normalizedRaw"]
    assert [r["normalized"] for r in result["lines"][6:9]] == [
        "Level: 78",
        "Str: 40",
        "Dex: 22",
    ]
    assert (
        "Requirements:\nLevel: 78\nStr: 40\nDex: 22\n--------"
        in normalizer.normalize("poe1", raw)["normalizedRaw"]
    )
    assert (
        normalizer.normalize("poe2", raw.replace("40 (unmet)", "40 (기타)"))["status"]
        == "blocked"
    )
    assert (
        normalizer.normalize("poe2", _RARE.replace("83", "83 (unmet)"))["status"]
        == "blocked"
    )


@pytest.mark.parametrize(
    "requirements",
    [
        "요구 사항: 레벨 78, 힘 40 (미충족), 지능 151",
        "요구사항: 40 힘, 레벨 78, 151 (미충족) 지능",
        "Requires: Level 78, 40 (unmet) Str, 151 Int",
    ],
)
def test_inline_requirements(
    normalizer: ItemClipboardNormalizer, requirements: str
) -> None:
    raw = _RARE.replace("아이템 레벨:", requirements + "\n--------\n아이템 레벨:")
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["lines"][5]["original"] == requirements
    assert "Requires: Level 78, 40 Str, 151 Int\n--------" in result["normalizedRaw"]


@_NEEDS_INDEX
def test_unrecognized_advanced_metadata_still_requires_unique_evidence(
    normalizer: ItemClipboardNormalizer,
) -> None:
    header = '{ 접두어 속성 부여 "윤이 나는" (등급: 8) — 피해, 물리, 미등록 }'
    effect = "공격 시 물리 피해 2(2-3)~4(4-6) 추가"
    raw = _RARE + "\n" + header + "\n" + effect
    named = normalizer.normalize("poe2", raw)
    assert named["status"] == "ok"
    assert '{ Prefix Modifier "Burnished" (Tier: 8) }' in named["normalizedRaw"]
    assert (
        normalizer.normalize("poe2", raw.replace(effect, "시전 속도 14% 증가"))[
            "status"
        ]
        == "blocked"
    )
    unknown = raw.replace("윤이 나는", "미등록 접두어")
    partial = normalizer.normalize("poe2", unknown)
    assert partial["status"] == "partial"
    assert "copyMode" not in partial and "blockCategory" not in partial
    assert partial["unresolvedLines"] == [unknown.splitlines()[-2]]
    assert partial["normalizedRaw"].endswith(
        "Adds 2(2-3) to 4(4-6) Physical Damage to Attacks"
    )
    ambiguous = normalizer.normalize("poe2", unknown.replace(effect, "화염 저항 25%"))
    assert (
        ambiguous["status"] == "blocked"
        and ambiguous["lines"][-1]["status"] == "ambiguous"
    )
    assert ambiguous["blockCategory"] == "ambiguous_mod"
    assert ambiguous["copyMode"] == "advanced"


@pytest.mark.parametrize(
    ("suffix", "expected"),
    [
        ("모독", "desecrated"),
        ("모독됨", "desecrated"),
        ("훼손", "desecrated"),
        ("훼손됨", "desecrated"),
        ("훼손된", "desecrated"),
        ("desecrated", "desecrated"),
        ("분열됨", "fractured"),
        ("제작됨", "crafted"),
        ("고정됨", "implicit"),
        ("인챈트됨", "enchant"),
    ],
)
def test_poe2_clipboard_markers(
    normalizer: ItemClipboardNormalizer, suffix: str, expected: str
) -> None:
    raw = _RARE.replace("(implicit)", f"({suffix})")
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["lines"][7]["normalized"] == f"+29% to Fire Resistance ({expected})"
    if expected == "desecrated":
        assert normalizer.normalize("poe1", raw)["status"] == "blocked"


@_NEEDS_INDEX
def test_quarterstaff_and_staff_use_separate_affixes(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = "아이템 종류: 육척봉\n희귀도: 희귀\n번개\n비호 육척봉\n--------\n공격 속도 27% 증가"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["normalizedRaw"].startswith("Item Class: Quarterstaves\n")
    assert result["normalizedRaw"].endswith("\n27% increased Attack Speed")
    inferred = raw.split("\n", 1)[1].replace("공격 속도 27% 증가", "화염 피해 2~5 추가")
    assert normalizer.normalize("poe2", inferred)["normalizedRaw"].endswith(
        "\nAdds 2 to 5 Fire Damage"
    )
    staff = raw.replace("육척봉", "지팡이").replace("비호", "잿빛")
    assert normalizer.normalize("poe2", staff)["unresolvedLines"] == [
        "공격 속도 27% 증가"
    ]
    assert (
        normalizer.normalize("poe2", staff.replace("공격 속도 27%", "시전 속도 14%"))[
            "status"
        ]
        == "ok"
    )
    assert (
        normalizer.normalize("poe2", raw.replace("비호 육척봉", "잿빛 지팡이"))[
            "status"
        ]
        == "blocked"
    )


@pytest.mark.skipif(
    not DbStore().has_game("poe1"), reason="requires the published PoE1 DB bundle"
)
def test_poe1_quarterstaff_is_a_staff(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for header in ("지팡이", "육척봉"):
        raw = f"아이템 종류: {header}\n희귀도: 일반\n육척봉"
        assert normalizer.normalize("poe1", raw)["normalizedRaw"] == (
            "Item Class: Staves\nRarity: Normal\nQuarterstaff"
        )


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("화염 저항 25%", "ambiguous"),
        ("생명력 최대치 +35", "ambiguous"),
        ("화염 저항 +20% (룬)", "unknown"),
        ("화염 저항 +20% (미지정)", "unknown"),
        ("공격 명중 시 받는 물리 피해 --4", "unknown"),
        ("공격 명중 시 받는 물리 피해 +-4", "unknown"),
        ("홈: S S\n홈: S S", "unknown"),
        ("요구 사항: 레벨 12, 힘 40, 30 힘", "unknown"),
        ("요구 사항: 레벨 12, 알 수 없음 23", "unknown"),
        ("요구 사항: 레벨 12, 힘 -4", "unknown"),
        ("요구 사항: 레벨 12, 힘 4 (기타)", "unknown"),
        ("홈: R-G가", "unknown"),
        ("미확인 속성 +23", "unknown"),
        ("치명타 확률 +22% 증가", "unknown"),
        ("생명력 최대치 +#", "unknown"),
        ("{ 접두어 속성 }", "unknown"),
    ],
)
def test_untrusted_effects_block_comparison(
    normalizer: ItemClipboardNormalizer, text: str, status: str
) -> None:
    result = normalizer.normalize("poe2", _RARE + "\n" + text)
    assert result["status"] == "blocked"
    assert result["normalizedRaw"] is None
    assert result["lines"][-1]["status"] == status
    assert result["lines"][-1]["reason"]
    assert result["unresolvedLines"] == [text.splitlines()[-1]]


def test_invalid_class_or_base(normalizer: ItemClipboardNormalizer) -> None:
    for raw in (
        _RARE.replace("종류: 반지", "종류: 목걸이"),
        _RARE.replace("루비 반지", "미지의 반지"),
        "희귀도: 희귀\n죽음의 매듭",
        " ",
    ):
        assert normalizer.normalize("poe2", raw)["status"] == "blocked"


@pytest.mark.parametrize(
    ("raw", "category", "mode"),
    [
        ("희귀도: 희귀\n죽음의 매듭", "header_missing", "basic"),
        ("미등록 옵션 +3", "header_missing", "basic"),
        (
            _RARE.replace("루비 반지", "미지의 반지") + "\n미확인 효과 +2",
            "unrecognized_base",
            "basic",
        ),
        (_RARE + "\n화염 저항 25%", "ambiguous_mod", "basic"),
        (_RARE + "\n미확인 효과 15~26 (enchant)", "unrecognized_mod", "basic"),
        (_RARE + "\n미확인 효과 8.9(8-10)%", "unrecognized_mod", "advanced"),
        (_RARE + "\n{ 접두어 속성 }\n미확인 효과 +5", "unrecognized_mod", "advanced"),
        (_RARE + "\n카오스 피해: 28-64 (cold)", "unrecognized_property", "basic"),
        (_RARE + "\n알 수 없는 속성: 25", "unrecognized_property", "basic"),
        (_RARE + "\n화염 저항 +20% (룬)", "rune_conflict", "basic"),
        (_RARE + "\n{ Rune Modifier }\n화염 저항 +20%", "rune_conflict", "advanced"),
        (" ", "other", "basic"),
        (
            "You cannot use this item. Its stats will be ignored.",
            "header_missing",
            "basic",
        ),
    ],
)
def test_blocked_copy_diagnostics(
    normalizer: ItemClipboardNormalizer, raw: str, category: str, mode: str
) -> None:
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "blocked" and result["normalizedRaw"] is None
    assert result["blockCategory"] == category
    assert result["copyMode"] == mode
    assert "reasonCode" not in result
    assert [line["original"] for line in result["lines"]] == raw.splitlines()


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (
            "Sample Ring\n루비 반지\n반지\n아이템 레벨: 44\n요구 사항: 레벨 30\n"
            "화염 저항 +28%\n공격 시 물리 피해 7~18 추가\n생명력 최대치 +70",
            "partial_item_copy",
        ),
        (
            "샘플 망치\n거대한 대망치\n양손 철퇴\n물리 피해: 438-582\n냉기 피해: 38-49\n"
            "치명타 명중 확률: 5.00%\n초당 공격 횟수: 0.94\n아이템 레벨: 81",
            "partial_item_copy",
        ),
        ("모든 주문 스킬 레벨 +3", "single_mod_line"),
        ("\r\n  모든 주문 스킬 레벨+3  \r\n", "single_mod_line"),
    ],
    ids=["ring", "hammer", "mod", "compact-mod"],
)
def test_headerless_copy_reason_preserves_blocked_input(
    normalizer: ItemClipboardNormalizer, raw: str, reason: str
) -> None:
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "blocked" and result["normalizedRaw"] is None
    assert result["reasonCode"] == reason
    assert result["blockCategory"] == reason
    assert result["copyMode"] == "basic"
    assert [line["original"] for line in result["lines"]] == raw.splitlines()
    assert result["unresolvedLines"] == [s for s in raw.splitlines() if s.strip()]
    first = next(line for line in result["lines"] if line["original"].strip())
    assert first["reason"] == "희귀도 또는 베이스를 확인할 수 없습니다"
    assert normalizer.normalize_trade("poe2", raw) is None


def test_headerless_copy_reason_requires_item_or_effect_evidence(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for raw in (
        "미등록 옵션 +3",
        "아이템 레벨: 44",
        "모든 주문 스킬 레벨 +3\n생명력 최대치 +70",
        "샘플\n루비 반지\n반지\n참고 내용",
        "샘플\n참고 내용\n추가 내용\n아이템 레벨: 44",
        _RARE + "\n미등록 옵션 +3",
        _RARE.replace("--------\n", ""),
        "Rarity: RARE\nSample Ring\nRuby Ring\n+25 to maximum Life",
    ):
        assert "reasonCode" not in normalizer.normalize("poe2", raw)


def test_poe2_exceptional_prefix_on_a_verified_base(
    normalizer: ItemClipboardNormalizer,
) -> None:
    expected = normalizer.normalize("poe2", _RARE)["normalizedRaw"]
    for prefix in ("특출난", "Exceptional"):
        copied = _RARE.replace("루비 반지", f"{prefix} 루비 반지")
        result = normalizer.normalize("poe2", copied)
        assert result["normalizedRaw"] == expected
        assert result["lines"][3]["original"] == f"{prefix} 루비 반지"
        trade = normalizer.normalize_trade("poe2", copied)
        assert trade and trade["baseTypeEn"] == "Ruby Ring"
        assert normalizer.normalize("poe1", copied)["status"] == "blocked"
    for base in (
        "특출난 미지의 반지",
        "특출난 특출난 루비 반지",
        "특출난 룬벼림 루비 반지",
    ):
        copied = _RARE.replace("루비 반지", base)
        assert normalizer.normalize("poe2", copied)["status"] == "blocked"
        assert normalizer.normalize_trade("poe2", copied) is None


@_NEEDS_INDEX
def test_poe2_exceptional_keeps_the_rune_base(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for ko, en in (("룬벼림", "Runeforged"), ("룬숙련", "Runemastered")):
        copied = (
            f"아이템 종류: 장갑\n희귀도: 희귀\n강철 손아귀\n특출난 {ko} 다부진 미트"
        )
        trade = normalizer.normalize_trade("poe2", copied)
        assert trade and trade["baseTypeEn"] == f"{en} Stocky Mitts"


@_NEEDS_INDEX
def test_runemastered_unique_cannot_use_and_unscalable_suffix(
    normalizer: ItemClipboardNormalizer,
) -> None:
    hrimnor = "\n".join(
        [
            "아이템 종류: 양손 철퇴",
            "아이템 희귀도: 고유",
            "흐림노르의 찬가",
            "룬숙련 참나무 대망치",
            "--------",
            "퀄리티: +1% (augmented)",
            "물리 피해: 198-365 (augmented)",
            "치명타 명중 확률: 5.00%",
            "초당 공격 횟수: 1.05",
            "홈: S S",
            "--------",
            "요구 사항: 레벨 55, 233 힘",
            "--------",
            "아이템 레벨: 73",
            "--------",
            "유발하는 기절 축적 37% 증가 (implicit)",
            "--------",
            "물리 피해 104% 증가",
            "힘 +10",
            "처치한 적 하나당 생명력 14 획득",
            "직접 사용하는 강타 스킬이 추가 여진 유발 — 변경이 불가능한 값",
        ]
    )
    norm = normalizer.normalize("poe2", hrimnor)
    assert norm["status"] == "ok", norm["unresolvedLines"]
    assert "Hrimnor's Hymn\nRunemastered Oak Greathammer" in norm["normalizedRaw"]
    assert "— Unscalable Value" in norm["normalizedRaw"]

    trade = normalizer.normalize_trade("poe2", hrimnor)
    assert trade is not None
    assert trade["nameEn"] == "Hrimnor's Hymn"
    assert trade["baseTypeEn"] == "Runemastered Oak Greathammer"
    assert trade["unresolvedLines"] == []

    # 착용 불가 경고 줄이 헤더에 끼어 있는 마법 양손 검(톱니의 몬탄테)
    cannot_use_sword = "\n".join(
        [
            "아이템 종류: 양손 검",
            "아이템 희귀도: 마법",
            "아이템 착용 불가. 아이템 효과 미적용",
            "톱니의 몬탄테",
            "--------",
            "물리 피해: 107-160 (augmented)",
            "치명타 명중 확률: 6.50%",
            "초당 공격 횟수: 1.15",
            "--------",
            "요구 사항: 레벨 56, 154 힘, 110 민첩",
            "--------",
            "아이템 레벨: 57",
            "--------",
            "공격 효과 범위 20% 증가 (implicit)",
            "--------",
            "물리 피해 60% 증가",
        ]
    )
    sword_norm = normalizer.normalize("poe2", cannot_use_sword)
    assert sword_norm["status"] == "ok", sword_norm["unresolvedLines"]
    assert "Rarity: Magic\n" in sword_norm["normalizedRaw"]
    assert "\nMontante\n" in sword_norm["normalizedRaw"]
    assert "아이템 착용 불가" not in sword_norm["normalizedRaw"]
    sword_trade = normalizer.normalize_trade("poe2", cannot_use_sword)
    assert sword_trade is not None
    assert sword_trade["baseTypeEn"] == "Montante"
    assert sword_trade["unresolvedLines"] == []

    # 실물 PoE 2 착용 불가 클립보드 포맷: 희귀도 + 경고 줄 뒤 `--------` 구분선이 오고 다음 섹션에 이름·베이스가 위치
    cannot_use_crossbow = "\n".join(
        [
            "아이템 종류: 쇠뇌",
            "아이템 희귀도: 희귀",
            "아이템 착용 불가. 아이템 효과 미적용",
            "--------",
            "적의 중심부",
            "거추장스러운 석궁",
            "--------",
            "물리 피해: 44-171 (augmented)",
            "냉기 피해: 3-5 (cold)",
            "치명타 명중 확률: 5.00%",
            "초당 공격 횟수: 1.50",
            "재장전 시간: 0.90",
            "--------",
            "요구 사항: 레벨 54, 127 힘 (unmet), 127 민첩 (unmet)",
            "--------",
            "아이템 레벨: 64",
            "--------",
            "쇠뇌 토템 수 제한 +1 (implicit)",
            "--------",
            "냉기 피해 3~5 추가",
            "물리 피해 71% 증가",
        ]
    )
    xbow_norm = normalizer.normalize("poe2", cannot_use_crossbow)
    assert xbow_norm["status"] == "ok", xbow_norm["unresolvedLines"]
    assert "Rarity: Rare\n" in xbow_norm["normalizedRaw"]
    assert "\nRare Item\nCumbrous Crossbow\n--------\n" in xbow_norm["normalizedRaw"]
    assert "아이템 착용 불가" not in xbow_norm["normalizedRaw"]
    xbow_trade = normalizer.normalize_trade("poe2", cannot_use_crossbow)
    assert xbow_trade is not None
    assert xbow_trade["rarity"] == "rare"
    assert xbow_trade["baseTypeEn"] == "Cumbrous Crossbow"
    assert xbow_trade["unresolvedLines"] == []

    # 영문 착용 불가 PoE 2 포맷도 경고 줄과 직후 구분선을 정리해 PoB2가 이름·베이스를 정상 인식해야 한다
    cannot_use_en = "\n".join(
        [
            "Item Class: Crossbows",
            "Rarity: Rare",
            "You cannot use this item. Its stats will be ignored",
            "--------",
            "Foe Core",
            "Cumbrous Crossbow",
            "--------",
            "Item Level: 64",
        ]
    )
    en_norm = normalizer.normalize("poe2", cannot_use_en)
    assert en_norm["status"] == "ok"
    assert (
        "Rarity: Rare\nFoe Core\nCumbrous Crossbow\n--------\nItem Level: 64"
        in en_norm["normalizedRaw"]
    )

    # 영문 마법 접두·접미어가 붙은 제목도 거래소 정규화 시 순수 영문 베이스(Montante)로 추출되어야 한다
    en_magic = "\n".join(
        [
            "Item Class: Two Hand Swords",
            "Rarity: Magic",
            "Serrated Montante of the Brute",
            "--------",
            "Physical Damage: 107-160 (augmented)",
            "Item Level: 57",
            "--------",
            "20% increased Area of Effect for Attacks (implicit)",
            "--------",
            "60% increased Physical Damage",
        ]
    )
    en_magic_trade = normalizer.normalize_trade("poe2", en_magic)
    assert en_magic_trade is not None
    assert en_magic_trade["rarity"] == "magic"
    assert en_magic_trade["baseTypeEn"] == "Montante"


def test_official_stat_id_slot_without_index(tmp_path: Path) -> None:
    class BundleWithIds(I18nBundle):
        def body(self, game: GameId, kind: BundleKind) -> bytes:
            payload = json.loads(super().body(game, kind))
            for row in payload["statTemplates"]:
                if row["en"] == "+# to maximum Life":
                    row["stat_id"] = "explicit.test_life"
            return json.dumps(payload).encode()

    normalizer = ItemClipboardNormalizer(
        BundleWithIds(DEFAULT_BUNDLE_DIR), DbStore(tmp_path)
    )
    result = normalizer.normalize("poe2", _RARE)
    assert result["status"] == "ok"
    assert result["lines"][-2]["statId"] == "explicit.test_life"
    trade = normalizer.normalize_trade("poe2", _RARE)
    assert trade is not None and trade["lines"][-2]["statId"] == "explicit.test_life"
    assert (
        normalizer.normalize("poe2", _RARE + "\n시전 속도 14% 증가")["status"]
        == "blocked"
    )
    assert (
        normalizer.normalize("poe2", _RARE.replace("루비 반지", "쌍보석 반지"))[
            "status"
        ]
        == "blocked"
    )


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)
def test_real_engine_applies_ordinary_and_advanced_rolls(
    normalizer: ItemClipboardNormalizer,
) -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        unmet = _RARE.replace(
            "아이템 레벨:",
            "요구 사항:\n레벨: 78 (미충족)\n힘: 40 (unmet)\n--------\n아이템 레벨:",
        ).replace("+37", "+37 (모독됨)")
        for raw, expected_fire, expected_cold in [
            (_RARE, 29, 23),
            (_ADVANCED, 52, 0),
            (
                _ADVANCED.replace("접두어", "모독된 접두어").replace(
                    "접미어", "분열된 접미어"
                ),
                52,
                0,
            ),
            (unmet, 29, 23),
        ]:
            normalized = normalizer.normalize("poe2", raw)["normalizedRaw"]
            preview = engine.preview_item(normalized, "Ring 1")["item"]
            assert preview["baseName"] == "Ruby Ring"
            assert not preview["unsupportedLines"]
            report = engine.what_if(
                [{"item": {"slot": "Ring 1", "raw": normalized}}],
                stats=("Life", "FireResist", "ColdResist"),
            )
            before = report["base"]["stats"]
            after = report["results"][0]["stats"]
            assert after["Life"] > before["Life"]
            assert after["FireResist"] - before["FireResist"] == expected_fire
            assert after["ColdResist"] - before["ColdResist"] == expected_cold


@_NEEDS_INDEX
@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)
def test_crafted_physical_damage_survives_native_xml_round_trip(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = normalizer.normalize("poe2", _CRAFTED_QUARTERSTAFF)["normalizedRaw"]
    slot = "Weapon 1"
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_level(90)
        engine.set_class("Monk")
        engine.set_skills([{"gems": [{"name": "Ice Strike", "level": 10}]}])
        base = engine.equip(slot, raw=raw.split("{", 1)[0])["item"]["properties"]
        report = engine.what_if(
            [{"item": {"slot": slot, "raw": raw}}], stats=["CombinedDPS"]
        )
        predicted = report["results"][0]["stats"]["CombinedDPS"]
        assert predicted > report["base"]["stats"]["CombinedDPS"]
        item = engine.equip(slot, raw=raw)["item"]
        assert not item["unsupportedLines"]
        assert item["properties"]["physicalMin"] == base["physicalMin"] + 17
        assert item["properties"]["physicalMax"] == base["physicalMax"] + 30
        assert engine.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"] == predicted
        engine.load_xml(engine.save_xml())
        restored = engine.get_item(slot)["item"]
        assert "{crafted}" in restored["raw"]
        assert restored["explicits"] == ["Adds 17 to 30 Physical Damage"]
        assert engine.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"] == predicted


@_NEEDS_INDEX
@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)
def test_native_enchanted_weapon_with_stash_price_and_desecrated_suffix(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = (
        _ENCHANTED_STAFF
        + "\n--------\n{"
        + _DESECRATED_STAFF.split("{", 1)[1]
        + "\n--------\n메모: ~b/o 9 divine"
    )
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.equip("Weapon 1", raw=result["normalizedRaw"])
        engine.load_xml(engine.save_xml())
        item = engine.get_item("Weapon 1")["item"]
        assert not item["unsupportedLines"]
        assert item["properties"]["fireMin"] == 15
        assert item["properties"]["fireMax"] == 26
        assert "{desecrated}" in item["raw"]
        assert "{enchant}" in item["raw"]


_JEWEL_SOCKET_HINT = (
    "패시브 스킬 트리에서 포인트를 할당한 주얼 슬롯에 장착하십시오. "
    "우클릭하면 슬롯에서 제거됩니다."
)
_DESECRATION_FOOTER = "4회 훼손할 수 있습니다.\n훼손하면 아이템이 불안정해집니다."
_UNDYING_HATE = f"""아이템 종류: 주얼
희귀도: 고유
죽지 않는 증오
무궁한 주얼
--------
중복 사용 제한: 1 역사적인 순간
적용 반경: 매우 넓은 반경
--------
아이템 레벨: 82
--------
{{ 타락 향상 — 능력치 }}
힘 +4(4-6)
--------
{{ 고유 속성 부여 }}
아마나무에게 바치는 영혼 3200(100-8000)개를 더럽힌 것을 찬미함
반경 내 패시브 스킬이 심연의 존재들에게 정복됨
역사적인 순간
--------
{_JEWEL_SOCKET_HINT}
--------
타락
--------
{_DESECRATION_FOOTER}"""


@_NEEDS_INDEX
def test_poe2_timeless_jewel_properties_and_trade_filters(
    normalizer: ItemClipboardNormalizer,
) -> None:
    result = normalizer.normalize("poe2", _UNDYING_HATE)
    assert result["status"] == "ok"
    assert not result["unresolvedLines"]
    lines = {row["original"]: row["normalized"] for row in result["lines"]}
    assert lines["중복 사용 제한: 1 역사적인 순간"] == "Limited to: 1 Historic"
    assert lines["적용 반경: 매우 넓은 반경"] == "Radius: Very Large"
    assert lines["{ 타락 향상 — 능력치 }"] == "{ Corruption Enhancement }"
    assert lines["힘 +4(4-6)"] == "+4(4-6) to Strength"
    for hint in (_JEWEL_SOCKET_HINT, *_DESECRATION_FOOTER.splitlines()):
        assert lines[hint] == ""

    trade = normalizer.normalize_trade("poe2", _UNDYING_HATE)
    assert trade and not trade["unresolvedLines"]
    assert [(row["scope"], row["english"]) for row in trade["lines"]] == [
        ("enchant", "+4 to Strength"),
        ("explicit", "Glorifying the defilement of 3200 souls in tribute to Amanamu"),
        ("explicit", "Passives in radius are Conquered by the Abyssals"),
        ("explicit", "Historic"),
    ]
    # The English compound modifier differs from the clipboard warning.
    english = result["normalizedRaw"].replace(
        "\nHistoric\n", "\nDesecration makes this item unstable\nHistoric\n"
    )
    english += (
        "\nPlace into an allocated Jewel Socket on the Passive Skill Tree. "
        "Right click to remove from the Socket.\nCan be Desecrated 4 times."
    )
    native = normalizer.normalize_trade("poe2", english)
    assert native and not native["unresolvedLines"]
    assert native["lines"][0]["scope"] == "enchant"
    assert native["lines"][-2]["english"] == "Desecration makes this item unstable"


@_NEEDS_INDEX
def test_poe2_timeless_jewel_rejects_unverified_lines(
    normalizer: ItemClipboardNormalizer,
) -> None:
    for original, unknown in (
        ("적용 반경: 매우 넓은 반경", "적용 반경: 미확인 반경"),
        ("중복 사용 제한: 1 역사적인 순간", "중복 사용 제한: 1 미확인"),
        ("힘 +4(4-6)", "힘 +4(4-6) (implicit)"),
        ("힘 +4(4-6)", "미확인 효과 +4(4-6)"),
        ("4회 훼손할 수 있습니다.", "4회 훼손할 수 있습니다. 미확인 효과 +7"),
    ):
        raw = _UNDYING_HATE.replace(original, unknown)
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "blocked"
        assert result["normalizedRaw"] is None
        assert unknown in result["unresolvedLines"]
        trade = normalizer.normalize_trade("poe2", raw)
        assert trade and unknown in trade["unresolvedLines"]


@_NEEDS_INDEX
def test_poe2_timeless_jewel_corruption_roll_applies_in_allocated_socket(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    engine = poe2_engine
    engine.set_class("Sorceress")
    engine.set_level(90)
    engine.allocate(15438)
    slot = "Jewel 15438"
    strength = []
    for roll in (4, 6):
        raw = _UNDYING_HATE.replace("힘 +4", f"힘 +{roll}")
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok"
        engine.equip(slot, raw=result["normalizedRaw"])
        item = engine.get_item(slot)["item"]
        assert item["title"] == "Undying Hate"
        assert item["corrupted"] and not item["unsupportedLines"]
        assert item["jewelRadius"]["active"]
        assert "Radius: Very Large" in item["raw"].splitlines()
        assert "Limited to: 1" in item["raw"].splitlines()
        assert item["enchantModifiers"] == ["+(4-6) to Strength"]
        strength.append(engine.evaluate(["Str"])["stats"]["Str"])
    assert strength[1] - strength[0] == 2


@_NEEDS_INDEX
def test_poe2_catalyst_quality_and_sanctification_reach_native_amulet(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    raw = """아이템 종류: 목걸이
아이템 희귀도: 희귀
기적의 별
담청색 목걸이
--------
퀄리티 (생명력 속성 부여): +20% (augmented)
--------
요구 사항: 레벨 55
--------
아이템 레벨: 83
--------
{ 접두어 속성 부여 "혈액 과다의" (등급: 6) — 생명력 }
생명력 최대치 +44(36-46)
--------
축성"""
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert "Quality (Life Modifiers): +20% (augmented)" in result["normalizedRaw"]
    poe2_engine.equip("Amulet", raw=result["normalizedRaw"])
    item = poe2_engine.get_item("Amulet")["item"]
    assert not item["unsupportedLines"]
    assert {"Catalyst: Flesh", "CatalystQuality: 20", "Sanctified"}.issubset(
        item["raw"].splitlines()
    )
    assert "+44 to maximum Life" in item["raw"]
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and not trade["unresolvedLines"]
    assert [line["english"] for line in trade["lines"]] == ["+44 to maximum Life"]
    assert normalizer.normalize_affix_item("poe2", raw.removesuffix("\n축성")) is None


@_NEEDS_INDEX
def test_poe2_catalyst_quality_requires_a_single_known_type_and_valid_value(
    normalizer: ItemClipboardNormalizer,
) -> None:
    jewel = "아이템 종류: 주얼\n아이템 희귀도: 일반\n루비\n--------\n"
    minion = "퀄리티 (소환수 속성): +7%"
    assert normalizer.normalize("poe2", jewel + minion)["normalizedRaw"].endswith(
        "Quality (Minion Modifiers): +7%"
    )
    ring = "아이템 종류: 반지\n아이템 희귀도: 일반\n균열 반지\n--------\n"
    mana = "퀄리티 (마나 속성 부여): +50%"
    assert normalizer.normalize("poe2", ring + mana)["normalizedRaw"].endswith(
        "Quality (Mana Modifiers): +50%"
    )
    for invalid in (
        ring + mana + "\n" + minion,
        ring + mana.replace("마나", "미확인"),
        ring + mana.replace("50%", "50"),
        ring + mana.replace("50%", "50% 미확인"),
        _QUARTERSTAFF + "\n" + minion,
    ):
        assert normalizer.normalize("poe2", invalid)["status"] == "blocked"
    for field in (mana, "축성"):
        assert normalizer.normalize("poe1", _RARE + "\n" + field)["status"] == "blocked"


@_NEEDS_INDEX
@pytest.mark.parametrize(
    ("resource", "recovery", "stat", "amount"),
    [
        ("생명력", "4초 동안 450 생명력 회복", "lifeTotal", 450),
        ("마나", "2.5초 동안 165 마나 회복", "manaTotal", 165),
    ],
)
def test_poe2_flask_display_keeps_charge_modifier(
    normalizer: ItemClipboardNormalizer,
    poe2_engine: Engine,
    resource: str,
    recovery: str,
    stat: str,
    amount: int,
) -> None:
    raw = (
        f"아이템 종류: {resource} 플라스크\n희귀도: 마법\n초대형 {resource} 플라스크 - 넓음\n"
        f"--------\n{recovery}\n사용 시 충전 93 (augmented) 중 10 소모\n현재 충전량: 40\n"
        "--------\n충전 최대치 24% 증가\n--------\n"
        "마시려면 우클릭하십시오. 허리띠에 장착 중일 때만 충전이 유지됩니다. "
        "우물에서 충전하거나 몬스터를 처치해서 충전할 수 있습니다."
    )
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok", result["unresolvedLines"]
    item = poe2_engine.preview_item(result["normalizedRaw"])["item"]
    assert not item["unsupportedLines"]
    assert item["properties"][stat] == amount
    assert item["properties"]["chargesMax"] == 93
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and not trade["unresolvedLines"]
    assert [line["english"] for line in trade["lines"]] == [
        "24% increased maximum Charges"
    ]
    wrong_resource = "마나" if resource == "생명력" else "생명력"
    for invalid in (
        _RARE + "\n" + recovery,
        raw.replace(recovery, recovery + " +9%"),
        raw.replace(recovery, recovery.replace(resource, wrong_resource)),
    ):
        assert normalizer.normalize("poe2", invalid)["status"] == "blocked"


@_NEEDS_INDEX
def test_poe2_jewel_radius_labels_reach_the_tree(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    poe2_engine.set_class("Sorceress")
    poe2_engine.set_level(90)
    poe2_engine.allocate(15438)
    slot = "Jewel 15438"
    ruby = "희귀도: 마법\n오래된 루비\n--------\n적용 반경: "
    variable = (
        "희귀도: 고유\n제어된 변형\n다이아몬드\n--------\n적용 반경: 변수\n"
        "--------\n중간 반경의 패시브 스킬에만 영향을 미침"
    )
    for raw, label in (
        (ruby + "작게", "Small"),
        (ruby + "중간", "Medium"),
        (ruby + "대형", "Large"),
        (variable, "Variable"),
    ):
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok", result["unresolvedLines"]
        poe2_engine.equip(slot, raw=result["normalizedRaw"])
        radius = poe2_engine.get_item(slot)["item"]["jewelRadius"]
        assert radius["active"] and radius["label"] == label
    assert normalizer.normalize("poe2", ruby + "거대한 반경")["status"] == "blocked"


@_NEEDS_INDEX
def test_poe2_tabula_jewel_sockets_are_not_rune_sockets(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    raw = "아이템 종류: 갑옷\n희귀도: 고유\n타뷸라 라사\n옷\n--------\n홈: J J J J J J"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok", result["unresolvedLines"]
    poe2_engine.equip("Body Armour", raw=result["normalizedRaw"])
    item = poe2_engine.get_item("Body Armour")["item"]
    assert "Sockets: J J J J J J" in item["raw"].splitlines()
    assert not item["runeSockets"]
    for invalid in (raw[:-1] + "S", raw[:-2], _RARE + "\n홈: J J J J J J"):
        assert normalizer.normalize("poe2", invalid)["status"] == "blocked"


@_NEEDS_INDEX
def test_poe2_item_status_is_not_an_affix(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    for ko, en in (
        ("분열된 아이템", "Fractured Item"),
        ("분할됨", "Split"),
        ("계정 귀속", "Account-bound"),
        ("속성 부여 불가", "Unmodifiable"),
        ("거래 및 속성 부여 개조 불가", "Cannot be traded or modified"),
        ("훼손된 접두어", "Desecrated Prefix"),
        ("훼손된 접미어", "Desecrated Suffix"),
    ):
        raw = _ADVANCED + "\n--------\n" + ko
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok", result["unresolvedLines"]
        assert result["lines"][-1]["normalized"] == en
        forwarded = en in result["normalizedRaw"].splitlines()
        assert forwarded == en.startswith("Desecrated")
        assert normalizer.normalize_affix_item("poe2", raw) is None
        trade = normalizer.normalize_trade("poe2", raw)
        assert trade and not trade["unresolvedLines"] and len(trade["lines"]) == 3
    raw = "희귀도: 일반\n루비 반지\n--------\n분할됨"
    normalized = normalizer.normalize("poe2", raw)["normalizedRaw"]
    item = poe2_engine.preview_item(normalized)["item"]
    assert not item["unsupportedLines"] and not item["explicits"]
    assert normalizer.normalize("poe2", raw + " +9")["status"] == "blocked"


@_NEEDS_INDEX
def test_poe2_status_hints_require_the_corresponding_item(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    hint = "이 아이템을 영혼의 우물로 가져가 훼손된 속성을 드러내십시오."
    raw = _RARE + "\n--------\n훼손된 접두어\n--------\n" + hint
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert "Desecrated Prefix" in result["normalizedRaw"]
    assert not poe2_engine.preview_item(result["normalizedRaw"])["item"][
        "unsupportedLines"
    ]
    assert not normalizer.normalize_trade("poe2", raw)["unresolvedLines"]
    foil = "희귀도: 고유\n타뷸라 라사\n옷\n--------\n반짝이 버전 고유 아이템"
    result = normalizer.normalize("poe2", foil)
    assert result["status"] == "ok"
    item = poe2_engine.preview_item(result["normalizedRaw"])["item"]
    assert item["rarity"] == "RELIC" and not item["unsupportedLines"]
    for clipboard in (foil, result["normalizedRaw"]):
        trade = normalizer.normalize_trade("poe2", clipboard)
        assert (
            trade and trade["nameEn"] == "Tabula Rasa" and not trade["unresolvedLines"]
        )
    for text in (hint, "반짝이 버전 고유 아이템", "보조 장비에 있을 경우 스킬 부여"):
        assert normalizer.normalize("poe2", _RARE + "\n" + text)["status"] == "blocked"


@_NEEDS_INDEX
def test_poe2_unidentified_rare_has_only_a_trade_base(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = "아이템 종류: 반지\n희귀도: 희귀\n루비 반지\n--------\n미확인"
    trade = normalizer.normalize_trade("poe2", raw)
    assert trade and trade["baseTypeEn"] == "Ruby Ring" and not trade["nameEn"]
    assert not trade["lines"] and not trade["unresolvedLines"]
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "blocked" and result["unresolvedLines"] == ["미확인"]
    assert normalizer.normalize_trade("poe2", raw.replace("희귀\n", "고유\n")) is None


_LIFE_GLOVES = "아이템 종류: 장갑\n희귀도: 희귀\n강철 손아귀\n다부진 미트\n--------\n"


@_NEEDS_INDEX
def test_poe2_marked_and_ordinary_life_rolls_both_apply(
    normalizer: ItemClipboardNormalizer, poe2_engine: Engine
) -> None:
    # PoB combines these two compatible prefixes into a single +97 life line.
    craft = {
        "base": "Stocky Mitts",
        "itemLevel": 83,
        "prefixes": [
            {"mod": "IncreasedLife5", "range": 0.63},
            {"mod": "LocalIncreasedArmourAndLife3", "range": 1},
        ],
    }
    poe2_engine.equip("Gloves", craft=craft)
    expected = poe2_engine.evaluate(["Life"])["stats"]["Life"]
    hybrid = "방어도 26% 증가\n생명력 최대치 +25"
    for mark in ("fractured", "desecrated", "crafted"):
        pure = f"생명력 최대치 +72 ({mark})"
        raw = _LIFE_GLOVES + pure + "\n" + hybrid
        result = normalizer.normalize("poe2", raw)
        assert result["status"] == "ok", result["unresolvedLines"]
        poe2_engine.equip("Gloves", raw=result["normalizedRaw"])
        item = poe2_engine.get_item("Gloves")["item"]
        assert not item["unsupportedLines"] and "{" + mark + "}" in item["raw"]
        assert poe2_engine.evaluate(["Life"])["stats"]["Life"] == expected
        trade = normalizer.normalize_trade("poe2", raw)
        assert trade and [line["scope"] for line in trade["lines"]] == [
            mark,
            "explicit",
            "explicit",
        ]
        assert normalizer.normalize_affix_item("poe2", raw) is None
        reverse = _LIFE_GLOVES + hybrid + "\n" + pure
        assert normalizer.normalize("poe2", reverse)["status"] == "ok"


@_NEEDS_INDEX
def test_poe2_life_rolls_still_require_distinct_sources(
    normalizer: ItemClipboardNormalizer,
) -> None:
    plain = "생명력 최대치 +25"
    marked = "생명력 최대치 +72 (fractured)"
    for effects in (
        "생명력 최대치 +72\n" + plain,
        marked + "\n" + plain + " (분열됨)",
        marked + "\n" + plain + "\n" + plain,
        '{ 접두어 속성 부여 "완강한" }\n' + marked + "\n" + plain,
        '{ 접두어 속성 부여 "완강한" }\n' + marked + "\n--------\n" + marked,
        '{ 분열된 접두어 속성 부여 "완강한" }\n' + plain + "\n--------\n" + marked,
    ):
        result = normalizer.normalize("poe2", _LIFE_GLOVES + effects)
        assert (
            result["status"] == "blocked" and result["blockCategory"] == "ambiguous_mod"
        )
    assert normalizer.normalize("poe1", _RARE + "\n" + marked)["status"] == "blocked"
