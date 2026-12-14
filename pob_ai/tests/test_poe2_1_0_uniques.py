"""PoE 2 1.0 보강 고유 단검 4종(`poe2_1_0_uniques.lua`) 통합 및 자동 퇴역 검증."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.web.item_assets import ItemAssets

_NEEDS_POE2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)

_EXPECTED_DAGGERS = [
    ("Winter's Bite", "Glass Shank", None),
    ("Seske's Spoon", "Crone Knife", None),
    ("Viper's Pledge", "Bloodletting Dagger", "Blood Sacrifice"),
    ("Belmund's Bane", "Winged Dagger", "Batwing Brume"),
]


@_NEEDS_POE2
def test_poe2_1_0_unique_daggers_load_equip_grant_skills_and_export() -> None:
    assets = ItemAssets()
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()

        dagger_uniques = engine.uniques(item_type="Dagger")
        by_pair = {(u["title"], u["baseName"]): u for u in dagger_uniques}

        for title, base_name, granted_skill in _EXPECTED_DAGGERS:
            assert (title, base_name) in by_pair, (
                f"누락된 고유 단검: {title} ({base_name})"
            )
            detail = engine.unique(title, base_name=base_name)
            assert detail["baseName"] == base_name
            assert detail["type"] == "Dagger"

            # 모든 1.0 고유 단검은 공식 아트워크 아이콘을 해소해야 한다.
            icon = assets.icon_url(
                "poe2",
                {
                    "rarity": "UNIQUE",
                    "title": title,
                    "name": title,
                    "baseName": base_name,
                    "type": "Dagger",
                },
            )
            assert icon and icon.endswith(".webp"), f"아이콘 누락: {title}"

            # 실제로 Weapon 1에 장착하고 부여 스킬과 고정 속성이 깨지지 않는지 확인한다.
            engine.equip("Weapon 1", unique=title, unique_base=base_name)
            state = engine.call("build.summary")
            assert state["className"] is not None
            if title == "Viper's Pledge":
                # 2줄 타락한 피 고정 속성이 명시 속성으로 갈라지지 않고 3줄 모두 고정에 유지되어야 한다.
                assert len(detail["implicits"]) == 3
                assert (
                    detail["implicits"][0]
                    == "Grants Skill: Level (1-20) Blood Sacrifice"
                )
                assert "Hit equal to (21-37)% of Damage dealt" in detail["implicits"][2]
            if granted_skill is not None:
                granted_meta = {
                    s if isinstance(s, str) else s.get("name")
                    for s in detail.get("grantedSkills", ())
                }
                assert granted_skill in granted_meta, (
                    f"{title} 상세 grantedSkills에 {granted_skill}이 없습니다: {detail.get('grantedSkills')}"
                )
                groups = engine.call("skills.get")["groups"]
                granted_names = {
                    gem.get("name") for group in groups for gem in group.get("gems", ())
                }
                assert granted_skill in granted_names, (
                    f"{title} 장착 시 부여 스킬 {granted_skill}이 스킬 목록에 생성되지 않았습니다"
                )

        # DB 추출 경로(db.export_items)에서도 4종 모두 중복 없이 1건씩 수출되어야 한다.
        exported = engine.call("db.export_items")
        exported_pairs = [
            (u["title"], u["baseName"])
            for u in exported["uniques"]
            if u.get("itemType") == "Dagger"
        ]
        for title, base_name, _ in _EXPECTED_DAGGERS:
            assert exported_pairs.count((title, base_name)) == 1
