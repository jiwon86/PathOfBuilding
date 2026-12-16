"""Read-only desktop passive guides from live PoB specs and installed dictionaries."""

import json
import shutil
from contextlib import closing
from pathlib import Path

import pytest

from pob_ai.engine import default_poe2_repo_root
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle
from pob_ai.web.passive_guide import build_passive_guide
from pob_ai.web.session_history import HistoryConflict
from pob_ai.web.sessions import WebSessionManager

from .helpers import LARGE_CLUSTER, nearest, sockets

pytestmark = [pytest.mark.web, pytest.mark.engine]
requires_poe2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)


def test_start_only_guide_and_missing_optional_locale(tmp_path: Path) -> None:
    directory = shutil.copytree(
        DEFAULT_BUNDLE_DIR, tmp_path / "i18n", ignore=shutil.ignore_patterns("*-ja*")
    )
    with closing(WebSessionManager()) as sessions:
        session = sessions.create_new(
            game="poe1", class_name="Witch", ascendancy="None", level=1
        )
        guide = build_passive_guide(
            sessions, session, "ja", "opaque", bundle=I18nBundle(directory)
        )
        assert guide["className"] == "Witch" and guide["ascendancyName"] is None
        assert guide["totalAllocated"] == 0 and not guide["edges"]
        (start,) = guide["nodes"]
        assert start["isStart"] and start["order"] == 0
        assert start["name"] == start["nameEn"]
        assert guide["bounds"] == {
            "minX": start["x"],
            "maxX": start["x"],
            "minY": start["y"],
            "maxY": start["y"],
        }
        with pytest.raises(HistoryConflict) as stale:
            build_passive_guide(
                sessions,
                session,
                "en",
                "opaque",
                expected_revision=guide["revision"] + 1,
            )
        assert stale.value.code == "stale_revision"


def test_guide_connects_cluster_and_selected_mastery_without_editing() -> None:
    with closing(WebSessionManager()) as sessions:
        session = sessions.create_new(
            game="poe1",
            class_name="Witch",
            ascendancy="Elementalist",
            level=90,
            name="Cluster test",
        )
        with sessions.use_engine(session) as engine:
            mastery = nearest(engine, "Mastery")
            effect = next(e for e in mastery["effects"] if not e["unsupported"])
            engine.allocate(mastery["id"], mastery_effect=effect["id"])
            socket = sockets(engine, "Large")[0]["id"]
            engine.equip(f"Jewel {socket}", raw=LARGE_CLUSTER)
            engine.allocate(socket)
            notable = next(
                n for n in engine.cluster_nodes(socket) if n["type"] == "Notable"
            )
            cluster_path = engine.allocate(notable["id"])["allocated"]
            expected = {n["id"] for n in engine.nodes(allocated=True)}
            xml = engine.save_xml()

        guide = build_passive_guide(sessions, session, "en", "opaque")
        assert guide["buildHandle"] == "opaque" and guide["buildName"] == "Cluster test"
        assert session.session_id not in json.dumps(guide)
        assert guide["revision"] == session.history.revision
        nodes = {n["id"]: n for n in guide["nodes"]}
        assert nodes.keys() == expected
        assert (
            guide["totalAllocated"]
            == guide["weaponSetCounts"]["main"]
            == len(nodes) - 2
        )
        assert nodes[mastery["id"]]["masteryEffect"] == effect["id"]
        assert nodes[mastery["id"]]["stats"] == effect["stats"]
        assert nodes[notable["id"]]["isMilestone"]
        assert sorted([socket, cluster_path[0]]) in guide["edges"]
        assert nodes[socket]["order"] < nodes[notable["id"]]["order"]
        assert guide["edges"] == [
            list(e) for e in sorted(set(map(tuple, guide["edges"])))
        ]
        assert all(
            a < b and nodes[a]["ascendancy"] == nodes[b]["ascendancy"]
            for a, b in guide["edges"]
        )
        with sessions.use_engine(session) as engine:
            assert engine.save_xml() == xml


@pytest.mark.poe2
@requires_poe2
def test_guide_localizes_class_specific_branch_and_traverses_both_starts() -> None:
    with closing(WebSessionManager()) as sessions:
        session = sessions.create_new(
            game="poe2", class_name="Witch", ascendancy="Infernalist", level=90
        )
        with sessions.use_engine(session) as engine:
            first = engine.nodes(allocated=False, max_path_dist=1)
            branch = next(n for n in first if n["name"] == "Spell and Minion Damage")
            asc = next(n for n in first if n.get("ascendancy"))
            engine.allocate(branch["id"], weapon_set=1)
            engine.allocate(asc["id"])
        guide = build_passive_guide(sessions, session, "ko", "opaque")
        assert (
            guide["className"] == "위치" and guide["ascendancyName"] == "인퍼널리스트"
        )
        assert guide["weaponSetCounts"] == {"main": 1, "set1": 1, "set2": 0, "set3": 0}
        assert [n["order"] for n in guide["nodes"]] == [0, 0, 1, 2]
        start, asc_start, spell, asc_node = guide["nodes"]
        assert start["isStart"] and asc_start["isStart"]
        assert (
            spell["nameEn"] == branch["name"] and spell["name"] == "주문 및 소환수 피해"
        )
        assert "주문 피해 10% 증가" in spell["stats"]
        assert asc_node["ascendancy"] == guide["ascendancyName"]
        assert sorted([start["id"], branch["id"]]) in guide["edges"]
        assert sorted([asc_start["id"], asc["id"]]) in guide["edges"]


@pytest.mark.poe2
@requires_poe2
def test_guide_distinguishes_third_set_attribute_from_dormant_selection() -> None:
    with closing(WebSessionManager()) as sessions:
        session = sessions.create_new(
            game="poe2", class_name="Duelist", ascendancy="Master at Arms", level=90
        )
        with sessions.use_engine(session) as engine:
            unlock = next(
                n["id"] for n in engine.nodes() if n["name"] == "Manifold Master"
            )
            engine.allocate(unlock)
            attr = next(
                n
                for n in engine.nodes(allocated=False, max_path_dist=4)
                if n.get("isAttribute")
            )
            used = engine.allocate(attr["id"], attribute="Strength", weapon_set=3)[
                "points"
            ]
        guide = build_passive_guide(sessions, session, "ja", "opaque")
        assert guide["weaponSetCounts"]["set3"] == used["weaponSet3Used"] > 0
        node = next(n for n in guide["nodes"] if n["id"] == attr["id"])
        assert node["attributeChoice"] == "Strength" and node["weaponSet"] == 3
        assert node["stats"] == ["筋力 +5"]
        ko_export = sessions.export_poe2_build(session, lang="ko")
        ko_passives = json.loads(ko_export["json"])["passives"]
        assert any(
            isinstance(p, dict) and p.get("additional_text") == "권장 능력치: 힘"
            for p in ko_passives
        )
        assert ko_export["warnings"] and "무기 세트 III" in ko_export["warnings"][0]["message"]
        ja_export = sessions.export_poe2_build(session, lang="ja")
        ja_passives = json.loads(ja_export["json"])["passives"]
        assert any(
            isinstance(p, dict) and p.get("additional_text") == "推奨ステータス: 筋力"
            for p in ja_passives
        )
        with sessions.use_engine(session) as engine:
            engine.deallocate(unlock)
            assert engine.allocated_tree()["dormantWeaponSets"][str(attr["id"])] == 3
        locked = build_passive_guide(sessions, session, "ja", "opaque")
        assert locked["weaponSetCounts"]["set3"] == 0
        assert attr["id"] not in {n["id"] for n in locked["nodes"]}
