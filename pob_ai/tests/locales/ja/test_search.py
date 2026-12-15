"""일본어 검색 정규화. 프론트엔드와 같은 벡터 파일을 검증한다."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pob_ai.web.locales.ja.search import normalize_search, to_hiragana
from pob_ai.web.locales.registry import get_language_pack

_VECTORS = json.loads(
    (Path(__file__).with_name("search_vectors.json")).read_text(encoding="utf-8")
)


@pytest.mark.parametrize("vector", _VECTORS, ids=[v["note"] for v in _VECTORS])
def test_shared_vectors(vector: dict[str, str]) -> None:
    assert normalize_search(vector["input"]) == vector["expected"]


def test_registry_serves_the_japanese_rule() -> None:
    assert (
        get_language_pack("ja").normalize_search("ウィル・オ・ウィスプ")
        == "うぃるおうぃすぷ"
    )
    # 다른 언어팩의 규칙은 그대로다.
    assert get_language_pack("ko").normalize_search("ウィル・オ") == "ウィル・オ"


def test_every_katakana_letter_has_one_hiragana_form() -> None:
    katakana = [chr(c) for c in range(ord("ァ"), ord("ヶ") + 1)]
    hiragana = to_hiragana("".join(katakana))
    assert hiragana == "".join(chr(c) for c in range(ord("ぁ"), ord("ゖ") + 1))
    assert to_hiragana(hiragana) == hiragana


def test_normalization_is_idempotent() -> None:
    for vector in _VECTORS:
        once = normalize_search(vector["input"])
        assert normalize_search(once) == once
