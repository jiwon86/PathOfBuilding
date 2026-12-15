"""Build standalone game dictionaries from a pinned official CDN snapshot."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
from typing import Any

from pob_ai.engine.client import default_poe2_repo_root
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
from pob_ai.scripts.pob_identities import pob_identities
from pob_ai.scripts.sync_client_i18n import compile_game_dictionary, run_ggpk_extract
from pob_ai.web.db_history import DEFAULT_HISTORY_DIR, load_archive, read_snapshot
from pob_ai.web.i18n_bundle import (
    CDN_LOCALES,
    CDNLocale,
    DictionaryPayload,
    clipboard_coverage,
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


def _poe2_catalogue(tree: str) -> tuple[dict[str, Any], dict[str, int], set[str]]:
    """Read native requirements by Metadata ID at the DB's exact PoB revision."""
    history = load_archive(DEFAULT_HISTORY_DIR, "poe2")
    if not history or history[-1]["treeVersion"] != tree:
        raise GgpkRuntimeError(f"Missing current PoE 2 DB snapshot for tree {tree}")
    meta = history[-1]
    snapshot = read_snapshot(DEFAULT_HISTORY_DIR / "poe2", meta, "poe2")
    uniques = {
        row["name"]
        for key, row in snapshot["categories"]["items"].items()
        if not key.startswith("base--")
    }
    identities, _ = pob_identities(default_poe2_repo_root(), meta["sourceRevision"])
    levels: dict[str, int] = {}
    for variants in identities.values():
        for base in variants:
            if levels.setdefault(base.id, base.level) != base.level:
                raise GgpkRuntimeError(f"Conflicting PoB requirements for {base.id}")
    if not levels or not uniques:
        raise GgpkRuntimeError("Empty PoE 2 clipboard catalogue")
    return meta, levels, uniques


def _compile_clipboard(
    raw: dict[str, Any], tree: str, public: dict[str, Any]
) -> tuple[bytes, dict[str, Any]]:
    tables = raw.get("clipboard")
    if not isinstance(tables, dict) or not all(
        isinstance(tables.get(key), list) and tables[key]
        for key in ("itemClasses", "baseCandidates", "uniqueWords", "affixNames")
    ):
        raise GgpkRuntimeError("Incomplete PoE 2 clipboard extraction")
    if not all(
        isinstance(row, dict) and isinstance(row.get("id"), str)
        for row in tables["baseCandidates"]
    ) or not all(
        isinstance(row, dict)
        and isinstance(row.get("inStash"), bool)
        and isinstance(row.get("en"), str)
        and isinstance(row.get("ja"), str)
        for row in tables["uniqueWords"]
    ):
        raise GgpkRuntimeError("Invalid PoE 2 clipboard base or unique row")
    meta, levels, unique_names = _poe2_catalogue(tree)
    provenance = {
        "sources": ["ggg-cdn", "pob2"],
        "unavailableSources": [],
        "sourceRevision": meta["sourceRevision"],
        "pobVersion": meta["pobVersion"],
        **{key: public[key] for key in ("cdnVersion", "indexSha256", "schemaVersion")},
    }
    # Preserve every named client row. A client-only ID has no verified level,
    # even when it shares a name with a known base or has a DropLevel.
    data = {
        "format": 1,
        "game": "poe2",
        "lang": "ja",
        "treeVersion": tree,
        "localeSha256": public["sha256"],
        **provenance,
        "itemClasses": tables["itemClasses"],
        "baseCandidates": [
            {**row, "levelReq": levels.get(row["id"])}
            for row in tables["baseCandidates"]
        ],
        "uniques": [
            {"en": row["en"], "ja": row["ja"]}
            for row in tables["uniqueWords"]
            if row["inStash"] or row["en"] in unique_names
        ],
        "affixNames": tables["affixNames"],
    }
    contents = json_bytes(data)
    return contents, {
        **provenance,
        "bytes": len(contents),
        "sha256": sha256(contents).hexdigest(),
        "coverage": clipboard_coverage(data),
    }


@contextmanager
def install_release(files: Iterable[tuple[Path, Path]]) -> Iterator[None]:
    """Install payloads before manifests and roll back failed writes or verification."""
    with ExitStack() as rollback:
        for staged, dest in files:
            contents = staged.read_bytes()
            before = dest.read_bytes() if dest.exists() else None
            if before == contents:
                continue
            # Moving a staged file can retain TemporaryDirectory's owner-only ACL.
            atomic_write(dest, contents)
            if before is None:
                rollback.callback(dest.unlink)
            else:
                rollback.callback(atomic_write, dest, before)
        yield
        rollback.pop_all()


def sync_locale_bundle(
    games: Sequence[GameId],
    locale: CDNLocale,
    *,
    runtime_dir: Path,
    bundle_dir: Path,
    cdn_version: str | None,
    cdn_cache_dir: Path | None,
    extracted_sources: Mapping[GameId, dict[str, Any]] | None = None,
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
        publish = []
        for game, payload in previous.items():
            if game not in games:
                trees[game] = payload.tree_version
                (staged / f"{game}-{locale}.json.gz").write_bytes(payload.gzipped)
                if "ja-clipboard" in records[game]["dictionaries"]:
                    name = f"{game}-ja-clipboard.json.gz"
                    (staged / name).write_bytes((bundle_dir / name).read_bytes())
        for game in games:
            source = extracted_sources[game] if extracted_sources is not None else None
            if source is not None:
                url = source["cdnUrl"]
            elif cdn_version is not None:
                url = cdn_version_url(game, cdn_version)
            else:
                url = resolve_live_cdn(game)
            tree = trees[game]
            patch = url.rstrip("/").rsplit("/", 1)[-1]
            if "_".join(patch.split(".")[:2]) != tree:
                raise GgpkRuntimeError(
                    f"{game}: CDN {patch} does not match tree {tree}"
                )
            raw_path = work / f"raw_{game}_{locale}.json"
            if source is None:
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
            if (
                source is not None
                and raw["meta"]["indexSha256"] != source["indexSha256"]
            ):
                raise GgpkRuntimeError(f"{game}/{locale}: CDN index mismatch")
            contents, record = _compile(
                raw, game, locale, url, tree, previous.get(game)
            )
            files: dict[str, Any] = {locale: record}
            records[game] = {"treeVersion": tree, "dictionaries": files}
            name = f"{game}-{locale}.json.gz"
            (staged / name).write_bytes(gzip.compress(contents, mtime=0))
            publish.append(name)
            if (game, locale) == ("poe2", "ja"):
                contents, files["ja-clipboard"] = _compile_clipboard(raw, tree, record)
                name = "poe2-ja-clipboard.json.gz"
                (staged / name).write_bytes(gzip.compress(contents, mtime=0))
                publish.append(name)
        manifest = {"format": 1, "games": records}
        write_json(staged / sidecar, manifest, indent=2, sort_keys=True, newline=True)
        load_locale_bundle(staged, locale, trees=trees)
        with install_release(
            (staged / name, bundle_dir / name) for name in [*publish, sidecar]
        ):
            return manifest
