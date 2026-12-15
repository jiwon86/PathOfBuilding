"""PoE 2 일본어 Ctrl+C 문법(1차). 확정할 수 없으면 조용히 통과시키지 않고 차단한다.

사전은 실측 poe2-ja 번들의 이름·옵션 템플릿에서 만든다. 베이스 클래스와 요구 레벨,
옵션 이름(Mods)은 번들에 없어 Codex 실측 증거(BaseItemTypes dropLevel)와 구성값을 쓴다.
"""

from __future__ import annotations

import json
from collections.abc import Iterable

import pytest

from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle
from pob_ai.web.locales.ja import POE2_CLIPBOARD_LABELS
from pob_ai.web.locales.ja.clipboard import (
    BaseCandidate,
    JaDictionary,
    display_text,
    parse_clipboard,
)
from pob_ai.web.locales.registry import is_capability_enabled

# PoE 2 1.0.0.4 ItemClasses (Codex 실측 classesById).
_CLASSES = {
    "指輪": "Rings",
    "手袋": "Gloves",
    "兜": "Helmets",
    "バックラー": "Bucklers",
    "フォーカス": "Foci",
    "ワンド": "Wands",
    "アミュレット": "Amulets",
}
# (영문 베이스, 클래스, 요구 레벨). 동명이인 레벨은 BaseItemTypes dropLevel 실측값이다.
_BASES = [
    ("Ruby Ring", "Rings", 0),
    ("Two-Stone Ring", "Rings", 0),
    ("Azure Amulet", "Amulets", 0),
    ("Withered Wand", "Wands", 0),
    ("Ominous Gloves", "Gloves", 45),
    ("Grim Gloves", "Gloves", 65),
    ("Swathed Cap", "Helmets", 26),
    ("Wrapped Cap", "Helmets", 54),
    ("Array Buckler", "Bucklers", 59),
    ("Arrayed Focus", "Foci", 54),
]
_UNIQUES = ["The Everlasting Gaze"]
# 번들의 영문 템플릿과 채울 값. 일본어 줄은 같은 행의 ja 템플릿을 채워 만든다.
_STATS = [
    ("+# to maximum Life", (37,)),
    ("+#% to Fire Resistance", (29,)),
    ("+#% to Fire Resistance", (23,)),
    ("#% increased maximum Life", (5,)),
    ("+# to maximum Mana", (48,)),
    ("Adds # to # Cold Damage", (9, 15)),
    ("#% increased Freeze Buildup", (30,)),
    ("Grants # Passive Skill Points", (1,)),
    ("Grants # Passive Skill Point", (1,)),
]
# 옵션 이름(Mods.Name)은 번들에 없어 구성값이다.
_AFFIXES = {"血に飢えた": frozenset({"Sanguine"}), "窯の": frozenset({"of the Kiln"})}


def _fill(template: str, values: Iterable[int]) -> str:
    for value in values:
        template = template.replace("#", str(value), 1)
    return template


@pytest.fixture(scope="module")
def bundle() -> dict[str, object]:
    body: dict[str, object] = json.loads(
        I18nBundle(DEFAULT_BUNDLE_DIR).body("poe2", "ja")
    )
    return body


@pytest.fixture(scope="module")
def ja(bundle: dict[str, object]) -> dict[str, str]:
    """영문 이름 → 번들의 일본어 이름."""
    items = bundle["items"]
    assert isinstance(items, dict)
    return {en: items[en] for en, _, _ in _BASES} | {en: items[en] for en in _UNIQUES}


@pytest.fixture(scope="module")
def dictionary(bundle: dict[str, object], ja: dict[str, str]) -> JaDictionary:
    templates = bundle["statTemplates"]
    gems = bundle["gems"]
    assert isinstance(templates, list) and isinstance(gems, dict)
    stats: dict[str, set[str]] = {}
    for en, values in _STATS:
        (row,) = [r for r in templates if r["en"] == en]
        stats.setdefault(_fill(row["text"], values), set()).add(_fill(en, values))
    bases: dict[str, set[BaseCandidate]] = {}
    for en, item_class, level in _BASES:
        bases.setdefault(ja[en], set()).add(BaseCandidate(en, item_class, level))
    return JaDictionary(
        item_classes=_CLASSES,
        bases={k: frozenset(v) for k, v in bases.items()},
        uniques={ja[en]: frozenset({en}) for en in _UNIQUES},
        skills={gems["Spark"]: frozenset({"Spark"})},
        affix_names=_AFFIXES,
        stats=lambda text: frozenset(stats.get(text, ())),
    )


def _english(dictionary: JaDictionary, raw: str) -> str | None:
    return parse_clipboard(raw, dictionary).english


def test_labels_are_the_display_text_of_measured_client_strings() -> None:
    assert display_text(POE2_CLIPBOARD_LABELS["Quality"]) == "品質"
    assert display_text(POE2_CLIPBOARD_LABELS["ItemDisplayShieldBlockChance"]) == (
        "ブロック率"
    )
    assert display_text(POE2_CLIPBOARD_LABELS["ItemDisplayGrantedSkill"]) == (
        "スキルを付与: レベル {1} {0}"
    )
    assert display_text(POE2_CLIPBOARD_LABELS["ItemDisplayGrantedSkillNoScaling"]) == (
        "スキルを付与: {0}"
    )


def test_the_japanese_clipboard_stays_switched_off() -> None:
    assert not is_capability_enabled("ja", "clipboard")


def test_rare_ring_becomes_its_english_copy(
    dictionary: JaDictionary, ja: dict[str, str]
) -> None:
    raw = (
        "アイテムクラス: 指輪\nレアリティ: レア\n破滅の輪\n" + ja["Ruby Ring"] + "\n"
        "--------\n装備条件：レベル 48, 器用さ 23\n--------\nアイテムレベル: 83\n"
        "--------\n火耐性 +29% (implicit)\n--------\n最大ライフ +37\n火耐性 +23%"
    )
    assert _english(dictionary, raw) == (
        "Item Class: Rings\nRarity: Rare\nRare Item\nRuby Ring\n--------\n"
        "Requires: Level 48, 23 Dex\n--------\nItem Level: 83\n--------\n"
        "+29% to Fire Resistance (implicit)\n--------\n"
        "+37 to maximum Life\n+23% to Fire Resistance"
    )


def test_requirement_values_may_come_before_their_labels(
    dictionary: JaDictionary, ja: dict[str, str]
) -> None:
    head = (
        "アイテムクラス: 指輪\nレアリティ: ノーマル\n"
        + ja["Ruby Ring"]
        + "\n--------\n"
    )
    english = "Item Class: Rings\nRarity: Normal\nRuby Ring\n--------\n"
    for line in ("装備条件：レベル 48, 23 器用さ", "装備条件: レベル 48、器用さ 23"):
        assert _english(dictionary, head + line) == (
            english + "Requires: Level 48, 23 Dex"
        )


def test_advanced_copy_headers(dictionary: JaDictionary, ja: dict[str, str]) -> None:
    raw = (
        "アイテムクラス: 指輪\nレアリティ: レア\n破滅の輪\n" + ja["Ruby Ring"] + "\n"
        "--------\n{ 暗黙モッド }\n火耐性 +29%\n--------\n"
        "{ プレフィックスモッド「血に飢えた」 (ティア: 6) — ライフ }\n最大ライフ +37\n"
        "{ クラフト サフィックスモッド 「窯の」 (ティア: 5) — 火, 耐性 }\n火耐性 +23%"
    )
    assert _english(dictionary, raw) == (
        "Item Class: Rings\nRarity: Rare\nRare Item\nRuby Ring\n--------\n"
        "{ Implicit Modifier }\n+29% to Fire Resistance\n--------\n"
        '{ Prefix Modifier "Sanguine" (Tier: 6) }\n+37 to maximum Life\n'
        '{ Crafted Suffix Modifier "of the Kiln" (Tier: 5) }\n+23% to Fire Resistance'
    )


def test_item_class_separates_a_shared_base_name(
    dictionary: JaDictionary, ja: dict[str, str]
) -> None:
    name = ja["Arrayed Focus"]
    assert ja["Array Buckler"] == name
    for item_class, english in (
        ("フォーカス", "Arrayed Focus"),
        ("バックラー", "Array Buckler"),
    ):
        raw = f"アイテムクラス: {item_class}\nレアリティ: ノーマル\n{name}"
        assert _english(dictionary, raw) == (
            f"Item Class: {_CLASSES[item_class]}\nRarity: Normal\n{english}"
        )


@pytest.mark.parametrize(("en", "low", "high"), [("Gloves", 45, 65), ("Cap", 26, 54)])
def test_required_level_separates_or_blocks_a_shared_base_name(
    dictionary: JaDictionary, ja: dict[str, str], en: str, low: int, high: int
) -> None:
    lower, upper = (
        ("Ominous Gloves", "Grim Gloves")
        if en == "Gloves"
        else ("Swathed Cap", "Wrapped Cap")
    )
    assert ja[lower] == ja[upper]
    item_class = "手袋" if en == "Gloves" else "兜"
    head = (
        f"アイテムクラス: {item_class}\nレアリティ: ノーマル\n{ja[lower]}\n--------\n"
    )
    # 상위 베이스의 요구 레벨보다 낮으면 하위 베이스뿐이다.
    english = _english(dictionary, head + f"装備条件：レベル {high - 1}")
    assert english is not None and english.splitlines()[2] == lower
    # 두 베이스 모두 가능하거나 레벨이 없으면 고르지 않고 막는다.
    for tail in (f"装備条件：レベル {high}", "アイテムレベル: 80"):
        result = parse_clipboard(head + tail, dictionary)
        assert result.english is None
        assert result.block_category == "unrecognized_base"
        assert result.lines[2].status == "ambiguous"
        assert result.lines[2].normalized is None


def test_superior_normal_base(dictionary: JaDictionary, ja: dict[str, str]) -> None:
    raw = (
        "アイテムクラス: 指輪\nレアリティ: ノーマル\n上質な "
        + ja["Two-Stone Ring"]
        + "\n--------\n品質: +20% (augmented)"
    )
    assert _english(dictionary, raw) == (
        "Item Class: Rings\nRarity: Normal\nSuperior Two-Stone Ring\n--------\n"
        "Quality: +20% (augmented)"
    )


def test_unique_amulet(dictionary: JaDictionary, ja: dict[str, str]) -> None:
    raw = (
        "アイテムクラス: アミュレット\nレアリティ: ユニーク\n"
        f"{ja['The Everlasting Gaze']}\n{ja['Azure Amulet']}\n--------\n最大マナ +48"
    )
    assert _english(dictionary, raw) == (
        "Item Class: Amulets\nRarity: Unique\nThe Everlasting Gaze\nAzure Amulet\n"
        "--------\n+48 to maximum Mana"
    )
    unknown = parse_clipboard(
        raw.replace(ja["The Everlasting Gaze"], "謎の首飾り"), dictionary
    )
    assert unknown.english is None
    assert unknown.block_category == "unrecognized_base"


def test_granted_skill_and_bonded_rune_lines(
    dictionary: JaDictionary, bundle: dict[str, object], ja: dict[str, str]
) -> None:
    gems = bundle["gems"]
    assert isinstance(gems, dict)
    raw = (
        "アイテムクラス: ワンド\nレアリティ: ノーマル\n"
        + ja["Withered Wand"]
        + "\n"
        f"--------\nスキルを付与: レベル 10 {gems['Spark']}\n--------\n"
        "#から#の冷気ダメージを追加する (rune)".replace("#", "9", 1).replace(
            "#", "15", 1
        )
        + "\n絆 凍結蓄積が30%増加する (rune)\n絆: 最大ライフが5%増加する (rune)"
    )
    assert _english(dictionary, raw) == (
        "Item Class: Wands\nRarity: Normal\nWithered Wand\n--------\n"
        "Grants Skill: Level 10 Spark\n--------\n"
        "Adds 9 to 15 Cold Damage (rune)\n"
        "Bonded: 30% increased Freeze Buildup (rune)\n"
        "Bonded: 5% increased maximum Life (rune)"
    )


def test_cannot_use_warning_is_dropped(
    dictionary: JaDictionary, ja: dict[str, str]
) -> None:
    raw = (
        "アイテムクラス: 指輪\nレアリティ: レア\n--------\n"
        "このアイテムを使用できません。アイテムの効果は無視されます\n--------\n"
        "破滅の輪\n" + ja["Ruby Ring"] + "\n--------\n最大ライフ +37"
    )
    result = parse_clipboard(raw, dictionary)
    assert result.english is not None
    assert [s for s in result.english.splitlines() if s] == [
        "Item Class: Rings",
        "Rarity: Rare",
        "Rare Item",
        "Ruby Ring",
        "--------",
        "+37 to maximum Life",
    ]


@pytest.mark.parametrize(
    ("tail", "status", "category"),
    [
        ("最大ライフ +36", "unknown", "unrecognized_mod"),  # 사전에 없는 옵션
        ("火耐性 +29% (暗黙)", "unknown", "unrecognized_mod"),  # 영문이 아닌 접미어
        # 번들의 두 영문이 같은 일본어
        ("1 パッシブポイントを得る", "ambiguous", "ambiguous_mod"),
        ("品質: 二十", "unknown", "unrecognized_property"),  # 숫자가 아닌 속성 값
        ("ソケット: ルーン", "unknown", "unrecognized_property"),
        # 모르는 요구사항 라벨, 같은 줄의 중복 항목, 4자리를 넘는 숫자
        ("装備条件：レベル 48, 幸運 3", "unknown", "unrecognized_property"),
        ("装備条件：レベル 65、レベル 45", "unknown", "unrecognized_property"),
        ("装備条件：レベル 4" + "0" * 4300, "unknown", "unrecognized_property"),
        ("スキルを付与: レベル 10 謎のスキル", "unknown", "unrecognized_mod"),
        ("{ プレフィックスモッド「謎の」 (ティア: 1) }", "unknown", "unrecognized_mod"),
        ("2回冒涜できる", "unknown", "unrecognized_mod"),  # 장비 범위 밖 안내 줄
        # 결속 효과는 룬에서만 온다: 룬 표식이 없거나 다른 표식이면 막는다.
        ("絆 最大ライフが5%増加する", "unknown", "rune_conflict"),
        ("絆: 最大ライフが5%増加する (crafted)", "unknown", "rune_conflict"),
    ],
)
def test_lines_it_cannot_settle_block_the_whole_copy(
    dictionary: JaDictionary, ja: dict[str, str], tail: str, status: str, category: str
) -> None:
    raw = (
        "アイテムクラス: 指輪\nレアリティ: レア\n破滅の輪\n"
        + ja["Ruby Ring"]
        + "\n--------\n"
        + tail
    )
    result = parse_clipboard(raw, dictionary)
    assert result.english is None
    assert result.block_category == category
    last = result.lines[-1]
    assert (last.normalized, last.status) == (None, status)
    assert last.reason
    # 나머지 줄은 영문으로 해석돼 있어 어느 줄이 막았는지 보인다.
    assert all(line.normalized is not None for line in result.lines[:-1])


@pytest.mark.parametrize(
    ("raw", "category"),
    [
        ("", "header_missing"),  # 빈 입력도 통과시키지 않는다
        (" \n\t\n", "header_missing"),
        ("最大ライフ +37", "header_missing"),
        ("アイテムクラス: 指輪\n最大ライフ +37\n火耐性 +23%", "header_missing"),
        ("アイテムクラス: 謎\nレアリティ: レア\n名\nベース", "unrecognized_base"),
        (
            "アイテムクラス: 指輪\nレアリティ: マジック\n血に飢えたルビーの指輪",
            "unrecognized_base",
        ),
        (
            "アイテムクラス: 指輪\nレアリティ: レア\n破滅の輪\n謎の指輪",
            "unrecognized_base",
        ),
    ],
)
def test_headers_and_bases_it_cannot_settle_block_loudly(
    dictionary: JaDictionary, raw: str, category: str
) -> None:
    result = parse_clipboard(raw, dictionary)
    assert result.english is None
    assert result.block_category == category
    assert not raw.strip() or any(
        line.normalized is None and line.reason for line in result.lines
    )


def test_magic_items_are_blocked_even_when_the_name_is_a_base(
    dictionary: JaDictionary, ja: dict[str, str]
) -> None:
    """마법 아이템 이름은 접두·접미가 붙는다. 베이스와 같아 보여도 아직 해석하지 않는다."""
    raw = f"アイテムクラス: 指輪\nレアリティ: マジック\n{ja['Ruby Ring']}\n--------\n最大ライフ +37"
    result = parse_clipboard(raw, dictionary)
    assert result.english is None
    assert result.block_category == "unrecognized_base"
    assert result.lines[2].normalized is None


def test_repeated_requirements_or_properties_block(
    dictionary: JaDictionary, ja: dict[str, str]
) -> None:
    head = (
        "アイテムクラス: 手袋\nレアリティ: ノーマル\n"
        + ja["Ominous Gloves"]
        + "\n--------\n"
    )
    for tail in ("装備条件：レベル 50\n装備条件：レベル 70", "品質: +10%\n品質: +20%"):
        result = parse_clipboard(head + tail, dictionary)
        assert result.english is None
        assert result.block_category == "unrecognized_property"
        assert result.lines[-1].normalized is None
        assert result.lines[-2].normalized is not None


@pytest.mark.parametrize(
    "evidence",
    [
        "装備条件：レベル 50 (augmented)",
        # 실측 번들의 "+# reduced Level Requirement" 템플릿
        "装備条件：レベル 50\nレベルの装備条件が+10減る",
    ],
)
def test_changed_level_requirements_do_not_pick_a_shared_base(
    bundle: dict[str, object], ja: dict[str, str], evidence: str
) -> None:
    """요구 레벨이 옵션으로 바뀌면 보고된 레벨은 베이스 레벨이 아니다. 고르지 않고 막는다."""
    templates = bundle["statTemplates"]
    assert isinstance(templates, list)
    (row,) = [r for r in templates if r["en"] == "+# reduced Level Requirement"]
    reduced = {_fill(row["text"], (10,)): "+10 reduced Level Requirement"}
    dictionary = JaDictionary(
        item_classes=_CLASSES,
        bases={
            ja["Ominous Gloves"]: frozenset(
                {
                    BaseCandidate("Ominous Gloves", "Gloves", 45),
                    BaseCandidate("Grim Gloves", "Gloves", 65),
                }
            )
        },
        uniques={},
        skills={},
        affix_names={},
        stats=lambda text: frozenset({reduced[text]} if text in reduced else ()),
    )
    head = (
        "アイテムクラス: 手袋\nレアリティ: ノーマル\n"
        + ja["Ominous Gloves"]
        + "\n--------\n"
    )
    plain = parse_clipboard(head + "装備条件：レベル 50", dictionary)
    assert plain.english is not None and "Ominous Gloves" in plain.english
    result = parse_clipboard(head + evidence, dictionary)
    assert result.english is None
    assert result.block_category == "unrecognized_base"
    assert result.lines[2].status == "ambiguous"
