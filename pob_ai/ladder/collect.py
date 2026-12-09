"""Bringing characters into a corpus: download, read with the engine, keep."""

from __future__ import annotations

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.validate import DESCRIPTION_VERSION, describe

from .corpus import Character, Corpus
from .errors import LadderError
from .poeninja import CharacterRef, PoeNinja, parse_character_url


def _check_character_game(
    character: CharacterRef, corpus: Corpus, engine: Engine
) -> None:
    if character.game != corpus.game or character.game != engine.game:
        raise LadderError(
            f"{character.game} character requires a matching corpus and engine"
        )


def keep_character(
    character: CharacterRef, code: str, corpus: Corpus, engine: Engine
) -> Character:
    """Read a downloaded character with the engine and keep it.

    The engine is left holding the character.
    """
    _check_character_game(character, corpus, engine)
    try:
        engine.import_code(code)
    except EngineCommandError as error:
        raise LadderError(
            f"Path of Building cannot read the build code of {character.url}: {error}"
        ) from error
    return corpus.add(character.url, code, describe(engine))


def add_character(
    url: str, corpus: Corpus, engine: Engine, ninja: PoeNinja | None = None
) -> Character:
    """Download the character behind the address of its poe.ninja page and keep it.

    The engine is left holding the character.
    """
    character = parse_character_url(url)
    _check_character_game(character, corpus, engine)
    code = (ninja or PoeNinja()).build_code(character)
    return keep_character(character, code, corpus, engine)


def described_characters(corpus: Corpus) -> list[Character]:
    """The kept characters, provided the current version of the description made all of them.

    Characters described by another version are not counted alike, and judging or comparing them
    would mix two kinds of numbers; ``LadderError`` says how to describe them again.
    """
    kept = corpus.characters()
    other = sum(
        character.profile.get("descriptionVersion") != DESCRIPTION_VERSION
        for character in kept
    )
    if other:
        game_option = f" --game {corpus.game}" if corpus.game != "poe1" else ""
        raise LadderError(
            f"{other} of the {len(kept)} characters in {corpus.directory} were described by "
            f"another version of pob_ai.validate; `python -m pob_ai.ladder{game_option} --corpus "
            f'"{corpus.directory}" describe` describes them again'
        )
    return kept


def describe_again(corpus: Corpus, engine: Engine) -> int:
    """Read every kept character with the engine again, as after an update of Path of Building.

    Returns how many were read. The engine is left holding the last of them.
    """
    if corpus.game != engine.game:
        raise LadderError(f"{corpus.game} corpus requires a matching engine")
    kept = corpus.characters()
    for character in kept:
        engine.import_code(corpus.code(character.key))
        corpus.describe_again(character.key, describe(engine))
    return len(kept)
