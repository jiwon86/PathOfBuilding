"""Real characters as test subjects.

Eight characters of the Covens league (Path of Exile 3.30), downloaded from poe.ninja on 2026-11-23
through the link it offers to Path of Building. The files in ``fixtures/characters`` are their build
codes as downloaded; a build code carries no account or character name. They are what people play,
not what this project makes, and they are not good builds by the rules here: one is short of
resistances, one lists more auras than its mana holds.

Every code also states what poe.ninja's Path of Building calculated for the character
(``stated_stats``), which is what the engine is held against.
"""

from __future__ import annotations

import base64
import re
import zlib
from pathlib import Path

FOLDER = Path(__file__).parent / "fixtures" / "characters"

#: Four Deadeyes using Lightning Arrow: two of level 100 and two of level 93.
LIGHTNING_ARROW = (
    "deadeye_lightning_arrow_a",
    "deadeye_lightning_arrow_b",
    "deadeye_lightning_arrow_c",
    "deadeye_lightning_arrow_d",
)
#: A level 93 Deadeye below the resistance cap, with a mark it cannot pay for and no limb items.
UNFINISHED = "deadeye_lightning_arrow_d"
#: Damage over time from the character's own burning, kept up by life regeneration.
RIGHTEOUS_FIRE = "chieftain_righteous_fire"
#: Chaos Inoculation and minions; Path of Building shows no damage without a spectre chosen.
SPECTRES = "necromancer_raise_spectre"
#: An energy shield character that stands on Coruscating Elixir being up all the time.
FLASK_BUILD = "occultist_soulrend"
#: Its export lists more auras than its mana can hold.
OVER_RESERVED = "slayer_cyclone_of_tumult"
NAMES = (*LIGHTNING_ARROW, RIGHTEOUS_FIRE, SPECTRES, FLASK_BUILD, OVER_RESERVED)

_STATED = re.compile(r'<PlayerStat stat="([^"]+)" value="([^"]+)"/>')


def code(name: str) -> str:
    """The build code of one of the characters."""
    return (FOLDER / f"{name}.txt").read_text(encoding="ascii").strip()


def stated_stats(name: str) -> dict[str, float]:
    """The numbers a character's export states: what poe.ninja's Path of Building calculated."""
    text = code(name)
    xml = zlib.decompress(
        base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    ).decode("utf-8")
    stated = {}
    for stat, value in _STATED.findall(xml):
        try:
            stated[stat] = float(value)
        except ValueError:
            continue
    return stated
