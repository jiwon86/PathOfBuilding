"""The runes a socket of a Path of Exile 2 item can take next, for the searches that fill sockets."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Any


def rune_fillings(
    pool: Mapping[str, Any], runes: Sequence[str], index: int, level: int
) -> Iterator[tuple[str, list[str]]]:
    """Every rune of ``pool`` (what ``Engine.runes`` answers for the item) that a character of
    ``level`` can put into socket ``index`` of an item holding ``runes``: the rune's name, and the
    item's runes with it in that socket. An ``index`` past the runes adds a socket for it. A rune
    with a ``limit`` goes into one item that many times at most."""
    for rune in pool["runes"]:
        if rune["levelReq"] > level:
            continue
        names = list(runes)
        if index < len(names):
            if names[index] == rune["name"]:
                continue
            names[index] = rune["name"]
        else:
            names.append(rune["name"])
        if rune.get("limit") and names.count(rune["name"]) > rune["limit"]:
            continue
        yield rune["name"], names
