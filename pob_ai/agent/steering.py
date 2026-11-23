"""What a model tells the searches about their own choices.

A search maximises a number. What the number does not show about a support, a unique or a passive
is the model's to judge, and these lists are how it says so: supports a search has to leave linked,
and supports, uniques and passives the build must not have. Like the goal they belong to the build
and stay until the model changes them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .gamedata import START_TYPES, GameData
from .toolbox import ToolError

#: The lists as a tool takes them. A list that is left out stays as it was; [] clears it.
STEERING_PROPERTIES: dict[str, Any] = {
    "keep_gems": {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            "Supports you linked to the main skill that the search must not replace, by exact "
            "name. Supports that change how the skill is used are kept anyway."
        ),
    },
    "avoid_gems": {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            "Supports the main skill must not be linked to, by exact name: ones whose number "
            "hides what they cost the build in play. Linked ones are taken out."
        ),
    },
    "avoid_uniques": {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            "Uniques no searched slot may hold, by exact title. Worn ones are taken off."
        ),
    },
    "avoid_passives": {
        "type": "array",
        "items": {"anyOf": [{"type": "integer"}, {"type": "string"}]},
        "description": (
            "Passives the tree must not have, by id or by the exact name of a keystone or "
            "notable. They are not taken, not passed through on the way to others, and given "
            "back where allocated."
        ),
    },
}


@dataclass(frozen=True)
class Steering:
    """The lists in force for a build."""

    kept_gems: frozenset[str] = frozenset()
    avoided_gems: frozenset[str] = frozenset()
    avoided_uniques: frozenset[str] = frozenset()
    avoided_passives: frozenset[int] = frozenset()


def steering_from(
    arguments: Mapping[str, Any], last: Steering, data: GameData
) -> Steering:
    """The lists a call gives, and for those it does not give the ones in force before.

    A name Path of Building does not know is a mistake, not something to skip quietly.
    """
    supports = data.support_names()
    support_names = ("exact names of support gems", "find_gems")
    return Steering(
        kept_gems=_names(
            arguments, "keep_gems", supports, last.kept_gems, *support_names
        ),
        avoided_gems=_names(
            arguments, "avoid_gems", supports, last.avoided_gems, *support_names
        ),
        avoided_uniques=_names(
            arguments,
            "avoid_uniques",
            data.unique_titles(),
            last.avoided_uniques,
            "exact titles of uniques",
            "find_uniques",
        ),
        avoided_passives=_passives(arguments, last.avoided_passives, data),
    )


def _names(
    arguments: Mapping[str, Any],
    key: str,
    known: set[str],
    last: frozenset[str],
    what: str,
    lookup: str,
) -> frozenset[str]:
    if key not in arguments:
        return last
    unknown = [name for name in arguments[key] if name not in known]
    if unknown:
        raise ToolError(
            f"{key} takes {what}, and these are none: {unknown}. Look them up with {lookup}."
        )
    return frozenset(arguments[key])


def _passives(
    arguments: Mapping[str, Any], last: frozenset[int], data: GameData
) -> frozenset[int]:
    if "avoid_passives" not in arguments:
        return last
    avoided = set()
    for passive in arguments["avoid_passives"]:
        try:
            node = data.node(data.passive_id(passive))
        except ToolError as error:
            raise ToolError(f"avoid_passives: {error}") from error
        if node is None or node["type"] in START_TYPES:
            raise ToolError(
                f"avoid_passives: {passive!r} is no passive of the tree that a search could "
                "take; find ids with find_passives"
            )
        avoided.add(node["id"])
    return frozenset(avoided)


def check_steering(
    steering: Steering,
    linked: set[str],
    pinned_passives: set[int],
    pinned_items: Mapping[str, str],
) -> None:
    """Refuse lists that contradict each other or what the model itself put into the build.

    ``linked`` are the gems of the main skill's socket group, ``pinned_items`` the titles of
    the items in pinned slots, by slot.
    """
    both = sorted(steering.kept_gems & steering.avoided_gems)
    if both:
        raise ToolError(f"{both} cannot be in keep_gems and in avoid_gems at once")
    unlinked = sorted(steering.kept_gems - linked)
    if unlinked:
        raise ToolError(
            f"keep_gems names supports that are not linked to the main skill: {unlinked}. "
            "A search does not link them itself: link them with set_skills, or give keep_gems "
            "without them."
        )
    pinned = sorted(steering.avoided_passives & pinned_passives)
    if pinned:
        raise ToolError(
            f"avoid_passives names passives you pinned: {pinned}. "
            "deallocate_passive gives a passive back and unpins it."
        )
    for slot, title in pinned_items.items():
        if title in steering.avoided_uniques:
            raise ToolError(
                f"avoid_uniques names {title}, which you pinned in {slot}. "
                "unequip_item takes it off and unpins the slot."
            )


def describe_ruled_out(steering: Steering, data: GameData) -> dict[str, list[str]]:
    """What a build's searches must not use, as it is shown back; empty kinds are left out."""
    passives = []
    for node_id in sorted(steering.avoided_passives):
        node = data.node(node_id)
        assert node is not None, (
            node_id
        )  # steering_from only lets passives of the tree through
        passives.append(f"{node['name']} ({node_id})")
    kinds = {
        "gems": sorted(steering.avoided_gems),
        "uniques": sorted(steering.avoided_uniques),
        "passives": passives,
    }
    return {kind: names for kind, names in kinds.items() if names}
