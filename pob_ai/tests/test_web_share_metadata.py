"""Build share cards read public metadata without loading an editor or a snapshot."""

from contextlib import closing
from html import escape
from pathlib import Path
import sqlite3

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.games import GameId
from pob_ai.web import create_app
from pob_ai.web.session_store import SessionStore


_INDEX = Path(__file__).resolve().parents[1] / "web" / "ui" / "index.html"


def test_in_memory_card_escapes_names_and_tracks_edits_and_undo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("pob_ai.web.server.DEFAULT_SESSION_DIR", tmp_path)
    name = '빌드 "</title><script>bad()</script> & 테스트'
    app = create_app(ui_dist_dir=_INDEX.parent, public_mode=True)
    with TestClient(app) as client:
        created = client.post(
            "/api/sessions/new",
            json={"name": name, "className": "Witch", "level": 62},
        )
        assert created.status_code == 201, created.text
        state = created.json()
        sid = state["sessionId"]
        route, share = f"/api/sessions/{sid}", f"/b/{sid}"
        response = client.get(share)
        assert (
            response.status_code == 200
            and response.headers["cache-control"] == "no-store"
        )
        page = response.text
        title = f"[PoE 1] Lv.62 Witch · {escape(name)} — PoB Agent"
        assert page.count("<title>") == 1 and f"<title>{title}</title>" in page
        assert "<script>bad()" not in page
        for attr, prefix in (("property", "og"), ("name", "twitter")):
            assert page.count(f'{attr}="{prefix}:title"') == 1
            assert f'{attr}="{prefix}:title" content="{title}"' in page
            assert page.count(f'{attr}="{prefix}:description"') == 1
            assert f'{attr}="{prefix}:description" content="Combined DPS ' in page
        assert f"Life {state['stats']['Life']:,} · ES 0" in page
        assert f'property="og:url" content="https://pobagent.com{share}"' in page
        assert 'property="og:image"' in page
        assert (
            page.split("</head>")[1]
            == _INDEX.read_text(encoding="utf-8").split("</head>")[1]
        )
        edited = client.patch(route + "/character", json={"level": 90}).json()
        changed = client.get(share).text
        assert (
            "Lv.90 Witch" in changed and f"Life {edited['stats']['Life']:,}" in changed
        )
        client.post(route + "/undo").raise_for_status()
        assert client.get(share).text == page


def test_saved_card_does_not_boot_a_worker_touch_lru_or_decompress_xml(
    tmp_path: Path,
) -> None:
    with TestClient(
        create_app(ui_dist_dir=_INDEX.parent, session_store_dir=tmp_path)
    ) as client:
        state = client.post("/api/sessions/new", json={"level": 20}).json()
        sid = state["sessionId"]
        edited = client.patch(
            f"/api/sessions/{sid}/character", json={"level": 65}
        ).json()

    store = SessionStore(tmp_path)
    store.save(
        {
            "sessionId": "older-format",
            "game": "poe2",
            "name": "Legacy",
            "summary": {
                "level": 81,
                "className": "Sorceress",
                "ascendClassName": "Stormweaver",
            },
            "revision": 0,
            "createdAt": 1,
            "updatedAt": 1,
            "xml": "Private",
            "history": {},
        },
        expected_revision=None,
    )
    with closing(sqlite3.connect(tmp_path / "sessions.sqlite3")) as db, db:
        db.execute("UPDATE sessions SET snapshot = X'00' WHERE session_id = ?", (sid,))
    boots: list[GameId] = []

    def boot(game: GameId) -> Engine:
        boots.append(game)
        return Engine(game=game, workers=1)

    with TestClient(
        create_app(
            ui_dist_dir=_INDEX.parent, session_store_dir=tmp_path, engine_factory=boot
        )
    ) as client:
        original = client.get("/").text
        assert client.get("/b/missing").text == original
        legacy = client.get("/b/older-format").text
        assert "[PoE 2] Lv.81 Stormweaver" in legacy and "Combined DPS" not in legacy
        order = store.list_metadata()
        shared = client.get(f"/b/{sid}")
        assert (
            "Lv.65" in shared.text
            and f"Life {edited['stats']['Life']:,}" in shared.text
        )
        assert client.head(f"/b/{sid}").headers["content-length"] == shared.headers[
            "content-length"
        ]
        assert client.head(
            f"/b/{sid}", headers={"Accept-Encoding": "identity"}
        ).headers["content-length"] == str(len(shared.content))
        assert store.list_metadata() == order
        with closing(sqlite3.connect(tmp_path / "sessions.sqlite3")) as db, db:
            db.execute(
                "UPDATE sessions SET summary = 'bad json' WHERE session_id = ?", (sid,)
            )
        assert client.get(f"/b/{sid}").text == original
        assert not boots
