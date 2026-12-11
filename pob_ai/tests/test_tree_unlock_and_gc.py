"""PoE2 패시브 트리 unlockConstraint 노출 및 빌드 전환 GC 회귀 테스트."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root


def _poe2_available() -> bool:
    root = default_poe2_repo_root()
    return (root / "src" / "HeadlessWrapper.lua").is_file()


@pytest.mark.skipif(not _poe2_available(), reason="PoE2 체크아웃이 없습니다")
def test_poe2_tree_layout_exposes_oracle_unlock_constraints_and_gc_switches():
    """PoE2 1.0 레이아웃이 오라클 히든 노드 해금 제약을 노출하고 반복 빌드 전환이 정상 동작한다."""
    with Engine(game="poe2") as engine:
        engine.new_build("Duelist 1.0")
        engine.set_class("Duelist")
        layout = engine.call("tree.layout", includeDynamic=False)
        nodes = layout["nodes"]

        oracle_nodes = [
            n
            for n in nodes
            if n.get("unlockConstraintAscendancy") == "Oracle"
            and n.get("unlockConstraintNodes") == [5571]
        ]
        # PoE2 1.0 트리의 오라클(The Unseen Path, 5571) 전용 히든 노드가 충분히 노출되어야 한다.
        assert len(oracle_nodes) >= 180

        # 일반 노드는 unlockConstraint 필드를 불필요하게 포함하지 않는다.
        unconstrained = [n for n in nodes if "unlockConstraintNodes" not in n]
        assert len(unconstrained) > 1000
        assert all("unlockConstraintAscendancy" not in n for n in unconstrained)

        # 동일 워커에서 여러 번 빌드 전환(Warm Handoff 시뮬레이션) 시 GC 경로가 정상 동작하고 상태가 격리된다.
        xml_duelist = engine.save_xml()
        for cls in ("Shadow", "Ranger", "Witch", "Warrior"):
            engine.new_build(f"{cls} 1.0")
            engine.set_class(cls)
            assert engine.summary()["className"] == cls

        engine.load_xml(xml_duelist, "Restored Duelist")
        assert engine.summary()["className"] == "Duelist"
