"""Compare on the native engine without changing or retaining the submitted build."""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.games import GameId
from pob_ai.web import create_app
from pob_ai.web.db_store import DbStore
from pob_ai.web.http_policy import ItemComparisonBudget
from pob_ai.web.item_assets import ItemAssets

_REQUIRES_POE2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)
_RING = (
    "Rarity: RARE\nPrivate Band\nIron Ring\n+57 to maximum Life\n"
    "+155% to Fire Resistance\n+2% to maximum Fire Resistance"
)
_KOREAN_RING = (
    "아이템 종류: 반지\n아이템 희귀도: 희귀\n죽음의 매듭\n루비 반지\n--------\n"
    "아이템 레벨: 83\n--------\n화염 저항 +25% (implicit)\n--------\n"
    "생명력 최대치 +37\n냉기 저항 +23%"
)
_KOREAN_RUNE_BOOTS = """아이템 종류: 장화
아이템 희귀도: 희귀
죽음의 매듭
철제 각반
--------
홈: S
--------
아이템 레벨: 83
--------
화염 저항 +14% (룬)
--------
화염 저항 +23%"""
_KOREAN_RUNE_DAGGER = """아이템 종류: 단검
희귀도: 희귀
희귀 단검
출혈 과다 단검
--------
홈: S
--------
아이템 레벨: 83
--------
물리 피해 16% 증가 (룬)"""
_KOREAN_QUARTERSTAFF = """아이템 종류: 육척봉
아이템 희귀도: 희귀
고통 주문
우아한 육척봉
--------
퀄리티: +20% (augmented)
물리 피해: 204-350 (augmented)
화염 피해: 59-97 (fire)
치명타 명중 확률: 12.00%
초당 공격 횟수: 1.35
홈: S S
--------
요구 사항: 레벨 58, 192 (augmented) 민첩, 77 (augmented) 지능
--------
아이템 레벨: 62
--------
연계를 총 10 소모한 후 순풍 1 획득 (implicit)"""
_ADVANCED_IRON_RING = """아이템 종류: 반지
아이템 희귀도: 희귀
룬 문자 손아귀
철제 반지
--------
요구 사항: 레벨 12
--------
아이템 레벨: 17
--------
{ 고정 속성 부여 — 피해, 물리, 공격 }
공격 시 물리 피해 1~4 추가
--------
{ 접두어 속성 부여 "윤이 나는" (등급: 8) — 피해, 물리, 공격 }
공격 시 물리 피해 2(2-3)~4(4-6) 추가
{ 접두어 속성 부여 "타닥대는" (등급: 7) — 피해, 원소, 번개, 공격 }
공격 시 번개 피해 1~21(16-22) 추가
{ 접두어 속성 부여 "충전된" (등급: 6) — 피해, 원소, 번개 }
번개 피해 9(8-12)% 증가
{ 접미어 속성 부여 "- 흡수" (등급: 6) — 마나 }
처치한 적 하나당 마나 2(2-3) 획득
{ 접미어 속성 부여 "- 새끼용" (등급: 8) — 원소, 화염, 저항 }
화염 저항 +8(6-10)%"""
_DARESSO = """아이템 종류: 갑옷
아이템 희귀도: 고유
다레소의 저항
검투사 방어구
--------
방어도: 595 (augmented)
회피: 542 (augmented)
--------
요구 사항: 레벨 58, 51 힘, 51 민첩
--------
아이템 레벨: 70
--------
{ 고정 속성 부여 }
적에게 명중당할 시 영광 1 생성
--------
{ 고유 속성 부여 — 방어도, 회피 }
방어도 및 회피 143(120-160)% 증가
{ 고유 속성 부여 — 능력치 }
힘 및 민첩 +20(10-20)
{ 고유 속성 부여 }
격분 충전을 소모할 때마다 다레소의 춤 1 획득
{ 고유 속성 부여 }
명중으로 피해를 받을 때 다레소의 춤 1 상실
{ 고유 속성 부여 }
원소 피해 명중을 튕겨낼 확률 5%당 해당 원소 피해에 적용되는 방어도의 비율 +5%
--------
다레소는 박자에 맞춰 움직이며 바르쿨의 분노를 피했다. 바르쿨은 도끼를
휘두르고 또 휘두르며 맹목적으로 전진하다 다레소의 함정에 빠졌다.
바르쿨은 투기장의 여느 야수들처럼 다레소에게 배가 갈렸고, 손에서 도끼를 떨어뜨렸다."""


def _artwork(directory: Path) -> ItemAssets:
    # Supply the external catalogue locally. The slot DTO itself has no images.
    def catalogue(_url: str, _limit: int) -> bytes:
        return b'{"ring":{"name":"Iron Ring","visual_identity":{"dds_file":"Art/2DItems/Rings/Basetypes/IronRing.dds"}}}'

    return ItemAssets(directory / "art", fetch_bytes=catalogue)


def _no_worker(_game: GameId) -> Engine:
    raise AssertionError("rejected comparison must not acquire a Lua worker")


@pytest.mark.parametrize("game", ["poe1", pytest.param("poe2", marks=_REQUIRES_POE2)])
def test_two_replacements_match_actual_equips_without_saving_input(
    game: GameId, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    workers: list[Engine] = []

    def start(g: GameId) -> Engine:
        engine = Engine(game=g, workers=1)
        workers.append(engine)
        return engine

    app = create_app(
        session_store_dir=tmp_path, item_assets=_artwork(tmp_path), engine_factory=start
    )
    with TestClient(app) as client:
        session = client.post("/api/sessions/new", json={"game": game, "level": 62})
        assert session.status_code == 201, session.text
        route = f"/api/sessions/{session.json()['sessionId']}"
        for i, life in enumerate((10, 30), 1):
            equipped = client.post(
                route + "/items/equip",
                json={
                    "slot": f"Ring {i}",
                    "raw": f"Rarity: RARE\nOld Band {i}\nIron Ring\n+{life} to maximum Life",
                },
            )
            assert equipped.status_code == 200, equipped.text

        old = client.get(route).json()
        revision = old["history"]["revision"]
        xml = client.get(route + "/export").json()["xml"]
        native = workers[0]
        native_revision = native.revision
        # Explicit opt-in is a positive control for the private input cache check.
        url = route + "/items/compare-slots"
        cached = client.post(
            url,
            json={
                "raw": _RING.replace("Private", "Public"),
                "noInputCache": False,
                "maxSlots": 1,
            },
        )
        assert cached.status_code == 200, cached.text
        assert [r["slot"] for r in cached.json()["results"]] == ["Ring 1"]
        cache = dict(native._batches.cache)
        assert "Public Band" in repr(cache)

        response = client.post(url, json={"raw": _RING, "expectedRevision": revision})
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        result = response.json()
        assert "rawText" not in response.text
        assert result["game"] == game and result["revision"] == revision
        assert result["treeVersion"] == native.summary()["treeVersion"]
        assert result["normalization"]["normalizedRaw"] == _RING
        first, second = result["results"]
        assert (
            result["candidateSlots"]
            == [first["slot"], second["slot"]]
            == ["Ring 1", "Ring 2"]
        )
        assert first["before"] == second["before"]
        assert first["delta"]["life"] > second["delta"]["life"] > 0
        assert first["resistGap"]["before"]["fire"]["missing"] > 0
        assert first["resistGap"]["after"]["fire"]["overCap"] > 0

        mixed = client.post(url, json={"raw": _RING, "slots": ["Gloves", "Ring 2"]})
        assert mixed.status_code == 200, mixed.text
        rejected, valid = mixed.json()["results"]
        assert not rejected["ok"] and rejected["errorCode"] == "invalid_slot"
        assert rejected["after"] is None and rejected["resistGap"] is None
        assert valid == second
        assert len(workers) == 1
        assert native.revision == native_revision and native._batches.cache == cache
        assert "Private Band" not in caplog.text
        assert client.get(route + "/export").json()["xml"] == xml
        current = client.get(route).json()
        assert current["history"] == old["history"] and current["slots"] == old["slots"]

        with native.isolated_copy(workers=1) as actual:
            for i, row in enumerate((first, second), 1):
                assert row["ok"] and not row["displaced"]
                assert row["item"] == {
                    "name": "Private Band",
                    "base": "Iron Ring",
                    "rarity": "RARE",
                }
                assert row["currentItem"]["name"] == f"Old Band {i}"
                actual.load_xml(xml)
                actual.equip(row["slot"], raw=_RING)
                stats = actual.evaluate("all")["stats"]
                assert row["after"]["life"] == stats["Life"]
                assert row["after"]["fireRes"] == stats["FireResist"]
                for element in ("Fire", "Cold", "Lightning", "Chaos"):
                    assert row["resistGap"]["after"][element.lower()] == {
                        "missing": stats[f"Missing{element}Resist"],
                        "overCap": stats[f"{element}ResistOverCap"],
                    }

    # A cold, persisted session must reject a stale request before rehydration.
    with TestClient(
        create_app(session_store_dir=tmp_path, engine_factory=_no_worker)
    ) as cold:
        conflict = cold.post(url, json={"raw": _RING, "expectedRevision": revision - 1})
        assert (
            conflict.status_code == 409 and conflict.json()["code"] == "stale_revision"
        )


def test_displaced_gear_and_unsupported_mods_are_visible_without_equipping(
    tmp_path: Path,
) -> None:
    with TestClient(
        create_app(session_store_dir=tmp_path, item_assets=_artwork(tmp_path))
    ) as client:
        session = client.post("/api/sessions/new", json={"game": "poe1"})
        route = f"/api/sessions/{session.json()['sessionId']}"
        old = client.post(
            route + "/items/equip",
            json={"slot": "Weapon 2", "raw": "Rarity: NORMAL\nYew Spirit Shield"},
        )
        assert old.status_code == 200, old.text
        xml = client.get(route + "/export").json()["xml"]
        compare = route + "/items/compare-slots"
        rod = client.post(compare, json={"raw": "Rarity: NORMAL\nFishing Rod"})
        assert rod.status_code == 200, rod.text
        (weapon,) = rod.json()["results"]
        assert weapon["ok"] and weapon["displaced"] == ["Weapon 2"]
        mod = "Item sells for much more to vendors"
        raw = f"Rarity: Rare\nNew Band\nIron Ring\n--------\n{mod} (implicit)\n--------\n+50 to maximum Life"
        response = client.post(compare, json={"raw": raw})
        assert response.status_code == 200, response.text
        report = response.json()["normalization"]
        assert report["status"] == "partial"
        assert report["unresolvedLines"] == [mod + " (implicit)"]
        assert report["lines"][4]["status"] == "unknown"
        assert client.get(route + "/export").json()["xml"] == xml


@_REQUIRES_POE2
def test_both_routes_normalize_korean_and_reject_unresolved_stats(
    tmp_path: Path,
) -> None:
    app = create_app(session_store_dir=tmp_path, item_assets=_artwork(tmp_path))
    with TestClient(app) as client:
        session = client.post("/api/sessions/new", json={"game": "poe2"})
        route = f"/api/sessions/{session.json()['sessionId']}/items/compare"
        multi = client.post(route + "-slots", json={"raw": _KOREAN_RING})
        assert multi.status_code == 200, multi.text
        normalization = multi.json()["normalization"]
        assert normalization["status"] == "ok" and normalization["detectedLang"] == "ko"
        single = client.post(route, json={"itemText": _KOREAN_RING})
        assert single.status_code == 200, single.text
        assert single.json()["item"]["rawText"] == normalization["normalizedRaw"]
        assert single.json()["item"]["unsupportedLines"] == []
        assert single.json()["delta"] == multi.json()["results"][0]["delta"]
        assert (
            single.json()["delta"]["fireRes"] == 25
            and single.json()["delta"]["coldRes"] == 23
        )
        for suffix, key in (("", "itemText"), ("-slots", "raw")):
            invalid = client.post(
                route + suffix, json={key: _KOREAN_RING + "\n미확인 효과 99%"}
            )
            assert (
                invalid.status_code == 400
                and invalid.headers["cache-control"] == "no-store"
            )
            error = invalid.json()
            assert error["code"] == "item_normalization_blocked"
            assert error["details"]["normalization"]["unresolvedLines"] == [
                "미확인 효과 99%"
            ]


@_REQUIRES_POE2
@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_korean_runes_match_comparisons_and_survive_equip(tmp_path: Path) -> None:
    app = create_app(session_store_dir=tmp_path, item_assets=_artwork(tmp_path))
    with TestClient(app) as client:
        session = client.post("/api/sessions/new", json={"game": "poe2"}).json()
        route = f"/api/sessions/{session['sessionId']}"
        items = route + "/items/"
        rune = "화염 저항 +14% (룬)"
        bonded = _KOREAN_RUNE_BOOTS.replace(
            rune,
            rune + "\n결속됨: 생명력 최대치 +20 (룬)\n결속됨: 마나 최대치 +20 (룬)",
        )
        advanced = _KOREAN_RUNE_BOOTS.replace(rune, "{ 룬 속성 부여 }\n화염 저항 +14%")
        for raw in (_KOREAN_RUNE_BOOTS, advanced, bonded):
            single = client.post(items + "compare", json={"itemText": raw})
            assert single.status_code == 200, single.text
            item = single.json()["item"]
            assert item["runes"] == ["Desert Rune"]
            assert item["explicits"] == ["+23% to Fire Resistance"]
            assert not item["unsupportedLines"]
            multi = client.post(items + "compare-slots", json={"raw": raw})
            assert multi.status_code == 200, multi.text
            report = multi.json()
            assert report["normalization"]["status"] == "ok"
            assert "runeLines" not in report["normalization"]
            (row,) = report["results"]
            assert row["ok"] and row["slot"] == "Boots"
            assert row["delta"] == single.json()["delta"]
            assert row["delta"]["fireRes"] == 37
            assert row["delta"]["life"] == 0

        equipped = client.post(items + "equip", json={"slot": "Boots", "raw": bonded})
        assert equipped.status_code == 200, equipped.text
        state = equipped.json()
        boots = next(s["item"] for s in state["slots"] if s["name"] == "Boots")
        assert boots["runes"] == ["Desert Rune"]
        assert state["stats"]["FireResist"] - session["stats"]["FireResist"] == 37
        xml = client.get(route + "/export").json()["xml"]
        # Native parsing can silently ignore an unmatched or conflicting rune.
        for invalid in (
            _KOREAN_RUNE_BOOTS.replace("+14%", "+21%"),
            bonded.replace("생명력 최대치 +20", "생명력 최대치 +25"),
            _KOREAN_RUNE_BOOTS.replace("홈: S", "홈: S S").replace(
                rune, rune + "\n냉기 저항 +23% (룬)"
            ),
        ):
            for endpoint, payload in (
                ("compare", {"itemText": invalid}),
                ("compare-slots", {"raw": invalid, "slots": ["Boots"]}),
                ("equip", {"slot": "Boots", "raw": invalid}),
            ):
                rejected = client.post(items + endpoint, json=payload)
                assert rejected.status_code == 400, rejected.text
                assert "룬" in rejected.json()["error"]
        current = client.get(route).json()
        assert current["history"] == state["history"]
        assert current["slots"] == state["slots"]
        assert client.get(route + "/export").json()["xml"] == xml


@_REQUIRES_POE2
@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_korean_quarterstaff_on_both_comparison_routes_and_equip(
    tmp_path: Path,
) -> None:
    app = create_app(session_store_dir=tmp_path, item_assets=_artwork(tmp_path))
    with TestClient(app) as client:
        session = client.post("/api/sessions/new", json={"game": "poe2"}).json()
        items = f"/api/sessions/{session['sessionId']}/items/"
        single = client.post(items + "compare", json={"itemText": _KOREAN_QUARTERSTAFF})
        assert single.status_code == 200, single.text
        item = single.json()["item"]
        assert item["base"] == "Graceful Quarterstaff"
        assert item["runeSockets"] == 2 and item["itemLevel"] == 62
        tailwind = "Gain 1 Tailwind after expending a total of 10 Combo"
        assert item["implicits"] == [tailwind]
        assert tailwind in item["unsupportedLines"]
        multi = client.post(items + "compare-slots", json={"raw": _KOREAN_QUARTERSTAFF})
        assert multi.status_code == 200, multi.text
        report = multi.json()
        assert report["normalization"] == single.json()["normalization"]
        assert report["normalization"]["status"] == "partial"
        assert (
            _KOREAN_QUARTERSTAFF.splitlines()[-1]
            in report["normalization"]["unresolvedLines"]
        )
        assert report["normalization"]["normalizedRaw"] == item["rawText"]
        (row,) = report["results"]
        assert row["ok"] and row["delta"] == single.json()["delta"]
        equipped = client.post(
            items + "equip", json={"slot": row["slot"], "raw": _KOREAN_QUARTERSTAFF}
        )
        assert equipped.status_code == 200, equipped.text
        staff = next(
            s["item"] for s in equipped.json()["slots"] if s["name"] == row["slot"]
        )
        assert staff["baseName"] == item["base"] and staff["runeSockets"] == 2


@_REQUIRES_POE2
@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_advanced_korean_iron_ring_on_both_comparison_routes(tmp_path: Path) -> None:
    app = create_app(session_store_dir=tmp_path, item_assets=_artwork(tmp_path))
    with TestClient(app) as client:
        session = client.post("/api/sessions/new", json={"game": "poe2"})
        route = f"/api/sessions/{session.json()['sessionId']}/items/compare"
        multi = client.post(route + "-slots", json={"raw": _ADVANCED_IRON_RING})
        assert multi.status_code == 200, multi.text
        report = multi.json()
        assert report["normalization"]["status"] == "ok"
        assert not report["normalization"]["unresolvedLines"]
        assert report["candidateSlots"] == ["Ring 1", "Ring 2"]
        single = client.post(route, json={"itemText": _ADVANCED_IRON_RING})
        assert single.status_code == 200, single.text
        item = single.json()["item"]
        assert item["rawText"] == report["normalization"]["normalizedRaw"]
        assert item["base"] == "Iron Ring"
        assert item["requirements"]["level"] == 12 and item["itemLevel"] == 17
        assert item["unsupportedLines"] == []
        assert item["implicits"] == ["Adds 1 to 4 Physical Damage to Attacks"]
        assert sorted(item["explicits"]) == sorted(
            [
                "Adds 2 to 4 Physical Damage to Attacks",
                "Adds 1 to 21 Lightning damage to Attacks",
                "9% increased Lightning Damage",
                "Gain 2 Mana per enemy killed",
                "+8% to Fire Resistance",
            ]
        )
        first, second = report["results"]
        assert first["ok"] and second["ok"]
        assert first["delta"] == second["delta"] == single.json()["delta"]
        assert first["delta"]["fireRes"] == 8 and first["delta"]["dps"] > 0


@_REQUIRES_POE2
@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_advanced_unique_reports_only_unmodelled_effects_on_both_routes(
    tmp_path: Path,
) -> None:
    workers: list[Engine] = []

    def start(game: GameId) -> Engine:
        engine = Engine(game=game, workers=1)
        workers.append(engine)
        return engine

    app = create_app(
        session_store_dir=tmp_path, item_assets=_artwork(tmp_path), engine_factory=start
    )
    with TestClient(app) as client:
        session = client.post("/api/sessions/new", json={"game": "poe2"})
        route = f"/api/sessions/{session.json()['sessionId']}/items/compare"
        multi = client.post(route + "-slots", json={"raw": _DARESSO})
        assert multi.status_code == 200, multi.text
        single = client.post(route, json={"itemText": _DARESSO})
        assert single.status_code == 200, single.text
        report = multi.json()["normalization"]
        assert single.json()["normalization"] == report
        assert report["status"] == "partial"
        lines = _DARESSO.splitlines()
        assert report["unresolvedLines"] == [lines[i] for i in (13, 20, 22, 24)]
        item = single.json()["item"]
        assert (
            item["title"] == "Daresso's Defiance" and item["base"] == "Gladiator Armour"
        )
        assert item["rawText"] == report["normalizedRaw"]
        assert len(item["unsupportedLines"]) == 4
        assert (
            item["properties"]["armour"] == 595 and item["properties"]["evasion"] == 542
        )
        (row,) = multi.json()["results"]
        assert row["ok"] and row["slot"] == "Body Armour"
        assert row["delta"] == single.json()["delta"]
        native = workers[0].what_if(
            [{"item": {"slot": row["slot"], "raw": item["rawText"]}}],
            stats=("Armour", "Evasion", "Str", "Dex"),
            no_input_cache=True,
        )
        before = native["base"]["stats"]
        after = native["results"][0]["stats"]
        assert {key: after[key] - before[key] for key in before} == {
            "Armour": 595,
            "Evasion": 542,
            "Str": 20,
            "Dex": 20,
        }


@_REQUIRES_POE2
@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_direct_korean_equip_and_blocked_paste_preserves_gear(tmp_path: Path) -> None:
    app = create_app(session_store_dir=tmp_path, item_assets=_artwork(tmp_path))
    with TestClient(app) as client:
        session = client.post("/api/sessions/new", json={"game": "poe2"}).json()
        route = f"/api/sessions/{session['sessionId']}"
        equip = route + "/items/equip"
        armour = client.post(equip, json={"slot": "Body Armour", "raw": _DARESSO})
        assert armour.status_code == 200, armour.text
        chest = next(
            s["item"] for s in armour.json()["slots"] if s["name"] == "Body Armour"
        )
        assert (
            chest["title"] == "Daresso's Defiance"
            and chest["baseName"] == "Gladiator Armour"
        )
        assert (
            chest["properties"]["armour"] == 595
            and chest["properties"]["evasion"] == 542
        )
        assert len(chest["unsupportedLines"]) == 4

        revision = armour.json()["history"]["revision"]
        ring = client.post(
            equip,
            json={"slot": "Ring 1", "raw": _KOREAN_RING, "expectedRevision": revision},
        )
        assert ring.status_code == 200, ring.text
        state = ring.json()
        assert state["history"]["revision"] == revision + 1
        band = next(s["item"] for s in state["slots"] if s["name"] == "Ring 1")
        assert band["baseName"] == "Ruby Ring" and not band["unsupportedLines"]
        assert state["stats"]["FireResist"] - armour.json()["stats"]["FireResist"] == 25
        assert state["stats"]["ColdResist"] - armour.json()["stats"]["ColdResist"] == 23

        xml = client.get(route + "/export").json()["xml"]
        invalid = _KOREAN_RING + "\n미확인 효과 99%"
        blocked = client.post(equip, json={"slot": "Ring 1", "raw": invalid})
        assert blocked.status_code == 400
        assert blocked.headers["cache-control"] == "no-store"
        assert blocked.json()["code"] == "item_normalization_blocked"
        report = blocked.json()["details"]["normalization"]
        assert report["status"] == "blocked" and report["normalizedRaw"] is None
        assert report["unresolvedLines"] == ["미확인 효과 99%"]
        current = client.get(route).json()
        assert (
            current["history"] == state["history"]
            and current["slots"] == state["slots"]
        )
        assert client.get(route + "/export").json()["xml"] == xml


@_REQUIRES_POE2
def test_equip_reports_broken_dictionary_only_for_korean_input(tmp_path: Path) -> None:
    database = tmp_path / "db"
    app = create_app(
        session_store_dir=tmp_path / "sessions",
        db_bundle_dir=database,
        item_assets=_artwork(tmp_path),
    )
    with TestClient(app) as client:
        session = client.post("/api/sessions/new", json={"game": "poe2"}).json()
        route = f"/api/sessions/{session['sessionId']}/items/equip"
        (database / "poe2").mkdir(parents=True)
        (database / "poe2" / "manifest.json").write_text("{}", encoding="utf-8")
        response = client.post(route, json={"slot": "Ring 1", "raw": _KOREAN_RING})
        assert response.status_code == 503 and response.json()["error"]
        english = client.post(route, json={"slot": "Ring 1", "raw": _RING})
        assert english.status_code == 200, english.text


def test_comparison_validation_and_shared_rate_budget(tmp_path: Path) -> None:
    app = create_app(session_store_dir=tmp_path, engine_factory=_no_worker)
    with TestClient(app) as client:
        single = "/api/sessions/missing/items/compare"
        multi = single + "-slots"
        invalid_inputs: list[dict[str, object]] = [
            {"raw": "\x00"},
            {"raw": "\ud801"},
            {"raw": True},
            {"statId": "untrusted"},
            {"slots": []},
            {"slots": ["A", "A"]},
            {"slots": ["A", "B", "C"]},
            {"slots": ["A", "B"], "maxSlots": 1},
            {"slots": [1]},
            {"maxSlots": True},
            {"maxSlots": 3},
            {"noInputCache": 1},
            {"expectedRevision": -1},
            {"expectedRevision": False},
        ]
        for invalid in invalid_inputs:
            response = client.post(multi, content=json.dumps({"raw": _RING, **invalid}))
            assert response.status_code == 400, response.text
        for url in (single, multi):
            assert client.post(url, content=b"x" * 65537).status_code == 413
        for _ in range(60):
            r = client.post(single, json={})
            if r.status_code == 429:
                break
            assert r.status_code == 400
        limited = client.post(multi, json={"raw": _RING})
        assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0


def test_comparison_admission_rejects_contention_and_releases_on_error() -> None:
    budget = ItemComparisonBudget(3)
    with pytest.raises(RuntimeError, match="interrupted"):
        with budget.admit("build", "ip", "user") as accepted:
            assert accepted
            with budget.admit("build", "other", None) as same_build:
                assert not same_build
            with budget.admit("another", "other", "user") as same_user:
                assert not same_user
            with budget.admit("other", "ip", None) as shared_ip:
                assert shared_ip
                with budget.admit("third", "ip", None) as full_ip:
                    assert not full_ip
                with budget.admit("third", "another", None) as full:
                    assert full
                    with budget.admit("fourth", "elsewhere", None) as over:
                        assert not over
            raise RuntimeError("interrupted")
    with budget.admit("build", "ip", "user") as again:
        assert again


@_REQUIRES_POE2
@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_korean_dual_wield_bloodletting_dagger_compares_both_hands_and_equips(
    tmp_path: Path,
) -> None:
    """2줄 고정 옵션을 가진 단검이 양손 비교(Weapon 1/2)와 보조무기 장착까지 통과한다."""
    raw = """아이템 종류: 단검
아이템 희귀도: 희귀
유황 파멸
출혈 과다 단검
--------
물리 피해: 13-34
번개 피해: 2-29 (lightning)
치명타 명중 확률: 19.05% (augmented)
초당 공격 횟수: 1.70
--------
요구 사항: 레벨 39, 46 민첩, 33 지능
--------
아이템 레벨: 42
--------
{ 고정 속성 부여 }
이 무기의 매복 명중이 준 피해의 29(21-37)%와 동일한
타락한 피를 명중 시 유발
--------
{ 접두어 속성 부여 "촉진시키는" (등급: 6) — 피해, 원소, 화염, 냉기, 번개 }
공격 스킬의 원소 피해 21(19-35)% 증가
{ 접두어 속성 부여 "타닥대는" (등급: 8) — 피해, 원소, 번개, 공격 }
번개 피해 2(1-2)~29(20-30) 추가
{ 접미어 속성 부여 "- 재난" (등급: 4) — 공격, 치명타 }
치명타 확률 27(27-36)% 증가
{ 접미어 속성 부여 "- 학생" (등급: 7) — 능력치 }
지능 +11(9-12)"""
    app = create_app(session_store_dir=tmp_path, item_assets=_artwork(tmp_path))
    with TestClient(app) as client:
        session = client.post(
            "/api/sessions/new", json={"game": "poe2", "level": 50}
        ).json()
        items = f"/api/sessions/{session['sessionId']}/items/"
        w1 = client.post(items + "equip", json={"slot": "Weapon 1", "raw": raw})
        assert w1.status_code == 200, w1.text
        multi = client.post(items + "compare-slots", json={"raw": raw})
        assert multi.status_code == 200, multi.text
        report = multi.json()
        # PoB2 엔진 자체가 매복 타락한 피 2줄 고정 옵션을 미지원으로 보고해 partial 경고를 보존한다.
        assert report["normalization"]["status"] == "partial"
        assert (
            "이 무기의 매복 명중이 준 피해의 29(21-37)%와 동일한"
            in report["normalization"]["unresolvedLines"]
        )
        assert report["candidateSlots"] == ["Weapon 1", "Weapon 2"]
        assert [row["slot"] for row in report["results"]] == ["Weapon 1", "Weapon 2"]
        assert all(row["ok"] for row in report["results"])
        w2 = client.post(items + "equip", json={"slot": "Weapon 2", "raw": raw})
        assert w2.status_code == 200, w2.text
        slots = {s["name"]: s.get("item") for s in w2.json()["slots"]}
        assert slots["Weapon 1"]["baseName"] == "Bloodletting Dagger"
        assert slots["Weapon 2"]["baseName"] == "Bloodletting Dagger"


@_REQUIRES_POE2
@pytest.mark.skipif(
    not DbStore().has_game("poe2"), reason="requires the published PoE2 DB bundle"
)
def test_inactive_rune_equip_keeps_comparisons_on_active_set(tmp_path: Path) -> None:
    app = create_app(session_store_dir=tmp_path, item_assets=_artwork(tmp_path))
    with TestClient(app) as client:
        created = client.post(
            "/api/sessions/new",
            json={
                "game": "poe2",
                "className": "Duelist",
                "ascendancy": "Master at Arms",
                "level": 90,
            },
        )
        assert created.status_code == 201, created.text
        route = f"/api/sessions/{created.json()['sessionId']}"
        items = route + "/items/"
        raw = _KOREAN_RUNE_DAGGER
        single = client.post(
            items + "compare", json={"slot": "Weapon 2 Swap", "itemText": raw}
        )
        assert single.status_code == 400 and single.json()["code"] == "invalid_slot"
        assert single.json()["details"]["candidateSlots"] == ["Weapon 1", "Weapon 2"]
        multi = client.post(
            items + "compare-slots", json={"slots": ["Weapon 2 Swap"], "raw": raw}
        )
        assert multi.status_code == 200, multi.text
        (row,) = multi.json()["results"]
        assert not row["ok"] and row["errorCode"] == "invalid_slot"
        assert multi.json()["candidateSlots"] == ["Weapon 1", "Weapon 2"]

        third = {"slot": "Weapon 2 Set 3", "raw": raw}
        locked = client.post(items + "equip", json=third)
        assert locked.status_code == 400 and locked.json()["code"] == "invalid_argument"
        for slot, active_set in (
            ("Weapon 2 Swap", 1),
            ("Weapon 2", 2),
            ("Weapon 2 Set 3", 2),
        ):
            if slot == "Weapon 2":
                switched = client.patch(
                    route + "/character", json={"activeWeaponSet": 2}
                )
                assert switched.status_code == 200, switched.text
            elif slot == "Weapon 2 Set 3":
                unlocked = client.post(route + "/tree/allocate", json={"nodeId": 50042})
                assert unlocked.status_code == 200, unlocked.text
            equipped = client.post(items + "equip", json={"slot": slot, "raw": raw})
            assert equipped.status_code == 200, equipped.text
            state = equipped.json()
            assert state["summary"]["activeWeaponSet"] == active_set
            entry = next(s for s in state["slots"] if s["name"] == slot)
            assert not entry["active"]
            assert entry["item"]["runes"] == ["Iron Rune"]
            assert "16% increased Physical Damage" in entry["item"]["runeModifiers"]

        # 비활성 슬롯에서도 룬 복원에 실패한 입력은 원래 장비를 바꾸면 안 된다.
        bad = client.post(
            items + "equip", json={"slot": "Weapon 2", "raw": raw.replace("16%", "99%")}
        )
        assert bad.status_code == 400 and "룬" in bad.json()["error"]
        assert client.get(route).json()["history"] == state["history"]


@_REQUIRES_POE2
def test_equip_slot_rejection_explains_offhand_and_logs_only_known_slot(
    tmp_path: Path,
) -> None:
    app = create_app(session_store_dir=tmp_path, item_assets=_artwork(tmp_path))
    with TestClient(app) as client:
        session = client.post("/api/sessions/new", json={"game": "poe2"}).json()
        url = f"/api/sessions/{session['sessionId']}/items/equip"
        raw = "Rarity: RARE\nPrivateClipboardName\nBloodletting Dagger"
        for main, reason, allowed in (
            ("Withered Wand", "off_hand_gear_only", ["Focus", "Sceptre", "Shield"]),
            ("Zealot Greathammer", "giants_blood_required", []),
        ):
            equipped = client.post(
                url, json={"slot": "Weapon 1", "raw": "Rarity: NORMAL\n" + main}
            )
            assert equipped.status_code == 200, equipped.text
            rejected = client.post(url, json={"slot": "Weapon 2", "raw": raw})
            assert (
                rejected.status_code == 400
                and rejected.json()["code"] == "invalid_slot"
            )
            assert rejected.json()["details"] == {
                "slot": "Weapon 2",
                "itemType": "Dagger",
                "mainHandSlot": "Weapon 1",
                "reasonCode": reason,
                "allowedItemTypes": allowed,
                "canDualWield": False,
                "giantsBlood": False,
            }
        wrong = client.post(url, json={"slot": "Boots", "raw": raw})
        assert wrong.json()["details"] == {"slot": "Boots", "itemType": "Dagger"}
        unknown = client.post(url, json={"slot": "PrivateSlot", "raw": raw})
        assert unknown.status_code == 400
        malformed = client.post(
            url, json={"slot": "Weapon 2 Swap", "raw": "Rarity: NORMAL\nPrivateBadBase"}
        )
        assert malformed.json()["code"] == "invalid_item_base"

    with closing(sqlite3.connect(tmp_path / "analytics.sqlite3")) as db:
        rows = db.execute(
            "SELECT code, message, detail_json FROM error_logs WHERE feature = 'item_equip' ORDER BY id"
        ).fetchall()
    assert "Private" not in str(rows)
    assert [
        json.loads(detail) for code, _, detail in rows if code == "invalid_slot"
    ] == [{"slot": "Weapon 2"}, {"slot": "Weapon 2"}, {"slot": "Boots"}]
    assert any(
        code == "invalid_item_base" and json.loads(detail) == {"slot": "Weapon 2 Swap"}
        for code, _, detail in rows
    )
