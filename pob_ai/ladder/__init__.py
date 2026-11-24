"""Real characters as a reference for the builds this project makes.

Characters are taken from poe.ninja one at a time, by the address of their page, kept on disk
with a description of what they are, and set next to builds by ``pob_ai.validate``.

    from pob_ai.ladder import Corpus, add_character

    kept = add_character("https://poe.ninja/poe1/builds/<league>/character/<account>/<name>",
                         Corpus(), engine)
"""

from .collect import (
    add_character,
    describe_again,
    described_characters,
    keep_character,
)
from .corpus import CORPUS_VARIABLE, Character, Corpus, default_corpus_dir
from .errors import LadderError
from .economy import PriceTable
from .poeninja import CharacterRef, PoeNinja, parse_character_url

__all__ = [
    "CORPUS_VARIABLE",
    "Character",
    "CharacterRef",
    "Corpus",
    "LadderError",
    "PoeNinja",
    "PriceTable",
    "add_character",
    "default_corpus_dir",
    "describe_again",
    "described_characters",
    "keep_character",
    "parse_character_url",
]
