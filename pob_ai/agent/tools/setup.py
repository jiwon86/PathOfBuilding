"""Tools for what a model decides itself: the character, its skills, and what it pins."""

from __future__ import annotations

from typing import Any

from pob_ai.diagnose import detect_core_locks
from pob_ai.engine import blocking_warnings
from pob_ai.search import BuildSeed
from pob_ai.validate import DAMAGE_STATS, damage_stat

from ..builds import BuildSession
from ..report import key_stats, rounded
from ..steering import Steering
from ..toolbox import Tool, ToolError
from .common import (
    ALT_VARIANTS_PROPERTY,
    BUILD_PROPERTY,
    PASSIVE_PROPERTY,
    Context,
    schema,
)

_GEMS = {
    "type": "array",
    "minItems": 1,
    "description": (
        "The linked gems, the skill gem first. A name, or an object for a level or quality other "
        "than 20/0. Supports the search may replace need not be listed; ones that change how the "
        "skill is used have to be."
    ),
    "items": {
        "anyOf": [
            {"type": "string"},
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["name"],
                "properties": {
                    "name": {"type": "string"},
                    "level": {"type": "integer", "minimum": 1},
                    "quality": {"type": "integer", "minimum": 0},
                    "skillPart": {"type": "integer", "minimum": 1},
                },
            },
        ]
    },
}
_MAIN_SKILL = schema(
    {
        "gems": _GEMS,
        "slot": {
            "type": "string",
            "description": "Where the gems are socketed. Default Body Armour.",
        },
    },
    required=["gems"],
)
_OTHER_SKILLS = {
    "type": "array",
    "description": "Further socket groups: auras, curses, golems, guard and movement skills.",
    "items": schema(
        {
            "gems": _GEMS,
            "label": {"type": "string"},
            "slot": {"type": "string"},
        },
        required=["gems"],
    ),
}
_CONFIG = {
    "type": "object",
    "description": (
        "Configuration by option `var` (see find_config_options): true/false, a number, or one of "
        "an option's choices; null puts an option back to its default. Only assume what the build "
        "really does."
    ),
}


def _gem(entry: Any) -> dict[str, Any]:
    return {"name": entry} if isinstance(entry, str) else dict(entry)


def _groups(arguments: dict[str, Any]) -> list[dict[str, Any]]:
    main = arguments["main_skill"]
    groups = [
        {
            "slot": main.get("slot", "Body Armour"),
            "gems": [_gem(entry) for entry in main["gems"]],
        }
    ]
    for other in arguments.get("other_skills", ()):
        group: dict[str, Any] = {"gems": [_gem(entry) for entry in other["gems"]]}
        for key in ("label", "slot"):
            if key in other:
                group[key] = other[key]
        groups.append(group)
    return groups


def _overview(session: BuildSession) -> dict[str, Any]:
    """Where a build stands after a change: its skill, the key numbers, what PoB says."""
    engine = session.engine
    evaluation = engine.evaluate(DAMAGE_STATS)
    summary = engine.summary()
    skills = engine.get_skills()
    main_skill = evaluation["mainSkill"]
    main_index = skills["mainSocketGroup"]
    group = (
        skills["groups"][main_index - 1]
        if 1 <= main_index <= len(skills["groups"])
        else {"gems": []}
    )
    metric = damage_stat(evaluation["stats"])
    overview: dict[str, Any] = {
        "build": session.name,
        "character": f"{summary['ascendClassName']} ({summary['className']}) level {summary['level']}",
        "passivePoints": summary["points"]["available"],
        "mainSkill": main_skill.get("name"),
        "links": [gem["name"] for gem in group["gems"]],
        "stats": key_stats(session),
        "warnings": blocking_warnings(evaluation["warnings"]),
    }
    if metric in evaluation["stats"]:
        overview["stats"][metric] = rounded(evaluation["stats"][metric])
    if main_skill.get("disabled") or not evaluation["stats"].get(metric):
        reason = main_skill.get("disableReason")
        overview["note"] = (
            "The main skill deals no damage as the build stands"
            + (f": {reason}." if reason else ".")
            + " A skill that needs a weapon type shows this until one is equipped (equip_item), and"
            " a search cannot start from a build without damage."
        )
    return overview


def tools(context: Context) -> list[Tool]:
    def load_build(arguments: dict[str, Any]) -> dict[str, Any]:
        name = arguments.get("build", "main")
        with context.sessions.importing(name) as session:
            if "code" in arguments:
                session.engine.import_code(arguments["code"], name)
            else:
                session.engine.load_xml(arguments["xml"], name)
            session.config = dict(session.engine.get_config()["changed"])
            if arguments.get("lock_core", True):
                core = detect_core_locks(session.engine)
                session.pinned_slots.update(s["slot"] for s in core["slots"])
                session.pinned_passives.update(p["id"] for p in core["passives"])
                session.steering = Steering(
                    kept_gems=frozenset(g["name"] for g in core["gems"])
                )
            return {
                **_overview(session),
                "pinnedSlots": sorted(session.pinned_slots),
                "pinnedPassives": sorted(session.pinned_passives),
                "keptGems": sorted(session.steering.kept_gems),
            }

    def start_build(arguments: dict[str, Any]) -> dict[str, Any]:
        name = arguments.get("build", "main")
        session = context.sessions.open(name)
        config = dict(arguments.get("config", {}))
        seed = BuildSeed(
            class_name=arguments["class_name"],
            ascendancy=arguments["ascendancy"],
            level=arguments["level"],
            skills=_groups(arguments),
            config=config,
            custom_mods=arguments.get("custom_mods"),
            name=name,
            bloodline=arguments.get("bloodline"),
        )
        seed.start(session.engine)
        session.config = config
        return _overview(session)

    def set_skills(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        session.engine.set_skills(_groups(arguments))
        return _overview(session)

    def set_config(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        values = arguments.get("values", {})
        if not values and "custom_mods" not in arguments:
            raise ToolError("set_config: give `values`, `custom_mods`, or both")
        before = key_stats(session)
        session.engine.set_config(values, custom_mods=arguments.get("custom_mods"))
        for var, value in values.items():
            if value is None:
                session.config.pop(var, None)
            else:
                session.config[var] = value
        return {
            "config": dict(session.config),
            "before": before,
            "after": key_stats(session),
        }

    def equip_item(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        slot = arguments["slot"]
        if ("unique" in arguments) == ("raw" in arguments):
            raise ToolError("equip_item: give exactly one of `unique` and `raw`")
        if "flask_in_use" in arguments:
            # Checked before anything is equipped: a refused call changes nothing.
            kinds = {
                entry["name"]: entry["kind"] for entry in session.engine.item_slots()
            }
            if kinds.get(slot) != "flask":
                raise ToolError(
                    f"equip_item: `flask_in_use` is for the flask slots, and {slot} is not one"
                )
        before = key_stats(session)
        equipped = session.engine.equip(
            slot,
            raw=arguments.get("raw"),
            unique=arguments.get("unique"),
            variant=arguments.get("variant"),
            alt_variants=arguments.get("alt_variants"),
            anoint=arguments.get("anoint"),
        )
        if "flask_in_use" in arguments:
            equipped = {
                **equipped,
                **session.engine.set_flask_active(slot, arguments["flask_in_use"]),
            }
        pinned = bool(arguments.get("pin", True))
        if pinned:
            session.pinned_slots.add(slot)
        else:
            session.pinned_slots.discard(slot)
        detail = session.engine.get_item(slot)["item"]
        result: dict[str, Any] = {
            "slot": slot,
            "item": detail["name"],
            "mods": [*detail["implicits"], *detail["explicits"]],
            "pinned": pinned,
            "before": before,
            "after": key_stats(session),
        }
        if detail["unsupportedLines"]:
            result["unmodelled"] = detail["unsupportedLines"]
        if detail.get("anoints"):
            result["anoints"] = detail["anoints"]
        if detail["altVariantSlots"]:
            result.update(
                {
                    key: detail[key]
                    for key in ("variant", "altVariantSlots", "altVariants")
                }
            )
        if "flaskActive" in equipped:
            result["inUse"] = equipped["flaskActive"]
            result.update(
                {
                    key: equipped[key]
                    for key in ("minUptime", "avgUptime", "flaskSustained")
                }
            )
        if equipped.get("active") is False:
            result["note"] = (
                "The slot is not active: a jewel only counts once its socket is allocated."
            )
        for effect in ("displaced", "deallocated"):
            if equipped.get(effect):
                result[effect] = equipped[effect]
        return result

    def unequip_item(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        slot = arguments["slot"]
        before = key_stats(session)
        emptied = session.engine.unequip(slot)
        # Pinned, the slot stays empty: a belt such as The Traitor gains flask charges for every
        # empty flask slot.
        pinned = bool(arguments.get("pin", False))
        if pinned:
            session.pinned_slots.add(slot)
        else:
            session.pinned_slots.discard(slot)
        result: dict[str, Any] = {
            "slot": slot,
            "pinned": pinned,
            "before": before,
            "after": key_stats(session),
        }
        if emptied.get("deallocated"):
            result["deallocated"] = emptied["deallocated"]
        return result

    def allocate_passive(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        node_id = context.data.passive_id(arguments["passive"])
        pin = arguments.get("pin", True)
        held = {node["id"] for node in session.engine.nodes(allocated=True)}
        if node_id in held and "mastery_effect" not in arguments:
            # Taken already, as part of the path to something else: nothing to allocate, but it
            # can still be pinned.
            if pin:
                session.pinned_passives.add(node_id)
            return {"allocated": [], "alreadyAllocated": True, "pinned": pin}
        before = key_stats(session)
        outcome = session.engine.allocate(node_id, arguments.get("mastery_effect"))
        if pin:
            session.pinned_passives.add(node_id)
        points = outcome["points"]
        return {
            "allocated": outcome["allocated"],
            "replaced": outcome["deallocated"],
            "pinned": pin,
            "passivePoints": f"{points['used']}/{points['available']}",
            "ascendancyPoints": f"{points['ascendancyUsed']}/{points['ascendancyAvailable']}",
            "before": before,
            "after": key_stats(session),
        }

    def deallocate_passive(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        node_id = context.data.passive_id(arguments["passive"])
        before = key_stats(session)
        outcome = session.engine.deallocate(node_id)
        session.pinned_passives.difference_update(outcome["deallocated"])
        return {
            "deallocated": outcome["deallocated"],
            "before": before,
            "after": key_stats(session),
        }

    def list_slots(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        sockets = {
            node["id"]: node
            for node in session.engine.nodes(types=["Socket"])
            if "pathDist" in node
        }
        equipment, jewels = [], []
        for slot in session.engine.item_slots():
            item = slot.get("item", {}).get("name")
            if slot["kind"] == "jewel":
                socket = sockets.get(slot["nodeId"])
                if socket is None or not (socket["allocated"] or item):
                    continue
                entry: dict[str, Any] = {
                    "slot": slot["name"],
                    "allocated": socket["allocated"],
                    "pointsAway": socket["pathDist"],
                }
                if "clusterJewelSize" in socket:
                    entry["takesClusterJewels"] = socket["clusterJewelSize"]
                if item:
                    entry["item"] = item
                if slot["name"] in session.pinned_slots:
                    entry["pinned"] = True
                jewels.append(entry)
            elif slot["active"] or item:
                entry = {"slot": slot["name"], "item": item}
                if slot["name"] in session.pinned_slots:
                    entry["pinned"] = True
                if "flaskActive" in slot:
                    entry["inUse"] = slot["flaskActive"]
                    entry.update(
                        {
                            key: slot[key]
                            for key in ("minUptime", "avgUptime", "flaskSustained")
                        }
                    )
                    if slot["flaskApplied"] and not slot["flaskActive"]:
                        # Applied whatever its box says: Mageblood keeps it up.
                        entry["keptUp"] = True
                equipment.append(entry)
        return {
            "equipment": equipment,
            "jewelSockets": sorted(jewels, key=lambda entry: entry["pointsAway"]),
            "note": "Jewel sockets are listed once allocated or filled; find others with find_passives (types: Socket).",
        }

    return [
        Tool(
            name="load_build",
            description="Load an existing Path of Building share code or XML into a named build. By default, preserve core equipment, tree-changing jewel sockets, keystones and main-skill delivery supports for searches. A failed import preserves the previous build.",
            input_schema={
                **schema(
                    {
                        "build": BUILD_PROPERTY,
                        "code": {"type": "string", "minLength": 1},
                        "xml": {"type": "string", "minLength": 1},
                        "lock_core": {"type": "boolean", "default": True},
                    }
                ),
                "oneOf": [{"required": ["code"]}, {"required": ["xml"]}],
            },
            handler=load_build,
        ),
        Tool(
            name="start_build",
            description=(
                "Start a character from scratch: class, ascendancy, level and skills. This replaces "
                "the build of that name. The answer shows whether the skill works and deals damage "
                "before anything is searched."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "class_name": {"type": "string"},
                    "ascendancy": {"type": "string"},
                    "bloodline": {
                        "type": "string",
                        "description": "A secondary ascendancy (see list_classes), if the build has one.",
                    },
                    "level": {"type": "integer", "minimum": 1, "maximum": 100},
                    "main_skill": _MAIN_SKILL,
                    "other_skills": _OTHER_SKILLS,
                    "config": _CONFIG,
                    "custom_mods": {
                        "type": "string",
                        "description": "Modifier lines PoB should apply on top, one per line.",
                    },
                },
                required=["class_name", "ascendancy", "level", "main_skill"],
            ),
            handler=start_build,
        ),
        Tool(
            name="set_skills",
            description=(
                "Replace all socket groups of a build: the main skill and the other skills. Give "
                "the full set; what is left out is removed."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "main_skill": _MAIN_SKILL,
                    "other_skills": _OTHER_SKILLS,
                },
                required=["main_skill"],
            ),
            handler=set_skills,
        ),
        Tool(
            name="set_config",
            description=(
                "Change what Path of Building assumes about the fight. Its numbers are only as true "
                "as these assumptions."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "values": _CONFIG,
                    "custom_mods": {"type": "string"},
                }
            ),
            handler=set_config,
        ),
        Tool(
            name="equip_item",
            description=(
                "Put a specific item into a slot: a unique by title, or any item as text in the "
                "format the game copies (Rarity, name, base, modifier lines). The slot is pinned, "
                "so the searches leave it alone: equipment, flasks and jewels alike."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "slot": {
                        "type": "string",
                        "description": (
                            "Weapon 1, Weapon 2, Helmet, Body Armour, Gloves, Boots, Amulet, Ring 1, "
                            "Ring 2, Belt, Flask 1 to Flask 5, or a jewel socket as list_slots "
                            "names it (Jewel <id>)."
                        ),
                    },
                    "unique": {"type": "string", "description": "Title of a unique."},
                    "anoint": {
                        "type": "string",
                        "description": "Oil-recipe notable to allocate on this amulet.",
                    },
                    "alt_variants": ALT_VARIANTS_PROPERTY,
                    "variant": {
                        "type": "string",
                        "description": "Variant of that unique, if it has several.",
                    },
                    "raw": {
                        "type": "string",
                        "description": (
                            "Item text. A base's implicit counts only when the text has it: a "
                            "tincture without its implicit line does nothing."
                        ),
                    },
                    "flask_in_use": {
                        "type": "boolean",
                        "description": "For flasks: whether PoB counts it as active. Default no.",
                    },
                    "pin": {"type": "boolean", "description": "Default true."},
                },
                required=["slot"],
            ),
            handler=equip_item,
        ),
        Tool(
            name="unequip_item",
            description=(
                "Empty a slot. Unpinned, the searches may fill it again; pinned, it stays empty."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "slot": {"type": "string"},
                    "pin": {"type": "boolean", "description": "Default false."},
                },
                required=["slot"],
            ),
            handler=unequip_item,
        ),
        Tool(
            name="allocate_passive",
            description=(
                "Allocate a passive together with the shortest path to it and pin it, so the tree "
                "search builds around it. Use this for keystones and notables the build depends on, "
                "and for jewel sockets."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "passive": PASSIVE_PROPERTY,
                    "mastery_effect": {
                        "type": "integer",
                        "description": "For a mastery: the id of the effect to select.",
                    },
                    "pin": {"type": "boolean", "description": "Default true."},
                },
                required=["passive"],
            ),
            handler=allocate_passive,
        ),
        Tool(
            name="deallocate_passive",
            description="Deallocate a passive and everything that is only connected through it.",
            input_schema=schema(
                {"build": BUILD_PROPERTY, "passive": PASSIVE_PROPERTY},
                required=["passive"],
            ),
            handler=deallocate_passive,
        ),
        Tool(
            name="list_slots",
            description=(
                "The item slots of a build and what they hold, which are pinned, and the jewel "
                "sockets that are allocated or filled."
            ),
            input_schema=schema({"build": BUILD_PROPERTY}),
            handler=list_slots,
            read_only=True,
        ),
    ]
