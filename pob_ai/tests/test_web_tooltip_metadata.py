"""패시브 성유·액체 감정 레시피/아이콘 및 유니크·패시브 서사(Flavour Text) 메타데이터 회귀 테스트."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image
import pytest
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.sessions import has_poe2_checkout


HAS_POE2 = has_poe2_checkout()


def test_poe1_oils_manifest_recipes_and_unique_flavour(tmp_path: Path) -> None:
    """PoE1 패시브 트리 레시피·서사, 성유 PNG 매니페스트, 유니크 서사(영문·한국어)가 모두 정상 제공된다."""
    app = create_app(session_store_dir=tmp_path / "sessions")
    with TestClient(app) as client:
        layout = client.get("/api/games/poe1/tree-layout").json()
        ver = layout["treeVersion"]
        nodes = layout["nodes"]
        recipes = [n for n in nodes if n.get("recipe")]
        flavours = [n for n in nodes if n.get("flavourText")]
        assert len(recipes) >= 400
        assert len(flavours) >= 40
        assert all(isinstance(x, str) for x in recipes[0]["recipe"])

        manifest = client.get(f"/api/tree-assets/poe1/{ver}/manifest").json()
        oils = manifest["oils"]
        assert "GoldenOil" in oils and "ClearOil" in oils
        golden = oils["GoldenOil"]
        assert golden["w"] == golden["sheetW"] and golden["h"] == golden["sheetH"]
        sheet_url = (
            f"/api/tree-assets/poe1/{ver}/sheet/{golden['sheet']}"
            f"?v={manifest['sheetVersions'][golden['sheet']]}"
        )
        img_res = client.get(sheet_url)
        assert img_res.status_code == 200
        with Image.open(BytesIO(img_res.content)) as img:
            assert img.size == (golden["sheetW"], golden["sheetH"])

        created = client.post(
            "/api/sessions/new", json={"game": "poe1", "className": "Witch", "level": 90}
        )
        assert created.status_code == 201, created.text
        sid = created.json()["sessionId"]
        uniq = client.get(f"/api/sessions/{sid}/items/unique/Headhunter")
        assert uniq.status_code == 200, uniq.text
        item = uniq.json()["item"]
        assert item["flavourText"] and item["flavourTextKo"]


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 체크아웃이 필요합니다")
def test_poe2_emotions_manifest_recipes_and_unique_flavour(tmp_path: Path) -> None:
    """PoE2 1.0 패시브 액체 감정 레시피·서사, RGBA DDS 폴백 스프라이트 시트, 유니크 서사가 모두 정상 제공된다."""
    app = create_app(session_store_dir=tmp_path / "sessions")
    with TestClient(app) as client:
        layout = client.get("/api/games/poe2/tree-layout").json()
        ver = layout["treeVersion"]
        nodes = layout["nodes"]
        recipes = [n for n in nodes if n.get("recipe")]
        flavours = [n for n in nodes if n.get("flavourText")]
        assert len(recipes) >= 900
        assert len(flavours) >= 80
        assert all(isinstance(x, str) for x in flavours[0]["flavourText"])

        manifest = client.get(f"/api/tree-assets/poe2/{ver}/manifest").json()
        oils = manifest["oils"]
        for emotion in ("Ire", "Guilt", "Greed", "Paranoia", "Envy", "Disgust", "Despair", "Fear", "Suffering", "Isolation"):
            assert emotion in oils, emotion
        paranoia = oils["Paranoia"]
        sheet_url = (
            f"/api/tree-assets/poe2/{ver}/sheet/{paranoia['sheet']}"
            f"?v={manifest['sheetVersions'][paranoia['sheet']]}"
        )
        img_res = client.get(sheet_url)
        assert img_res.status_code == 200
        with Image.open(BytesIO(img_res.content)) as img:
            assert img.size == (paranoia["sheetW"], paranoia["sheetH"])
            assert img.mode == "RGBA"

        created = client.post(
            "/api/sessions/new", json={"game": "poe2", "className": "Monk", "level": 90}
        )
        assert created.status_code == 201, created.text
        sid = created.json()["sessionId"]

        # PoE2 신규 유니크(영문 서사) 및 PoE1 공용 유니크(영문+공식 한국어 서사) 모두 검증
        aeris = client.get(
            f"/api/sessions/{sid}/items/unique/Aerisvane's%20Wings"
        ).json()["item"]
        assert aeris["flavourText"] == [
            "The strongest souls are forged through struggle and defeat."
        ]

        astra = client.get(f"/api/sessions/{sid}/items/unique/Astramentis").json()["item"]
        assert astra["flavourText"] and astra["flavourTextKo"]
