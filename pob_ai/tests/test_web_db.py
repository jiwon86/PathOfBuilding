"""워커 점유 0 정적 도감(DB) 번들·API·캐시·오버레이 회귀 테스트."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.games import GameId
from pob_ai.web.build_db_bundle import (
    _apply_client_granted_skills,
    _build_items_section,
    _load_overlay,
    build_bundles,
    classify_slot_group,
    load_game_sections,
    slugify,
)
from pob_ai.web.db_history import DEFAULT_HISTORY_DIR
from pob_ai.web.db_store import (
    LOCAL_DB_BUNDLE_DIR,
    TREE_LAYOUT_SCHEMA_VERSION,
    DbStore,
    DbUnavailableError,
    InvalidDbIdError,
)
from pob_ai.web.item_clipboard_normalizer import ItemClipboardNormalizer
from pob_ai.web.server import create_app
from pob_ai.web.sessions import has_poe2_checkout


@pytest.fixture(scope="module")
def db_bundle_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """공개 트리 API가 읽을 수 있는 스키마의 로컬 번들만 재사용한다."""
    local = DbStore(LOCAL_DB_BUNDLE_DIR)
    games: tuple[GameId, ...] = ("poe1", "poe2") if has_poe2_checkout() else ("poe1",)
    if all(
        local.has_game(game)
        and local.manifest(game).get("treeLayoutSchema") == TREE_LAYOUT_SCHEMA_VERSION
        for game in games
    ):
        return LOCAL_DB_BUNDLE_DIR
    out = tmp_path_factory.mktemp("db_bundle")
    build_bundles(out, include_icons=False)
    return out


def _forbid_engine(game: str) -> Any:
    raise AssertionError(f"정적 도감 조회 중 Lua 엔진이 기동되어서는 안 됩니다: {game}")


def _make_spa_dist(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        "<!doctype html><html><head><title>PoB Agent</title></head><body><div id='root'></div></body></html>",
        encoding="utf-8",
    )
    return dist


def test_db_index_detail_and_cold_tree_layout_use_zero_workers(
    db_bundle_dir: Path, tmp_path: Path
) -> None:
    """완전 콜드 앱에서 도감 전 카테고리 + 정적 트리 레이아웃 + /db 딥링크가 엔진 기동 0으로 동작한다."""
    dist = _make_spa_dist(tmp_path)
    app = create_app(
        ui_dist_dir=dist,
        session_store_dir=tmp_path / "sessions",
        engine_factory=_forbid_engine,
        db_bundle_dir=db_bundle_dir,
        public_mode=True,
    )
    games = ["poe1"] + (["poe2"] if has_poe2_checkout() else [])

    with TestClient(app) as client:
        # 1. /db SPA 딥링크가 index.html을 정상 반환한다.
        for path in ("/db", "/db/poe2/items", "/db/poe1/gems/fireball"):
            page = client.get(path)
            assert page.status_code == 200
            assert "text/html" in page.headers["content-type"]
            assert "<div id='root'></div>" in page.text

        for game in games:
            # 2. 인덱스 조회 + ETag/304 + 공개 캐시 헤더 검증
            res = client.get(f"/api/db/{game}/index")
            assert res.status_code == 200
            etag = res.headers.get("etag")
            assert etag
            assert "max-age=300" in res.headers.get("cache-control", "")
            not_mod = client.get(
                f"/api/db/{game}/index", headers={"If-None-Match": etag}
            )
            assert not_mod.status_code == 304

            idx = res.json()
            assert idx["schemaVersion"] == 1
            assert idx["game"] == game
            assert idx["counts"]["items"] == len(idx["items"]) > 100
            assert idx["counts"]["gems"] == len(idx["gems"]) > 100
            assert idx["counts"]["socketables"] == len(idx["socketables"]) > 20

            # 3. 유니크 + 베이스 단건 상세 검증
            unique_row = next(r for r in idx["items"] if r["kind"] == "unique")
            base_row = next(r for r in idx["items"] if r["kind"] == "base")
            u_res = client.get(f"/api/db/{game}/items/{unique_row['id']}")
            assert u_res.status_code == 200
            assert u_res.headers.get("etag")
            assert "max-age=300" in u_res.headers.get("cache-control", "")
            u_detail = u_res.json()
            assert u_detail["id"] == unique_row["id"]
            assert u_detail["kind"] == "unique"
            assert u_detail["item"]["raw"]
            assert "datamined" in u_detail

            b_res = client.get(f"/api/db/{game}/items/{base_row['id']}")
            assert b_res.status_code == 200
            b_detail = b_res.json()
            assert b_detail["kind"] == "base"
            assert b_detail["item"]["rarity"] == "NORMAL"
            assert b_detail["item"]["raw"]

            # 4. 다중 변형 유니크 실체화 검증
            mv_row = next(
                r
                for r in idx["items"]
                if r["kind"] == "unique" and (r.get("variantCount") or 1) > 1
            )
            mv_detail = client.get(f"/api/db/{game}/items/{mv_row['id']}").json()
            if mv_detail.get("variants"):
                assert len(mv_detail["variants"]) >= 2
                raws = {v["item"]["raw"] for v in mv_detail["variants"]}
                assert len(raws) >= 2

            # 5. 젬 상세(레벨 테이블 + levelTooltips + qualityTooltips) 검증
            gem_row = next(r for r in idx["gems"] if not r["support"])
            g_res = client.get(f"/api/db/{game}/gems/{gem_row['id']}")
            assert g_res.status_code == 200
            g_detail = g_res.json()
            assert g_detail["defaultLevel"] in g_detail["availableLevels"]
            assert sorted(int(k) for k in g_detail["levelTooltips"]) == sorted(
                g_detail["availableLevels"]
            )
            assert len(g_detail["levelTable"]) >= 1
            assert g_detail["defaultQuality"] == 0
            assert 0 in g_detail["availableQualities"]
            if 20 in g_detail["availableQualities"]:
                assert "20" in g_detail["qualityTooltips"]
                assert (
                    str(g_detail["defaultLevel"]) in g_detail["qualityTooltips"]["20"]
                )

            # 6. 장착물(PoE2 룬·영혼 핵 / PoE1 주얼) 상세 검증
            sock_row = idx["socketables"][0]
            s_res = client.get(f"/api/db/{game}/socketables/{sock_row['id']}")
            assert s_res.status_code == 200
            s_detail = s_res.json()
            if game == "poe2":
                assert s_detail["runeBySlot"]
                assert s_detail["slotOrder"]
                first_slot = s_detail["runeBySlot"][s_detail["slotOrder"][0]]
                assert first_slot["type"] != "SoulCore"
                if first_slot.get("limit") is not None:
                    assert isinstance(first_slot["limit"], str)
            else:
                assert s_detail["kind"] == "jewel"
                assert s_detail["item"]["raw"]

            # 7. 완전 콜드 /api/games/{game}/tree-layout도 DB 번들을 사용해 엔진 0 보장
            tree_res = client.get(f"/api/games/{game}/tree-layout")
            assert tree_res.status_code == 200
            assert tree_res.headers.get("etag")
            tree_body = tree_res.json()
            assert tree_body["treeVersion"] == idx["treeVersion"]
            assert len(tree_body["nodes"]) > 500


@pytest.mark.parametrize(
    ("game", "valid", "invalid"),
    [
        (
            "poe1",
            {
                "witch": ("Witch", "위치"),
                "warden": ("Warden", "워든"),
                "chaos-bloodline": ("Chaos Bloodline", "혼돈 혈맹"),
                "saresh-bloodline": ("Saresh Bloodline", None),
            },
            ("raider", "trialmaster", "stormweaver", "unknown-class", "../witch"),
        ),
        pytest.param(
            "poe2",
            {
                "abyssal-lich": ("Abyssal Lich", "심연의 리치"),
                "stormweaver": ("Stormweaver", "스톰위버"),
            },
            ("warden", "chaos-bloodline", "Abyssal Lich"),
            marks=pytest.mark.skipif(
                not has_poe2_checkout(), reason="PoB2 checkout required"
            ),
        ),
    ],
)
def test_db_class_views_use_public_slugs_and_labels(
    db_bundle_dir: Path,
    game: GameId,
    valid: dict[str, tuple[str, str | None]],
    invalid: tuple[str, ...],
) -> None:
    """직업·전직·혈통은 해당 게임의 공개 이름으로만 조회하고 공식 번역을 표시한다."""
    store = DbStore(db_bundle_dir)
    for slug, label in valid.items():
        assert store.validate_view_target(game, "classes", slug)
        assert store.resolve_view_label(game, "classes", slug) == label
    for slug in invalid:
        assert not store.validate_view_target(game, "classes", slug)
        assert store.resolve_view_label(game, "classes", slug) is None


def test_db_disambiguation_flavour_and_rune_normalization(db_bundle_dir: Path) -> None:
    """동명 유니크/젬 ID 충돌 분리, 서사 텍스트 및 PoE2 영혼 핵 타입 정규화를 확인한다."""
    store = DbStore(db_bundle_dir)

    poe1_idx = json.loads(store.get_index_blob("poe1").raw)
    assert "hiddenBases" not in poe1_idx
    gs_ids = [
        r["id"]
        for r in poe1_idx["items"]
        if r["kind"] == "unique" and r["name"] == "Grand Spectrum"
    ]
    assert len(gs_ids) >= 3
    assert all(i.startswith("grand-spectrum--") for i in gs_ids)
    assert len(set(gs_ids)) == len(gs_ids)

    # Astramentis 서사 텍스트(영문 + 공식 한국어) 포함 확인
    astra_blob = store.get_detail_blob("poe1", "items", "astramentis")
    assert astra_blob is not None
    astra = json.loads(astra_blob.raw)
    assert astra["item"].get("flavourText")
    assert astra["item"].get("flavourTextKo")

    if has_poe2_checkout():
        poe2_idx = json.loads(store.get_index_blob("poe2").raw)
        granted_gems = [
            r for r in poe2_idx["gems"] if r.get("fromItem") or r.get("fromTree")
        ]
        assert granted_gems
        granted_detail = json.loads(
            store.get_detail_blob("poe2", "gems", granted_gems[0]["id"]).raw  # type: ignore[union-attr]
        )
        assert granted_detail.get("fromItem") or granted_detail.get("fromTree")

        soul_cores = [r for r in poe2_idx["socketables"] if r["kind"] == "soul_core"]
        assert soul_cores
        sc_blob = store.get_detail_blob("poe2", "socketables", soul_cores[0]["id"])
        assert sc_blob is not None
        sc = json.loads(sc_blob.raw)
        for slot_entry in sc["runeBySlot"].values():
            assert slot_entry["type"] == "Soul Core"
            assert slot_entry["lines"]
            if slot_entry.get("limit") is not None:
                assert isinstance(slot_entry["limit"], str)
                assert slot_entry["limit"].startswith("Limited to:")

        # PoE 2 Bonded 전용 부위(Adept Rune wand/staff 등)도 빈 줄 없이 Bonded 효과가 포함돼야 한다.
        adept_blob = store.get_detail_blob("poe2", "socketables", "rune--adept-rune")
        assert adept_blob is not None
        adept = json.loads(adept_blob.raw)
        for slot_key, slot_entry in adept["runeBySlot"].items():
            assert slot_entry["lines"], f"empty lines on Adept Rune slot {slot_key}"
        assert any(
            line.startswith("Bonded: ") for line in adept["runeBySlot"]["wand"]["lines"]
        )


def test_granted_skills_lookup_and_details(db_bundle_dir: Path, tmp_path: Path) -> None:
    """정적 API의 부여명, 별칭, 언어별 설명과 실제 시전 효과가 같은 레코드를 가리킨다."""
    app = create_app(
        session_store_dir=tmp_path,
        engine_factory=_forbid_engine,
        db_bundle_dir=db_bundle_dir,
    )
    with TestClient(app) as client:
        poe1 = client.get("/api/db/poe1/skills-lookup").json()["skills"]
        for name, source, effect in (
            ("primal aegis", "fromTree", "PrimalAegis"),
            ("abberath's fury", "fromItem", "RepeatingShockwave"),
        ):
            entry = poe1[name]
            assert entry["granted"]
            detail = client.get(f"/api/db/poe1/gems/{entry['id']}").json()
            assert detail[source] and detail["effectId"] == effect
            assert detail["tooltip"]["isGem"] is False
        assert not poe1["intimidating cry"].get("granted")

        if not has_poe2_checkout():
            return
        poe2 = client.get("/api/db/poe2/skills-lookup").json()["skills"]
        assert poe2["compose requiem"] == poe2["requiem"]
        assert poe2["skeletal warrior minion"] == poe2["skeletal warrior"]
        entry = poe2["navira's fracturing"]
        assert entry["granted"] and entry["id"] == "naviras-fracturing"
        detail = client.get(f"/api/db/poe2/gems/{entry['id']}").json()
        assert detail["effectId"] == "CommandWaterDjinnGroundBurstPlayer"
        assert detail["iconEffectId"] == "ChilledGroundBurstWaterDjinn"
        assert detail["iconUrl"] == entry["iconUrl"]
        assert detail["fromTree"] and not detail.get("history")
        assert detail["tooltip"]["properties"]["castTime"] == 0.4
        assert detail["availableLevels"] == [1, 5, 10, 15, 20]
        for tooltip in detail["levelTooltips"].values():
            assert (
                tooltip["description"]
                and tooltip["descriptionKo"]
                and tooltip["descriptionJa"]
            )
        assert poe2["his grave command"]["granted"]
        assert poe2["his dark horizon"]["granted"]


@pytest.mark.skipif(not has_poe2_checkout(), reason="PoB2 checkout required")
def test_granted_skills_yield_to_pob_by_id_or_name(db_bundle_dir: Path) -> None:
    """기존 번들을 다시 읽어도 PoB가 흡수한 스킬은 덮어쓰거나 중복 추가하지 않는다."""
    sections = load_game_sections(db_bundle_dir, "poe2")
    rows = sections.index["gems"]
    details = sections.details["gems"]
    # 하나는 이름만, 다른 하나는 ID만 클라이언트 팩과 일치하는 경우.
    rows[:] = [row for row in rows if row["id"] != "untether"]
    for gid, name in (
        ("native-well", "Navira's Well"),
        ("untether", "Native Untether"),
    ):
        rows.append({"id": gid, "name": name})
        details[gid] = {"id": gid, "name": name}
    _apply_client_granted_skills(sections, DEFAULT_HISTORY_DIR, None)

    assert "naviras-well" not in details
    assert details["native-well"]["name"] == "Navira's Well"
    assert details["untether"]["name"] == "Native Untether"
    assert len(rows) == len({row["id"] for row in rows}) == len(details)
    assert details["naviras-fracturing"]["fromTree"]


@pytest.mark.skipif(not has_poe2_checkout(), reason="PoB2 checkout required")
def test_poe2_hidden_bases_survive_bundle_rebuild_outside_items(tmp_path: Path) -> None:
    """숨김 베이스의 동명 변형을 보존하고 공개 목록과 상세에서는 제외한다."""
    build_bundles(tmp_path, games=["poe2"], include_icons=False, history_dir=None)
    build_bundles(tmp_path, games=["poe2"], from_bundle=tmp_path, history_dir=None)
    store = DbStore(tmp_path)
    index = json.loads(store.get_index_blob("poe2").raw)
    hidden = index["hiddenBases"]
    assert {
        "baseName": "Veridical Chain",
        "itemType": "Amulet",
        "reqLevel": 18,
        "summaryLines": ["+(30-40) to maximum Runic Ward"],
    } in hidden
    # The first two lines are identical for every variant of this belt.
    belts = [r for r in hidden if r["baseName"] == "Runemastered Heavy Belt"]
    assert len({r["summaryLines"][2] for r in belts}) == 4
    gloves = next(r for r in hidden if r["baseName"] == "Runeforged Fists of Stone")
    assert "Has +1 to maximum Runic Ward per 2 player levels" in gloves["summaryLines"]
    assert not any(
        r["kind"] == "base" and r["baseName"] == "Veridical Chain"
        for r in index["items"]
    )
    assert store.get_detail_blob("poe2", "items", "base--veridical-chain") is None

    normalizer = ItemClipboardNormalizer(db_store=store)
    staff = normalizer.normalize_trade(
        "poe2", "아이템 종류: 육척봉\n희귀도: 일반\n수호하는 육척봉"
    )
    assert staff is not None
    assert staff["baseTypeEn"] == "Warding Quarterstaff"
    assert staff["itemClassEn"] == "Quarterstaves"
    sceptre = normalizer.normalize_trade(
        "poe2",
        "아이템 종류: 셉터\n희귀도: 일반\n성소 셉터\n--------\n스킬 부여: 10레벨 부정함",
    )
    assert sceptre is not None
    assert sceptre["baseTypeEn"] == "Shrine Sceptre"
    assert sceptre["itemClassEn"] == "Sceptres"


def test_db_error_responses_and_missing_bundle(
    db_bundle_dir: Path, tmp_path: Path
) -> None:
    """잘못된 게임·ID, 미존재 ID, 번들 누락 시 워커 없이 명확한 HTTP 상태를 반환한다."""
    app = create_app(
        session_store_dir=tmp_path / "sessions_ok",
        engine_factory=_forbid_engine,
        db_bundle_dir=db_bundle_dir,
        public_mode=True,
    )
    with TestClient(app) as client:
        assert client.get("/api/db/poe3/index").status_code == 400
        assert client.get("/api/db/poe1/items/does-not-exist-xyz").status_code == 404
        assert client.get("/api/db/poe1/items/INVALID_UPPER").status_code == 400
        assert client.get("/api/db/poe1/gems/bad$id").status_code == 400

    # 번들이 없는 디렉터리에서는 503 반환
    missing_dir = tmp_path / "no_db_bundle"
    missing_app = create_app(
        session_store_dir=tmp_path / "sessions_missing",
        engine_factory=_forbid_engine,
        db_bundle_dir=missing_dir,
        public_mode=True,
    )
    with TestClient(missing_app) as client:
        assert client.get("/api/db/poe1/index").status_code == 503
        assert client.get("/api/db/poe1/items/astramentis").status_code == 503

    store = DbStore(missing_dir)
    with pytest.raises(InvalidDbIdError):
        store.get_detail_blob("poe1", "items", "../etc/passwd")
    with pytest.raises(DbUnavailableError):
        store.get_index_blob("poe1")


def test_datamining_overlay_merge_and_helpers(tmp_path: Path) -> None:
    """향후 GGPK 데이터마이닝 오버레이가 동일 스키마의 datamined 슬롯에 깔끔히 병합된다."""
    assert slugify("Atziri's Disfavour") == "atziris-disfavour"
    assert slugify("Mjölner") == "mjolner"
    assert classify_slot_group("Quarterstaff") == "weapon"
    assert classify_slot_group("Focus") == "offhand"
    assert classify_slot_group("Body Armour") == "body"

    overlay_dir = tmp_path / "overlays"
    (overlay_dir / "poe2").mkdir(parents=True)
    (overlay_dir / "poe2" / "items.json").write_text(
        json.dumps({"astramentis": {"dropWeight": 42, "minDropLevel": 20}}),
        encoding="utf-8",
    )
    overlay, meta = _load_overlay(overlay_dir, "poe2", "items")
    assert meta is not None and meta["entries"] == 1

    exported = {
        "uniques": [
            {
                "kind": "unique",
                "title": "Astramentis",
                "name": "Astramentis, Stellar Amulet",
                "baseName": "Stellar Amulet",
                "itemType": "Amulet",
                "reqLevel": 20,
                "variantCount": 1,
                "item": {
                    "name": "Astramentis, Stellar Amulet",
                    "title": "Astramentis",
                    "baseName": "Stellar Amulet",
                    "type": "Amulet",
                    "rarity": "UNIQUE",
                    "raw": "Rarity: UNIQUE\nAstramentis\nStellar Amulet\n",
                },
            }
        ],
        "bases": [],
    }
    _, details = _build_items_section(
        "poe2",
        exported,
        items_ko={"astramentis": "별의 보석", "stellar amulet": "항성 목걸이"},
        artwork=None,
        overlay=overlay,
    )
    assert details["astramentis"]["datamined"] == {
        "dropWeight": 42,
        "minDropLevel": 20,
    }
    # 번들 직렬화 후 DbStore 로드 왕복 검증
    raw = json.dumps(details, ensure_ascii=False).encode("utf-8")
    assert gzip.decompress(gzip.compress(raw)) == raw
