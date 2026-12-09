"""Characters kept on disk.

A corpus is a folder with one build code per character and an index that says what each of them is
(``pob_ai.validate.describe``), so characters can be chosen and compared without an engine.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from pob_ai.games import GameId

from .errors import LadderError

#: Environment variable that names the folder of the corpus; the default is ``pob_ai/corpus``.
CORPUS_VARIABLE = "POB_AI_CORPUS"
_INDEX = "index.json"
_FORMAT = 1


def default_corpus_dir(game: GameId = "poe1") -> Path:
    configured = os.environ.get(CORPUS_VARIABLE)
    root = (
        Path(configured)
        if configured
        else Path(__file__).resolve().parents[1] / "corpus"
    )
    return root / "poe2" if game == "poe2" else root


@dataclass(frozen=True)
class Character:
    """A kept character: where it came from and what it is."""

    key: str
    #: The address of the page the character was taken from, or a label for one without a page.
    source: str
    profile: dict[str, Any]


class Corpus:
    """The characters in a folder. Nothing is read or created before it is needed."""

    def __init__(self, directory: Path | None = None, *, game: GameId = "poe1") -> None:
        self.game = game
        self.directory = directory or default_corpus_dir(game)

    def characters(self) -> list[Character]:
        return [
            Character(key, entry["source"], entry["profile"])
            for key, entry in sorted(self._read().items())
        ]

    def code(self, key: str) -> str:
        """The build code of a kept character."""
        path = self.directory / f"{key}.txt"
        if key not in self._read() or not path.is_file():
            raise LadderError(
                f"the corpus in {self.directory} has no character '{key}'"
            )
        return path.read_text(encoding="ascii").strip()

    def add(self, source: str, code: str, profile: Mapping[str, Any]) -> Character:
        """Keep a character, replacing what was kept from the same source."""
        self._check_profile(profile)
        key = hashlib.sha1(source.encode("utf-8")).hexdigest()[:12]
        entries = self._read()
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / f"{key}.txt").write_text(
            code.rstrip("\r\n"), encoding="ascii"
        )
        entries[key] = {"source": source, "profile": dict(profile)}
        self._write(entries)
        return Character(key, source, dict(profile))

    def describe_again(self, key: str, profile: Mapping[str, Any]) -> None:
        """Replace what the index says a kept character is."""
        self._check_profile(profile)
        entries = self._read()
        if key not in entries:
            raise LadderError(
                f"the corpus in {self.directory} has no character '{key}'"
            )
        entries[key]["profile"] = dict(profile)
        self._write(entries)

    # ------------------------------------------------------------------------------------------

    def _check_profile(self, profile: Mapping[str, Any]) -> None:
        if profile.get("game", "poe1") != self.game:
            raise LadderError(
                f"character description is for a different game than {self.game}"
            )

    def _read(self) -> dict[str, dict[str, Any]]:
        path = self.directory / _INDEX
        if not path.is_file():
            return {}
        try:
            index = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(index, dict):
                raise LadderError(f"{path} is not a corpus index")
            if index.get("game", "poe1") != self.game:
                raise LadderError(f"{path} is not a {self.game} corpus")
            if index["format"] != _FORMAT:
                raise LadderError(
                    f"{path} has format {index['format']}; this version reads format {_FORMAT}"
                )
            return dict(index["characters"])
        except (ValueError, KeyError, TypeError) as error:
            raise LadderError(f"{path} is not a corpus index: {error}") from error

    def _write(self, entries: Mapping[str, Any]) -> None:
        path = self.directory / _INDEX
        temporary = path.with_suffix(".json.new")
        temporary.write_text(
            json.dumps(
                {
                    "format": _FORMAT,
                    "game": self.game,
                    "characters": dict(sorted(entries.items())),
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        temporary.replace(path)
