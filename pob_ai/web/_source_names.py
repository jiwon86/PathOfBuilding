"""Match PoB's English names to unambiguous entries in published indexes."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable


def unique_pairs(pairs: Iterable[tuple[str, str]]) -> dict[str, str]:
    result: dict[str, str] = {}
    ambiguous: set[str] = set()
    for key, value in pairs:
        if key in result and result[key] != value:
            ambiguous.add(key)
        result[key] = value
    return {key: value for key, value in result.items() if key not in ambiguous}


def ascii_aliases(entries: dict[str, str]) -> dict[str, str]:
    """PoB drops accents in some names. Keep direct keys and omit collisions."""
    pairs = []
    for name, value in entries.items():
        if name.isascii():
            continue
        plain = "".join(
            char
            for char in unicodedata.normalize("NFD", name)
            if not unicodedata.combining(char)
        )
        if plain.isascii() and plain and plain not in entries:
            pairs.append((plain, value))
    return unique_pairs(pairs)
