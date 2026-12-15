"""PoE 2 일본어 Ctrl+C 문법(1차). 확정할 수 없으면 조용히 통과시키지 않고 차단한다.

사전은 실측 poe2-ja 번들의 이름·옵션 템플릿에서 만든다. 베이스 클래스와 요구 레벨,
옵션 이름과 동명이인 베이스 레벨은 Codex 서버 전용 ja 클립보드 사전(PoB2 검증 levelReq)의 실측값이다.
"""

from __future__ import annotations

from dataclasses import replace

import json
from collections.abc import Iterable

import pytest

from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle
from pob_ai.web.item_clipboard_normalizer import poe2_property_value
from pob_ai.web.locales.ja import POE2_CLIPBOARD_LABELS
from pob_ai.web.locales.ja.clipboard import (
    BaseCandidate,
    JaDictionary,
    UniqueBase,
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
# (영문 베이스, 클래스, 요구 레벨). 동명이인 레벨은 PoB2 검증 levelReq 실측값이다.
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
# 옵션 이름(Mods.Name): Codex 서버 전용 ja 클립보드 사전의 실측값.
_AFFIXES = {
    ("Prefix", "血色良い"): frozenset({"Sanguine"}),
    ("Suffix", "窯の"): frozenset({"of the Kiln"}),
}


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
        item_classes={ja: frozenset({en}) for ja, en in _CLASSES.items()},
        bases={k: frozenset(v) for k, v in bases.items()},
        uniques={ja[en]: frozenset({en}) for en in _UNIQUES},
        skills={gems["Spark"]: frozenset({"Spark"})},
        affix_names=_AFFIXES,
        # 아이템 DB 실측: The Everlasting Gaze는 Azure Amulet 고유다.
        unique_bases={"The Everlasting Gaze": frozenset({UniqueBase("Azure Amulet")})},
        stats=lambda text: frozenset(stats.get(text, ())),
        property_value=poe2_property_value,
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
        "{ プレフィックスモッド「血色良い」 (ティア: 6) — ライフ }\n最大ライフ +37\n"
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
        # 서픽스 이름을 프리픽스 자리에 쓰면 받지 않는다.
        ("{ プレフィックスモッド「窯の」 (ティア: 1) }", "unknown", "unrecognized_mod"),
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
            "アイテムクラス: 指輪\nレアリティ: マジック\n血色良いルビーの指輪",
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
        item_classes={ja: frozenset({en}) for ja, en in _CLASSES.items()},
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
        unique_bases={},
        stats=lambda text: frozenset({reduced[text]} if text in reduced else ()),
        property_value=poe2_property_value,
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


def _wand(properties: str) -> str:
    return (
        "アイテムクラス: ワンド\nレアリティ: ノーマル\n名もなき杖\n--------\n"
        + properties
    )


@pytest.mark.parametrize(
    ("line", "english"),
    [
        # 원소 표식은 영문(fire/cold/lightning)으로 받는다(PL 1B 계약, 실물 확인 전).
        # 표식은 라벨과 맞아야 한다.
        (
            "元素ダメージ: 24-48 (fire), 15-30 (cold), 2-55 (lightning) (augmented)",
            "Elemental Damage: 24-48 (fire), 15-30 (cold), 2-55 (lightning) (augmented)",
        ),
        ("冷気ダメージ: 5-31 (cold)", "Cold Damage: 5-31 (cold)"),
        ("混沌ダメージ: 7-12 (chaos)", "Chaos Damage: 7-12 (chaos)"),
        ("物理ダメージ: 10-20 (augmented)", "Physical Damage: 10-20 (augmented)"),
        ("ソケット: S S", "Sockets: S S"),
        ("火ダメージ: 5-10 (cold)", None),  # 라벨과 다른 원소
        ("物理ダメージ: 10-20, 30-40", None),  # 원소 피해만 여러 값을 가진다
        ("ソケット: S-x", None),
    ],
)
def test_property_values_follow_the_english_grammar(
    ja: dict[str, str], line: str, english: str | None
) -> None:
    dictionary = JaDictionary(
        item_classes={"ワンド": frozenset({"Wands"})},
        bases={"名もなき杖": frozenset({BaseCandidate("Withered Wand", "Wands")})},
        uniques={},
        skills={},
        affix_names={},
        unique_bases={},
        stats=lambda text: frozenset(),
        property_value=poe2_property_value,
    )
    result = parse_clipboard(_wand(line), dictionary)
    if english is None:
        assert result.english is None
        assert result.block_category == "unrecognized_property"
    else:
        assert result.english == (
            "Item Class: Wands\nRarity: Normal\nWithered Wand\n--------\n" + english
        )


def test_copy_mode_is_reported_for_blocked_copies(
    dictionary: JaDictionary, ja: dict[str, str]
) -> None:
    head = (
        "アイテムクラス: 指輪\nレアリティ: レア\n破滅の輪\n"
        + ja["Ruby Ring"]
        + "\n--------\n"
    )
    plain = parse_clipboard(head + "最大ライフ +36", dictionary)
    assert plain.english is None and plain.copy_mode == "basic"
    for tail in ("最大ライフ +36(30-39)", "{ 暗黙モッド }\n最大ライフ +36"):
        result = parse_clipboard(head + tail, dictionary)
        assert result.english is None and result.copy_mode == "advanced"


def test_a_note_inside_the_item_is_blocked(
    dictionary: JaDictionary, ja: dict[str, str]
) -> None:
    raw = (
        "アイテムクラス: 指輪\nレアリティ: ノーマル\n" + ja["Ruby Ring"] + "\n"
        "--------\nメモ: ~price 3 chaos\n--------\n最大ライフ +37"
    )
    result = parse_clipboard(raw, dictionary)
    assert result.english is None
    assert result.block_category == "other"
    assert result.lines[4].normalized is None


def test_shared_item_class_names_and_unknown_base_levels(ja: dict[str, str]) -> None:
    def build(classes: frozenset[str], levels: tuple[int | None, ...]) -> JaDictionary:
        return JaDictionary(
            item_classes={"手袋": classes},
            bases={
                ja["Ominous Gloves"]: frozenset(
                    BaseCandidate(name, "Gloves", level)
                    for name, level in zip(("Ominous Gloves", "Grim Gloves"), levels)
                )
            },
            uniques={},
            skills={},
            affix_names={},
            unique_bases={},
            stats=lambda text: frozenset(),
            property_value=poe2_property_value,
        )

    raw = (
        "アイテムクラス: 手袋\nレアリティ: ノーマル\n" + ja["Ominous Gloves"] + "\n"
        "--------\n装備条件：レベル 50"
    )
    shared = parse_clipboard(raw, build(frozenset({"Gloves", "Gauntlets"}), (45,)))
    assert shared.english is None
    assert shared.block_category == "unrecognized_base"
    assert shared.lines[0].status == "ambiguous"
    # 검증된 레벨이 없는 후보(None)는 레벨로 제외하지 않는다.
    gloves = frozenset({"Gloves"})
    assert parse_clipboard(raw, build(gloves, (None,))).english is not None
    unknown = parse_clipboard(raw, build(gloves, (45, None)))
    assert unknown.english is None and unknown.lines[2].status == "ambiguous"
    assert "Ominous Gloves" in (
        parse_clipboard(raw, build(gloves, (45, 65))).english or ""
    )


def test_same_english_bases_need_one_pob_id(ja: dict[str, str]) -> None:
    """영문 이름이 같은 PoB 베이스가 여럿이면 ID 하나로 좁혀질 때만 받고 그 ID를 넘긴다."""
    garb = "禁欲の衣"
    dictionary = JaDictionary(
        item_classes={"鎧": frozenset({"Body Armours"})},
        bases={
            garb: frozenset(
                {
                    BaseCandidate("Ascetic Garb", "Body Armours", 45, "Metadata/A"),
                    BaseCandidate("Ascetic Garb", "Body Armours", 51, "Metadata/B"),
                }
            )
        },
        uniques={},
        skills={},
        affix_names={},
        unique_bases={},
        stats=lambda text: frozenset(),
        property_value=poe2_property_value,
    )
    head = f"アイテムクラス: 鎧\nレアリティ: ノーマル\n{garb}\n--------\n"
    settled = parse_clipboard(head + "装備条件：レベル 50", dictionary)
    assert settled.english == (
        "Item Class: Body Armours\nRarity: Normal\nAscetic Garb\n"
        "Base Type Id: Metadata/A\n--------\nRequires: Level 50"
    )
    both = parse_clipboard(head + "装備条件：レベル 65", dictionary)
    assert both.english is None
    assert both.block_category == "unrecognized_base"
    assert both.lines[2].status == "ambiguous"


def test_a_unique_must_use_one_of_its_bases(
    dictionary: JaDictionary, ja: dict[str, str]
) -> None:
    raw = (
        "アイテムクラス: 指輪\nレアリティ: ユニーク\n"
        + ja["The Everlasting Gaze"]
        + "\n"
        + ja["Ruby Ring"]
        + "\n--------\nアイテムレベル: 80"
    )
    result = parse_clipboard(raw, dictionary)
    assert result.english is None
    assert result.block_category == "unrecognized_base"
    assert result.lines[3].normalized is None
    # 아이템 DB가 없으면 조합을 확인할 수 없으므로 맞는 베이스여도 받지 않는다.
    unverified = replace(dictionary, unique_bases=None)
    good = raw.replace(ja["Ruby Ring"], ja["Azure Amulet"]).replace(
        "指輪", "アミュレット"
    )
    assert parse_clipboard(good, dictionary).english is not None
    blocked = parse_clipboard(good, unverified)
    assert blocked.english is None
    assert blocked.block_category == "other"
    assert "DB" in (blocked.lines[3].reason or "")


def test_a_unique_base_variant_is_matched_by_its_pob_id() -> None:
    """같은 영문 이름의 베이스는 고유가 밝힌 PoB ID로만 받는다(DB 실측: Thunderstep)."""
    boots = "Metadata/Items/Armours/Boots/FourBootsDex4"
    dictionary = JaDictionary(
        item_classes={"靴": frozenset({"Boots"})},
        bases={
            "スタッドブーツ": frozenset(
                {BaseCandidate("Studded Boots", "Boots", 28, boots)}
            ),
            "鋲付きのブーツ": frozenset(
                {BaseCandidate("Studded Boots", "Boots", 54, boots + "Cruel")}
            ),
        },
        uniques={"サンダーステップ": frozenset({"Thunderstep"})},
        skills={},
        affix_names={},
        unique_bases={"Thunderstep": frozenset({UniqueBase("Studded Boots", boots)})},
        stats=lambda text: frozenset(),
        property_value=poe2_property_value,
    )
    head = "アイテムクラス: 靴\nレアリティ: ユニーク\nサンダーステップ\n"
    assert parse_clipboard(head + "スタッドブーツ", dictionary).english == (
        "Item Class: Boots\nRarity: Unique\nThunderstep\nStudded Boots"
        + f"\nBase Type Id: {boots}"
    )
    cruel = parse_clipboard(head + "鋲付きのブーツ", dictionary)
    assert cruel.english is None
    assert cruel.block_category == "unrecognized_base"
    assert cruel.lines[3].status == "unknown"
    # 고유 쪽이 동명 베이스의 ID를 밝히지 않았으면 어느 것인지 모르므로 보류한다.
    unclear = replace(
        dictionary,
        unique_bases={"Thunderstep": frozenset({UniqueBase("Studded Boots")})},
    )
    held = parse_clipboard(head + "スタッドブーツ", unclear)
    assert held.english is None
    assert held.block_category == "unrecognized_base"
    assert held.lines[3].status == "ambiguous"
