"""Build standalone game dictionaries from a pinned official CDN snapshot."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import ExitStack
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
from typing import Any

from pob_ai.games import GameId
from pob_ai.scripts.ggpk_runtime import (
    GgpkRuntimeError,
    atomic_write,
    cdn_version_url,
    json_bytes,
    read_json,
    resolve_live_cdn,
    write_json,
)
from pob_ai.scripts.sync_client_i18n import compile_game_dictionary, run_ggpk_extract
from pob_ai.web.i18n_bundle import (
    CDN_LOCALES,
    CDNLocale,
    DictionaryPayload,
    load_locale_bundle,
)

_FIELDS = (
    "nodesById",
    "nodeNames",
    "classes",
    "items",
    "gems",
    "exactStats",
    "statTemplates",
)
_BROKEN_LINK = re.compile(r"[\[\]|]")


def _exclude_broken_links(data: dict[str, Any]) -> dict[str, int]:
    # Some official rows contain empty links ([UniqueDefianceOfDestiny|]) or
    # unmatched delimiters. Do not publish a partial label or guess its meaning.
    exact = data["exactStats"]
    templates = data["statTemplates"]
    data["exactStats"] = {
        en: text
        for en, text in exact.items()
        if not _BROKEN_LINK.search(en) and not _BROKEN_LINK.search(text)
    }
    data["statTemplates"] = [
        row
        for row in templates
        if not _BROKEN_LINK.search(row["en"]) and not _BROKEN_LINK.search(row["text"])
    ]
    return {
        "exactStats": len(exact) - len(data["exactStats"]),
        "statTemplates": len(templates) - len(data["statTemplates"]),
    }


def _compile(
    raw: dict[str, Any],
    game: GameId,
    locale: CDNLocale,
    url: str,
    tree: str,
    previous: DictionaryPayload | None,
) -> tuple[bytes, dict[str, Any]]:
    meta = raw["meta"]
    version = url.rstrip("/").rsplit("/", 1)[-1]
    if (
        meta.get("format") != "cdn"
        or meta.get("game") != game
        or meta.get("lang") != locale
        or meta.get("cdnUrl") != url
        or meta.get("cdnVersion") != version
        or not re.fullmatch("[0-9a-f]{64}", meta.get("indexSha256", ""))
    ):
        raise GgpkRuntimeError(f"{game}/{locale}: CDN source mismatch")
    data = compile_game_dictionary(raw, game, locale)
    excluded = _exclude_broken_links(data)
    coverage = {field: len(data[field]) for field in _FIELDS}
    if not all(coverage.values()):
        raise GgpkRuntimeError(
            f"{game}/{locale}: incomplete game dictionary {coverage}"
        )
    data.update(treeVersion=tree, sources=["ggg-cdn"], unavailableSources=[])
    # Unchanged content must not invalidate the ETag on every sync.
    timestamp = int(time.time())
    if previous is not None:
        prior = json.loads(previous.raw)
        updated_at = prior.pop("updatedAt")
        if data == prior:
            timestamp = updated_at
    data["updatedAt"] = timestamp
    contents = json_bytes(data)
    record = {
        "bytes": len(contents),
        "sha256": sha256(contents).hexdigest(),
        "sources": data["sources"],
        "unavailableSources": data["unavailableSources"],
        "cdnVersion": version,
        "indexSha256": meta["indexSha256"],
        "schemaVersion": meta["schemaVersion"],
        "coverage": coverage,
        "excludedMalformedLinks": excluded,
    }
    return contents, record


def sync_locale_bundle(
    games: Sequence[GameId],
    locale: CDNLocale,
    *,
    runtime_dir: Path,
    bundle_dir: Path,
    cdn_version: str | None,
    cdn_cache_dir: Path | None,
) -> dict[str, Any]:
    """Validate the entire sidecar, including unselected games, before publishing."""
    if locale not in CDN_LOCALES:
        raise GgpkRuntimeError(f"Unsupported CDN dictionary: {locale}")
    if cdn_version is not None and len(games) != 1:
        raise GgpkRuntimeError("--cdn-version은 단일 게임에만 지정할 수 있습니다.")
    bundle_dir = bundle_dir.expanduser().resolve()
    base = read_json(bundle_dir / "manifest.json")
    try:
        if base["format"] != 1:
            raise GgpkRuntimeError("Unsupported i18n bundle format")
        trees = {game: base["games"][game]["treeVersion"] for game in games}
    except (KeyError, TypeError) as exc:
        raise GgpkRuntimeError("Missing game tree in i18n manifest") from exc
    sidecar = f"manifest-{locale}.json"
    previous = {}
    records: dict[str, Any] = {}
    if (bundle_dir / sidecar).is_file():
        previous = load_locale_bundle(bundle_dir, locale)
        records = read_json(bundle_dir / sidecar)["games"]

    work = runtime_dir / "cdn-i18n"
    work.mkdir(parents=True, exist_ok=True)
    cache = cdn_cache_dir.expanduser().resolve() if cdn_cache_dir else work / "cache"
    with TemporaryDirectory(dir=bundle_dir) as directory:
        staged = Path(directory)
        for game, payload in previous.items():
            if game not in games:
                trees[game] = payload.tree_version
                (staged / f"{game}-{locale}.json.gz").write_bytes(payload.gzipped)
        for game in games:
            url = (
                cdn_version_url(game, cdn_version)
                if cdn_version is not None
                else resolve_live_cdn(game)
            )
            tree = trees[game]
            patch = url.rstrip("/").rsplit("/", 1)[-1]
            if "_".join(patch.split(".")[:2]) != tree:
                raise GgpkRuntimeError(
                    f"{game}: CDN {patch} does not match tree {tree}"
                )
            raw_path = work / f"raw_{game}_{locale}.json"
            run_ggpk_extract(
                game,
                None,
                runtime_dir,
                raw_path,
                locales=(locale,),
                cdn_url=url,
                cdn_cache=cache,
            )
            raw = read_json(raw_path)["locales"][locale]
            contents, record = _compile(
                raw, game, locale, url, tree, previous.get(game)
            )
            records[game] = {"treeVersion": tree, "dictionaries": {locale: record}}
            (staged / f"{game}-{locale}.json.gz").write_bytes(
                gzip.compress(contents, mtime=0)
            )
        manifest = {"format": 1, "games": records}
        write_json(staged / sidecar, manifest, indent=2, sort_keys=True, newline=True)
        load_locale_bundle(staged, locale, trees=trees)
        # Publish the manifest last. Restore the previous payloads if a later
        # write fails (e.g. a Windows reader has locked the manifest).
        with ExitStack() as rollback:
            for name in [*(f"{game}-{locale}.json.gz" for game in games), sidecar]:
                dest = bundle_dir / name
                contents = (staged / name).read_bytes()
                before = dest.read_bytes() if dest.exists() else None
                if before == contents:
                    continue
                # Moving the staged file would retain TemporaryDirectory's owner-only ACL.
                atomic_write(dest, contents)
                if before is None:
                    rollback.callback(dest.unlink)
                else:
                    rollback.callback(atomic_write, dest, before)
            rollback.pop_all()
    return manifest
