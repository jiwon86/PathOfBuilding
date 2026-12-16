"""Locate game patch metadata and import an operator-provided Korean export.

``POE1_CLIENT_DIR`` and ``POE2_CLIENT_DIR`` select a standalone or Steam client.
``POE1_KO_DICTIONARY`` and ``POE2_KO_DICTIONARY`` select a JSON export or a
directory containing ``ko.json``. Without that override, look for
``pob-ai-i18n/ko.json`` next to the client. The export uses the i18n API's
dictionary fields plus ``game`` and ``lang``. Binary game assets are never opened
by the web server. The client archive or bundle index only tracks patch changes.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from stat import S_ISREG
from typing import Any

from pob_ai.games import GameId

from .localization_templates import valid_stat_template

_LOG = logging.getLogger(__name__)
_TEXT_FIELDS = ("nodeNames", "classes", "gems", "items", "exactStats")
_MAX_EXPORT_BYTES = 32 * 1024 * 1024


class LocalDictionaryError(ValueError):
    """An explicitly supplied local export could not be loaded."""


def _stat_file(path: Path) -> os.stat_result | None:
    try:
        stat = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        _LOG.warning("Cannot inspect PoE client file %s: %s", path.name, error.strerror)
        return None
    return stat if S_ISREG(stat.st_mode) else None


def _client_roots(game: GameId) -> list[Path]:
    override = os.environ.get(f"{game.upper()}_CLIENT_DIR")
    if override:
        path = Path(override).expanduser()
        return [path.parent if path.name.casefold() == "content.ggpk" else path]
    title = "Path of Exile" if game == "poe1" else "Path of Exile 2"
    defaults = {
        "poe1": Path(r"E:\Daum Games\Path of Exile"),
        "poe2": Path(r"F:\GAME\Path of Exile2"),
    }
    roots = [defaults[game]] if os.name == "nt" else []
    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        if program_files := os.environ.get(variable):
            base = Path(program_files)
            roots.extend(
                (
                    base / "Grinding Gear Games" / title,
                    base / "Steam" / "steamapps" / "common" / title,
                )
            )
    return list(dict.fromkeys(roots))


def valid_trade_bases(data: dict[str, Any]) -> bool:
    """Validate the optional PoE2 class index against the same Korean export."""
    if "tradeBases" not in data:
        return True
    groups = data["tradeBases"]
    if not isinstance(groups, dict) or not groups:
        return False

    def name(value: Any) -> bool:
        return isinstance(value, str) and bool(value) and value == value.strip()

    korean_classes: set[str] = set()
    for label, row in groups.items():
        if (
            not name(label)
            or not isinstance(row, dict)
            or row.keys() != {"ko", "bases", "prefixes", "suffixes"}
            or not name(row["ko"])
            or row["ko"] in korean_classes
        ):
            return False
        korean_classes.add(row["ko"])
        for field in ("bases", "prefixes", "suffixes"):
            values = row[field]
            if not isinstance(values, list) or not all(map(name, values)):
                return False
        # Uncut gems are indexed separately from the other base items.
        if not row["bases"] or any(
            base not in data.get("items", {}) and base not in data.get("gems", {})
            for base in row["bases"]
        ):
            return False
    return True


def _dictionary_data(data: Any, game: GameId) -> dict[str, Any]:
    if not isinstance(data, dict) or (data.get("game"), data.get("lang")) != (
        game,
        "ko",
    ):
        raise LocalDictionaryError(
            "The local dictionary must identify its game and Korean locale"
        )

    result: dict[str, Any] = {"sources": ["local-extract"]}
    for field in _TEXT_FIELDS:
        values = data.get(field, {})
        if not isinstance(values, dict) or any(
            not key.strip() or not isinstance(value, str) or not value.strip()
            for key, value in values.items()
        ):
            raise LocalDictionaryError(f"Invalid local dictionary section: {field}")
        result[field] = values

    if game == "poe2" and "tradeBases" in data:
        if not valid_trade_bases(data):
            raise LocalDictionaryError("Invalid local dictionary section: tradeBases")
        result["tradeBases"] = data["tradeBases"]

    nodes = data.get("nodesById", {})
    if not isinstance(nodes, dict) or any(
        not (key.isascii() and key.isdecimal())
        or not isinstance(value, dict)
        or not isinstance(value.get("name"), str)
        or not value["name"].strip()
        or (
            "en" in value
            and (not isinstance(value["en"], str) or not value["en"].strip())
        )
        for key, value in nodes.items()
    ):
        raise LocalDictionaryError("Invalid local dictionary section: nodesById")
    result["nodesById"] = {
        key: {field: value[field] for field in ("name", "en") if field in value}
        for key, value in nodes.items()
    }

    templates = data.get("statTemplates", [])
    if not isinstance(templates, list) or any(
        not isinstance(row, dict)
        or not isinstance(row.get("en"), str)
        or not isinstance(row.get("ko"), str)
        or not valid_stat_template(row["en"], row["ko"])
        for row in templates
    ):
        raise LocalDictionaryError("Invalid local dictionary section: statTemplates")
    result["statTemplates"] = [{"en": row["en"], "ko": row["ko"]} for row in templates]

    if not any(
        result[field] for field in (*_TEXT_FIELDS, "nodesById", "statTemplates")
    ):
        raise LocalDictionaryError("The local Korean dictionary contains no entries")
    return result


@dataclass(frozen=True)
class LocalInputs:
    game: GameId
    archive: Path | None
    export: Path | None
    explicit_export: bool = False

    def fingerprint(self, *, include_export: bool = True) -> list[list[int | str]]:
        """Return JSON-safe file metadata for the private cache record."""
        return [
            [str(path.absolute()), stat.st_mtime_ns, stat.st_size]
            for path in (self.archive, self.export if include_export else None)
            if path is not None and (stat := _stat_file(path)) is not None
        ]

    def dictionary(self) -> dict[str, Any] | None:
        if self.export is None:
            return None
        stat = _stat_file(self.export)
        if stat is None:
            raise LocalDictionaryError("Cannot read the local Korean dictionary export")
        if not self.explicit_export and self.archive is not None:
            client = _stat_file(self.archive)
            if client is not None and stat.st_mtime_ns < client.st_mtime_ns:
                _LOG.info(
                    "Ignoring Korean export older than the %s client archive", self.game
                )
                return None
        try:
            with self.export.open("rb") as stream:
                payload = stream.read(_MAX_EXPORT_BYTES + 1)
            if len(payload) > _MAX_EXPORT_BYTES:
                raise LocalDictionaryError(
                    "The local Korean dictionary export exceeds 32 MiB"
                )
            return _dictionary_data(json.loads(payload.decode("utf-8-sig")), self.game)
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise LocalDictionaryError(
                "Cannot read the local Korean dictionary export"
            ) from error


def discover_local_inputs(game: GameId) -> LocalInputs:
    """Prefer an explicitly selected installation/export, then conventional paths."""
    archive = None
    default_export = None
    for root in _client_roots(game):
        standalone = root / "Content.ggpk"
        steam = root / "Bundles2" / "_.index.bin"
        archive = next((path for path in (standalone, steam) if _stat_file(path)), None)
        candidate = root / "pob-ai-i18n" / "ko.json"
        default_export = candidate if _stat_file(candidate) else None
        if archive is not None or default_export is not None:
            break

    configured = os.environ.get(f"{game.upper()}_KO_DICTIONARY")
    if configured:
        export = Path(configured).expanduser()
        if export.is_dir():
            export /= "ko.json"
        return LocalInputs(game, archive, export, explicit_export=True)
    return LocalInputs(game, archive, default_export)
