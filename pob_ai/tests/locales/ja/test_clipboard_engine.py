"""PoE 2 일본어 Ctrl+C → 정규화기 → 실제 PoB2 엔진(슬롯 비교·장착)의 전 구간.

일본어 클립보드는 레지스트리에서 꺼져 있다(실물 100건 검증 전). 여기서는 정규화기에
허용 언어 정책만 주입해 문법·사전·엔진 연결을 검증하고, 기본 정책이 막는지도 함께 본다.
아이템 줄은 실측 번들(poe2-ja 옵션 템플릿, 서버 전용 ja 클립보드 사전)의 일본어로 만든다.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from pob_ai.engine import default_poe2_repo_root
from pob_ai.games import GameId
from pob_ai.web.db_store import DbStore, DbUnavailableError
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, CDNLocale, I18nBundle
from pob_ai.web.item_assets import ItemAssets
from pob_ai.web.item_clipboard_normalizer import (
    ItemClipboardNormalizer,
    verify_clipboard_runes,
)
from pob_ai.web.pobbin import WebInputError
from pob_ai.web.sessions import WebSession, WebSessionManager

_REQUIRES_POE2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)


def _allow_japanese(lang: str) -> bool:
    return lang in ("en", "ko", "ja")


@pytest.fixture(scope="module")
def bundle() -> I18nBundle:
    return I18nBundle(DEFAULT_BUNDLE_DIR)


@pytest.fixture(scope="module")
def normalizer(bundle: I18nBundle) -> ItemClipboardNormalizer:
    return ItemClipboardNormalizer(bundle, clipboard_languages=_allow_japanese)


@pytest.fixture(scope="module")
def jp(bundle: I18nBundle) -> dict[str, Any]:
    """영문 → 실측 일본어: 클래스, 베이스(영문, 요구 레벨), 옵션 템플릿."""
    clip = bundle.clipboard_dictionary("poe2", "ja")
    body = json.loads(bundle.body("poe2", "ja"))
    return {
        "classes": {r["en"]: r["ja"] for r in clip["itemClasses"]},
        "bases": {
            (r["en"], r["levelReq"]): r["ja"]
            for r in clip["baseCandidates"]
            if r["itemClass"]
        },
        "stats": {r["en"]: r["text"] for r in body["statTemplates"]},
    }


def _stat(jp: dict[str, Any], template: str, *values: int) -> str:
    text: str = jp["stats"][template]
    for value in values:
        text = text.replace("#", str(value), 1)
    return text


def _ring(jp: dict[str, Any]) -> str:
    return (
        f"アイテムクラス: {jp['classes']['Rings']}\nレアリティ: レア\n破滅の輪\n"
        f"{jp['bases']['Ruby Ring', 8]}\n--------\n装備条件：レベル 48\n--------\n"
        "アイテムレベル: 83\n--------\n"
        + _stat(jp, "+#% to Fire Resistance", 29)
        + " (implicit)\n--------\n"
        + _stat(jp, "+# to maximum Life", 37)
        + "\n"
        + _stat(jp, "+#% to Cold Resistance", 23)
    )


_RING_ENGLISH = (
    "Item Class: Rings\nRarity: Rare\nRare Item\nRuby Ring\n--------\n"
    "Requires: Level 48\n--------\nItem Level: 83\n--------\n"
    "+29% to Fire Resistance (implicit)\n--------\n"
    "+37 to maximum Life\n+23% to Cold Resistance"
)


def _boots(jp: dict[str, Any], rune: str) -> str:
    return (
        f"アイテムクラス: {jp['classes']['Boots']}\nレアリティ: レア\n破滅の歩み\n"
        f"{jp['bases']['Iron Greaves', 11]}\n--------\nソケット: S\n--------\n"
        "アイテムレベル: 83\n--------\n"
        + rune
        + "\n--------\n"
        + _stat(jp, "+#% to Fire Resistance", 23)
    )


@pytest.fixture(scope="module")
def sessions(tmp_path_factory: pytest.TempPathFactory) -> Iterator[WebSessionManager]:
    # 외부 아이템 이미지 목록 대신 빈 목록을 쓴다. 비교 결과에는 이미지가 필요 없다.
    art = ItemAssets(
        Path(tmp_path_factory.mktemp("art")), fetch_bytes=lambda _url, _limit: b"{}"
    )
    manager = WebSessionManager(item_assets=art)
    try:
        yield manager
    finally:
        manager.close()


def _session(sessions: WebSessionManager) -> WebSession:
    return sessions.create_new(
        game="poe2", class_name="Warrior", ascendancy="None", level=60
    )


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_the_registry_keeps_japanese_copies_blocked(
    bundle: I18nBundle, jp: dict[str, Any], game: GameId
) -> None:
    result = ItemClipboardNormalizer(bundle).normalize(game, _ring(jp))
    assert result["detectedLang"] == "ja"
    assert result["status"] == "blocked"
    assert result["blockCategory"] == "unsupported_language"
    assert result["normalizedRaw"] is None


def test_japanese_poe1_copies_stay_blocked_when_the_language_is_allowed(
    normalizer: ItemClipboardNormalizer, jp: dict[str, Any]
) -> None:
    result = normalizer.normalize("poe1", _ring(jp))
    assert result["status"] == "blocked"
    assert result["blockCategory"] == "unsupported_language"


def test_a_final_japanese_price_note_is_left_out(
    normalizer: ItemClipboardNormalizer, jp: dict[str, Any]
) -> None:
    raw = _ring(jp) + "\n--------\nメモ: ~price 3 chaos"
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    assert result["normalizedRaw"] == _RING_ENGLISH
    assert [line["original"] for line in result["lines"]] == raw.splitlines()


@_REQUIRES_POE2
def test_japanese_ring_compares_and_equips_like_its_english_copy(
    normalizer: ItemClipboardNormalizer,
    sessions: WebSessionManager,
    jp: dict[str, Any],
) -> None:
    result = normalizer.normalize("poe2", _ring(jp))
    assert result["detectedLang"] == "ja" and result["status"] == "ok"
    assert result["normalizedRaw"] == _RING_ENGLISH
    session = _session(sessions)
    ja = sessions.compare_item_slots(session, result["normalizedRaw"])
    en = sessions.compare_item_slots(session, _RING_ENGLISH)
    assert [row["slot"] for row in ja["results"]] == ["Ring 1", "Ring 2"]
    assert all(row["ok"] for row in ja["results"])
    assert [row["delta"] for row in ja["results"]] == [
        row["delta"] for row in en["results"]
    ]
    delta = ja["results"][0]["delta"]
    assert delta["fireRes"] == 29 and delta["coldRes"] == 23 and delta["life"] > 0
    assert ja.get("unsupportedLines", []) == []
    with sessions.use_engine(session) as engine:
        item = engine.equip("Ring 1", raw=result["normalizedRaw"])["item"]
    assert item["baseName"] == "Ruby Ring"
    assert not item["unsupportedLines"]


@_REQUIRES_POE2
@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_japanese_rune_lines_match_what_the_engine_rebuilds(
    normalizer: ItemClipboardNormalizer,
    sessions: WebSessionManager,
    jp: dict[str, Any],
) -> None:
    rune = _stat(jp, "+#% to Fire Resistance", 14) + " (rune)"
    # 결속 효과는 콜론이 있든 없든 룬 표식과 함께 온다.
    bonded = (
        f"{rune}\n絆 {_stat(jp, '+# to maximum Life', 20)} (rune)"
        f"\n絆: {_stat(jp, '+# to maximum Mana', 20)} (rune)"
    )
    result = normalizer.normalize("poe2", _boots(jp, bonded))
    assert result["status"] == "ok"
    assert result["runeLines"] == [
        "+14% to Fire Resistance",
        "Bonded: +20 to maximum Life",
        "Bonded: +20 to maximum Mana",
    ]
    session = _session(sessions)
    report = sessions.compare_item_slots(
        session, result["normalizedRaw"], rune_lines=result["runeLines"]
    )
    (row,) = report["results"]
    assert row["ok"] and row["slot"] == "Boots"
    assert row["delta"]["fireRes"] == 37
    with sessions.use_engine(session) as engine:
        preview = engine.preview_item(result["normalizedRaw"], "Boots")["item"]
    assert preview["runes"] == ["Desert Rune"]
    assert not preview["unsupportedLines"]
    verify_clipboard_runes(result["runeLines"], preview)
    # 엔진은 맞지 않는 룬 값을 조용히 버린다. 복사한 룬 효과와 대조해 막는다.
    wrong = normalizer.normalize(
        "poe2", _boots(jp, _stat(jp, "+#% to Fire Resistance", 21) + " (rune)")
    )
    with sessions.use_engine(session) as engine:
        item = engine.preview_item(wrong["normalizedRaw"], "Boots")["item"]
    with pytest.raises(WebInputError):
        verify_clipboard_runes(wrong["runeLines"], item)


@_REQUIRES_POE2
def test_shared_base_names_are_settled_by_level_or_blocked(
    normalizer: ItemClipboardNormalizer,
    sessions: WebSessionManager,
    jp: dict[str, Any],
) -> None:
    # 禁欲の衣는 Ascetic Garb(45)와 Austere Garb(80)이 함께 쓰는 이름이다.
    name = jp["bases"]["Austere Garb", 80]
    assert name == jp["bases"]["Ascetic Garb", 45]
    head = (
        f"アイテムクラス: {jp['classes']['Body Armours']}\nレアリティ: ノーマル\n"
        f"{name}\n--------\n"
    )
    settled = normalizer.normalize("poe2", head + "装備条件：レベル 50")
    assert settled["status"] == "ok"
    cruel = "Metadata/Items/Armours/BodyArmours/FourBodyDexInt1Cruel"
    assert f"Ascetic Garb\nBase Type Id: {cruel}" in settled["normalizedRaw"]
    with sessions.use_engine(_session(sessions)) as engine:
        item = engine.preview_item(settled["normalizedRaw"], "Body Armour")["item"]
    assert item["baseName"] == "Ascetic Garb"
    # 45레벨판의 실제 속성 요구치와 방어(엔진 실측: 민첩·지능 41, 회피 176, ES 57).
    # 요구 레벨은 복사본의 "Requires: Level" 줄을 따르므로 베이스 판별에 쓰지 않는다.
    assert item["requirements"]["dex"] == 41 and item["requirements"]["int"] == 41
    assert item["properties"] == {"evasion": 176, "energyShield": 57}
    # 요구 레벨을 낮추는 옵션이 있으면 보고된 레벨로 베이스를 가르지 않는다.
    reduced = _stat(jp, "+# reduced Level Requirement", 10)
    for tail in (
        "装備条件：レベル 50\n--------\n" + reduced,
        "装備条件：レベル 50 (augmented)",
    ):
        blocked = normalizer.normalize("poe2", head + tail)
        assert blocked["status"] == "blocked"
        assert blocked["blockCategory"] == "unrecognized_base"
        assert blocked["lines"][2]["status"] == "ambiguous"


def test_bonded_and_magic_copies_are_blocked(
    normalizer: ItemClipboardNormalizer, jp: dict[str, Any]
) -> None:
    bonded = "絆 " + _stat(jp, "+# to maximum Life", 20)
    for rune, category in (
        (bonded, "rune_conflict"),
        (bonded + " (crafted)", "rune_conflict"),
    ):
        result = normalizer.normalize("poe2", _boots(jp, rune))
        assert result["status"] == "blocked"
        assert result["blockCategory"] == category
    magic = _ring(jp).replace("レアリティ: レア\n破滅の輪\n", "レアリティ: マジック\n")
    result = normalizer.normalize("poe2", magic)
    assert result["status"] == "blocked"
    assert result["blockCategory"] == "unrecognized_base"
    assert result["copyMode"] == "basic"
    # 막힌 고급 복사는 일본어 머리글로 고급 복사임을 알린다.
    advanced = (
        _ring(jp)
        .replace(
            "--------\nアイテムレベル: 83\n--------\n",
            "--------\nアイテムレベル: 83\n--------\n{ 暗黙モッド }\n",
        )
        .replace(" (implicit)", "")
        + "\n謎の効果 +9"
    )
    result = normalizer.normalize("poe2", advanced)
    assert result["status"] == "blocked"
    assert result["blockCategory"] == "unrecognized_mod"
    assert result["copyMode"] == "advanced"


@_REQUIRES_POE2
def test_the_japanese_name_picks_the_exact_pob_base(
    normalizer: ItemClipboardNormalizer,
    sessions: WebSessionManager,
    jp: dict[str, Any],
) -> None:
    """禁欲者の服는 51레벨 Ascetic Garb다. 이름만 넘기면 PoB가 45레벨판을 고른다."""
    raw = (
        f"アイテムクラス: {jp['classes']['Body Armours']}\nレアリティ: レア\n破滅の衣\n"
        f"{jp['bases']['Ascetic Garb', 51]}\n--------\n回避力: 197\nエナジーシールド: 63\n"
        "--------\n装備条件：レベル 65\n--------\nアイテムレベル: 83\n--------\n"
        + _stat(jp, "+# to maximum Life", 37)
    )
    result = normalizer.normalize("poe2", raw)
    assert result["status"] == "ok"
    english = result["normalizedRaw"]
    exact = "Base Type Id: Metadata/Items/Armours/BodyArmours/FourBodyDexInt8"
    assert exact in english.splitlines()
    with sessions.use_engine(_session(sessions)) as engine:
        ja = engine.preview_item(english, "Body Armour")["item"]
        named = engine.preview_item(english.replace(exact + "\n", ""), "Body Armour")
    assert not ja["unsupportedLines"]
    # 51레벨판(FourBodyDexInt8): 민첩·지능 45, 복사본의 회피 197·ES 63 그대로.
    assert ja["requirements"]["dex"] == 45 and ja["requirements"]["int"] == 45
    assert ja["properties"] == {"evasion": 197, "energyShield": 63}
    # 이름만 넘기면 PoB가 45레벨판을 실어 요구치와 방어가 달라진다(Codex 재현 값).
    assert named["item"]["requirements"]["dex"] == 41
    assert named["item"]["properties"] == {"evasion": 176, "energyShield": 57}


@_REQUIRES_POE2
def test_negative_values_keep_their_sign(
    normalizer: ItemClipboardNormalizer,
    sessions: WebSessionManager,
    jp: dict[str, Any],
) -> None:
    ring = _ring(jp)
    for line, english in (
        ("静止中の混沌耐性 -5%", "-5% to Chaos Resistance while stationary"),
        ("静止中の混沌耐性 +5%", "+5% to Chaos Resistance while stationary"),
    ):
        result = normalizer.normalize("poe2", ring + "\n" + line)
        assert result["status"] == "ok"
        assert result["normalizedRaw"].splitlines()[-1] == english
        with sessions.use_engine(_session(sessions)) as engine:
            item = engine.preview_item(result["normalizedRaw"], "Ring 1")["item"]
        assert not item["unsupportedLines"]
        assert english in item["explicits"]


@_REQUIRES_POE2
@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_a_unique_must_sit_on_its_own_base(
    normalizer: ItemClipboardNormalizer,
    sessions: WebSessionManager,
    jp: dict[str, Any],
    bundle: I18nBundle,
) -> None:
    names = {
        r["en"]: r["ja"] for r in bundle.clipboard_dictionary("poe2", "ja")["uniques"]
    }

    def unique(name: str, item_class: str, base: tuple[str, int]) -> str:
        return (
            f"アイテムクラス: {jp['classes'][item_class]}\nレアリティ: ユニーク\n"
            f"{names[name]}\n{jp['bases'][base]}\n--------\nアイテムレベル: 80"
        )

    good = normalizer.normalize(
        "poe2", unique("Stone of Lazhwar", "Amulets", ("Lapis Amulet", 8))
    )
    assert good["status"] == "ok"
    with sessions.use_engine(_session(sessions)) as engine:
        item = engine.preview_item(good["normalizedRaw"], "Amulet")["item"]
    assert item["title"] == "Stone of Lazhwar" and item["baseName"] == "Lapis Amulet"
    for name, item_class, base in (
        ("Stone of Lazhwar", "Amulets", ("Azure Amulet", 0)),
        ("The Everlasting Gaze", "Rings", ("Ruby Ring", 8)),
    ):
        wrong = normalizer.normalize("poe2", unique(name, item_class, base))
        assert wrong["status"] == "blocked"
        assert wrong["blockCategory"] == "unrecognized_base"
    # 변형마다 베이스가 다른 고유는 변형의 베이스도 받는다(DB 실측: 두 베이스).
    for base in (("Furtive Wraps", 54), ("Spiral Wraps", 33)):
        variant = normalizer.normalize(
            "poe2", unique("Hand of Wisdom and Action", "Gloves", base)
        )
        assert variant["status"] == "ok", base
    # 베이스 변형은 PoB ID로 가른다(DB 원문: 1=FourBootsDex4, 2=FourBootsDex4Verisium,
    # 3=FourBootsDex4CruelVerisium). 같은 이름의 54레벨 Studded Boots는 Thunderstep이 아니다.
    boots = "Metadata/Items/Armours/Boots/FourBootsDex4"
    for base, base_id, evasion in (
        (("Studded Boots", 28), boots, 102),
        (("Runeforged Studded Boots", 28), boots + "Verisium", 102),
        (("Runeforged Studded Boots", 54), boots + "CruelVerisium", 179),
    ):
        allowed = normalizer.normalize("poe2", unique("Thunderstep", "Boots", base))
        assert allowed["status"] == "ok", base
        assert f"{base[0]}\nBase Type Id: {base_id}\n" in allowed["normalizedRaw"]
        with sessions.use_engine(_session(sessions)) as engine:
            boot = engine.preview_item(allowed["normalizedRaw"], "Boots")["item"]
        assert boot["baseName"] == base[0] and not boot["unsupportedLines"]
        assert boot["properties"]["evasion"] == evasion
        assert boot["requirements"]["level"] == base[1]
    cruel = normalizer.normalize(
        "poe2", unique("Thunderstep", "Boots", ("Studded Boots", 54))
    )
    assert cruel["status"] == "blocked"
    assert cruel["blockCategory"] == "unrecognized_base"


@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_a_db_from_another_pob_version_is_refused(jp: dict[str, Any]) -> None:
    """베이스 ID·요구 레벨을 만든 PoB와 다른 버전의 아이템 DB로는 고유 조합을 믿지 않는다."""

    class OlderDictionary(I18nBundle):
        def clipboard_dictionary(self, game: GameId, lang: CDNLocale) -> dict[str, Any]:
            payload = dict(super().clipboard_dictionary(game, lang))
            payload["pobVersion"] = "0.0.0"
            return payload

    normalizer = ItemClipboardNormalizer(
        OlderDictionary(DEFAULT_BUNDLE_DIR), clipboard_languages=_allow_japanese
    )
    with pytest.raises(DbUnavailableError):
        normalizer.normalize("poe2", _ring(jp))


@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_a_unique_base_id_must_name_the_same_base(jp: dict[str, Any]) -> None:
    """고유 원문의 베이스 ID가 사전에서 다른 베이스를 가리키면 둘 중 하나가 틀렸다."""

    class RenamedBase(I18nBundle):
        def clipboard_dictionary(self, game: GameId, lang: CDNLocale) -> dict[str, Any]:
            payload = dict(super().clipboard_dictionary(game, lang))
            payload["baseCandidates"] = [
                {**row, "en": "Cavalry Boots"}
                if row["id"].endswith("/FourBootsDex4Verisium")
                else row
                for row in payload["baseCandidates"]
            ]
            return payload

    normalizer = ItemClipboardNormalizer(
        RenamedBase(DEFAULT_BUNDLE_DIR), clipboard_languages=_allow_japanese
    )
    with pytest.raises(DbUnavailableError):
        normalizer.normalize("poe2", _ring(jp))


def test_korean_property_spellings_are_not_japanese(
    normalizer: ItemClipboardNormalizer, jp: dict[str, Any]
) -> None:
    head = (
        f"アイテムクラス: {jp['classes']['Wands']}\nレアリティ: ノーマル\n"
        f"{jp['bases']['Withered Wand', 0]}\n--------\n"
    )
    assert (
        normalizer.normalize("poe2", head + "元素ダメージ: 3-8 (fire)")["status"]
        == "ok"
    )
    for value in ("3-8 (화염)", "3-8 (강화됨)"):
        result = normalizer.normalize("poe2", head + "元素ダメージ: " + value)
        assert result["status"] == "blocked"
        assert result["blockCategory"] == "unrecognized_property"
