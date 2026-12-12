"""워커 점유 0 DB 어픽스/크래프팅 번들(affixes.json.gz) 및 /api/db/{game}/affixes API 테스트."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.web.build_db_bundle import build_bundles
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
