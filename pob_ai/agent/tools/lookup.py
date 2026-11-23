"""Tools for looking up what the game has: classes, gems, uniques, passives, configuration."""

from __future__ import annotations

from typing import Any

from ..toolbox import Tool
from .common import Context, schema

_QUERY = {
    "type": "string",
    "description": "Words that all have to occur in the name or text. Case does not matter.",
}


def _limit(default: int) -> dict[str, Any]:
    return {
        "type": "integer",
        "minimum": 1,
        "maximum": 50,
        "description": f"How many matches to return. Default {default}.",
    }


def tools(context: Context) -> list[Tool]:
    data = context.data
    return [
        Tool(
            name="list_classes",
            description=(
                "The classes with their ascendancies, the bloodlines (secondary ascendancies), and "
                "the Path of Building and passive tree versions the tools run on."
            ),
            input_schema=schema({}),
            handler=lambda arguments: data.classes(),
            read_only=True,
        ),
        Tool(
            name="describe_ascendancy",
            description=(
                "Every passive of an ascendancy or bloodline with its stat lines. Read this before "
                "choosing an ascendancy: ascendancies are reworked between leagues."
            ),
            input_schema=schema(
                {
                    "ascendancy": {
                        "type": "string",
                        "description": "Its name, e.g. Elementalist.",
                    }
                },
                required=["ascendancy"],
            ),
            handler=lambda arguments: data.ascendancy(arguments["ascendancy"]),
            read_only=True,
        ),
        Tool(
            name="find_gems",
            description=(
                "Search skill and support gems by name, description and tags. Each match comes with "
                "the game's description. Supports marked changesHowSkillIsUsed (triggers, totems, "
                "traps, mines, brands, aura supports) decide what kind of build it is: link them "
                "yourself in start_build or set_skills, the search never does."
            ),
            input_schema=schema(
                {
                    "query": _QUERY,
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Gem tags that all have to be present, lower case: spell, attack, "
                            "projectile, area, melee, minion, aura, hex, lightning, fire, cold, "
                            "chaos, physical, duration, critical, trigger, totem, trap, mine, ..."
                        ),
                    },
                    "kind": {"type": "string", "enum": ["skill", "support"]},
                    "limit": _limit(15),
                }
            ),
            handler=lambda arguments: data.gems(
                arguments.get("query"),
                arguments.get("tags"),
                arguments.get("kind"),
                arguments.get("limit", 15),
            ),
            read_only=True,
        ),
        Tool(
            name="find_uniques",
            description=(
                "Search unique items by title and modifier text. Lines listed under unmodelled are "
                "ones Path of Building leaves out of its calculation; the search skips such uniques "
                "unless told otherwise, but you can equip and pin one with equip_item."
            ),
            input_schema=schema(
                {
                    "query": _QUERY,
                    "item_type": {
                        "type": "string",
                        "description": (
                            "Base type: Amulet, Ring, Belt, Helmet, Body Armour, Gloves, Boots, "
                            "Shield, Quiver, Jewel, Flask, Wand, Sceptre, Staff, Bow, Claw, Dagger, "
                            "One Handed Sword, Two Handed Axe, ..."
                        ),
                    },
                    "limit": _limit(10),
                }
            ),
            handler=lambda arguments: data.uniques(
                arguments.get("query"),
                arguments.get("item_type"),
                arguments.get("limit", 10),
            ),
            read_only=True,
        ),
        Tool(
            name="find_passives",
            description=(
                "Search the passive tree by name and stat text. Keystones and notables by default; "
                "masteries list their effects with the ids allocate_passive needs."
            ),
            input_schema=schema(
                {
                    "query": _QUERY,
                    "types": {
                        "type": "array",
                        "items": {
                            "type": "string",
                            "enum": [
                                "Keystone",
                                "Notable",
                                "Mastery",
                                "Normal",
                                "Socket",
                            ],
                        },
                        "description": "Default: Keystone and Notable.",
                    },
                    "limit": _limit(15),
                }
            ),
            handler=lambda arguments: data.passives(
                arguments.get("query"),
                arguments.get("types"),
                arguments.get("limit", 15),
            ),
            read_only=True,
        ),
        Tool(
            name="find_config_options",
            description=(
                "Search Path of Building's configuration options: what it assumes about the enemy "
                "and about the character in combat (charges, buffs, conditions). The `var` of an "
                "option is what set_config and start_build take."
            ),
            input_schema=schema({"query": _QUERY, "limit": _limit(15)}),
            handler=lambda arguments: data.config_options(
                arguments.get("query"), arguments.get("limit", 15)
            ),
            read_only=True,
        ),
    ]
