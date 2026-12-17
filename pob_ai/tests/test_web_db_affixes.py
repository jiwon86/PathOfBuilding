"""워커 점유 0 DB 어픽스/크래프팅 번들(affixes.json.gz) 및 /api/db/{game}/affixes API 테스트."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.web.build_db_bundle import (
    _apply_client_affixes_overlay,
    _build_affixes_section,
    build_bundles,
    classify_slot_group,
)
from pob_ai.web.db_store import LOCAL_DB_BUNDLE_DIR
from pob_ai.web.server import create_app
from pob_ai.web.sessions import has_poe2_checkout


@pytest.fixture(scope="module")
def db_bundle_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """로컬에 affixes.json.gz까지 포함된 번들이 있으면 재사용하고, 없으면 임시 빌드한다."""
    poe1_ok = (LOCAL_DB_BUNDLE_DIR / "poe1" / "affixes.json.gz").is_file()
    poe2_needed = has_poe2_checkout()
    poe2_ok = (not poe2_needed) or (
        LOCAL_DB_BUNDLE_DIR / "poe2" / "affixes.json.gz"
    ).is_file()
    if poe1_ok and poe2_ok:
        return LOCAL_DB_BUNDLE_DIR
    out = tmp_path_factory.mktemp("db_affixes_bundle")
    build_bundles(out, include_icons=False)
    return out


def _forbid_engine(game: str) -> Any:
    raise AssertionError(f"어픽스 DB 조회 중 Lua 엔진이 기동되어서는 안 됩니다: {game}")


def test_db_affixes_endpoint_zero_worker_etag_and_schema(
    db_bundle_dir: Path, tmp_path: Path
) -> None:
    """PoE1/PoE2 /api/db/{game}/affixes가 워커 0·ETag 304·정규화 스키마·티어 정렬을 만족한다."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html></html>", encoding="utf-8")

    app = create_app(
        ui_dist_dir=dist,
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=db_bundle_dir,
        public_mode=True,
    )
    games = ["poe1"] + (["poe2"] if has_poe2_checkout() else [])

    with TestClient(app) as client:
        for game in games:
            res = client.get(f"/api/db/{game}/affixes")
            assert res.status_code == 200
            etag = res.headers.get("etag")
            assert etag
            assert "max-age=300" in res.headers.get("cache-control", "")

            not_mod = client.get(
                f"/api/db/{game}/affixes", headers={"If-None-Match": etag}
            )
            assert not_mod.status_code == 304

            data = res.json()
            assert data["schemaVersion"] == 1
            assert data["game"] == game
            assert data["counts"]["families"] > 100
            assert data["counts"]["tiers"] > 1000
            assert "item" in data["pools"]

            type_names = {t["type"] for t in data["itemTypes"]}
            assert "Body Armour" in type_names
            assert "Ring" in type_names
            assert "Jewel" in type_names

            # IncreasedLife 가족은 T1(최고 레벨)이 첫 번째이고 Bow(무기)에는 붙지 않아야 한다.
            life_fam = next(
                f
                for f in data["families"]
                if f["pool"] == "item"
                and f["type"] == "Prefix"
                and f["group"] == "IncreasedLife"
            )
            tiers = life_fam["tiers"]
            assert len(tiers) >= 8
            assert tiers[0]["level"] >= tiers[-1]["level"]
            for tier in tiers:
                weights = tier.get("weights", life_fam["weights"])
                assert "Bow" not in weights

            if game == "poe2":
                assert "Quarterstaff" in type_names
                assert "Staff" in type_names
                assert "Transcendent Limb" not in type_names
                assert {"item", "desecrated", "jewel", "flask", "charm"}.issubset(
                    set(data["pools"])
                )
            else:
                assert "Warstaff" in type_names
                assert "Viscera" not in type_names

            # DB 조회 비컨도 affixes 섹션을 204로 수락해야 한다.
            view = client.post(
                f"/api/db/{game}/views",
                json={"section": "affixes", "event": "list"},
                headers={"Origin": "https://testserver"},
            )
            assert view.status_code == 204


@pytest.mark.parametrize("native_type", ["TrapTool", "Trap"])
def test_poe2_traps_keep_the_two_hand_weapon_filter(native_type: str) -> None:
    exported = {
        "itemTypes": [{"type": native_type}],
        "affixes": [
            {
                "id": "Dexterity1",
                "type": "Suffix",
                "stats": ["+(5-8) to Dexterity"],
                "weights": {native_type: 1},
            }
        ],
    }
    data = _build_affixes_section("poe2", exported, pob_version=None)
    assert data["itemTypes"] == [
        {"type": "Trap Tool", "slotGroup": "weapon", "defences": []}
    ]
    assert data["families"][0]["weights"] == {"Trap Tool": 1}
    assert classify_slot_group(native_type) == "weapon"


def test_poe2_exports_desecrated_jewels_without_client_overlay(
    poe2_engine: Engine,
) -> None:
    exported = poe2_engine.call("db.export_affixes")
    rows = [
        row
        for row in exported["affixes"]
        if row["id"] == "AbyssModJewelPrefixAttackDamageArmour"
    ]
    assert len(rows) == 1
    assert rows[0]["pool"] == "desecrated"
    assert rows[0]["weights"] == {"Jewel": 1}


@pytest.mark.skipif(not has_poe2_checkout(), reason="PoE 2 체크아웃 필요")
def test_coin_bundle_keeps_native_tiers_and_official_suffixes(tmp_path: Path) -> None:
    """이전 클라이언트 오버레이와 동전 번역이 적용된 실제 번들을 검사한다."""
    build_bundles(tmp_path, games=["poe2"], include_icons=False)
    data = json.loads(gzip.decompress((tmp_path / "poe2/affixes.json.gz").read_bytes()))
    coin = "Prospero's Coin"
    assert data["pools"].index("coin") > data["pools"].index("charm")
    assert {"type": coin, "slotGroup": "other", "defences": []} in data["itemTypes"]
    tiers = {}
    for family in data["families"]:
        for tier in family["tiers"]:
            weights = tier.get("weights", family["weights"])
            if family["pool"] != "coin":
                assert coin not in weights
                continue
            assert weights == {coin: 1}
            assert tier["id"] not in tiers
            tiers[tier["id"]] = tier
    life = tiers["AssassinCoinPrefixMaximumLifeIncreasePercent1"]
    assert life["level"] == 0 and life["affix"] == ""
    assert life["stats"] == ["(3-5)% increased maximum Life"]
    coal = tiers["AssassinCoinCoalStoker1"]
    assert coal["level"] == 0 and coal["affix"] == "- Coal Stoker"
    assert coal["affixKo"] == "- 석탄 때기"
    assert coal["stats"] == ["+(10-12)% to all Elemental Resistances"]


def test_active_overlay_scopes_coin_weights_and_keeps_level_zero(
    tmp_path: Path,
) -> None:
    coin = "Prospero's Coin"
    base = _build_affixes_section(
        "poe2",
        {
            "affixes": [
                {
                    "id": key,
                    "pool": "coin",
                    "type": "Prefix",
                    "group": "Life",
                    "weights": {coin: 1},
                    "level": 0,
                    "stats": ["(3-5)% increased maximum Life"],
                }
                for key in ("Unchanged", "Updated")
            ]
        },
        pob_version=None,
    )
    entry = {
        "pool": "coin",
        "type": "Suffix",
        "level": 0,
        "weights": {coin: 2, "Ring": 9},
        "statsEn": ["+(10-12)% to all Elemental Resistances"],
    }
    overlay = {
        "schemaVersion": 1,
        "game": "poe2",
        "mods": {
            "Updated": {**entry, "type": "Prefix", "statsEn": None},
            "Added": {**entry, "affix": "- Coal Stoker", "affixKo": "- 석탄 때기"},
            "Regular": {**entry, "pool": "item"},
            "Desecrated": {**entry, "pool": "desecrated"},
            "WrongCoin": {**entry, "weights": {"Ring": 1}},
            "WrongItem": {**entry, "pool": "item", "weights": {coin: 1}},
        },
    }
    hist = tmp_path / "poe2"
    hist.mkdir()
    (hist / "client_affixes_1_0.json.gz").write_bytes(
        gzip.compress(json.dumps(overlay).encode())
    )
    merged, _ = _apply_client_affixes_overlay(tmp_path, "poe2", base)
    assert merged is not None
    rows = {
        tier["id"]: (fam["pool"], tier.get("weights", fam["weights"]), tier["level"])
        for fam in merged["families"]
        for tier in fam["tiers"]
    }
    assert rows == {
        "Unchanged": ("coin", {coin: 1}, 0),
        "Updated": ("coin", {coin: 2}, 0),
        "Added": ("coin", {coin: 2}, 0),
        "Regular": ("item", {"Ring": 9}, 1),
        "Desecrated": ("desecrated", {"Ring": 9}, 1),
    }


def test_client_affixes_overlay_merges_real_weights_changes_and_auto_retires(
    tmp_path: Path,
) -> None:
    """GGPK 어픽스 오버레이가 실가중치·1.0 범위 변경·신규 모드를 병합하고 0.25.0에서 자동 비활성화된다."""
    base_payload: dict[str, Any] = {
        "schemaVersion": 1,
        "game": "poe2",
        "pobVersion": "0.24.0",
        "counts": {"families": 1, "tiers": 2},
        "pools": ["item"],
        "itemTypes": [
            {"type": "Body Armour", "slotGroup": "body", "defences": ["ar", "es"]}
        ],
        "tags": ["life"],
        "families": [
            {
                "id": "item-prefix-increasedlife",
                "pool": "item",
                "type": "Prefix",
                "group": "IncreasedLife",
                "tags": ["life"],
                "weights": {"Body Armour": 1},
                "tiers": [
                    {
                        "id": "IncreasedLife5",
                        "affix": "Stout",
                        "level": 33,
                        "stats": ["+(60-69) to maximum Life"],
                    },
                    {
                        "id": "IncreasedLife1",
                        "affix": "Hale",
                        "level": 1,
                        "stats": ["+(10-19) to maximum Life"],
                    },
                ],
            }
        ],
    }

    hist = tmp_path / "db_history"
    poe2_hist = hist / "poe2"
    poe2_hist.mkdir(parents=True)
    overlay = {
        "schemaVersion": 1,
        "game": "poe2",
        "targetGameVersion": "1.0.0",
        "capturedAt": 1_796_950_000,
        "overlayPolicy": {
            "basePobVersion": "0.24.0",
            "targetGameVersion": "1.0.0",
            "retiresAtPobVersion": "0.25.0",
        },
        "mods": {
            "IncreasedLife5": {
                "pool": "item",
                "type": "Prefix",
                "group": "IncreasedLife",
                "affix": "Stout",
                "affixKo": "강인한",
                "level": 33,
                "weights": {"Body Armour": 1000},
                "statsEn": ["+(60-79) to maximum Life"],
                "statsKo": ["생명력 최대치 +(60-79)"],
                "changedFromPob": True,
                "pobStatsEn": ["+(60-69) to maximum Life"],
            },
            # statsEn 생략(null) 시 PoB 기존 문구를 보존하되 실가중치·한글 어픽스명은 적용한다.
            "IncreasedLife1": {
                "pool": "item",
                "type": "Prefix",
                "group": "IncreasedLife",
                "affix": "Hale",
                "affixKo": "건강한",
                "level": 1,
                "weights": {"Body Armour": 1000},
                "statsEn": None,
                "changedFromPob": False,
            },
            # 1.0 신규 모드 병합 (changedFromPob=False, isNewInClient=True)
            "IncreasedLife10New": {
                "pool": "item",
                "type": "Prefix",
                "group": "IncreasedLife",
                "affix": "Prime",
                "affixKo": "최고의",
                "level": 82,
                "weights": {"Body Armour": 500},
                "statsEn": ["+(150-169) to maximum Life"],
                "statsKo": ["생명력 최대치 +(150-169)"],
                "isNewInClient": True,
                "changedFromPob": False,
            },
            # 모독 주얼(PoB db.lua에는 없으나 isNewInClient=False인 항목)도 누락 없이 삽입된다.
            "AbyssModJewelPrefixAttackDamageEnergyShield": {
                "pool": "desecrated",
                "type": "Prefix",
                "group": "AttackDamageEnergyShield",
                "affix": "Amanamu's",
                "affixKo": "아마나무의",
                "level": 65,
                "weights": {"Jewel": 1},
                "statsEn": ["(5-10)% increased Attack Damage"],
                "isNewInClient": False,
                "changedFromPob": False,
            },
        },
    }
    (poe2_hist / "client_affixes_1_0.json.gz").write_bytes(
        gzip.compress(json.dumps(overlay, ensure_ascii=False).encode("utf-8"))
    )

    merged, retired = _apply_client_affixes_overlay(
        hist, "poe2", base_payload, current_pob_version="0.24.0"
    )
    assert retired == []
    assert merged is not None
    assert merged["clientOverlay"]["weightedTiers"] == 4
    assert merged["clientOverlay"]["changedTiers"] == 1
    assert merged["clientOverlay"]["newTiers"] == 1
    assert "desecrated" in merged["pools"]
    assert any(t["type"] == "Jewel" for t in merged["itemTypes"])
    fam = next(f for f in merged["families"] if f["group"] == "IncreasedLife")
    assert [t["id"] for t in fam["tiers"]] == [
        "IncreasedLife10New",
        "IncreasedLife5",
        "IncreasedLife1",
    ]
    assert fam["weights"] == {"Body Armour": 1000}
    assert fam["tiers"][0]["weights"] == {"Body Armour": 500}
    assert fam["tiers"][0]["isNewInClient"] is True
    assert "changedFromPob" not in fam["tiers"][0]
    assert fam["tiers"][1]["affixKo"] == "강인한"
    assert fam["tiers"][1]["stats"] == ["+(60-79) to maximum Life"]
    assert fam["tiers"][1]["pobStats"] == ["+(60-69) to maximum Life"]
    assert fam["tiers"][1]["changedFromPob"] is True
    assert fam["tiers"][2]["stats"] == ["+(10-19) to maximum Life"]
    assert fam["tiers"][2]["affixKo"] == "건강한"

    # PoB 0.25.0 도달 시 오버레이는 자동 승격(비활성화)된다.
    unmodified, retired_025 = _apply_client_affixes_overlay(
        hist, "poe2", base_payload, current_pob_version="0.25.0"
    )
    assert len(retired_025) == 1
    assert retired_025[0]["file"] == "client_affixes_1_0.json.gz"
    assert unmodified is not None
    assert "clientOverlay" not in unmodified
    assert unmodified["families"][0]["weights"] == {"Body Armour": 1}
    tiers = unmodified["families"][0]["tiers"]
    assert [row["affixKo"] for row in tiers] == ["강인한", "건강한"]
    assert tiers[0]["stats"] == ["+(60-69) to maximum Life"]
    assert "changedFromPob" not in tiers[0]
    assert "affixKo" not in base_payload["families"][0]["tiers"][0]

    base_payload["families"][0]["tiers"][0]["affix"] = "Renamed"
    renamed, _ = _apply_client_affixes_overlay(
        hist, "poe2", base_payload, current_pob_version="0.25.0"
    )
    assert renamed is not None
    assert "affixKo" not in renamed["families"][0]["tiers"][0]


def test_client_affixes_overlay_preserves_shared_flask_and_charm_pools(
    tmp_path: Path,
) -> None:
    """Flask와 Charm 양쪽에 공존하는 동일 ModId가 각 풀을 유지한 채 오버레이된다."""
    base_payload = {
        "schemaVersion": 1,
        "game": "poe2",
        "pobVersion": "0.24.0",
        "counts": {"families": 2, "tiers": 2},
        "pools": ["flask", "charm"],
        "itemTypes": [
            {"type": "Flask", "slotGroup": "flask", "defences": []},
            {"type": "Charm", "slotGroup": "charm", "defences": []},
        ],
        "tags": [],
        "families": [
            {
                "id": "flask-prefix-extracharges",
                "pool": "flask",
                "type": "Prefix",
                "group": "ExtraCharges",
                "tags": [],
                "weights": {"Flask": 1},
                "tiers": [
                    {
                        "id": "FlaskExtraCharges3_",
                        "affix": "Ample",
                        "level": 20,
                        "stats": ["(30-40)% increased Charges"],
                    }
                ],
            },
            {
                "id": "charm-prefix-extracharges",
                "pool": "charm",
                "type": "Prefix",
                "group": "ExtraCharges",
                "tags": [],
                "weights": {"Charm": 1},
                "tiers": [
                    {
                        "id": "FlaskExtraCharges3_",
                        "affix": "Ample",
                        "level": 20,
                        "stats": ["(30-40)% increased Charges"],
                    }
                ],
            },
        ],
    }
    hist = tmp_path / "db_history" / "poe2"
    hist.mkdir(parents=True)
    overlay = {
        "schemaVersion": 1,
        "game": "poe2",
        "targetGameVersion": "1.0.0",
        "overlayPolicy": {"basePobVersion": "0.24.0", "retiresAtPobVersion": "0.25.0"},
        "mods": {
            "FlaskExtraCharges3_": {
                "pool": "flask",
                "type": "Prefix",
                "group": "ExtraCharges",
                "affix": "Ample",
                "affixKo": "넉넉한",
                "level": 22,
                "weights": {"Flask": 1, "Charm": 1},
                "statsEn": ["(35-45)% increased Charges"],
                "changedFromPob": True,
            }
        },
    }
    (hist / "client_affixes_1_0.json.gz").write_bytes(
        gzip.compress(json.dumps(overlay, ensure_ascii=False).encode("utf-8"))
    )
    merged, retired = _apply_client_affixes_overlay(
        tmp_path / "db_history", "poe2", base_payload, current_pob_version="0.24.0"
    )
    assert retired == []
    assert merged is not None
    by_pool = {fam["pool"]: fam for fam in merged["families"]}
    assert set(by_pool) == {"flask", "charm"}
    assert by_pool["flask"]["weights"] == {"Flask": 1}
    assert by_pool["charm"]["weights"] == {"Charm": 1}
    for pool in ("flask", "charm"):
        tier = by_pool[pool]["tiers"][0]
        assert tier["affixKo"] == "넉넉한"
        assert tier["level"] == 22
        assert tier["pobLevel"] == 20
        assert tier["stats"] == ["(35-45)% increased Charges"]
        assert tier["changedFromPob"] is True
