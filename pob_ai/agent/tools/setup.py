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
    GAME_PROPERTY,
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


def _groups(
    arguments: dict[str, Any], *, equipment_links_skills: bool = True
) -> list[dict[str, Any]]:
    main = arguments["main_skill"]
    main_group: dict[str, Any] = {"gems": [_gem(entry) for entry in main["gems"]]}
    if "slot" in main:
        main_group["slot"] = main["slot"]
    elif equipment_links_skills:
        main_group["slot"] = "Body Armour"
    groups = [main_group]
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
        "game": getattr(engine, "game", "poe1"),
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


def _item_tree_changes(outcome: dict[str, Any]) -> dict[str, Any]:
    return {
        key: outcome[native_key]
        for key, native_key in (
            ("allocated", "allocatedNodeIds"),
            ("deallocated", "deallocated"),
            ("displaced", "displaced"),
        )
        if outcome.get(native_key)
    }


def _jewel_radius(radius: dict[str, Any]) -> dict[str, Any]:
    summary = {
        key: radius[key] for key in ("nodeId", "inner", "outer", "label", "active")
    }
    if "allocatableNodeIds" in radius:
        summary["allocatableCount"] = len(radius["allocatableNodeIds"])
    return summary


def tools(context: Context) -> list[Tool]:
    def load_build(arguments: dict[str, Any]) -> dict[str, Any]:
        name = arguments.get("build", "main")
        game = arguments.get("game", "auto")
        with context.sessions.importing(name, game=game) as session:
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
        game = arguments.get("game", "auto")
        session = context.sessions.open(name, game=game)
        config = dict(arguments.get("config", {}))
        links_in_gear = getattr(session.engine, "profile", None)
        eq_links = (
            links_in_gear.equipment_links_skills if links_in_gear is not None else True
        )
        seed = BuildSeed(
            class_name=arguments["class_name"],
            ascendancy=arguments["ascendancy"],
            level=arguments["level"],
            skills=_groups(arguments, equipment_links_skills=eq_links),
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
        links_in_gear = getattr(session.engine, "profile", None)
        eq_links = (
            links_in_gear.equipment_links_skills if links_in_gear is not None else True
        )
        session.engine.set_skills(_groups(arguments, equipment_links_skills=eq_links))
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
        before = key_stats(session)
        equipped = session.engine.equip(
            slot,
            raw=arguments.get("raw"),
            unique=arguments.get("unique"),
            unique_base=arguments.get("unique_base"),
            variant=arguments.get("variant"),
            alt_variants=arguments.get("alt_variants"),
            variant_groups=arguments.get("variant_groups"),
            anoint=arguments.get("anoint"),
            runes=arguments.get("runes"),
            flask_active=arguments.get("flask_in_use"),
        )
        pinned = bool(arguments.get("pin", True))
        if pinned:
            session.pinned_slots.add(slot)
        else:
            session.pinned_slots.discard(slot)
        detail = session.engine.get_item(slot)["item"]
        result: dict[str, Any] = {
            "slot": slot,
            "item": detail["name"],
            "mods": [
                *detail.get("enchantModifiers", []),
                *detail["implicits"],
                *detail["explicits"],
            ],
            "pinned": pinned,
            "before": before,
            "after": key_stats(session),
            **_item_tree_changes(equipped),
        }
        if detail["unsupportedLines"]:
            result["unmodelled"] = detail["unsupportedLines"]
        for key in (
            "anoints",
            "runes",
            "variant",
            "variantGroups",
            "changesPassiveTree",
        ):
            if detail.get(key):
                result[key] = detail[key]
        if detail["altVariantSlots"]:
            result.update(
                {key: detail[key] for key in ("altVariantSlots", "altVariants")}
            )
        if grants := detail.get("grantedPassives"):
            result["grantedPassives"] = [
                {key: node[key] for key in ("id", "name", "type")} for node in grants
            ]
        if radius := detail.get("jewelRadius"):
            result["jewelRadius"] = _jewel_radius(radius)
        if radii := detail.get("jewelRadii"):
            result["jewelRadii"] = [_jewel_radius(radius) for radius in radii]
        if "flaskActive" in equipped:
            result["inUse"] = equipped["flaskActive"]
            result.update(
                {
                    key: equipped[key]
                    for key in ("minUptime", "avgUptime", "flaskSustained")
                    if key in equipped
                }
            )
        if equipped.get("active") is False:
            result["note"] = (
                "The slot is not active: a jewel only counts once its socket is allocated."
            )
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
        return {
            "slot": slot,
            "pinned": pinned,
            "before": before,
            "after": key_stats(session),
            **_item_tree_changes(emptied),
        }

    def allocate_passive(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        node_id = context.data_for(getattr(session.engine, "game", "poe1")).passive_id(
            arguments["passive"]
        )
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
        node_id = context.data_for(getattr(session.engine, "game", "poe1")).passive_id(
            arguments["passive"]
        )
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
                            if key in slot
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
                        "game": GAME_PROPERTY,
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
                    "game": GAME_PROPERTY,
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
                "so the searches leave it alone: equipment, flasks and jewels alike. The result "
                "includes the item's measured passive grants and any changes to tree allocation."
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
                    "unique_base": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Exact base name when several items share a unique title.",
                    },
                    "anoint": {
                        "type": "string",
                        "description": "Oil-recipe notable to allocate on this amulet.",
                    },
                    "runes": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "description": "PoE2 runes or soul cores to socket into this item.",
                    },
                    "alt_variants": ALT_VARIANTS_PROPERTY,
                    "variant_groups": {
                        "type": "object",
                        "propertyNames": {"pattern": "^[1-9][0-9]*$"},
                        "additionalProperties": {"type": "integer", "minimum": 1},
                        "description": "Native variant group IDs mapped to selected option IDs.",
                    },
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
                        "description": (
                            "Set the flask or charm's active checkbox as part of equipping it."
                        ),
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
