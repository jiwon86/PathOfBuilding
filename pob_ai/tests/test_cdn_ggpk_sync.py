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


def test_node_cdn_retries_transient_bundle_404_with_revalidation_headers(
    tmp_path: Path,
) -> None:
    # 번들의 일시적 404는 캐시 재검증 헤더로 재시도해 복구하고, 인덱스의 404는 즉시 실패해야 한다.
    script = r"""
import assert from 'node:assert/strict';
import { CdnBundleLoader } from './pob_ai/scripts/ggpk/lib.mjs';
const [root, dir] = process.argv.slice(1);
const seen = [];
globalThis.fetch = async (url, options) => {
  seen.push({ url, headers: options.headers });
  if (url.endsWith('_.index.bin')) {
    return new Response('not found', { status: 404 });
  }
  if (seen.filter((entry) => entry.url === url).length === 1) {
    return new Response('edge 404', { status: 404 });
  }
  return new Response('bundle-ok', { status: 200 });
};
const loader = await CdnBundleLoader.open(root, dir);
try {
  await assert.rejects(loader.fetchFile('_.index.bin'), /HTTP 404/);
  assert.equal(seen.length, 1);
  const bytes = await loader.fetchFile('Folders/data/29/balance.datc64.bundle.bin');
  assert.equal(bytes.toString(), 'bundle-ok');
  assert.equal(seen.length, 3);
  assert.equal(seen[1].headers['Cache-Control'], undefined);
  assert.equal(seen[2].headers['Cache-Control'], 'no-cache');
  assert.equal(seen[2].headers.Pragma, 'no-cache');
  assert.equal(seen[2].headers.Connection, 'close');
} finally {
  await loader.close();
}
"""
    subprocess.run(
        ["node", "--input-type=module", "-e", script, POE2_ROOT, str(tmp_path)],
        cwd=i18n.REPO_ROOT,
        check=True,
        timeout=30,
    )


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
