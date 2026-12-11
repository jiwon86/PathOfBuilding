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


@pytest.mark.skipif(not _poe2_available(), reason="PoE2 체크아웃이 없습니다")
def test_poe2_tree_layout_exposes_switchable_options():
    """PoE2 직업·전직별 분기 시작/어센던시 노드(isSwitchable)가 정적·동적 레이아웃에 모두 정확히 노출된다."""
    with Engine(game="poe2") as engine:
        engine.new_build("Switchable Check")
        static_layout = engine.call("tree.layout", includeDynamic=False)
        by_id = {n["id"]: n for n in static_layout["nodes"]}

        # 쉐도우 시작 구역: 36479(Essence of the Storm -> Weak Points), 32683(Essence of the Mountain -> Paralysed in Fear)
        storm = by_id[36479]
        sw_storm = storm.get("switchableOptions") or {}
        assert sw_storm["Monk"]["name"] == "Essence of the Storm"
        assert sw_storm["Shadow"]["name"] == "Weak Points"
        assert sw_storm["Shadow"]["id"] == 13829
        assert sw_storm["Shadow"]["icon"]
        assert sw_storm["Shadow"]["stats"]

        mountain = by_id[32683]
        assert mountain["switchableOptions"]["Shadow"]["name"] == "Paralysed in Fear"

        # 듀얼리스트 시작 구역: 11037(Volatile Catalyst -> Combatant)
        assert by_id[11037]["switchableOptions"]["Duelist"]["name"] == "Combatant"

        # 어비설 리치 대체 전직: 2516(Price of Power -> Steward of Kulemak)
        lich_node = by_id[2516]
        assert lich_node["ascendancy"] == "Lich"
        assert (
            lich_node["switchableOptions"]["Abyssal Lich"]["name"]
            == "Steward of Kulemak"
        )

        # 동적 레이아웃에서도 쉐도우 변환 및 어비설 리치 기본 전직 그래프 연결이 유지된다.
        engine.set_class("Shadow", "None")
        shadow_dyn = {
            n["id"]: n for n in engine.call("tree.layout", includeDynamic=True)["nodes"]
        }
        assert shadow_dyn[36479]["name"] == "Weak Points"
        assert shadow_dyn[36479]["variantId"] == 13829
        assert "switchableOptions" not in shadow_dyn[36479]

        engine.set_class("Witch", "Abyssal Lich")
        al_dyn = {
            n["id"]: n for n in engine.call("tree.layout", includeDynamic=True)["nodes"]
        }
        assert al_dyn[2516]["name"] == "Steward of Kulemak"
        assert al_dyn[2516]["ascendancy"] == "Lich"
        assert al_dyn[2516]["variantId"] == 11705


@pytest.mark.skipif(not _poe2_available(), reason="PoE2 체크아웃이 없습니다")
def test_poe2_tree_layout_exposes_special_hidden_passive_metadata():
    """PoE2 비오라클 조건부 히든·무료 할당·불길한 소켓·히든 성유 메타데이터 및 실제 동작을 검증한다."""
    with Engine(game="poe2") as engine:
        engine.new_build("Special Hidden Check")
        static_layout = engine.call("tree.layout", includeDynamic=False)
        by_id = {n["id"]: n for n in static_layout["nodes"]}

        # 1) 비오라클 조건부 히든 노드 (unlockConstraintNodes 노출, 오라클 전용 어센던시 필드는 미포함)
        hollowkeeper = by_id[42078]
        assert hollowkeeper["name"] == "The Hollowkeeper"
        assert hollowkeeper["unlockConstraintNodes"] == [59657, 49356]
        assert "unlockConstraintAscendancy" not in hollowkeeper

        renegade = by_id[51850]
        assert renegade["name"] == "Path of the Renegade"
        assert renegade["unlockConstraintNodes"] == [50239, 9535, 61309]

        assert by_id[10451]["unlockConstraintNodes"] == [20677]
        assert by_id[49819]["unlockConstraintNodes"] == [10451]

        sacred_unity = by_id[28254]
        assert sacred_unity["name"] == "Sacred Unity"
        assert sacred_unity["unlockConstraintNodes"] == [41401, 62743, 46070]
        assert sacred_unity.get("isFreeAllocate") is True

        # 2) 무료 할당(isFreeAllocate): 특수 3종만 True, 일반 노드는 키 미포함
        for free_id in (8415, 9988, 28254):
            assert by_id[free_id].get("isFreeAllocate") is True
        assert "isFreeAllocate" not in by_id[59657]

        # 3) 불길한 주얼 소켓(sinister): Voices/Zarokh's Gift 소켓만 True, 일반 연결 주얼 소켓은 미포함
        for sin_id in (3367, 11184, 23960, 26178, 39087, 62152):
            assert by_id[sin_id].get("sinister") is True
        normal_socket = next(
            n
            for n in static_layout["nodes"]
            if n["type"] == "Socket" and n.get("linked")
        )
        assert "sinister" not in normal_socket

        # 4) 히든 성유 전용(isAnointOnly): 비연결 레시피 노드만 True, 일반 트리 연결 노드는 미포함
        for anoint_id in (26214, 11184, 20686):
            assert by_id[anoint_id].get("isAnointOnly") is True
        assert "isAnointOnly" not in by_id[59657]

        # 5) 실제 동작: The Hollowkeeper 선행 할당 -> 해금 할당 -> 선행 해제 시 연쇄 회수
        engine.set_class("Shadow", "None")
        engine.call("tree.allocate", nodeId=59657)
        engine.call("tree.allocate", nodeId=49356)
        alloc_res = engine.call("tree.allocate", nodeId=42078)
        assert 42078 in alloc_res["allocated"]
        dealloc_res = engine.call("tree.deallocate", nodeId=49356)
        assert 42078 in dealloc_res["deallocated"]

        # 6) Spirit Walker에서 Sacred Unity(28254) 할당 시 전직 포인트 소모 없음(0pt)
        engine.new_build("Sacred Unity Free Check")
        engine.set_class("Huntress", "Spirit Walker")
        engine.call("tree.allocate", nodeId=41401)
        engine.call("tree.allocate", nodeId=62743)
        r_before = engine.call("tree.allocate", nodeId=46070)
        asc_before = r_before["points"]["ascendancyUsed"]
        r_su = engine.call("tree.allocate", nodeId=28254)
        assert 28254 in r_su["allocated"]
        assert r_su["points"]["ascendancyUsed"] == asc_before
