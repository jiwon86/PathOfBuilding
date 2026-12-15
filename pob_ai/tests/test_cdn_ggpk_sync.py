"""CDN 주소, 추출 기록, 캐시와 게임별 한국어 번들 게시 계약."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess

import pytest

from pob_ai.scripts import ggpk_runtime as runtime
from pob_ai.scripts import sync_client_data, sync_client_i18n as i18n
from pob_ai.scripts.sync_locale_bundle import install_release
from pob_ai.web import localization_io
from pob_ai.web.i18n_bundle import (
    DEFAULT_BUNDLE_DIR,
    I18nBundle,
    I18nBundleError,
    export_bundle,
)
from pob_ai.web.localization_io import publish_snapshot
from pob_ai.web.localization_local import LocalInputs


POE2_ROOT = "https://patch-poe2.poecdn.com/1.0.0.4/"


@pytest.mark.parametrize(
    "url",
    [
        "http://patch-poe2.poecdn.com/1.0.0.4/",
        "https://patch-poe2.poecdn.com.evil.invalid/1.0.0.4/",
        "https://patch-poe2.poecdn.com@127.0.0.1/1.0.0.4/",
        "https://patch.poecdn.com/1.0.0.4/",
        POE2_ROOT + "../1.0.0.3/",
        POE2_ROOT + "%2e%2e/",
        POE2_ROOT + "?url=https://invalid.example",
    ],
)
def test_cdn_rejects_noncanonical_game_roots(url: str) -> None:
    with pytest.raises(runtime.GgpkRuntimeError):
        runtime.validate_cdn_url("poe2", url)


def test_patch_handshake_and_version_provider_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch = "https://poe.gdn.gamecdn.net/live/patch/3.30.0.9.2/"
    client, server = socket.socketpair()
    with server:
        server.sendall(b"\x12" + patch.encode("utf-16-le"))
        monkeypatch.setattr(socket, "create_connection", lambda addr, timeout: client)
        assert runtime.resolve_live_cdn("poe1") == patch
        assert server.recv(2) == b"\x01\x07"

    def metadata(host: str, path: str) -> str:
        if (host, path) == ("ggpk.exposed", "/version?poe=1"):
            return "https://patch.poecdn.com/3.30.0.9.2/"
        if (host, path) == ("ggpk.exposed", "/version?poe=2"):
            raise TimeoutError
        assert (host, path) == ("repoe-fork.github.io", "/poe2/version.txt")
        return "1.0.0.4"

    def unavailable(addr: tuple[str, int], timeout: int) -> None:
        raise TimeoutError

    monkeypatch.setattr(socket, "create_connection", unavailable)
    monkeypatch.setattr(runtime, "_version_text", metadata)
    assert runtime.resolve_live_cdn("poe1") == "https://patch.poecdn.com/3.30.0.9.2/"
    assert runtime.resolve_live_cdn("poe2") == POE2_ROOT
    monkeypatch.setattr(
        runtime, "_version_text", lambda host, path: "https://invalid.example"
    )
    with pytest.raises(runtime.GgpkRuntimeError, match="보조 CDN"):
        runtime.resolve_live_cdn("poe2")


@pytest.mark.parametrize(
    "options",
    [
        ["--targets", "gems", "--from-cdn"],
        ["--targets", "i18n", "--cdn-version", "1.0.0.4"],
        ["--targets", "i18n", "--from-cdn", "--cdn-version", "../abc"],
        [
            "--game",
            "all",
            "--targets",
            "i18n",
            "--from-cdn",
            "--cdn-version",
            "1.0.0.4",
        ],
    ],
)
def test_invalid_cdn_flags_fail_before_writes(
    tmp_path: Path, options: list[str]
) -> None:
    args = sync_client_data.build_parser().parse_args(
        ["sync", "--runtime-dir", str(tmp_path), *options]
    )
    result = sync_client_data.run(args)
    assert result["status"] == "error"
    assert (
        "CDN" in result["error"]["message"]
        or "--cdn-version" in result["error"]["message"]
    )
    assert not list(tmp_path.iterdir())


def test_cdn_receipt_tracks_index_and_each_export_without_an_install(
    tmp_path: Path,
) -> None:
    fingerprint = {
        "format": "cdn",
        "cdnVersion": "1.0.0.4",
        "cdnUrl": POE2_ROOT,
        "indexSha256": sha256(b"test index").hexdigest(),
    }
    ko, keywords = i18n.compile_raw_extraction(
        {
            "items": {"Gold": "골드"},
            "keywords": {
                "Shock": {
                    "termEn": "Shock",
                    "definitionEn": "Ailment",
                    "termKo": "감전",
                }
            },
        },
        "poe2",
    )
    result = i18n.write_local_exports(
        tmp_path, "poe2", ko, keywords, client_fingerprint=fingerprint
    )
    inputs = LocalInputs("poe2", None, Path(result["koPath"]))
    status = i18n.client_export_status(
        "poe2", inputs=inputs, cdn_fingerprint=fingerprint
    )
    assert not status["archivePresent"] and status["fingerprintStatus"] == "current"
    changed = {**fingerprint, "indexSha256": "b" * 64}
    assert i18n.client_export_status("poe2", inputs=inputs, cdn_fingerprint=changed)[
        "exportStale"
    ]
    Path(result["keywordsPath"]).write_text("{}", encoding="utf-8")
    status = i18n.client_export_status(
        "poe2", inputs=inputs, cdn_fingerprint=fingerprint
    )
    assert status["keywordsExportStale"] and not status["exportStale"]


def test_node_cdn_uses_versioned_cache_and_rejects_paths(tmp_path: Path) -> None:
    # Serve only fixture bytes at the network boundary, using the actual loader and on-disk cache.
    script = r"""
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { CdnBundleLoader } from './pob_ai/scripts/ggpk/lib.mjs';
const [root, dir] = process.argv.slice(1);
let calls = 0;
globalThis.fetch = async (url, options) => {
  assert.equal(options.redirect, 'error');
  calls++;
  return new Response(url);
};
for (const bad of ['http://patch.poecdn.com/3.30.0/', root + '../', root + '?x', 'https://invalid.example/1.0.0/']) {
  await assert.rejects(CdnBundleLoader.open(bad, dir));
}
for (const version of [root, root, root.replace('1.0.0.4','1.0.0.5')]) {
  const loader = await CdnBundleLoader.open(version, dir);
  try {
    for (const bad of ['../x.bundle.bin', 'a/../x.bundle.bin','%2e%2e/x.bundle.bin','a\\b.bundle.bin','/abc.bundle.bin']) {
      await assert.rejects(loader.fetchFile(bad));
    }
    for (const name of ['_.index.bin','Folders/data/7A/balance.datc64.bundle.bin']) {
      assert.equal((await loader.fetchFile(name)).toString(), version + 'Bundles2/' + name);
    }
    assert.equal(loader.indexSha256, createHash('sha256').update(version+'Bundles2/_.index.bin').digest('hex'));
  } finally { await loader.close(); }
}
assert.equal(calls, 4);
"""
    subprocess.run(
        ["node", "--input-type=module", "-e", script, POE2_ROOT, str(tmp_path)],
        cwd=i18n.REPO_ROOT,
        check=True,
        timeout=30,
    )
    assert not list(tmp_path.rglob("*.tmp"))


def test_node_cdn_retries_only_transient_failures_with_safe_diagnostics(
    tmp_path: Path,
) -> None:
    # Keep the loader, headers, retry decisions and disk writes real. Only
    # replace the clock and remote responses, so tests never call the CDN.
    script = r"""
import assert from 'node:assert/strict';
import { syncBuiltinESMExports } from 'node:module';
import timers from 'node:timers/promises';
const delays = [];
timers.setTimeout = async ms => { delays.push(ms); };
syncBuiltinESMExports();
const { CdnBundleLoader, CdnTransportError } = await import('./pob_ai/scripts/ggpk/lib.mjs');
const [root, dir] = process.argv.slice(1);
let calls = 0;
let respond;
globalThis.fetch = async (url, options) => {
  assert.deepEqual(options.headers, {'Accept-Encoding': 'identity'});
  assert.equal(options.redirect, 'error');
  calls++;
  return respond();
};
const loader = await CdnBundleLoader.open(root, dir);
const missing = () => new Response('edge 404', {status: 404, headers: {
  'Content-Length':'8', 'Age':'21', 'Cache-Control':'max-age=60', 'Retry-After':'1',
  'X-Cache':'TCP_MISS from internal.test', 'X-Cache-Remote':'TCP_HIT from internal.test',
  'Set-Cookie':'unused=value'
}});
try {
  respond = missing;
  await assert.rejects(loader.fetchFile('_.index.bin'), e => !(e instanceof CdnTransportError));
  assert.equal(calls, 1);
  respond = () => { respond = () => new Response('bundle-ok'); return missing(); };
  const bytes = await loader.fetchFile('Folders/data/29/balance.datc64.bundle.bin');
  assert.equal(bytes.toString(), 'bundle-ok');
  assert.equal(calls, 3);
  assert.deepEqual(delays.splice(0), [2000]);
  assert.equal(loader.retryEvents.length, 1);
  assert.match(loader.retryEvents[0], /balance\.datc64\.bundle\.bin.*404/);
  respond = missing;
  await assert.rejects(loader.fetchFile('missing.bundle.bin'), CdnTransportError);
  assert.deepEqual(delays.splice(0), [2000, 8000, 20000, 35000, 60000, 60000]);
  respond = () => { throw new TypeError('fetch failed', {cause: {code: 'ECONNRESET'}}); };
  await assert.rejects(loader.fetchFile('reset.bundle.bin'), CdnTransportError);
  assert.equal(delays.splice(0).length, 6);
  respond = () => { throw new TypeError('fetch failed', {cause: {code: 'CERT_HAS_EXPIRED'}}); };
  await assert.rejects(loader.fetchFile('tls.bundle.bin'), e => !(e instanceof CdnTransportError));
  respond = () => new Response('denied', {status: 403});
  await assert.rejects(loader.fetchFile('denied.bundle.bin'), e => !(e instanceof CdnTransportError));
  assert.deepEqual(delays, []);
} finally {
  await loader.close();
}

// A fresh extraction gets 600 s shared by all files, including recovered requests.
const shared = await CdnBundleLoader.open(root, dir);
async function recover(file, failures) {
  respond = () => failures-- > 0 ? missing() : new Response('ok');
  assert.equal((await shared.fetchFile(file)).toString(), 'ok');
}
try {
  await recover('Folders/data/C5/balance.datc64.bundle.bin', 6);
  await recover('Folders/data/7E/statdescriptions.bundle.bin', 6);
  await recover('third.bundle.bin', 5);
  await recover('fourth.bundle.bin', 4);
  assert.equal(delays.reduce((a, b) => a + b, 0), 560000);
  delays.length = 0;
  respond = () => new Response('busy', {status: 503});
  await assert.rejects(shared.fetchFile('limited.bundle.bin'), CdnTransportError);
  // The next 35 s delay cannot fit. The remaining 10 s are still usable.
  assert.deepEqual(delays.splice(0), [2000, 8000, 20000]);
  await recover('last.bundle.bin', 2);
  assert.deepEqual(delays.splice(0), [2000, 8000]);
  respond = missing;
  await assert.rejects(shared.fetchFile('exhausted.bundle.bin'), CdnTransportError);
  assert.deepEqual(delays, []);
} finally {
  await shared.close();
}
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script, POE2_ROOT, str(tmp_path)],
        cwd=i18n.REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "internal.test" not in result.stderr and "unused=value" not in result.stderr
    events = [
        json.loads(line[4:])
        for line in result.stderr.splitlines()
        if line.startswith("CDN {")
    ]
    failed = [row for row in events if row["file"] == "missing.bundle.bin"]
    assert len(failed) == 7
    last = failed[-1]
    assert last["utc"].endswith("Z") and last["status"] == 404 and last["bytes"] == 8
    assert last["age"] == 21 and last["retryAfter"] == "1"
    assert last["cacheControl"] == "max-age=60"
    assert last["xCache"] == "TCP_MISS" and last["xCacheRemote"] == "TCP_HIT"
    limited = [row for row in events if row["file"] == "limited.bundle.bin"]
    assert [row["retryMs"] for row in limited] == [2000, 8000, 20000, None]
    assert events[-1]["file"] == "exhausted.bundle.bin"
    assert events[-1]["attempt"] == 1 and events[-1]["retryMs"] is None
    assert not list(tmp_path.rglob("missing.bundle.bin"))
    assert not list(tmp_path.rglob("*.tmp"))


@pytest.mark.parametrize(
    ("code", "diagnostic", "expected"),
    [
        (3, "CDN_TRANSPORT: CDN transport failed after 7 attempts", 3),
        (3, "Node runtime failure", 1),
        (2, "SCHEMA_MISMATCH: table", 1),
        (1, "CDN_TRANSPORT: not a retry signal on its own", 1),
    ],
)
def test_only_confirmed_cdn_failures_propagate_through_both_clis(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    code: int,
    diagnostic: str,
    expected: int,
) -> None:
    # Supply a failing extractor process at the Node/Python boundary, with no npm install.
    script = tmp_path / "extract.mjs"
    script.write_text(
        f"console.error({json.dumps(diagnostic)}); process.exitCode={code};",
        encoding="utf-8",
    )
    monkeypatch.setattr(i18n, "EXTRACTOR_SCRIPT", script)
    monkeypatch.setattr(i18n, "ensure_extractor_runtime", lambda directory: directory)
    runtime.write_json(tmp_path / "schema.min.json", {"tables": []})
    args = [
        "sync",
        "--game",
        "poe2",
        "--from-cdn",
        "--cdn-version",
        "1.0.0.4",
        "--runtime-dir",
        str(tmp_path),
        "--json",
    ]
    assert (
        i18n.main(
            [*args, "--strict-schema", "--schema", str(tmp_path / "schema.min.json")]
        )
        == expected
    )
    capsys.readouterr()
    # Do not contact the schema provider in the schema-mismatch case.
    monkeypatch.setattr(
        i18n,
        "ensure_schema_file",
        lambda *a, **kw: (tmp_path / "schema.min.json", True),
    )
    assert sync_client_data.main([*args, "--targets", "i18n"]) == expected
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "error" and report["error"]["stage"] == "i18n"
    assert diagnostic in report["error"]["message"]
    assert (report["error"].get("kind") == "cdn_transport") == (expected == 3)


@pytest.mark.parametrize(
    ("locale", "mismatch"),
    [
        ("ko", None),
        ("ko,ja", None),
        ("ko,ja", "indexSha256"),
        ("ko,ja", "schemaVersion"),
    ],
)
def test_cdn_failure_leaves_release_files_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, locale: str, mismatch: str | None
) -> None:
    flavour = tmp_path / "unique_flavour.json.gz"
    runtime.write_json(
        flavour, {"poe1": {"Ring": {"en": ["Example"]}}, "poe2": {}}, compressed=True
    )
    original = flavour.read_bytes()
    monkeypatch.setattr(
        i18n, "resolve_live_cdn", lambda game: runtime.cdn_version_url(game, "1.2.3")
    )

    calls = []

    def extract(game, archive, runtime_dir, raw_out, **options):
        calls.append(game)
        assert options["cdn_cache"] == tmp_path / "shared"
        assert options["locales"] == (("ko", "ja") if locale == "ko,ja" else ())
        if game == "poe2":
            raise i18n.CdnTransportError("interrupted")
        meta = {
            "game": game,
            "format": "cdn",
            "cdnVersion": "1.2.3",
            "cdnUrl": options["cdn_url"],
            "indexSha256": "a" * 64,
            "schemaVersion": 7,
        }
        ko = {
            "meta": meta,
            "items": {"Ring": "반지"},
            "flavourPairs": [["Example", "보기"]],
        }
        if locale == "ko,ja":
            ja = {"meta": dict(meta, lang="ja")}
            ko["meta"] = dict(meta, lang="ko")
            if mismatch:
                ja["meta"][mismatch] = "b" * 64 if mismatch == "indexSha256" else 8
            runtime.write_json(raw_out, {"meta": meta, "locales": {"ko": ko, "ja": ja}})
        else:
            runtime.write_json(raw_out, ko)
        return {}

    monkeypatch.setattr(i18n, "run_ggpk_extract", extract)
    monkeypatch.setattr(
        i18n.LocalizationCatalog, "get", lambda *a, **kw: pytest.fail("early refresh")
    )
    args = sync_client_data.build_parser().parse_args(
        [
            "sync",
            "--game",
            "all",
            "--from-cdn",
            "--locale",
            locale,
            "--cdn-cache-dir",
            str(tmp_path / "shared"),
            "--targets",
            "i18n",
            "--runtime-dir",
            str(tmp_path / "runtime"),
            "--flavour-bundle",
            str(flavour),
            "--bundle-dir",
            str(tmp_path / "release"),
            "--cache-dir",
            str(tmp_path / "localization"),
        ]
    )
    result = sync_client_data.run(args)
    if mismatch:
        assert calls == ["poe1"]
        assert "source mismatch" in result["error"]["message"]
        assert "kind" not in result["error"]
    else:
        assert calls == ["poe1", "poe2"]
        assert result["error"]["kind"] == "cdn_transport"
    assert flavour.read_bytes() == original
    assert not (tmp_path / "release").exists()


def test_failed_verification_restores_both_manifests_and_flavour(
    tmp_path: Path,
) -> None:
    files = []
    for name in (
        "poe2-ko.json.gz",
        "poe2-ja.json.gz",
        "unique_flavour.json.gz",
        "manifest.json",
        "manifest-ja.json",
    ):
        staged, dest = tmp_path / ("new-" + name), tmp_path / name
        staged.write_bytes(b"new")
        if name != "manifest-ja.json":
            dest.write_bytes(b"previous")
        files.append((staged, dest))

    with pytest.raises(RuntimeError, match="release gate"):
        with install_release(files):
            assert all(dest.read_bytes() == b"new" for _, dest in files)
            raise RuntimeError("release gate")
    assert not (tmp_path / "manifest-ja.json").exists()
    assert all(dest.read_bytes() == b"previous" for _, dest in files[:-1])


def test_scoped_export_needs_only_one_cache_and_retains_unmodified_bytes(
    tmp_path: Path,
) -> None:
    cache, output = tmp_path / "cache", tmp_path / "bundle"
    previous = I18nBundle(DEFAULT_BUNDLE_DIR)
    source = json.loads(previous.body("poe1", "ko"))
    original = json.loads((DEFAULT_BUNDLE_DIR / "manifest.json").read_bytes())["games"]
    version = original["poe1"]["dictionaries"]["ko"]["sourceCacheFormat"]
    publish_snapshot(cache / "poe1_ko.json", version, [], source)
    first = export_bundle(cache, output, selected_games=["poe1"])
    assert first["games"]["poe2"] == original["poe2"]
    for path in output.glob("poe2-*.json.gz"):
        assert path.read_bytes() == (DEFAULT_BUNDLE_DIR / path.name).read_bytes()
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    source["updatedAt"] += 1
    publish_snapshot(cache / "poe1_ko.json", version, [["new cache", 1, 2]], source)
    export_bundle(cache, output, selected_games=["poe1"])
    assert {p.name: p.read_bytes() for p in output.iterdir()} == before
    source["unavailableSources"] = ["offline"]
    publish_snapshot(cache / "poe1_ko.json", version, [], source)
    with pytest.raises(I18nBundleError, match="offline"):
        export_bundle(cache, output, selected_games=["poe1"])
    assert {p.name: p.read_bytes() for p in output.iterdir()} == before
    (output / "poe2-ko.json.gz").write_bytes(b"broken")
    with pytest.raises(I18nBundleError):
        export_bundle(cache, output, selected_games=["poe1"])


def test_scoped_export_refuses_lost_keyword_links_before_publication(
    tmp_path: Path,
) -> None:
    cache = tmp_path / "cache"
    previous = I18nBundle(DEFAULT_BUNDLE_DIR)
    manifest = json.loads((DEFAULT_BUNDLE_DIR / "manifest.json").read_bytes())
    records = manifest["games"]["poe2"]["dictionaries"]
    for kind in ("ko", "keywords"):
        source = json.loads(previous.body("poe2", kind))
        if kind == "keywords":
            for row in source["keywords"].values():
                row["autoMatch"] = False
        publish_snapshot(
            cache / f"poe2_{kind}.json", records[kind]["sourceCacheFormat"], [], source
        )
    with pytest.raises(I18nBundleError, match="autoMatch"):
        export_bundle(cache, tmp_path / "output", selected_games=["poe2"])
    assert not (tmp_path / "output").exists()


def test_localization_fetch_retries_transient_errors_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from io import BytesIO
    from urllib.error import HTTPError, URLError

    class _FakeResponse:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def read(self, _limit: int = -1) -> bytes:
            return self._body

        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    sleeps: list[float] = []
    monkeypatch.setattr(localization_io.time, "sleep", sleeps.append)

    attempts = {"count": 0}

    class _TransientOpener:
        def open(self, _req: object, timeout: int = 0) -> _FakeResponse:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise URLError("temporary reset")
            if attempts["count"] == 2:
                raise HTTPError(
                    "https://repoe-fork.github.io/uniques.min.json",
                    503,
                    "Service Unavailable",
                    None,
                    BytesIO(b""),
                )
            return _FakeResponse(b'{"ok":true}')

    monkeypatch.setattr(localization_io, "build_opener", lambda *_a: _TransientOpener())
    assert localization_io.fetch_json(
        "https://repoe-fork.github.io/uniques.min.json"
    ) == {"ok": True}
    assert attempts["count"] == 3
    assert sleeps == list(localization_io._FETCH_RETRY_DELAYS)

    sleeps.clear()
    not_found_calls = {"count": 0}

    class _NotFoundOpener:
        def open(self, _req: object, timeout: int = 0) -> _FakeResponse:
            not_found_calls["count"] += 1
            raise HTTPError(
                "https://repoe-fork.github.io/missing.min.json",
                404,
                "Not Found",
                None,
                BytesIO(b""),
            )

    monkeypatch.setattr(localization_io, "build_opener", lambda *_a: _NotFoundOpener())
    with pytest.raises(ValueError, match="HTTP 404"):
        localization_io.fetch_json("https://repoe-fork.github.io/missing.min.json")
    assert not_found_calls["count"] == 1
    assert sleeps == []
