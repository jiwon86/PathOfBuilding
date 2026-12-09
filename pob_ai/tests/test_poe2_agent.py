"""PoE2 멀티게임 MCP 툴박스 통합 테스트."""

from __future__ import annotations

from pathlib import Path

import pytest

from pob_ai.agent.instructions import INSTRUCTIONS
from pob_ai.agent.toolbox import ToolError
from pob_ai.agent.tools import create_toolbox
from pob_ai.engine import default_poe2_repo_root

POB2_ROOT = default_poe2_repo_root()
HAS_POB2 = (POB2_ROOT / "src" / "HeadlessWrapper.lua").is_file()


def test_instructions_length_stays_under_limit() -> None:
    """MCP 서버 INSTRUCTIONS는 Claude Code 4,096자 상한 이내를 유지한다."""
    assert len(INSTRUCTIONS) <= 4096
    assert "poe2" in INSTRUCTIONS.lower()


@pytest.mark.skipif(not HAS_POB2, reason="PathOfBuilding-PoE2 체크아웃이 없습니다")
def test_poe2_mcp_toolbox_flow(tmp_path: Path) -> None:
    """단일 MCP 툴박스로 PoE2 조회·빌드 생성·룬 장착·리포트·검증·내보내기/재수입을 수행한다."""
    with create_toolbox(out_dir=tmp_path) as toolbox:
        # 1. PoE2 직업·젬 조회
        classes = toolbox.call("list_classes", {"game": "poe2"})
        assert classes["game"] == "poe2"
        class_names = {c["name"] for c in classes["classes"]}
        assert "Sorceress" in class_names and "Monk" in class_names

        gems = toolbox.call(
            "find_gems", {"game": "poe2", "query": "Spark", "kind": "skill"}
        )
        assert any(g["name"] == "Spark" for g in gems["gems"])

        # 2. PoE2 빌드 생성
        started = toolbox.call(
            "start_build",
            {
                "build": "storm",
                "game": "poe2",
                "class_name": "Sorceress",
                "ascendancy": "Stormweaver",
                "level": 90,
                "main_skill": {"gems": ["Spark", "Considered Casting"]},
            },
        )
        assert started["game"] == "poe2"
        assert started["stats"]["CombinedDPS"] > 0
        assert "Spirit" in started["stats"]

        # 3. PoE2 유니크 장착 + 룬 장착 + 슬롯 조회 + 리포트 + 검증
        uniques = toolbox.call(
            "find_uniques", {"game": "poe2", "item_type": "Body Armour", "limit": 5}
        )
        ba_title = uniques["uniques"][0]["title"]
        equipped = toolbox.call(
            "equip_item",
            {"build": "storm", "slot": "Body Armour", "unique": ba_title},
        )
        assert equipped["slot"] == "Body Armour"

        slots = toolbox.call("list_slots", {"build": "storm"})
        slot_names = {entry["slot"] for entry in slots["equipment"]}
        assert "Flask 1" in slot_names and "Flask 3" not in slot_names

        report = toolbox.call("build_report", {"build": "storm"})
        assert report["build"]["game"] == "poe2"

        judged = toolbox.call("validate_build", {"build": "storm"})
        assert "findings" in judged and "canBePlayedAsCalculated" in judged

        # 4. PoE1 전용 optimize_companion은 PoE2 빌드에서 명확히 거부되어야 함
        with pytest.raises(ToolError, match="Path of Exile 1"):
            toolbox.call("optimize_companion", {"build": "storm"})

        # 5. 내보내기 및 load_build(game="poe2") 재수입
        exported = toolbox.call("export_build", {"build": "storm"})
        code = Path(exported["codeFile"]).read_text(encoding="utf-8").strip()
        reloaded = toolbox.call(
            "load_build",
            {"build": "storm_copy", "game": "poe2", "code": code, "lock_core": False},
        )
        assert reloaded["game"] == "poe2"
        assert reloaded["stats"]["CombinedDPS"] > 0
