"""Validate and serve immutable dictionaries from published source snapshots."""

from __future__ import annotations

import argparse
import gzip
import hashlib
from functools import lru_cache
from io import BytesIO
import json
import re
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal, TypeGuard, get_args

from pob_ai.engine import Engine, EngineError
from pob_ai.games import GameId

from ._source_names import unique_pairs
from .config_i18n import config_translations
from .keywords import KeywordCatalog, KeywordsUnavailableError
from .locales.registry import REGISTERED_LOCALES
from .localization import (
    LocalizationCatalog,
    LocalizationUnavailableError,
    character_names,
)
from .localization_io import DEFAULT_I18N_CACHE
from .localization_local import valid_trade_bases

CDNLocale = Literal["ja"]
CDN_LOCALES: tuple[CDNLocale, ...] = get_args(CDNLocale)
BundleKind = Literal["ko", "keywords", "config-i18n"] | CDNLocale
_FileKind = BundleKind | Literal["ja-clipboard"]
DEFAULT_BUNDLE_DIR = Path(__file__).resolve().parent / "data" / "i18n"
_FORMAT = 1
_GAMES: tuple[GameId, ...] = ("poe1", "poe2")
_KINDS: tuple[BundleKind, ...] = ("ko", "keywords", "config-i18n")
_MAX_DICTIONARY = 32 * 1024 * 1024
_HANGUL = re.compile("[가-힣ㄱ-ㅎㅏ-ㅣ]")
_NEUTRAL_CHOICE = re.compile(r"[+-]?\d+(?:\.\d+)?%")
_FORBIDDEN_JEWELS = ("Forbidden Flame", "Forbidden Flesh")
_FORBIDDEN_NAME_KO = re.compile(
    r"금단의 (?:화염|살점)에 일치하는 속성이 있을 경우 (.+) 할당"
)


class I18nBundleError(ValueError):
    """The bundled dictionaries are missing, incompatible, or corrupted."""


class StaleDictionaryError(I18nBundleError):
    """A valid locale release targets an earlier or later game tree."""


def is_cdn_locale(lang: str) -> TypeGuard[CDNLocale]:
    return lang in CDN_LOCALES and lang in REGISTERED_LOCALES


def _json_bytes(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _bundle_filename(game: GameId, kind: _FileKind) -> str:
    return f"{game}-{kind}.json.gz"


def _valid_tree_version(tree: Any) -> bool:
    return (
        isinstance(tree, str)
        and re.fullmatch(r"[0-9]+_[0-9]+(?:_[a-z]+)*", tree) is not None
    )


@dataclass(frozen=True)
class DictionaryPayload:
    raw: bytes
    gzipped: bytes
    fingerprint: str
    tree_version: str

    def for_tree(self, tree: str) -> DictionaryPayload:
        if self.tree_version != tree:
            raise StaleDictionaryError(f"Dictionary tree {self.tree_version} != {tree}")
        return self


def _read_dictionary(
    directory: Path, game: GameId, kind: _FileKind, record: dict[str, Any]
) -> tuple[DictionaryPayload, dict[str, Any]]:
    filename = _bundle_filename(game, kind)
    file = record["dictionaries"][kind]
    compressed = (directory / filename).read_bytes()
    with gzip.GzipFile(fileobj=BytesIO(compressed), mode="rb") as source:
        contents = source.read(_MAX_DICTIONARY + 1)
    fingerprint = _sha256(contents)
    if (
        len(contents) > _MAX_DICTIONARY
        or file["sha256"] != fingerprint
        or file["bytes"] != len(contents)
    ):
        raise I18nBundleError(f"Invalid dictionary contents: {filename}")
    data = json.loads(contents)
    if not isinstance(data, dict) or (
        data.get("game"),
        data.get("treeVersion"),
    ) != (game, record["treeVersion"]):
        raise I18nBundleError(f"Invalid dictionary game or tree: {filename}")
    if any(
        data.get(field) != file[field] for field in ("sources", "unavailableSources")
    ):
        raise I18nBundleError(f"Invalid source metadata: {filename}")
    if kind == "config-i18n":
        config_fingerprint = data.get("fingerprint")
        if (
            not isinstance(config_fingerprint, str)
            or file["fingerprint"] != config_fingerprint
            or not isinstance(data.get("options"), dict)
        ):
            raise I18nBundleError(f"Invalid configuration dictionary: {filename}")
        fingerprint = config_fingerprint
    return DictionaryPayload(
        contents, compressed, fingerprint, record["treeVersion"]
    ), data


def _valid_locale_data(data: dict[str, Any], lang: CDNLocale) -> bool:
    nodes = data.get("nodesById")
    templates = data.get("statTemplates")
    return (
        data.get("lang") == lang
        and data.get("sources") == ["ggg-cdn"]
        and data.get("unavailableSources") == []
        and isinstance(data.get("updatedAt"), int)
        and all(
            isinstance(data.get(key), dict)
            and all(isinstance(label, str) for label in data[key].values())
            for key in ("nodeNames", "classes", "items", "gems", "exactStats")
        )
        and isinstance(nodes, dict)
        and all(
            isinstance(node, dict)
            and isinstance(node.get("en"), str)
            and isinstance(node.get("name"), str)
            for node in nodes.values()
        )
        and isinstance(templates, list)
        and all(
            isinstance(row, dict)
            and isinstance(row.get("en"), str)
            and isinstance(row.get("text"), str)
            and "ko" not in row
            for row in templates
        )
    )


def clipboard_coverage(data: dict[str, Any]) -> dict[str, int]:
    counts = {
        field: len(data[field])
        for field in ("itemClasses", "baseCandidates", "uniques", "affixNames")
    }
    counts["verifiedBaseLevels"] = sum(
        row["levelReq"] is not None for row in data["baseCandidates"]
    )
    return counts


def _valid_clipboard_data(
    data: dict[str, Any], public: dict[str, Any], record: dict[str, Any]
) -> bool:
    def text(value: Any) -> bool:
        return (
            isinstance(value, str)
            and bool(value.strip())
            and not re.search(r"[\x00-\x1f\ufffd]", value)
        )

    if (
        data.get("format") != 1
        or data.get("lang") != "ja"
        or data.get("sources") != ["ggg-cdn", "pob2"]
        or data.get("unavailableSources") != []
        or data.get("localeSha256") != public["sha256"]
        or not re.fullmatch(r"[0-9a-f]{40}", data.get("sourceRevision", ""))
        or data["sourceRevision"] != record["sourceRevision"]
        or not text(data.get("pobVersion"))
        or data["pobVersion"] != record["pobVersion"]
        or any(
            data.get(key) != record[key] or record[key] != public[key]
            for key in ("cdnVersion", "indexSha256", "schemaVersion")
        )
    ):
        return False
    for field in ("itemClasses", "baseCandidates", "uniques", "affixNames"):
        rows = data.get(field)
        if not isinstance(rows, list) or not rows:
            return False
        ids: set[str] = set()
        for row in rows:
            if (
                not isinstance(row, dict)
                or not text(row.get("en"))
                or not text(row.get("ja"))
            ):
                return False
            if field != "uniques":
                if not text(row.get("id")) or row["id"] in ids:
                    return False
                ids.add(row["id"])
            if field == "affixNames" and row.get("type") not in ("Prefix", "Suffix"):
                return False
    classes = {row["en"] for row in data["itemClasses"]}
    for base in data["baseCandidates"]:
        level = base["levelReq"]
        if (
            not base["id"].startswith("Metadata/")
            or (base["itemClass"] is not None and base["itemClass"] not in classes)
            or (
                level is not None
                and (type(level) is not int or level < 0 or not base["itemClass"])
            )
        ):
            return False
    counts = clipboard_coverage(data)
    return counts["verifiedBaseLevels"] > 0 and counts == record["coverage"]


_LOAD_ERRORS = (
    OSError,
    EOFError,
    KeyError,
    ValueError,
    TypeError,
    RecursionError,
    zlib.error,
)


def load_locale_bundle(
    directory: Path,
    lang: CDNLocale,
    *,
    trees: Mapping[GameId, str] | None = None,
) -> dict[GameId, DictionaryPayload]:
    """Validate a staged locale release or check it against the installed game trees."""
    return _load_locale_release(directory, lang, trees=trees)[0]


def _load_locale_release(
    directory: Path,
    lang: CDNLocale,
    *,
    trees: Mapping[GameId, str] | None = None,
) -> tuple[dict[GameId, DictionaryPayload], dict[GameId, DictionaryPayload]]:
    if not is_cdn_locale(lang):
        raise I18nBundleError(f"Unknown dictionary locale: {lang}")
    path = directory / f"manifest-{lang}.json"
    try:
        manifest = json.loads(path.read_bytes())
        if not isinstance(manifest, dict) or manifest.get("format") != _FORMAT:
            raise I18nBundleError(f"Unsupported i18n bundle manifest: {path.name}")
        games = manifest["games"]
        if not isinstance(games, dict) or not games or games.keys() - set(_GAMES):
            raise I18nBundleError(f"Invalid games in {path.name}")
        result: dict[GameId, DictionaryPayload] = {}
        clipboards: dict[GameId, DictionaryPayload] = {}
        for game in _GAMES:
            if game not in games:
                continue
            record = games[game]
            tree = record["treeVersion"]
            filename = _bundle_filename(game, lang)
            if not _valid_tree_version(tree) or (
                trees is not None and trees[game] != tree
            ):
                raise I18nBundleError(f"Invalid tree version for {filename}")
            payload, data = _read_dictionary(directory, game, lang, record)
            if not _valid_locale_data(data, lang):
                raise I18nBundleError(f"Invalid locale dictionary: {filename}")
            result[game] = payload
            # Older releases have no clipboard. A declared companion is mandatory
            # and must match this exact public dictionary, even on a partial sync.
            files = record["dictionaries"]
            if "ja-clipboard" in files:
                if (game, lang) != ("poe2", "ja"):
                    raise I18nBundleError(f"Unexpected clipboard for {filename}")
                extra, metadata = _read_dictionary(
                    directory, game, "ja-clipboard", record
                )
                if not _valid_clipboard_data(
                    metadata, files[lang], files["ja-clipboard"]
                ):
                    raise I18nBundleError(
                        f"Invalid clipboard dictionary for {filename}"
                    )
                clipboards[game] = extra
        return result, clipboards
    except I18nBundleError:
        raise
    except _LOAD_ERRORS as exc:
        raise I18nBundleError(f"Unable to load {path}: {exc}") from exc


def _installed_locale(
    directory: Path,
    lang: CDNLocale,
) -> tuple[
    dict[GameId, str], dict[GameId, DictionaryPayload], dict[GameId, DictionaryPayload]
]:
    """Live Korean catalog mode needs only the shipped CDN dictionaries."""
    if not is_cdn_locale(lang):
        raise I18nBundleError(f"Unknown dictionary locale: {lang}")
    if not (directory / f"manifest-{lang}.json").exists():
        return {}, {}, {}
    path = directory / "manifest.json"
    try:
        manifest = json.loads(path.read_bytes())
        if not isinstance(manifest, dict) or manifest.get("format") != _FORMAT:
            raise I18nBundleError("Unsupported i18n bundle manifest")
        games = manifest["games"]
        dictionaries, clipboards = _load_locale_release(directory, lang)
        trees = {game: games[game]["treeVersion"] for game in dictionaries}
    except I18nBundleError:
        raise
    except _LOAD_ERRORS as exc:
        raise I18nBundleError(f"Unable to load {path}: {exc}") from exc
    return trees, dictionaries, clipboards


@lru_cache(maxsize=len(CDN_LOCALES))
def _default_locale_bundle(
    lang: CDNLocale,
) -> tuple[
    dict[GameId, str], dict[GameId, DictionaryPayload], dict[GameId, DictionaryPayload]
]:
    return _installed_locale(DEFAULT_BUNDLE_DIR, lang)


def default_locale_dictionary(game: GameId, lang: CDNLocale) -> DictionaryPayload:
    trees, dictionaries, _ = _default_locale_bundle(lang)
    return dictionaries[game].for_tree(trees[game])


def _clipboard_data(
    game: GameId,
    lang: CDNLocale,
    payload: DictionaryPayload | None,
    trees: Mapping[GameId, str],
) -> dict[str, Any]:
    if payload is None:
        raise I18nBundleError(f"Missing clipboard dictionary for {game}/{lang}")
    return json.loads(payload.for_tree(trees[game]).raw)


def load_clipboard_dictionary(
    game: GameId, lang: CDNLocale, *, directory: Path = DEFAULT_BUNDLE_DIR
) -> dict[str, Any]:
    """Read a validated server-only dictionary without loading Korean catalogues."""
    trees, _, clipboards = (
        _default_locale_bundle(lang)
        if directory == DEFAULT_BUNDLE_DIR
        else _installed_locale(directory, lang)
    )
    return _clipboard_data(game, lang, clipboards.get(game), trees)


class I18nBundle:
    """One validated release snapshot, independent of game data and upstream sources."""

    def __init__(self, directory: Path) -> None:
        try:
            manifest = json.loads((directory / "manifest.json").read_bytes())
            if not isinstance(manifest, dict) or manifest.get("format") != _FORMAT:
                raise I18nBundleError("Unsupported i18n bundle manifest")
            self._dictionaries: dict[tuple[GameId, BundleKind], DictionaryPayload] = {}
            self._clipboards: dict[tuple[GameId, CDNLocale], DictionaryPayload] = {}
            self._class_names: dict[GameId, dict[str, str]] = {}
            self._item_names: dict[GameId, dict[str, str]] = {}
            self._trees: dict[GameId, str] = {}
            for game in _GAMES:
                record = manifest["games"][game]
                tree = record["treeVersion"]
                if not _valid_tree_version(tree):
                    raise I18nBundleError(f"Invalid tree version for {game}")
                self._trees[game] = tree
                for kind in _KINDS:
                    filename = _bundle_filename(game, kind)
                    payload, data = _read_dictionary(directory, game, kind, record)
                    if kind == "ko":
                        classes = data.get("classes")
                        name_maps = (data["items"], data["gems"])
                        if (
                            data.get("lang") != "ko"
                            or not isinstance(data.get("nodesById"), dict)
                            or not isinstance(data.get("nodeNames", {}), dict)
                            or not isinstance(classes, dict)
                            or not all(
                                isinstance(label, str) for label in classes.values()
                            )
                            or any(
                                not isinstance(names, dict)
                                or not all(
                                    isinstance(label, str) for label in names.values()
                                )
                                for names in name_maps
                            )
                            or (game == "poe2" and not valid_trade_bases(data))
                        ):
                            raise I18nBundleError(
                                f"Invalid Korean dictionary: {filename}"
                            )
                        self._class_names[game] = character_names(data)
                        # Omit homonyms even if only one candidate has a price or artwork.
                        self._item_names[game] = unique_pairs(
                            (label.casefold(), english.casefold())
                            for names in name_maps
                            for english, label in names.items()
                        )
                    elif kind == "keywords" and not isinstance(
                        data.get("keywords"), dict
                    ):
                        raise I18nBundleError(f"Invalid keyword dictionary: {filename}")
                    self._dictionaries[game, kind] = payload
            for lang in CDN_LOCALES:
                if (directory / f"manifest-{lang}.json").exists():
                    # KO refreshes may advance the tree before a CDN locale is rebuilt.
                    # Validate the artifacts now and reject stale trees only on access.
                    public, clipboards = _load_locale_release(directory, lang)
                    for game, payload in public.items():
                        self._dictionaries[game, lang] = payload
                    for game, payload in clipboards.items():
                        self._clipboards[game, lang] = payload
        except I18nBundleError:
            raise
        except _LOAD_ERRORS as exc:
            raise I18nBundleError(
                f"Unable to load i18n bundle at {directory}: {exc}"
            ) from exc

    def dictionary(self, game: GameId, kind: BundleKind) -> DictionaryPayload:
        return self._dictionaries[game, kind].for_tree(self._trees[game])

    def clipboard_dictionary(self, game: GameId, lang: CDNLocale) -> dict[str, Any]:
        return _clipboard_data(
            game, lang, self._clipboards.get((game, lang)), self._trees
        )

    def body(self, game: GameId, kind: BundleKind) -> bytes:
        """Return pre-serialized JSON, avoiding large per-request encodes."""
        return self.dictionary(game, kind).raw

    def body_gzip(self, game: GameId, kind: BundleKind) -> bytes:
        """디스크에 사전 압축된 gzip 바이트를 그대로 반환해 런타임 압축 비용을 제거한다."""
        return self.dictionary(game, kind).gzipped

    def fingerprint(self, game: GameId, kind: BundleKind) -> str:
        return self.dictionary(game, kind).fingerprint

    def class_names(self, game: GameId) -> dict[str, str]:
        """Official labels used by the editor and character advisor."""
        return self._class_names[game].copy()


@lru_cache(maxsize=1)
def _default_item_names() -> dict[GameId, dict[str, str]]:
    # Apps using live translations need only the small reverse index from disk.
    return I18nBundle(DEFAULT_BUNDLE_DIR)._item_names


def canonical_item_name(
    game: GameId, value: str, bundle: I18nBundle | None
) -> str | None:
    """Return a case-insensitive English key only when the Korean label is unique."""
    key = value.strip().casefold()
    if not _HANGUL.search(key):
        return key or None
    names = bundle._item_names if bundle is not None else _default_item_names()
    return names[game].get(key)


def _config_coverage(
    options: list[dict[str, Any]], pack: dict[str, Any]
) -> dict[str, Any]:
    translated = pack["options"]
    headings = {row.get("subSection") for row in options} - {None, ""}
    totals = {
        "labels": 0,
        "labelsKo": 0,
        "staticTooltips": 0,
        "staticTooltipsKo": 0,
        "textChoices": 0,
        "textChoicesKo": 0,
        "neutralChoices": 0,
    }
    for row in options:
        local = translated.get(row.get("optionId"), {})
        totals["labels"] += bool(row.get("label"))
        totals["labelsKo"] += bool(local.get("label"))
        totals["staticTooltips"] += bool(row.get("tooltip"))
        totals["staticTooltipsKo"] += bool(local.get("tooltip"))
        for choice in row.get("choices", ()):
            label = choice.get("label")
            if isinstance(label, str) and _NEUTRAL_CHOICE.fullmatch(label):
                totals["neutralChoices"] += 1
            elif label:
                value = choice.get("value")
                key = str(value).lower() if isinstance(value, bool) else str(value)
                totals["textChoices"] += 1
                totals["textChoicesKo"] += key in local.get("choices", {})
    return {
        **totals,
        "subSections": len(headings),
        "subSectionsKo": len(headings & pack["subSections"].keys()),
    }


def _name_key(text: str) -> str:
    return " ".join(text.lower().split())


def _gem_names(
    names: dict[str, Any], native_gems: list[dict[str, Any]]
) -> dict[str, str]:
    """Index native support names by the translations of their full gem names."""
    gems = dict(names["gems"])
    direct = {_name_key(name) for name in gems}
    active = {_name_key(row["name"]) for row in native_gems if not row["support"]}
    official = {
        _name_key(name): label
        for section in (names["items"], gems)
        for name, label in section.items()
        if _name_key(name).endswith(" support")
    }
    for row in native_gems:
        key = _name_key(row["name"])
        if row["support"] and key not in direct and key not in active:
            if label := official.get(f"{key} support"):
                gems[row["name"]] = label
    return gems


def _node_names(
    names: dict[str, Any], native_nodes: list[dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, int]]:
    """Recover names already present under another exact key in the same game."""
    by_id = names["nodesById"]
    node_names = dict(names["nodeNames"])
    known = {_name_key(name) for name in node_names}
    classes = {_name_key(en): ko for en, ko in names["classes"].items()}
    additions: dict[str, str] = {}
    coverage = {
        "nativeTreeNodes": len(native_nodes),
        "nativeTreeNodeIdsInSource": 0,
        "nativeTreeNodeIdsNameMatched": 0,
        "nativeTreeNamesMatched": 0,
        "nodeNamesAddedFromClasses": 0,
        "nodeNamesAddedFromForbiddenJewels": 0,
    }
    for row in native_nodes:
        name = row.get("name")
        if not name:
            continue
        key = _name_key(name)
        direct = by_id.get(str(row["id"]))
        if direct is not None:
            coverage["nativeTreeNodeIdsInSource"] += 1
            if (not direct.get("en") or _name_key(direct["en"]) == key) and direct.get(
                "name"
            ):
                coverage["nativeTreeNodeIdsNameMatched"] += 1
                coverage["nativeTreeNamesMatched"] += 1
                continue
        if key in known:
            coverage["nativeTreeNamesMatched"] += 1
            continue
        if row["type"] in ("ClassStart", "AscendClassStart") and (
            localized := classes.get(key)
        ):
            coverage["nodeNamesAddedFromClasses"] += 1
        else:
            # Both fixed-name jewel descriptions must identify the same Korean
            # passive before adding the alias. Keep the original stat rows.
            matches = [
                _FORBIDDEN_NAME_KO.fullmatch(
                    names["exactStats"].get(
                        f"Allocates {name} if you have the matching modifier on {item}",
                        "",
                    )
                )
                for item in _FORBIDDEN_JEWELS
            ]
            first, second = matches
            if not first or not second or first[1] != second[1]:
                continue
            localized = first[1]
            coverage["nodeNamesAddedFromForbiddenJewels"] += 1
        additions[name] = localized
        known.add(key)
        coverage["nativeTreeNamesMatched"] += 1
    node_names.update(additions)
    return {**names, "nodeNames": node_names}, coverage


def export_bundle(
    cache_dir: Path,
    output_dir: Path,
    *,
    selected_games: Sequence[GameId] | None = None,
) -> dict[str, Any]:
    """Export published caches. For a scoped update keep the other validated game intact."""
    selected = _GAMES if selected_games is None else tuple(selected_games)
    if not selected or not set(selected).issubset(_GAMES):
        raise I18nBundleError("Invalid game selection for i18n export")
    previous = None
    previous_games: dict[str, Any] = {}
    if selected_games is not None:
        # A new output directory inherits the checked-in release. An incomplete
        # destination must fail validation instead of silently being replaced.
        baseline = (
            output_dir
            if output_dir.exists() and any(output_dir.iterdir())
            else DEFAULT_BUNDLE_DIR
        )
        previous = I18nBundle(baseline)
        previous_games = json.loads((baseline / "manifest.json").read_bytes())["games"]
    localized = LocalizationCatalog(cache_dir)
    games: dict[str, Any] = {}
    artifacts: dict[str, bytes] = {}
    for game in _GAMES:
        if game not in selected:
            assert previous is not None
            games[game] = previous_games[game]
            for kind in _KINDS:
                artifacts[_bundle_filename(game, kind)] = previous.body_gzip(game, kind)
            continue
        source = localized.read_cached_snapshot(game)
        names = source["data"]
        # Keep the existing empty PoE1 keyword response.
        if game == "poe2":
            keyword_snapshot = KeywordCatalog(cache_dir).read_cached_snapshot()
            mechanics = keyword_snapshot["data"]
        else:
            mechanics = {
                "game": game,
                "updatedAt": names["updatedAt"],
                "sources": [],
                "unavailableSources": [],
                "keywords": {},
            }
        with Engine(game=game, workers=1) as engine:
            engine.new_build("Korean dictionary export")
            layout = engine.tree_layout()
            tree = str(engine.info["latestTreeVersion"])
            if (
                not _valid_tree_version(tree)
                or engine.info["game"] != game
                or (layout["game"], layout["treeVersion"]) != (game, tree)
            ):
                raise I18nBundleError(f"Native tree version mismatch for {game}")
            gems = _gem_names(names, engine.gems())
            native = engine.config_options()
            target = str(engine.info["liveTargetVersion"])

        added_support_names = len(gems) - len(names["gems"])
        names = {**names, "gems": gems}
        config = {
            **config_translations(game, native, names, mechanics),
            "sources": list(
                dict.fromkeys(
                    [
                        "pob-native-options",
                        "pob-ai-authored-config-ko",
                        *names["sources"],
                        *mechanics["sources"],
                    ]
                )
            ),
            "unavailableSources": list(
                dict.fromkeys(
                    [*names["unavailableSources"], *mechanics["unavailableSources"]]
                )
            ),
        }
        bundled_names, node_coverage = _node_names(names, layout["nodes"])
        records: dict[BundleKind, tuple[dict[str, Any], dict[str, Any]]] = {
            "ko": (
                bundled_names,
                {
                    **{
                        field: len(bundled_names[field])
                        for field in (
                            "nodesById",
                            "nodeNames",
                            "classes",
                            "gems",
                            "items",
                            "exactStats",
                            "statTemplates",
                        )
                    },
                    **node_coverage,
                    "supportNamesAddedFromSource": added_support_names,
                    **(
                        {
                            "tradeBases": sum(
                                len(g["bases"]) for g in names["tradeBases"].values()
                            )
                        }
                        if "tradeBases" in names
                        else {}
                    ),
                },
            ),
            "keywords": (
                mechanics,
                {
                    "keywords": len(mechanics["keywords"]),
                    "termsKo": sum(
                        bool(row["termKo"]) for row in mechanics["keywords"].values()
                    ),
                    "definitionsKo": sum(
                        bool(row["definitionKo"])
                        for row in mechanics["keywords"].values()
                    ),
                },
            ),
            "config-i18n": (config, _config_coverage(native, config)),
        }
        files = {}
        for kind, (data, coverage) in records.items():
            payload = {**data, "game": game, "treeVersion": tree}
            if previous is not None:
                # Scheduled refreshes change the local cache mtime and updatedAt
                # even when no published translations or coverage have changed.
                old = json.loads(previous.body(game, kind))
                entry = previous_games[game]["dictionaries"][kind]
                missing = set(data["unavailableSources"]) - set(
                    entry["unavailableSources"]
                )
                if missing:
                    raise I18nBundleError(
                        f"{game} {kind} source unavailable: {', '.join(sorted(missing))}"
                    )
                if kind == "keywords" and game == "poe2":
                    # Ignore retired terms, but prevent an empty or incomplete
                    # stat source from disabling tooltip links across the game.
                    current = data["keywords"]
                    retained = sum(
                        bool(row.get("autoMatch"))
                        for key, row in old["keywords"].items()
                        if key in current
                    )
                    matched = sum(
                        bool(row.get("autoMatch")) for row in current.values()
                    )
                    if matched < retained:
                        raise I18nBundleError(
                            f"PoE 2 keyword autoMatch coverage decreased ({retained} to {matched})"
                        )
                if "updatedAt" in payload:
                    old["updatedAt"] = payload["updatedAt"]
                if old == payload and entry.get("coverage") == coverage:
                    files[kind] = entry
                    artifacts[_bundle_filename(game, kind)] = previous.body_gzip(
                        game, kind
                    )
                    continue
            contents = _json_bytes(payload)
            if len(contents) > _MAX_DICTIONARY:
                raise I18nBundleError(f"Dictionary is too large: {game} {kind}")
            artifacts[_bundle_filename(game, kind)] = gzip.compress(contents, mtime=0)
            files[kind] = {
                "sha256": _sha256(contents),
                "bytes": len(contents),
                "sources": data["sources"],
                "unavailableSources": data["unavailableSources"],
                "coverage": coverage,
            }
            if kind == "config-i18n":
                files[kind]["fingerprint"] = data["fingerprint"]
            elif kind == "ko" or game == "poe2":
                original = source if kind == "ko" else keyword_snapshot
                files[kind]["sourceCacheFormat"] = original["format"]
                files[kind]["sourceCacheFingerprintSha256"] = _sha256(
                    _json_bytes(original["localFingerprint"])
                )
        games[game] = {
            "treeVersion": tree,
            "liveTargetVersion": target,
            "dictionaries": files,
        }

    manifest = {"format": _FORMAT, "games": games}
    output_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_dir) as staging:
        staged = Path(staging)
        for filename, contents in artifacts.items():
            (staged / filename).write_bytes(contents)
        (staged / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        I18nBundle(staged)
        for filename in (*artifacts, "manifest.json"):
            destination = output_dir / filename
            if (
                previous is not None
                and destination.is_file()
                and destination.read_bytes() == (staged / filename).read_bytes()
            ):
                continue
            (staged / filename).replace(destination)
    return manifest


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser(
        "export", help="export existing caches and native options"
    )
    export.add_argument("--cache-dir", type=Path, default=DEFAULT_I18N_CACHE)
    export.add_argument("--output-dir", type=Path, default=DEFAULT_BUNDLE_DIR)
    args = parser.parse_args(argv)
    try:
        manifest = export_bundle(args.cache_dir, args.output_dir)
    except (
        I18nBundleError,
        LocalizationUnavailableError,
        KeywordsUnavailableError,
        EngineError,
        OSError,
    ) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
