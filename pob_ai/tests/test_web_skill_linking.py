"""액티브-액티브·징표·저주·메타 스킬 연결 및 PoE2 오라클 해금 제약(unlockConstraint) 회귀 테스트."""

from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.sessions import has_poe2_checkout


HAS_POE2 = has_poe2_checkout()


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 체크아웃이 필요합니다")
def test_poe2_meta_skills_expose_compatible_marks_curses_spells_and_patch_socket(
    tmp_path: Path,
) -> None:
    """PoE2 메타 스킬(Pounce, Hand of Chayula, Blasphemy, Cast on Critical)이 호환 액티브를 반환하고 소켓 장착/교체된다."""
    app = create_app(session_store_dir=tmp_path / "sessions")
    with TestClient(app) as client:
        created = client.post(
            "/api/sessions/new",
            json={"game": "poe2", "className": "Monk", "level": 90},
        )
        assert created.status_code == 201, created.text
        sid = created.json()["sessionId"]

        put = client.put(
            f"/api/sessions/{sid}/skills",
            json={
                "groups": [
                    {"gems": [{"name": "Pounce"}]},
                    {"gems": [{"name": "Hand of Chayula"}]},
                    {"gems": [{"name": "Blasphemy"}]},
                    {"gems": [{"name": "Cast on Critical"}]},
                    {"gems": [{"name": "Spark"}]},
                ],
                "mainSocketGroup": 1,
            },
        )
        assert put.status_code == 200, put.text

        # 1. Pounce: 징표(Mark)만 호환, 비징표 주문(Fireball)은 미호환
        pounce = client.get(f"/api/sessions/{sid}/skills/1/supports").json()
        assert pounce["acceptsActiveGems"] is True
        assert pounce["metaSupports"] == ["Pounce"]
        pounce_ok = {r["name"] for r in pounce["compatibleActives"] if r["compatible"]}
        assert {"Sniper's Mark", "Bloodhound's Mark", "Freezing Mark", "Voltaic Mark"} <= pounce_ok
        assert "Fireball" not in pounce_ok
        assert all(r.get("iconUrl") for r in pounce["compatibleActives"][:4])

        # 2. Hand of Chayula: 주 스킬이 무기 미장착으로 비활성이어도 메타 연결 가능 액티브(징표·저주)를 반환
        hoc = client.get(f"/api/sessions/{sid}/skills/2/supports").json()
        assert hoc["acceptsActiveGems"] is True
        assert hoc["metaSupports"] == ["Hand of Chayula"]
        hoc_ok = {r["name"] for r in hoc["compatibleActives"] if r["compatible"]}
        assert {"Sniper's Mark", "Despair", "Elemental Weakness"} <= hoc_ok

        # 3. Blasphemy: 저주(Curse)만 호환
        blasphemy = client.get(f"/api/sessions/{sid}/skills/3/supports").json()
        assert blasphemy["acceptsActiveGems"] is True
        blasphemy_ok = {r["name"] for r in blasphemy["compatibleActives"] if r["compatible"]}
        assert {"Despair", "Elemental Weakness", "Enfeeble"} <= blasphemy_ok
        assert "Sniper's Mark" not in blasphemy_ok

        # 4. Cast on Critical: 주문(Spell) 호환
        coc = client.get(f"/api/sessions/{sid}/skills/4/supports").json()
        assert coc["acceptsActiveGems"] is True
        coc_ok = {r["name"] for r in coc["compatibleActives"] if r["compatible"]}
        assert {"Arc", "Comet"} <= coc_ok

        # 5. 일반 스킬(Spark)은 메타 보조 효과가 없으므로 액티브 연결 비허용
        spark = client.get(f"/api/sessions/{sid}/skills/5/supports").json()
        assert spark["acceptsActiveGems"] is False
        assert spark["compatibleActives"] == []

        # 6. PATCH /skills/gem으로 Pounce 2번 슬롯에 Sniper's Mark 장착(support=False) 및 교체(replaceIndex=2)
        linked = client.patch(
            f"/api/sessions/{sid}/skills/gem",
            json={"group": 1, "index": 2, "name": "Sniper's Mark", "support": False},
        )
        assert linked.status_code == 200, linked.text
        gems = linked.json()["skills"]["groups"][0]["gems"]
        assert [g["name"] for g in gems] == ["Pounce", "Sniper's Mark"]
        assert gems[1]["support"] is False

        # 이미 장착된 징표는 already_socketed, replaceIndex=2 조회 시 다시 compatible=True
        after = client.get(f"/api/sessions/{sid}/skills/1/supports").json()
        by_name = {r["name"]: r for r in after["compatibleActives"]}
        assert by_name["Sniper's Mark"]["reason"] == "already_socketed"

        rep = client.get(
            f"/api/sessions/{sid}/skills/1/supports", params={"replaceIndex": 2}
        )
        assert rep.status_code == 200, rep.text
        rep_by_name = {r["name"]: r for r in rep.json()["compatibleActives"]}
        assert rep_by_name["Sniper's Mark"]["compatible"] is True

        # 주 스킬(index=1)은 replaceIndex로 여전히 보호된다
        bad = client.get(
            f"/api/sessions/{sid}/skills/1/supports", params={"replaceIndex": 1}
        )
        assert bad.status_code == 400

        # 동일 이름 변형(Unleash)에 support=False 요청 시 보조 젬으로 낙하하지 않고 4xx 거절되며 원본 그룹이 보존된다
        unleash_bad = client.patch(
            f"/api/sessions/{sid}/skills/gem",
            json={"group": 4, "index": 2, "name": "Unleash", "support": False},
        )
        assert unleash_bad.status_code == 400, unleash_bad.text
        preserved = client.get(f"/api/sessions/{sid}").json()["skills"]["groups"][3]["gems"]
        assert [g["name"] for g in preserved] == ["Cast on Critical"]

        # PUT /skills에서도 gemSpec.support=False를 보존하고 미존재 변형은 거절한다
        put_bad = client.put(
            f"/api/sessions/{sid}/skills",
            json={
                "groups": [
                    {
                        "gems": [
                            {"name": "Cast on Critical", "support": False},
                            {"name": "Unleash", "support": False},
                        ]
                    }
                ],
                "mainSocketGroup": 1,
            },
        )
        assert put_bad.status_code == 400, put_bad.text


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 체크아웃이 필요합니다")
def test_poe2_tree_layout_exposes_oracle_unlock_constraint(tmp_path: Path) -> None:
    """PoE2 1.0 패시브 트리 레이아웃이 오라클 히든 노드의 unlockConstraint(The Unseen Path=5571)를 노출한다."""
    app = create_app(session_store_dir=tmp_path / "sessions")
    with TestClient(app) as client:
        res = client.get("/api/games/poe2/tree-layout")
        assert res.status_code == 200, res.text
        nodes = res.json()["nodes"]
        constrained = [n for n in nodes if n.get("unlockConstraint")]
        assert len(constrained) >= 150
        sample = constrained[0]["unlockConstraint"]
        assert sample["ascendancy"] == "Oracle"
        assert 5571 in sample["nodes"]
        # 일반 시작/키스톤 노드는 unlockConstraint가 없어야 한다
        unconstrained = [n for n in nodes if not n.get("unlockConstraint")]
        assert len(unconstrained) > 1000


def test_poe1_trigger_supports_and_multi_active_groups(tmp_path: Path) -> None:
    """PoE1에서 Mark On Hit / CWDT 트리거 보조 및 일반 그룹이 호환 액티브(징표·주문 등)를 반환한다."""
    app = create_app(session_store_dir=tmp_path / "sessions")
    with TestClient(app) as client:
        created = client.post(
            "/api/sessions/new",
            json={"game": "poe1", "className": "Ranger", "level": 90},
        )
        assert created.status_code == 201, created.text
        sid = created.json()["sessionId"]

        put = client.put(
            f"/api/sessions/{sid}/skills",
            json={
                "groups": [
                    {"gems": [{"name": "Mark On Hit Support"}]},
                    {
                        "gems": [
                            {"name": "Cast when Damage Taken Support"},
                            {"name": "Molten Shell"},
                        ]
                    },
                    {"gems": [{"name": "Hextouch Support"}]},
                    {"gems": [{"name": "Cast On Critical Strike Support"}]},
                    {"gems": [{"name": "Spellslinger"}]},
                    {"gems": [{"name": "Arcanist Brand"}]},
                ],
                "mainSocketGroup": 2,
            },
        )
        assert put.status_code == 200, put.text

        moh = client.get(f"/api/sessions/{sid}/skills/1/supports").json()
        assert moh["acceptsActiveGems"] is True
        moh_ok = {r["name"] for r in moh["compatibleActives"] if r["compatible"]}
        assert {"Sniper's Mark", "Assassin's Mark", "Poacher's Mark"} <= moh_ok
        assert "Fireball" not in moh_ok

        cwdt = client.get(f"/api/sessions/{sid}/skills/2/supports").json()
        assert cwdt["acceptsActiveGems"] is True
        cwdt_map = {r["name"]: r for r in cwdt["compatibleActives"]}
        assert cwdt_map["Molten Shell"]["reason"] == "already_socketed"
        assert cwdt_map["Assassin's Mark"]["compatible"] is True

        # PoE1 2중 보조/메타 효과(grantedEffectList/secondaryGrantedEffect) 검증
        hextouch = client.get(f"/api/sessions/{sid}/skills/3/supports").json()
        assert hextouch["metaSupports"] == ["Hextouch"]
        hextouch_ok = {r["name"] for r in hextouch["compatibleActives"] if r["compatible"]}
        assert {"Enfeeble", "Fireball", "Cyclone"} <= hextouch_ok

        coc = client.get(f"/api/sessions/{sid}/skills/4/supports").json()
        assert coc["metaSupports"] == ["Cast On Critical Strike"]
        coc_ok = {r["name"] for r in coc["compatibleActives"] if r["compatible"]}
        assert {"Fireball", "Cyclone"} <= coc_ok

        sling = client.get(f"/api/sessions/{sid}/skills/5/supports").json()
        assert sling["metaSupports"] == ["Spellslinger"]
        sling_ok = {r["name"] for r in sling["compatibleActives"] if r["compatible"]}
        assert "Fireball" in sling_ok and "Heavy Strike" not in sling_ok

        brand = client.get(f"/api/sessions/{sid}/skills/6/supports").json()
        assert brand["metaSupports"] == ["Arcanist Brand"]
        brand_ok = {r["name"] for r in brand["compatibleActives"] if r["compatible"]}
        assert "Fireball" in brand_ok and "Heavy Strike" not in brand_ok
