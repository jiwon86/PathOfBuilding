"""언어별 클립보드 표본을 출시 품질 게이트로 채점한다."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import pytest

from pob_ai.web.db_store import DbStore
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle
from pob_ai.web.item_clipboard_normalizer import ItemClipboardNormalizer

from .harness import (
    SAMPLE_FOLDERS,
    Expectation,
    Sample,
    canonical_text,
    load_samples,
    score,
)


@pytest.fixture(scope="module")
def normalizer() -> ItemClipboardNormalizer:
    return ItemClipboardNormalizer(I18nBundle(DEFAULT_BUNDLE_DIR))


@pytest.mark.parametrize("folder", SAMPLE_FOLDERS)
def test_folder_passes_the_release_gate(
    normalizer: ItemClipboardNormalizer, folder: str
) -> None:
    samples = load_samples(folder)
    result = score(samples, normalizer.normalize, has_db=DbStore().has_game)
    assert not result.gate_failures(), result.summary()
    assert not result.silent
    unsupported = [s for s in samples if s.unsupported]
    assert result.unsupported_blocked == len(unsupported)


def test_phase0_fixtures_are_all_exact(normalizer: ItemClipboardNormalizer) -> None:
    """만든 표본은 게이트 기준(95%)이 아니라 전부 맞아야 한다."""
    samples = [s for f in SAMPLE_FOLDERS for s in load_samples(f)]
    result = score(samples, normalizer.normalize, has_db=DbStore().has_game)
    assert {o.verdict for o in result.scored} <= {"exact", "blocked_as_expected"}
    assert {s.folder for s in samples if s.unsupported} == {"ja", "zh_tw", "ru"}


def _sample(raw: str, expect: Expectation, english: str | None = None) -> Sample:
    return Sample("test", "s", "poe2", "constructed", raw, expect, english)


def test_scorer_counts_an_unsupported_language_that_passed(
    normalizer: ItemClipboardNormalizer,
) -> None:
    # 판별 전의 동작처럼 일본어를 영문으로 통과시키는 정규화기를 흉내 낸다.
    def passes_everything(game: str, raw: str) -> dict[str, object]:
        return {"detectedLang": "en", "status": "ok", "normalizedRaw": raw}

    ja = load_samples("ja")
    result = score(ja, passes_everything)
    assert len(result.silent) == len(ja)
    assert result.unsupported_blocked == 0
    assert result.gate_failures()
    assert not score(ja, normalizer.normalize).gate_failures()


def test_scorer_counts_wrong_english_as_silent(
    normalizer: ItemClipboardNormalizer,
) -> None:
    ring = next(s for s in load_samples("ko") if s.id == "poe2-rare-ring-normal")
    assert ring.english is not None
    wrong = replace(ring, english=ring.english.replace("+37", "+38"))
    result = score([wrong], normalizer.normalize)
    assert [o.verdict for o in result.outcomes] == ["silent_misjudgement"]
    assert result.exact_rate == 0


def test_scorer_separates_wrong_and_false_blocks(
    normalizer: ItemClipboardNormalizer,
) -> None:
    blocked_ko = _sample(
        "아이템 종류: 반지\n희귀도: 희귀\n미지의 반지",
        Expectation("ko", "ok"),
        "Item Class: Rings",
    )
    wrong_category = _sample(
        "Класс предмета: Кольца",
        Expectation("unknown", "blocked", "unsupported_language"),
    )
    result = score([blocked_ko, wrong_category], normalizer.normalize)
    assert [o.verdict for o in result.outcomes] == ["false_block", "wrong_block"]
    assert result.exact_rate == 0
    assert len(result.gate_failures()) == 2


def test_samples_without_the_db_are_skipped_not_scored(
    normalizer: ItemClipboardNormalizer,
) -> None:
    ring = next(s for s in load_samples("ko") if s.id == "poe2-rare-ring-normal")
    result = score(
        [replace(ring, requires_db=True)], normalizer.normalize, has_db=lambda g: False
    )
    assert [o.verdict for o in result.outcomes] == ["skipped"]
    assert result.exact_rate is None and not result.gate_failures()


def test_canonical_text_ignores_only_line_endings_and_padding() -> None:
    assert canonical_text("\r\nA \r\nB\r\n\r\n") == "A\nB"
    assert canonical_text("A\nB") != canonical_text("A\n\nB")


def test_manifest_errors_fail_loudly(tmp_path: Path) -> None:
    folder = tmp_path / "xx"
    folder.mkdir()
    (folder / "a.txt").write_text("x", encoding="utf-8")
    bad = {
        "folder": "xx",
        "samples": [
            {
                "id": "a",
                "game": "poe2",
                "source": "ingame",
                "clipboard": "a.txt",
                "expect": {"detectedLang": "en", "status": "ok"},
            }
        ],
    }
    (folder / "manifest.json").write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="english"):
        load_samples("xx", tmp_path)


def test_scorer_counts_a_reported_partial_as_degraded_not_silent() -> None:
    ring = next(s for s in load_samples("ko") if s.id == "poe2-rare-ring-normal")

    def partial(game: str, raw: str) -> dict[str, object]:
        return {
            "detectedLang": "ko",
            "status": "partial",
            "normalizedRaw": "Rarity: Rare",
            "unresolvedLines": [raw.splitlines()[0]],
        }

    result = score([ring], partial)
    assert [o.verdict for o in result.outcomes] == ["degraded"]
    assert not result.silent and result.exact_rate == 0
    assert result.gate_failures()


def test_folders_pass_the_gate_without_the_db_bundle(tmp_path: Path) -> None:
    """DB 번들이 없는 CI에서는 DB가 필요한 표본만 건너뛰고 나머지는 그대로 맞아야 한다."""
    empty = DbStore(tmp_path)
    no_db = ItemClipboardNormalizer(I18nBundle(DEFAULT_BUNDLE_DIR), empty)
    for folder in SAMPLE_FOLDERS:
        result = score(load_samples(folder), no_db.normalize, has_db=empty.has_game)
        assert not result.gate_failures(), (folder, result.summary())
        assert {o.verdict for o in result.scored} <= {"exact", "blocked_as_expected"}
    ko = score(load_samples("ko"), no_db.normalize, has_db=empty.has_game)
    assert ko.summary()["skipped"] == 5
