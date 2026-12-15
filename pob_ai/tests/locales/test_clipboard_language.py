"""클립보드 입력 언어 판별과 미지원 언어 차단 계약."""

from __future__ import annotations

from collections.abc import Iterator
import json
from pathlib import Path

import pytest

from pob_ai.engine import default_poe2_repo_root, default_repo_root
from pob_ai.games import GameId
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle
from pob_ai.web.item_clipboard_normalizer import (
    CLIPBOARD_GRAMMARS,
    ItemClipboardNormalizer,
    detect_clipboard_language,
)
from pob_ai.web.locales.registry import (
    REGISTERED_LOCALES,
    UNREGISTERED_CLIPBOARD_HEADERS,
    get_language_pack,
    is_capability_enabled,
    supported_locales,
)

# 공식 ClientStrings(ItemDisplayStringClass·Rarity) 라벨. PoE1·PoE2 공통이다.
_OFFICIAL_HEADERS = {
    "ja": "アイテムクラス: 指輪\nレアリティ: レア",
    "zh-tw": "物品種類: 戒指\n稀有度: 稀有",
    "ru": "Класс предмета: Кольца\nРедкость: Редкий",
}
# 등록되지 않은 라틴 문자 클라이언트의 공식 헤더. 판별만 하고 unknown으로 막는다.
# 값(Anneaux 등)은 자리표시다.
_UNREGISTERED_HEADERS = {
    "fr": "Classe d'objet : Anneaux\nRareté : Rare",
    "de": "Gegenstandsklasse: Ringe\nSeltenheit: Selten",
    "es": "Clase de objeto: Anillos\nRareza: Raro",
    "pt": "Classe do Item: Anéis\nRaridade: Raro",
}


@pytest.fixture(scope="module")
def normalizer() -> ItemClipboardNormalizer:
    return ItemClipboardNormalizer(I18nBundle(DEFAULT_BUNDLE_DIR))


@pytest.mark.parametrize(("lang", "header"), sorted(_OFFICIAL_HEADERS.items()))
def test_official_headers_name_their_language(lang: str, header: str) -> None:
    assert detect_clipboard_language(header) == lang
    # 전각 콜론과 프랑스식 콜론 앞 공백도 같은 라벨이다.
    assert detect_clipboard_language(header.replace(": ", "：")) == lang
    assert detect_clipboard_language(header.replace(": ", " : ")) == lang


def test_explicit_foreign_header_outranks_a_korean_note() -> None:
    for lang, header in _OFFICIAL_HEADERS.items():
        raw = f"{header}\n샘플\n--------\n메모: 한글 메모"
        assert detect_clipboard_language(raw) == lang


def test_a_foreign_header_after_an_english_one_still_counts() -> None:
    # 영문 클래스 라벨 뒤의 번체 희귀도 라벨: 한자만으로는 unknown이 되므로 헤더가 결정한다.
    assert detect_clipboard_language("Item Class: Rings\n稀有度：稀有") == "zh-tw"
    assert (
        detect_clipboard_language("Item Class: Rings\nRarity: Rare\n物品") == "unknown"
    )


def test_scripts_decide_headerless_copies() -> None:
    assert detect_clipboard_language("アイテムレベル: 83") == "ja"
    assert detect_clipboard_language("Уровень предмета: 83") == "ru"
    # 한자만으로는 일본어와 중국어를 가를 수 없다.
    assert detect_clipboard_language("物品等級: 83\n已汙染") == "unknown"
    assert detect_clipboard_language("ระดับไอเทม: 83") == "unknown"


def test_english_needs_no_other_language_evidence() -> None:
    assert detect_clipboard_language("Item Class: Rings\nRarity: Rare") == "en"
    assert detect_clipboard_language("Rarity: Unique\nMjölner\nGavel") == "en"
    assert detect_clipboard_language("+37 to maximum Life") == "en"
    # 영문 헤더 아래 다른 언어 본문은 영문이 아니다.
    assert detect_clipboard_language("Rarity: Rare\nサンプル\n+37 ライフ") == "ja"


def test_korean_detection_is_unchanged() -> None:
    assert detect_clipboard_language("아이템 종류: 반지\n아이템 희귀도: 희귀") == "ko"
    # 영문 헤더에 한국어 본문이면 기존처럼 한국어 문법이 해석한다.
    assert (
        detect_clipboard_language("Item Class: Rings\nRarity: Rare\n루비 반지") == "ko"
    )
    assert detect_clipboard_language("모든 주문 스킬 레벨 +3") == "ko"
    assert detect_clipboard_language(" \n ") == "unknown"


def test_every_registered_header_is_detected() -> None:
    """레지스트리에 언어팩이 더해지면 그 공식 헤더도 판별·차단 대상이 된다."""
    for code in REGISTERED_LOCALES:
        class_label, rarity_label = get_language_pack(code).CLIPBOARD_HEADERS
        detected = detect_clipboard_language(f"{class_label}: x\n{rarity_label}: y")
        assert detected == code, code


@pytest.mark.parametrize("raw", sorted(_UNREGISTERED_HEADERS.values()))
def test_unregistered_latin_clients_are_not_english(raw: str) -> None:
    assert detect_clipboard_language(raw) == "unknown"
    # 희귀도 줄만 있어도, 영문 줄 뒤에 있어도 같다.
    assert detect_clipboard_language(raw.split("\n")[1]) == "unknown"
    assert detect_clipboard_language("Item Class: Rings\n" + raw.split("\n")[1]) == (
        "unknown"
    )


def test_every_unregistered_header_is_detected() -> None:
    labels = [
        label for pair in UNREGISTERED_CLIPBOARD_HEADERS.values() for label in pair
    ]
    assert len(labels) == 2 * len(UNREGISTERED_CLIPBOARD_HEADERS) >= 8
    for label in labels:
        assert detect_clipboard_language(f"{label}: x") == "unknown", label


def test_clipboard_locales_all_have_a_grammar() -> None:
    assert set(supported_locales("clipboard")) <= CLIPBOARD_GRAMMARS.keys()
    assert {"en", "ko"} <= set(supported_locales("clipboard"))


@pytest.mark.parametrize("game", ["poe1", "poe2"])
@pytest.mark.parametrize(
    ("lang", "raw"),
    [
        *sorted(_OFFICIAL_HEADERS.items()),
        ("ja", "\r\nアイテムレベル: 83\r\n\r\n品質: +20%\r\n"),
        ("unknown", "物品等級: 83"),
        ("unknown", "ระดับไอเทม: 83"),
        *(("unknown", raw) for raw in sorted(_UNREGISTERED_HEADERS.values())),
    ],
)
def test_unsupported_languages_are_blocked_loudly(
    normalizer: ItemClipboardNormalizer, game: GameId, lang: str, raw: str
) -> None:
    assert not is_capability_enabled(lang, "clipboard")
    result = normalizer.normalize(game, raw)
    assert result["detectedLang"] == lang
    assert result["status"] == "blocked"
    assert result["normalizedRaw"] is None
    assert result["blockCategory"] == "unsupported_language"
    assert "reasonCode" not in result
    assert [line["original"] for line in result["lines"]] == raw.splitlines()
    assert result["unresolvedLines"] == [s for s in raw.splitlines() if s.strip()]
    assert all(
        line["status"] == "unknown" and line["normalized"] is None
        for line in result["lines"]
        if line["original"].strip()
    )


def test_unsupported_language_keeps_a_trailing_stash_price(
    normalizer: ItemClipboardNormalizer,
) -> None:
    raw = _OFFICIAL_HEADERS["ru"] + "\n--------\nNote: ~price 1 chaos"
    result = normalizer.normalize("poe2", raw)
    assert result["blockCategory"] == "unsupported_language"
    assert [line["original"] for line in result["lines"]] == raw.splitlines()


def _english_game_lines(root: Path) -> Iterator[str]:
    """PoB가 싣는 영문 고유·접사·베이스 원문 전체."""
    data = root / "src" / "Data"
    files = [
        *(data / "Uniques").rglob("*.lua"),
        *data.glob("Mod*.lua"),
        *(data / "Bases").glob("*.lua"),
    ]
    assert files, data
    for path in files:
        yield from path.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_english_game_text_is_never_taken_for_another_language(game: GameId) -> None:
    root = default_repo_root() if game == "poe1" else default_poe2_repo_root()
    if game == "poe2" and not (root / "src" / "HeadlessWrapper.lua").is_file():
        pytest.skip("requires the native PoE2 checkout")
    lines = [line for line in _english_game_lines(root) if line.strip()]
    assert len(lines) > 40_000
    flagged = [line for line in lines if detect_clipboard_language(line) != "en"]
    assert not flagged, flagged[:5]


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_english_dictionary_keys_are_english(game: GameId) -> None:
    body = json.loads(I18nBundle(DEFAULT_BUNDLE_DIR).body(game, "ko"))
    keys: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                keys.append(key)
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(body)
    english = [k for k in keys if k.strip() and detect_clipboard_language(k) != "ko"]
    assert len(english) > 50_000
    assert all(detect_clipboard_language(k) == "en" for k in english)
