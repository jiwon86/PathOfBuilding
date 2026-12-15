"""PoE 2 일본어 실물 인게임 표본 수집기(`collect_ja_ingame_samples.py`) 단위 테스트."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil

import pytest

from pob_ai.scripts.collect_ja_ingame_samples import (
    DEFAULT_FIXTURES_DIR,
    _cleanup_staging_if_complete,
    _save_staging,
    _sync_already_registered_staged,
    check_pair_compatibility,
    format_en_reference,
    has_remaining_note_line,
    inspect_clipboard_meta,
    load_static_ja_tables,
    redact_mid_item_notes,
    register_ingame_pair,
    resolve_static_base_type_id,
    strip_trailing_note,
    summarize_status,
)
from pob_ai.tests.locales.harness import load_samples
from pob_ai.web.i18n_bundle import I18nBundleError
from pob_ai.web.item_clipboard_normalizer import ItemClipboardNormalizer
from pob_ai.web.item_flavour import lookup_unique_flavour

_JA_RARE_RING = """アイテムクラス: 指輪
レアリティ: レア
破滅の印
ルビーの指輪
--------
装備条件：レベル 48
--------
アイテムレベル: 82
--------
火耐性 +29% (implicit)
--------
最大ライフ +37
冷気耐性 +23%
"""

_EN_RARE_RING = """Item Class: Rings
Rarity: Rare
Doom Signet
Ruby Ring
--------
Requires: Level 48
--------
Item Level: 82
--------
+29% to Fire Resistance (implicit)
--------
+37 to maximum Life
+23% to Cold Resistance
"""


def _copy_fixtures(tmp_path: Path) -> Path:
    dest = tmp_path / "ja" / "fixtures"
    shutil.copytree(DEFAULT_FIXTURES_DIR, dest)
    return dest


def test_load_static_ja_tables_reads_real_bundle_and_fails_loud(tmp_path: Path) -> None:
    tables = load_static_ja_tables()
    assert len(tables.item_classes) >= 90
    assert "Rings" in tables.item_classes["指輪"]
    assert "Amulets" not in tables.item_classes["指輪"]
    assert len(tables.pob_ids_by_en["Ascetic Garb"]) > 1
    assert len(tables.pob_ids_by_en["Runeforged Studded Boots"]) > 1

    # 번들이 없는 경로는 조용히 빈 맵을 반환하지 않고 예외를 올려야 한다(fail-loud).
    with pytest.raises((I18nBundleError, FileNotFoundError, KeyError)):
        load_static_ja_tables(tmp_path / "missing_bundle")


def test_strip_trailing_note_supports_fullwidth_colon_and_redacts_mid_notes() -> None:
    for note_line in (
        "メモ: ~price 10 exalt",
        "メモ：~price 10 exalt",
        "メモ ： ~b/o 1 divine",
    ):
        cleaned, stripped = strip_trailing_note(_JA_RARE_RING + f"--------\n{note_line}\n")
        assert stripped is True
        assert "メモ" not in cleaned
        assert "冷気耐性 +23%" in cleaned

    cleaned_en, stripped_en = strip_trailing_note(
        _EN_RARE_RING + "--------\nNote: ~b/o 1 divine\n"
    )
    assert stripped_en is True
    assert "Note:" not in cleaned_en

    # 중간에 끼인 메모는 말미 제거에서 건드리지 않고, 차단 표본 마스킹 함수만 개인 문구를 치환한다.
    mid_note = _JA_RARE_RING.replace(
        "アイテムレベル: 82", "メモ：내 계정 비밀 메모\n--------\nアイテムレベル: 82"
    )
    kept, stripped_mid = strip_trailing_note(mid_note)
    assert stripped_mid is False
    assert kept == mid_note

    redacted, changed = redact_mid_item_notes(mid_note)
    assert changed is True
    assert "비밀 메모" not in redacted
    assert "メモ: redacted" in redacted


def test_crlf_advanced_detection_and_real_bundle_pair_compatibility() -> None:
    tables = load_static_ja_tables()
    adv_ja = (DEFAULT_FIXTURES_DIR / "poe2-ring-advanced.txt").read_text(encoding="utf-8")
    adv_en = (DEFAULT_FIXTURES_DIR / "poe2-ring-advanced.en.txt").read_text(encoding="utf-8")
    # Windows CRLF에서도 advanced 복사 모드를 정확히 판별해야 한다.
    ja_meta = inspect_clipboard_meta(adv_ja.replace("\n", "\r\n"))
    en_meta = inspect_clipboard_meta(adv_en.replace("\n", "\r\n"))
    assert ja_meta is not None and en_meta is not None
    assert ja_meta.copy_mode == "advanced"
    assert en_meta.copy_mode == "advanced"
    assert check_pair_compatibility(ja_meta, en_meta, tables).ok is True

    # 실제 번들 itemClasses(96행 리스트)로 指輪 vs Amulets 오짝짓기를 차단해야 한다.
    ring_ja = inspect_clipboard_meta(_JA_RARE_RING)
    amulet_en = inspect_clipboard_meta(
        _EN_RARE_RING.replace("Item Class: Rings", "Item Class: Amulets").replace(
            "Ruby Ring", "Ruby Amulet"
        )
    )
    assert ring_ja is not None and amulet_en is not None
    res_cls = check_pair_compatibility(ring_ja, amulet_en, tables)
    assert res_cls.ok is False
    assert any("아이템 종류" in w for w in res_cls.warnings)

    # 같은 클래스·희귀도·iLvl이어도 본문 수치가 다르면(같은 탭의 다른 희귀 반지) 오짝짓기를 차단한다.
    other_ring_en = inspect_clipboard_meta(
        _EN_RARE_RING.replace("+37 to maximum Life", "+55 to maximum Life")
    )
    assert other_ring_en is not None
    res_num = check_pair_compatibility(ring_ja, other_ring_en, tables)
    assert res_num.ok is False
    assert any("본문 수치 묶음" in w for w in res_num.warnings)


def test_format_en_reference_handles_leading_cannot_use_flavour_and_forbids_normalizer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbid(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("format_en_reference must never call ItemClipboardNormalizer")

    monkeypatch.setattr(ItemClipboardNormalizer, "normalize", _forbid)

    # 1) Rarity 직후 착용 불가 경고 섹션([구분선, 경고, 구분선]) → 빈 줄 수 보존 + 희귀 이름 치환 + 말미 Note 제거
    leading_warn_en = (
        "Item Class: Rings\r\n"
        "Rarity: Rare\r\n"
        "--------\r\n"
        "You cannot use this item. Its stats will be ignored.\r\n"
        "--------\r\n"
        "Doom Band\r\n"
        "Ruby Ring\r\n"
        "--------\r\n"
        "+37 to maximum Life\r\n"
        "--------\r\n"
        "Note: ~price 5 chaos\r\n"
    )
    formatted, adj = format_en_reference(leading_warn_en)
    assert formatted.splitlines() == [
        "Item Class: Rings",
        "Rarity: Rare",
        "",
        "",
        "",
        "Rare Item",
        "Ruby Ring",
        "--------",
        "+37 to maximum Life",
    ]
    assert "Rarity 직후 착용 불가 경고 제거" in adj
    assert "희귀 이름 -> Rare Item" in adj
    assert "말미 Note 제거" in adj

    # 2) lookup_unique_flavour 튜플의 flavour[0] 줄 목록과 완전 일치하는 고유 서사 제거
    flavour = lookup_unique_flavour("poe2", {"rarity": "Unique", "title": "Ab Aeterno"})
    assert flavour is not None and len(flavour[0]) >= 1
    unique_en = (
        "Item Class: Boots\n"
        "Rarity: Unique\n"
        "Ab Aeterno\n"
        "Iron Greaves\n"
        "--------\n"
        "Item Level: 80\n"
        "--------\n"
        "20% increased Movement Speed\n"
        "--------\n"
        + "\n".join(flavour[0])
        + "\n"
    )
    formatted_u, adj_u = format_en_reference(unique_en)
    assert flavour[0][0] not in formatted_u
    assert "검증된 고유 서사 제거" in adj_u


def test_all_25_constructed_passing_fixtures_round_trip_as_real_en_client_copies(
    tmp_path: Path,
) -> None:
    """구성 통과 표본 25쌍의 영문 정답을 실제 영문 클라이언트 복사 형태(임의 희귀명·Base Type Id 없음·Note·CRLF)로
    되돌린 뒤 register_ingame_pair에 넣었을 때 동명 베이스·룬포지 고유 포함 25/25 전량 exact를 달성한다.
    """
    passing = [
        s
        for s in load_samples("fixtures", DEFAULT_FIXTURES_DIR.parent)
        if s.source == "constructed" and s.expect.status != "blocked"
    ]
    assert len(passing) >= 25

    fixtures_dir = _copy_fixtures(tmp_path)
    manifest_before = json.loads((fixtures_dir / "manifest.json").read_text(encoding="utf-8"))
    seen_unique_requires_db: list[tuple[str, bool]] = []

    for idx, sample in enumerate(passing):
        assert sample.english is not None
        # 실제 영문 클라이언트 복사로 복원: Base Type Id 줄 제거, 희귀 이름 복원, 말미 Note·CRLF 추가
        en_client_lines = [
            "Doom TestTitle" if line.strip() == "Rare Item" else line
            for line in sample.english.splitlines()
            if not re.match(r"^Base Type Id:\s*", line.strip())
        ]
        en_client_raw = "\r\n".join(en_client_lines) + "\r\n--------\r\nNote: ~price 1 chaos\r\n"
        ja_client_raw = sample.raw.replace("\n", "\r\n") + f"\r\n--------\r\nメモ：~price {idx + 1} chaos\r\n"

        reg = register_ingame_pair(
            ja_client_raw,
            en_client_raw,
            fixtures_dir=fixtures_dir,
        )
        assert reg.normalizer_verdict == "exact", (
            f"{sample.id} -> {reg.normalizer_verdict} ({reg.normalizer_detail})\n{reg.normalizer_diff}"
        )
        meta = inspect_clipboard_meta(sample.raw)
        assert meta is not None
        manifest_after = json.loads((fixtures_dir / "manifest.json").read_text(encoding="utf-8"))
        added = manifest_after["samples"][-1]
        seen_unique_requires_db.append((meta.rarity, bool(added.get("requiresDb", False))))

    # 고유 아이템만 requiresDb=True이고 일반/희귀/동명 베이스는 requiresDb가 생략된다.
    assert any(r == "Unique" and req for r, req in seen_unique_requires_db)
    assert all((not req) for r, req in seen_unique_requires_db if r != "Unique")
    manifest_final = json.loads((fixtures_dir / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest_final["samples"]) == len(manifest_before["samples"]) + len(passing)


def test_magic_rejection_reason_code_harness_judge_dedup_and_staging_cleanup(
    tmp_path: Path,
) -> None:
    fixtures_dir = _copy_fixtures(tmp_path)

    # 1) 매직은 통과 표본으로 등록 거부된다.
    ja_magic = (DEFAULT_FIXTURES_DIR / "poe2-ring-magic.txt").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="매직 아이템"):
        register_ingame_pair(ja_magic, _EN_RARE_RING, fixtures_dir=fixtures_dir)

    # 2) 차단 표본에 잘못된 reasonCode를 넣으면 harness.judge가 wrong_block으로 정확히 잡는다.
    reg_wrong = register_ingame_pair(
        ja_magic,
        None,
        fixtures_dir=fixtures_dir,
        expect_blocked="unrecognized_base",
        reason_code="bogus_reason_code",
    )
    assert reg_wrong.normalizer_verdict == "wrong_block"

    # 3) 중복 쌍(CRLF 차이 포함)은 거부된다.
    reg_ok = register_ingame_pair(_JA_RARE_RING, _EN_RARE_RING, fixtures_dir=fixtures_dir)
    assert reg_ok.normalizer_verdict == "exact"
    with pytest.raises(ValueError, match="이미 동일한 실물 표본"):
        register_ingame_pair(
            _JA_RARE_RING.replace("\n", "\r\n"),
            _EN_RARE_RING.replace("\n", "\r\n"),
            fixtures_dir=fixtures_dir,
        )

    # 4) 중간 메모 차단 표본 등록 시 개인 문구가 마스킹되어 저장된다.
    mid_note_ja = _JA_RARE_RING.replace(
        "アイテムレベル: 82", "メモ：민감한 개인 메모\n--------\nアイテムレベル: 82"
    )
    reg_mid = register_ingame_pair(
        mid_note_ja,
        None,
        fixtures_dir=fixtures_dir,
        expect_blocked="other",
    )
    saved_mid = reg_mid.ja_path.read_text(encoding="utf-8")
    assert "민감한 개인 메모" not in saved_mid
    assert "メモ: redacted" in saved_mid
    assert reg_mid.normalizer_verdict == "blocked_as_expected"

    # 5) 본문 중간 메모(JA/EN)는 일반 등록 시 거부되어 영구 파일에 저장되지 않는다.
    mid_ja = _JA_RARE_RING.replace("アイテムレベル: 82", "メモ： secret\n--------\nアイテムレベル: 82")
    mid_en = _EN_RARE_RING.replace("Item Level: 82", "Note: secret\n--------\nItem Level: 82")
    assert has_remaining_note_line(mid_ja) is True
    assert has_remaining_note_line(mid_en) is True
    with pytest.raises(ValueError, match="개인 메모"):
        register_ingame_pair(mid_ja, _EN_RARE_RING, fixtures_dir=fixtures_dir)
    with pytest.raises(ValueError, match="개인 Note"):
        register_ingame_pair(_JA_RARE_RING, mid_en, fixtures_dir=fixtures_dir)

    # 6) Rarity 직후 착용 불가 경고 2종([구분선, 경고, 구분선] 및 [경고, 구분선]) 모두 register -> harness.judge exact
    for idx, (ja_block, en_block) in enumerate(
        (
            (
                "--------\nこのアイテムを使用できません。アイテムの効果は無視されます\n--------\n",
                "--------\nYou cannot use this item. Its stats will be ignored.\n--------\n",
            ),
            (
                "このアイテムを使用できません。アイテムの効果は無視されます\n--------\n",
                "You cannot use this item. Its stats will be ignored.\n--------\n",
            ),
        ),
        start=1,
    ):
        ja_cannot = (
            "アイテムクラス: 指輪\nレアリティ: レア\n"
            + ja_block
            + f"破滅の印\nルビーの指輪\n--------\nアイテムレベル: {70 + idx}\n--------\n最大ライフ +37\n"
        )
        en_cannot = (
            "Item Class: Rings\nRarity: Rare\n"
            + en_block
            + f"Doom Signet\nRuby Ring\n--------\nItem Level: {70 + idx}\n--------\n+37 to maximum Life\n"
        )
        reg_warn = register_ingame_pair(ja_cannot, en_cannot, fixtures_dir=fixtures_dir)
        assert reg_warn.normalizer_verdict == "exact", reg_warn.normalizer_diff

    # 7) (augmented) 요구 레벨은 동명 베이스 Base Type Id 확정 근거에서 제외된다(Golden Bracers 사례).
    tables = load_static_ja_tables()
    ja_aug = (
        "アイテムクラス: 手袋\nレアリティ: レア\nテスト\n黄金のブレーサー\n--------\n"
        "装備条件：レベル 12 (augmented)\n--------\nアイテムレベル: 80\n--------\n最大ライフ +37\n"
    )
    en_aug = (
        "Item Class: Gloves\nRarity: Rare\nDoom Grip\nGolden Bracers\n--------\n"
        "Requires: Level 12 (augmented)\n--------\nItem Level: 80\n--------\n+37 to maximum Life\n"
    )
    ja_aug_meta = inspect_clipboard_meta(ja_aug)
    en_aug_meta = inspect_clipboard_meta(en_aug)
    assert ja_aug_meta is not None and en_aug_meta is not None
    assert ja_aug_meta.req_level is None and en_aug_meta.req_level is None
    assert (
        resolve_static_base_type_id(
            tables,
            en_base="Golden Bracers",
            ja_base="黄金のブレーサー",
            en_item_class="Gloves",
            req_level=ja_aug_meta.req_level,
        )
        is None
    )
    en_aug_ref, _ = format_en_reference(en_aug, ja_meta=ja_aug_meta, tables=tables)
    assert "Base Type Id:" not in en_aug_ref

    # 8) manifest 저장 직후 중단 재개 시 이미 등록된 항목은 paired로 동기화 후 스테이징을 정리한다.
    staging_dir = tmp_path / "staging"
    items = [{"index": 1, "raw": _JA_RARE_RING, "paired": False}]
    _save_staging(staging_dir, items)
    assert _sync_already_registered_staged(items, fixtures_dir) == 1
    assert items[0]["paired"] is True and items[0]["sampleId"] == reg_ok.sample_id
    assert _cleanup_staging_if_complete(staging_dir, items) is True
    assert not (staging_dir / "staged_ja.json").exists()


def test_summarize_status_schema_on_real_fixtures() -> None:
    st = summarize_status(DEFAULT_FIXTURES_DIR)
    assert st["targetPairs"] == 100
    assert st["ingameSupportedPairs"] >= 0
    assert st["remainingPairs"] == max(0, st["targetPairs"] - st["ingameSupportedPairs"])
    assert st["constructedCount"] >= 30
