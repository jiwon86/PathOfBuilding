"""Exercise the operator boundary and real bundle files with isolated external sources."""

from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import socket
from threading import Event
import time
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from pob_ai.web import admin_update_watch as watch, create_app
from pob_ai.web.auth_api import AUTH_COOKIE_NAME
from pob_ai.web.auth_store import AuthStore, DEFAULT_ADMIN_EMAILS
from pob_ai.web.db_store import DbStore

_ORIGIN = "https://testserver"
_WATCH = "/api/admin/update-watch"


def _entry(name: str) -> dict:
    return {"name": name, "flags": {"unique": True}, "type": "Titan Mitts"}


@pytest.fixture
def sources(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    for name in (
        "POB_UPDATE_WATCH_ENABLED",
        "POB_UPDATE_WATCH_INTERVAL_SEC",
        "POB_UPDATE_WATCH_WEBHOOK_URL",
        "POB_UPDATE_WATCH_GITHUB_TOKEN",
        "GITHUB_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    for game in ("poe1", "poe2"):
        directory = tmp_path / "db" / game
        directory.mkdir(parents=True)
        names = [
            "Byrnabas",
            "Mjolner",
            "Horns of Bynden",
            "Splinter of Lorrata",
            "Safrin's Resolve",
        ]
        raw = json.dumps(
            {"game": game, "items": [{"kind": "unique", "name": s} for s in names]}
        ).encode()
        (directory / "index.json.gz").write_bytes(gzip.compress(raw))
        (directory / "manifest.json").write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "game": game,
                    "sourceRevision": "a" * 40,
                    "pobVersion": "0.26.0",
                    "treeVersion": "1_0",
                    "files": {
                        "index": {
                            "file": "index.json.gz",
                            "bytes": len(raw),
                            "sha256": sha256(raw).hexdigest(),
                        }
                    },
                    "counts": {"items": len(names), "gems": 100, "socketables": 5},
                    "iconCoverage": {"totalMissing": 0, "totalBlank": 0},
                    "exportErrors": [],
                }
            ),
            encoding="utf-8",
        )
    overlay = tmp_path / "overlay.lua"
    overlay.write_text(
        'return {{title="Byrnabas",base="Iron Ring"},{title="Mjolner",base="Hammer"}}',
        encoding="utf8",
    )
    monkeypatch.setattr(watch, "_OVERLAY", overlay)
    official = tmp_path / "upstream/src/Data/Uniques"
    official.mkdir(parents=True)
    (official / "ring.lua").write_text(
        "return {[[Byrnabas\nWrong Ring\n]]}", encoding="utf8"
    )
    monkeypatch.setenv("POB2_REPO_ROOT", str(tmp_path / "upstream"))
    sample = SimpleNamespace(
        official=official,
        calls=[],
        sent=[],
        tag="v0.26.0",
        dev="a" * 40,
        note=100,
        cdn="3.30.0.1.2",
        poe2_cdn="https://patch-poe2.poecdn.com/1.0.0.4/",
        poe2_mirror="1.0.0.4",
        poe1_trade=[_entry("Mjolner")],
        repoe={"poe1": [], "poe2": []},
        down=False,
        trade=[
            _entry(name)
            for name in (
                "Brynabas",
                "Mjölner",
                "Horns of Brynden",
                "Splinter of Loratta",
                "Sekhema's Resolve Fire",
                "Sekhema's Resolve",
                "INCOMPLETE",
            )
        ],
    )

    def get(host, path):
        sample.calls.append(path)
        if host == "ggpk.exposed":
            assert path == "/version?poe=2"
            if sample.poe2_cdn is None:
                raise TimeoutError
            return sample.poe2_cdn.encode()
        if host == "repoe-fork.github.io":
            assert path == "/poe2/version.txt"
            return sample.poe2_mirror.encode()
        if host == "api.github.com":
            if path.endswith("/releases/latest"):
                return json.dumps(
                    {"tag_name": sample.tag, "published_at": "2026-12-15T00:00:00Z"}
                ).encode()
            return json.dumps(
                {
                    "sha": sample.dev,
                    "commit": {
                        "committer": {"date": "2026-12-15T00:00:00Z"},
                        "message": "new commit\nsecond line",
                    },
                }
            ).encode()
        assert host == "www.pathofexile.com"
        return (
            "".join(
                f'<a href="/forum/view-thread/{n}">Patch &amp; {n}</a>'
                for n in range(sample.note, sample.note - 7, -1)
            )
        ).encode()

    def fetch(url):
        sample.calls.append(url)
        if "repoe" in url:
            names = sample.repoe["poe2" if "/poe2/" in url else "poe1"]
            return {
                "0": {"name": "Mjolner", "item_class": "Mace"},
                "1": {"name": "Alt", "item_class": "Mace", "is_alternate_art": True},
                "2": {"name": "Not equipment", "item_class": "HeistContract"},
                **{name: {"name": name, "item_class": "Sword"} for name in names},
            }
        if "trade2" in url and sample.down:
            raise OSError("third party diagnostic must not be exposed")
        return {
            "result": [
                {
                    "id": "armour",
                    "entries": sample.trade if "trade2" in url else sample.poe1_trade,
                },
                {"id": "map", "entries": [_entry("Map")]},
                {"id": "relic", "entries": [_entry("Relic")]},
            ]
        }

    def cdn():
        if not sample.cdn:
            raise TimeoutError
        return {
            "version": sample.cdn,
            "url": f"https://poe.gdn.gamecdn.net/live/patch/{sample.cdn}/",
        }

    monkeypatch.setattr(watch, "_get", get)
    monkeypatch.setattr(watch, "fetch_json", fetch)
    monkeypatch.setattr(watch, "_poe1_cdn_patch", cdn)
    monkeypatch.setattr(
        watch, "_notify", lambda target, payload: sample.sent.append(payload)
    )
    return sample


def _monitor(path: Path, public=False):
    return watch.RemoteUpdateMonitor(
        data_dir=path, db_store=DbStore(bundle_dir=path / "db"), public_mode=public
    )


def test_poe2_cdn_validated_mirror_and_delta_after_outage(
    sources, tmp_path, monkeypatch
):
    monkeypatch.setattr(watch, "_COOLDOWN", 0)
    monitor = _monitor(tmp_path)
    first = monitor.check()
    assert first["games"]["poe2"]["cdnPatch"] == {
        "version": "1.0.0.4",
        "url": sources.poe2_cdn,
        "error": None,
    }
    assert "/poe2/version.txt" not in sources.calls
    assert first["recommendedCommands"]["i18nSyncCdn"] == (
        "python pob_ai/scripts/sync_client_data.py sync --game poe2 --targets i18n --from-cdn"
    )
    sources.poe2_cdn = "https://patch-poe2.poecdn.com.example.org/2.0.0.1/"
    mirror = monitor.check()
    assert "/poe2/version.txt" in sources.calls
    assert mirror["games"]["poe2"]["cdnPatch"] == first["games"]["poe2"]["cdnPatch"]
    assert not mirror["alerts"]
    sources.poe2_cdn = None
    sources.poe2_mirror = "1.0.0.5/../../admin"
    failed = monitor.check()
    cdn = failed["games"]["poe2"]["cdnPatch"]
    assert cdn["error"] and cdn["version"] is None and cdn["url"] is None
    assert not failed["alerts"]
    sources.poe2_mirror = "1.0.0.5\n"
    changed = _monitor(tmp_path).check()
    assert changed["games"]["poe2"]["cdnPatch"] == {
        "version": "1.0.0.5",
        "url": "https://patch-poe2.poecdn.com/1.0.0.5/",
        "error": None,
    }
    [alert] = changed["alerts"]
    assert alert["game"] == "poe2" and alert["kind"] == "cdn_patch" and alert["isNew"]
    sources.poe2_cdn = "https://patch-poe2.poecdn.com/1.0.0.5/"
    assert not _monitor(tmp_path).check()["alerts"]


def test_known_exclusions_preserve_new_mismatches_and_saved_baseline(
    sources, tmp_path, monkeypatch
):
    monkeypatch.setattr(watch, "_COOLDOWN", 0)
    monitor = _monitor(tmp_path)
    assert monitor.check()["status"] == "ok"
    # A deployment can already have an older format-1 file with no exclusion keys.
    path = tmp_path / "update_watch_state.json"
    saved = json.loads(path.read_bytes())
    for game in saved["games"].values():
        remote = game["remoteUniques"]
        for key in list(remote):
            if "Excluded" in key:
                del remote[key]
    del saved["baseline"]["poe2"]["cdn"]
    path.write_text(json.dumps(saved), encoding="utf-8")
    monitor = _monitor(tmp_path)
    assert monitor.snapshot()["status"] == "ok"
    sources.poe1_trade += [
        _entry("Demigod’s Triumph"),
        _entry("Talisman of the Victor"),
    ]
    sources.repoe["poe1"] = [
        "Angler's Plait",
        "The Wellhook",
        "Broadstroke",
        "Deshret's Vise",
        "Hellbringer",
        "Tipua Kaikohuru",
    ]
    sources.trade += [_entry("Demigod's Virtue"), _entry("The Dancing Dervish")]
    sources.repoe["poe2"] = [
        "Echo of Kalandra",
        "Gatecrasher",
        "Graveturn Bell",
        "Requiem",
        "Silver Wolves Heirloom",
        "Zalatl's Ire",
    ]
    result = monitor.check()
    assert result["status"] == "ok" and not result["alerts"]
    poe1 = result["games"]["poe1"]["remoteUniques"]
    poe2 = result["games"]["poe2"]["remoteUniques"]
    assert poe1["tradeExcludedCount"] == poe2["tradeExcludedCount"] == 2
    assert poe1["repoeExcludedCount"] == poe2["repoeExcludedCount"] == 6
    assert {r["reason"] for r in poe1["repoeExcludedSample"]} == {
        "낚시 이스터에그",
        "레거시·미출시",
    }
    assert poe2["tradeExcludedSample"][0] == {
        "name": "Demigod's Virtue",
        "baseType": "Titan Mitts",
        "category": "armour",
        "reason": "레이스 보상",
    }
    assert poe2["repoeExcludedSample"][0] == {
        "name": "Echo of Kalandra",
        "itemClass": "Sword",
        "reason": "미공개·미드랍",
    }
    for remote in (poe1, poe2):
        assert remote["tradeMissingCount"] == remote["repoeMissingCount"] == 0
    # A previously unreleased entry requires review once the trade API lists it.
    sources.trade += [_entry("Gatecrasher"), _entry("Demigod's New Ring")]
    sources.repoe["poe2"].append("New Unique")
    result = monitor.check()
    poe2 = result["games"]["poe2"]["remoteUniques"]
    assert poe2["tradeMissingCount"] == 2 and poe2["repoeMissingCount"] == 1
    assert {item["name"] for item in poe2["tradeMissingSample"]} == {
        "Gatecrasher",
        "Demigod's New Ring",
    }
    assert {a["id"] for a in result["alerts"] if a["isNew"]} == {
        "poe2:missing_uniques:trade",
        "poe2:missing_uniques:repoe",
    }
    assert _monitor(tmp_path).check()["summary"]["newAlertCount"] == 0


def test_persistent_delta_recovery_and_retirement(sources, tmp_path, monkeypatch):
    wall = [time.time()]
    monkeypatch.setattr(watch, "time", SimpleNamespace(time=lambda: wall[0]))
    url = "https://alerts.example/hook?key=private"
    monkeypatch.setenv("POB_UPDATE_WATCH_WEBHOOK_URL", url)
    monitor = _monitor(tmp_path)
    assert monitor.summary()["status"] == "never_run" and not sources.calls
    first = monitor.check()
    assert first["status"] == "ok" and not sources.sent
    poe2 = first["games"]["poe2"]
    assert poe2["overlay"] == {"count": 2, "retiredCandidates": []}
    assert (
        len(poe2["patchNotes"]) == 5 and poe2["patchNotes"][0]["title"] == "Patch & 100"
    )
    assert poe2["remoteUniques"]["tradeMissingCount"] == 0
    assert poe2["health"]["gems"] == 100
    path = tmp_path / "update_watch_state.json"
    saved = path.read_bytes()
    assert url not in json.dumps(first) and b"key=private" not in saved
    monitor = _monitor(tmp_path)
    assert monitor.snapshot()["games"] == first["games"]
    with pytest.raises(watch.WatchCooldown):
        monitor.check()
    assert path.read_bytes() == saved
    sources.trade.append(_entry("Caged Mammoth"))
    sources.dev = "b" * 40
    sources.tag = "v0.27.0"
    sources.note += 1
    sources.cdn = "3.30.0.9.2"
    (sources.official / "Generated.lua").write_text(
        'local item = {"Mjolner", "Hammer"}\ntable.insert(data.uniques.generated, table.concat(item,"\\n"))',
        encoding="utf8",
    )
    wall[0] += 31
    result = monitor.check()
    assert result["status"] == "attention"
    assert result["games"]["poe2"]["upstream"]["updateAvailable"]
    assert result["games"]["poe2"]["overlay"]["retiredCandidates"] == ["Mjolner"]
    assert result["games"]["poe2"]["remoteUniques"]["tradeMissingSample"] == [
        {"name": "Caged Mammoth", "baseType": "Titan Mitts", "category": "armour"}
    ]
    expected = {
        "missing_uniques",
        "pob_release",
        "pob_commit",
        "patch_note",
        "cdn_patch",
        "overlay_retire",
    }
    assert {a["kind"] for a in result["alerts"] if a["isNew"]} == expected
    assert len(sources.sent) == 1
    payload = sources.sent[0]
    assert payload["content"] == payload["text"]
    assert "Caged Mammoth" in payload["content"] and len(payload["text"]) <= 1900
    assert payload["allowed_mentions"] == {"parse": []}
    assert (
        len(result["recentEvents"])
        == sources.sent[0]["newAlertCount"]
        == result["summary"]["newAlertCount"]
    )
    wall[0] += 31
    unchanged = monitor.check()
    assert unchanged["summary"]["newAlertCount"] == 0 and len(sources.sent) == 1
    assert unchanged["recentEvents"] == result["recentEvents"]
    wall[0] += 31
    sources.down = True
    sources.cdn = None
    outage = monitor.check()
    assert outage["status"] == "error" and "third party diagnostic" not in json.dumps(
        outage
    )
    assert outage["games"]["poe2"]["remoteUniques"]["tradeUniqueCount"] is None
    assert outage["games"]["poe1"]["cdnPatch"]["error"]
    assert sources.sent[-1]["newAlertCount"] == 1
    sources.down = False
    wall[0] += 31
    restored = monitor.check()
    assert (
        restored["status"] == "attention" and restored["summary"]["newAlertCount"] == 0
    )
    sources.trade[-1] = _entry("Different unique")
    wall[0] += 31
    replacement = monitor.check()
    assert (
        replacement["summary"]["newAlertCount"] == 1
        and "Different unique" in sources.sent[-1]["alerts"][0]["detail"]
    )


def test_commit_pending_until_deployment_and_broken_state_recovery(
    sources, tmp_path, monkeypatch
):
    wall = [time.time()]
    monkeypatch.setattr(watch, "time", SimpleNamespace(time=lambda: wall[0]))
    monitor = _monitor(tmp_path)
    assert monitor.check()["status"] == "ok"
    sources.dev = "d" * 40
    wall[0] += 31
    assert monitor.check()["summary"]["newAlertCount"] == 2
    wall[0] += 31
    current = _monitor(tmp_path).check()
    assert current["summary"]["newAlertCount"] == 0
    assert current["games"]["poe2"]["upstream"]["updateAvailable"]
    manifest = tmp_path / "db/poe2/manifest.json"
    info = json.loads(manifest.read_bytes())
    info["sourceRevision"] = sources.dev
    manifest.write_text(json.dumps(info), encoding="utf-8")
    wall[0] += 31
    assert not _monitor(tmp_path).check()["games"]["poe2"]["upstream"][
        "updateAvailable"
    ]
    path = tmp_path / "update_watch_state.json"
    saved = json.loads(path.read_bytes())
    saved["baseline"]["poe2"] = None
    path.write_text(json.dumps(saved), encoding="utf-8")
    restored = _monitor(tmp_path)
    assert restored.summary()["status"] == "error"
    assert restored.check()["status"] == "ok"
    assert _monitor(tmp_path).summary()["status"] == "ok"


@pytest.mark.parametrize("revision", ["d" * 40, "invalid"])
def test_image_revision_only_for_poe2_without_manifest_revision(
    sources, tmp_path, monkeypatch, revision
):
    monkeypatch.setenv("POE2_REVISION", revision)
    for game in ("poe1", "poe2"):
        manifest = tmp_path / "db" / game / "manifest.json"
        info = json.loads(manifest.read_bytes())
        info["sourceRevision"] = None
        manifest.write_text(json.dumps(info), encoding="utf8")
    games = _monitor(tmp_path).check()["games"]
    assert games["poe1"]["deployedRevision"] is None
    assert games["poe2"]["deployedRevision"] == (
        revision if len(revision) == 40 else None
    )


def test_scheduler_timeout_discards_late_response(sources, tmp_path, monkeypatch):
    started, release = Event(), Event()

    def slow():
        started.set()
        assert release.wait(5)
        raise TimeoutError

    monkeypatch.setattr(watch, "_poe1_cdn_patch", slow)
    monkeypatch.setattr(watch, "_STOP_TIMEOUT", 0.1)
    monkeypatch.setattr(watch, "_INITIAL_DELAY", 0)
    monitor = _monitor(tmp_path, public=True)
    monitor.start()
    try:
        assert started.wait(3)
        monitor.stop()
        assert monitor.summary()["checking"]
    finally:
        release.set()
    end = time.monotonic() + 4
    while monitor.summary()["checking"] and time.monotonic() < end:
        time.sleep(0.01)
    assert not monitor.summary()["checking"]
    assert not (tmp_path / "update_watch_state.json").exists()


def test_shutdown_waits_for_manual_check(sources, tmp_path, monkeypatch):
    entered, release = Event(), Event()

    def blocked():
        entered.set()
        assert release.wait(5)
        raise TimeoutError

    monkeypatch.setattr(watch, "_poe1_cdn_patch", blocked)
    monitor = _monitor(tmp_path)
    monitor.start()
    with ThreadPoolExecutor(2) as pool:
        running = pool.submit(monitor.check)
        assert entered.wait(3)
        try:
            stopped = pool.submit(monitor.stop)
            with pytest.raises(TimeoutError):
                stopped.result(timeout=0.1)
        finally:
            release.set()
        stopped.result(timeout=5)
        assert running.result()["status"] == "ok"
    assert not monitor.snapshot()["checking"]


def test_admin_only_origin_conflict_and_cooldown(sources, tmp_path, monkeypatch):
    started = Event()
    resume = Event()

    def slow_cdn():
        started.set()
        assert resume.wait(10)
        return {
            "version": "3.30.0.1",
            "url": "https://poe.gdn.gamecdn.net/live/patch/3.30.0.1/",
        }

    monkeypatch.setattr(watch, "_poe1_cdn_patch", slow_cdn)
    app = create_app(session_store_dir=tmp_path, db_bundle_dir=tmp_path / "db")
    store = AuthStore(tmp_path)
    with TestClient(app, base_url=_ORIGIN) as client:

        def post():
            return client.post(_WATCH + "/check", headers={"Origin": _ORIGIN})

        def login(email):
            user = store.upsert_google_user(
                google_sub=email, email=email, display_name="operator"
            )
            client.cookies.set(AUTH_COOKIE_NAME, store.create_session(user.user_id))

        assert client.get(_WATCH).status_code == post().status_code == 401
        login("non-admin@example.invalid")
        assert client.get(_WATCH).status_code == post().status_code == 403
        login(next(iter(DEFAULT_ADMIN_EMAILS)))
        assert (
            client.post(
                _WATCH + "/check", headers={"Origin": "https://other.example"}
            ).status_code
            == 403
        )
        response = client.get(_WATCH)
        assert response.headers["cache-control"] == "no-store"
        assert not response.json()["schedulerEnabled"]
        assert (
            client.get("/api/admin/overview").json()["updateWatchSummary"]
            == response.json()["summary"]
        )
        assert not sources.calls
        with ThreadPoolExecutor(1) as executor:
            first = executor.submit(post)
            try:
                assert started.wait(5)
                assert client.get(_WATCH).json()["checking"]
                assert post().status_code == 409
            finally:
                resume.set()
            result = first.result()
        assert result.status_code == 200 and result.json()["status"] == "ok"
        limited = post()
        assert (
            limited.status_code == 429
            and 1 <= int(limited.headers["Retry-After"]) <= 30
        )
        calls = len(sources.calls)
        assert (
            client.get("/api/admin/overview").json()["updateWatchSummary"]
            == result.json()["summary"]
        )
        assert len(sources.calls) == calls


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/private",
        "https://localhost/h",
        "https://127.0.0.1/h",
        "https://10.0.0.1/",
        "https://[::1]/",
        "https://[::ffff:127.0.0.1]/",
        "https://169.254.169.254/",
        "https://user:secret@example.org/h",
    ],
)
def test_reject_unsafe_webhook_urls(tmp_path, monkeypatch, url):
    monkeypatch.setenv("POB_UPDATE_WATCH_WEBHOOK_URL", url)
    result = _monitor(tmp_path).snapshot()
    assert not result["webhookConfigured"] and result["lastError"]
    assert url not in json.dumps(result)


def test_mixed_private_dns_is_rejected_before_connect(monkeypatch):
    replies = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
        for ip in ("8.8.8.8", "192.168.1.1")
    ]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: replies)
    monkeypatch.setattr(
        socket, "socket", lambda *args: pytest.fail("unexpected connection")
    )
    with pytest.raises(ValueError):
        watch._notify(("example.org", 443, "/hook"), {})


def test_public_schedule_and_explicit_disable(tmp_path, sources, monkeypatch):
    monitor = _monitor(tmp_path, public=True)
    monitor.start()
    try:
        view = monitor.snapshot()
        assert view["schedulerEnabled"] and view["intervalSec"] == 21600
        assert view["nextCheckAt"] and not sources.calls
    finally:
        monitor.stop()
    assert monitor.snapshot()["nextCheckAt"] is None
    monkeypatch.setenv("POB_UPDATE_WATCH_ENABLED", "0")
    assert not _monitor(tmp_path, public=True).snapshot()["schedulerEnabled"]
    monkeypatch.setenv("POB_UPDATE_WATCH_ENABLED", "1")
    monkeypatch.setenv("POB_UPDATE_WATCH_INTERVAL_SEC", "3600")
    monkeypatch.setattr(watch, "_INITIAL_DELAY", 0)
    scheduler = _monitor(tmp_path)
    scheduler.start()
    try:
        end = time.monotonic() + 6
        while not scheduler.summary()["lastCheckedAt"] and time.monotonic() < end:
            time.sleep(0.01)
        result = scheduler.snapshot()
        assert (
            result["status"] == "ok"
            and result["intervalSec"] == 3600
            and result["nextCheckAt"]
        )
    finally:
        scheduler.stop()
