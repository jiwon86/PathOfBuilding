"""Tools for looking up what the game has: classes, gems, uniques, passives, configuration."""

from __future__ import annotations

from typing import Any

from pob_ai.discover import FAMILIES, PARSE_STATES, SOURCE_KINDS

from ..toolbox import Tool
from .common import GAME_PROPERTY, Context, schema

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
    def data_for(arguments: dict[str, Any]):
        return context.data_for(arguments.get("game"))

    return [
        Tool(
            name="find_interactions",
            description=(
                "Explore build directions before choosing a class or skill. With no arguments, see "
                "the mechanic families and cross-family interactions from this PoB version. Give a "
                "family to browse its topics, then pass a topic key, game text or an entity name as "
                "query for source lines, item variants and named inputs to effects. Related topics "
                "share evidence. Actual build compatibility, DPS and uptime need a separate trial."
            ),
            input_schema=schema(
                {
                    "game": GAME_PROPERTY,
                    "query": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Topic key, English game text or name, or a common Korean mechanic term.",
                    },
                    "family": {
                        "type": "string",
                        "enum": list(FAMILIES),
                        "description": "Browse this family or restrict query matches to it.",
                    },
                    "kind": {
                        "type": "string",
                        "enum": list(SOURCE_KINDS),
                        "description": "Restrict query evidence to this kind of source.",
                    },
                    "role": {
                        "type": "string",
                        "enum": ["input", "output"],
                        "description": "For an exact topic key, find modifiers that depend on it (input) or change it (output).",
                    },
                    "parse": {
                        "type": "string",
                        "enum": list(PARSE_STATES),
                        "description": "Browse lines by PoB's handling. Use unmodelled alone for its blind spots.",
                    },
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 25,
                        "description": "Results per page, default 12. The overview previews up to three topics per family.",
                    },
                    "offset": {
                        "type": "integer",
                        "minimum": 0,
                        "description": "Use nextOffset from the previous family or query page.",
                    },
                }
            ),
            handler=lambda arguments: data_for(arguments).interactions.explore(
                **{k: v for k, v in arguments.items() if k != "game"}
            ),
            read_only=True,
        ),
        Tool(
            name="list_classes",
            description=(
                "The classes with their ascendancies, the bloodlines (secondary ascendancies), and "
                "the Path of Building and passive tree versions the tools run on."
            ),
            input_schema=schema({"game": GAME_PROPERTY}),
            handler=lambda arguments: data_for(arguments).classes(),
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
                    "game": GAME_PROPERTY,
                    "ascendancy": {
                        "type": "string",
                        "description": "Its name, e.g. Elementalist.",
                    },
                },
                required=["ascendancy"],
            ),
            handler=lambda arguments: data_for(arguments).ascendancy(
                arguments["ascendancy"]
            ),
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
                    "game": GAME_PROPERTY,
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
            handler=lambda arguments: data_for(arguments).gems(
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
                "Search unique items by title and default modifier text. find_interactions includes "
                "alternative variants. Lines listed under unmodelled are "
                "ones Path of Building leaves out of its calculation; the search skips such uniques "
                "unless told otherwise, but you can equip and pin one with equip_item."
            ),
            input_schema=schema(
                {
                    "game": GAME_PROPERTY,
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
            handler=lambda arguments: data_for(arguments).uniques(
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
                    "game": GAME_PROPERTY,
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
            handler=lambda arguments: data_for(arguments).passives(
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
            input_schema=schema(
                {"game": GAME_PROPERTY, "query": _QUERY, "limit": _limit(15)}
            ),
            handler=lambda arguments: data_for(arguments).config_options(
                arguments.get("query"), arguments.get("limit", 15)
            ),
            read_only=True,
        ),
    ]
