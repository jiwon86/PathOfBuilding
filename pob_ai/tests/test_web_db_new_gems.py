"""PoE 2 1.0 신규 젬·전직 스킬 GGPK 오버레이(client_new_gems_*.json.gz) 병합 및 자동 은퇴 테스트."""

from __future__ import annotations

import gzip
import json
from base64 import b64decode
from pathlib import Path
from typing import Any
from zipfile import ZIP_STORED, ZipFile

from pob_ai.web.build_db_bundle import (
    _apply_client_new_gems_overlay,
    _summarize_icon_coverage,
)
from pob_ai.web.item_assets import ItemAssets

_WEBP = b64decode("UklGRh4AAABXRUJQVlA4TBEAAAAvAAAAAAdQmSIXqv+BiOh/AAA=")


def _make_gem_fixtures() -> tuple[
    dict[str, list[dict[str, Any]]],
    dict[str, dict[str, dict[str, Any]]],
    dict[str, dict[str, dict[str, Any]]],
    dict[str, Any],
]:
    existing_row = {
        "id": "arc",
        "name": "Arc",
        "nameKo": "연쇄 번개",
        "reqLevel": 1,
        "support": False,
        "color": "blue",
        "tags": ["Spell"],
    }
    index = {"items": [], "gems": [existing_row], "socketables": []}
    rows_by_id = {"items": {}, "gems": {"arc": existing_row}, "socketables": {}}
    details = {
        "items": {},
        "gems": {"arc": {"id": "arc", "name": "Arc"}},
        "socketables": {},
    }
    client_gem_diff = {
        "schemaVersion": 1,
        "game": "poe2",
        "counts": {"buff": 1, "nerf": 0, "adjusted": 0, "added": 0, "removed": 0},
        "entries": [],
    }
    return index, rows_by_id, details, client_gem_diff


def test_client_new_gems_overlay_merges_and_deduplicates_and_auto_retires(
    tmp_path: Path,
) -> None:
    """신규 1.0 젬을 병합·중복 방지하고 clientGemDiff.counts.added에 반영하며 0.25에서 자동 은퇴한다."""
    hist = tmp_path / "db_history"
    poe2 = hist / "poe2"
    poe2.mkdir(parents=True)
    payload = {
        "schemaVersion": 1,
        "game": "poe2",
        "targetGameVersion": "1.0.0",
        "capturedAt": 1_796_990_000,
        "overlayPolicy": {
            "basePobVersion": "0.24.0",
            "targetGameVersion": "1.0.0",
            "retiresAtPobVersion": "0.25.0",
        },
        "gems": [
            # 이미 PoB에 있는 Arc는 덮어쓰지 않고 건너뛴다.
            {
                "id": "arc",
                "name": "Arc",
                "support": False,
                "color": "blue",
                "tags": ["Spell"],
                "defaultLevel": 20,
                "availableLevels": [1, 20],
                "tooltip": {"name": "Arc", "level": 20},
            },
            {
                "id": "assassins-mark",
                "name": "Assassin's Mark",
                "nameKo": "암살자의 징표",
                "support": False,
                "color": "green",
                "tags": ["Mark", "Spell", "Critical"],
                "tagString": "Mark, Spell, Critical",
                "reqLevel": 1,
                "fromTree": True,
                "defaultLevel": 20,
                "availableLevels": [1, 20],
                "tooltip": {
                    "name": "Assassin's Mark",
                    "gemType": "Active Skill Gem",
                    "support": False,
                    "color": "green",
                    "level": 20,
                    "description": "Marks a target, granting Critical Hit Chance against them.",
                    "properties": {},
                    "requirements": {},
                    "statSets": [],
                },
                "levelTable": [
                    {"level": 1, "primaryStats": []},
                    {"level": 20, "primaryStats": []},
                ],
                "levelTooltips": {
                    "1": {"name": "Assassin's Mark", "level": 1},
                    "20": {"name": "Assassin's Mark", "level": 20},
                },
            },
        ],
    }
    (poe2 / "client_new_gems_1_0.json.gz").write_bytes(
        gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    )

    bundled = tmp_path / "bundled"
    bundled.mkdir()
    skill_rel = "Art/Textures/Interface/2D/2DArt/SkillIcons/AssassinsMark.webp"
    with ZipFile(bundled / "poe2_client_icons_1_0.zip", "w", ZIP_STORED) as zf:
        zf.writestr(
            "manifest.json",
            json.dumps(
                {
                    "schemaVersion": 1,
                    "game": "poe2",
                    "skills": {"assassin's mark": skill_rel},
                }
            ).encode("utf-8"),
        )
        zf.writestr(skill_rel, _WEBP)
    assets = ItemAssets(
        tmp_path / "cache",
        fetch_bytes=lambda _u, _l: b"{}",
        bundled_dir=bundled,
    )

    index, rows_by_id, details, gem_diff = _make_gem_fixtures()
    added, retired = _apply_client_new_gems_overlay(
        hist,
        "poe2",
        index,
        rows_by_id,
        details,
        gem_diff,
        current_pob_version="0.24.0",
        item_assets=assets,
    )
    assert added == 1
    assert retired == []
    assert "assassins-mark" in rows_by_id["gems"]
    row = rows_by_id["gems"]["assassins-mark"]
    expected_icon = f"/api/item-assets/poe2/image/{skill_rel}"
    assert row["nameKo"] == "암살자의 징표"
    assert row["fromTree"] is True
    assert row["clientOnly"] is True
    assert row["iconUrl"] == expected_icon
    assert row["latestChange"] == "added"
    assert details["gems"]["assassins-mark"]["iconUrl"] == expected_icon
    assert details["gems"]["assassins-mark"]["clientOnly"] is True
    assert details["gems"]["assassins-mark"]["datamined"]["isNewInClient"] is True
    assert gem_diff["counts"]["added"] == 1
    assert gem_diff["entries"][0]["id"] == "assassins-mark"
    assert gem_diff["entries"][0]["iconUrl"] == expected_icon
    assert gem_diff["entries"][0]["direction"] == "added"

    # PoB 0.25.0 도달 시 자동 비활성화
    index2, rows2, details2, diff2 = _make_gem_fixtures()
    added_025, retired_025 = _apply_client_new_gems_overlay(
        hist,
        "poe2",
        index2,
        rows2,
        details2,
        diff2,
        current_pob_version="0.25.0",
    )
    assert added_025 == 0
    assert len(retired_025) == 1
    assert retired_025[0]["file"] == "client_new_gems_1_0.json.gz"
    assert retired_025[0]["kind"] == "client_new_gems"
    assert "assassins-mark" not in rows2["gems"]


def test_summarize_icon_coverage_flags_missing_and_blank_placeholders() -> None:
    """아이콘 누락과 BlankGem 플레이스홀더를 카테고리와 패치 이력까지 정확히 집계한다."""
    cov = _summarize_icon_coverage(
        {
            "items": [
                {
                    "id": "ok-item",
                    "iconUrl": "/api/item-assets/poe2/image/Art/2DItems/A.webp",
                },
                {"id": "missing-item", "iconUrl": None},
            ],
            "gems": [
                {
                    "id": "blank-gem",
                    "iconUrl": "/api/item-assets/poe2/image/Art/2DItems/Gems/New/BlankGem.webp",
                },
            ],
            "socketables": [],
        },
        {
            "entries": [
                {"category": "passives", "id": "p1", "iconUrl": None},
                {"category": "items", "id": "removed-item", "iconUrl": None},
            ]
        },
        None,
    )
    assert cov["totalMissing"] == 2
    assert cov["totalBlank"] == 1
    assert cov["items"]["missingIds"] == ["missing-item"]
    assert cov["gems"]["blankIds"] == ["blank-gem"]
    assert cov["latestDiff"]["missingIds"] == ["removed-item"]
