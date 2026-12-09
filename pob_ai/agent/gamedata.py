"""What Path of Building knows about the game, for looking things up before deciding on a build.

Everything here is the same for every build of a PoB version: classes, gems, uniques, the passives of
the latest tree, configuration options. It is read from an engine once and kept, so lookups work
while the engines that hold builds are busy searching.
"""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Any, Callable, Iterable

from pob_ai.discover import InteractionIndex
from pob_ai.engine import Engine
from pob_ai.games import detect_game_from_info
from pob_ai.search import DELIVERY_TAGS

from .toolbox import ToolError

#: The node types where a class and its ascendancy start: they follow from the class and are not
#: passives anyone takes or gives back.
START_TYPES = ("ClassStart", "AscendClassStart")
# Tags that say what kind of gem it is rather than what it does.
_ATTRIBUTE_TAGS = frozenset(
    {"strength", "dexterity", "intelligence", "support", "exceptional", "low_max_level"}
)


def _terms(query: str | None) -> list[str]:
    return (query or "").lower().split()


def _matches(terms: list[str], *texts: str | Iterable[str]) -> bool:
    """Every term occurs somewhere in the texts (case does not matter)."""
    haystack = " \n".join(
        text if isinstance(text, str) else " \n".join(text) for text in texts
    ).lower()
    return all(term in haystack for term in terms)


@dataclass(frozen=True)
class _Loaded:
    info: dict[str, Any]
    classes: dict[str, Any]
    gems: list[dict[str, Any]]
    uniques: list[dict[str, Any]]
    nodes: list[dict[str, Any]]
    options: list[dict[str, Any]]


class GameData:
    """Lookups over PoB's data. ``engine_factory`` makes the engine the data is read from, once."""

    def __init__(self, engine_factory: Callable[[], Engine] = Engine) -> None:
        self._engine_factory = engine_factory
        self._loaded: _Loaded | None = None
        self._interactions: InteractionIndex | None = None
        self._interaction_lock = Lock()

    @property
    def interactions(self) -> InteractionIndex:
        with self._interaction_lock:
            if self._interactions is None:
                with self._engine_factory() as engine:
                    engine.new_build()
                    self._interactions = InteractionIndex(engine)
        return self._interactions

    @property
    def _data(self) -> _Loaded:
        if self._loaded is None:
            with self._engine_factory() as engine:
                engine.new_build()
                self._loaded = _Loaded(
                    info=engine.info,
                    classes=engine.classes(),
                    gems=engine.gems(),
                    uniques=engine.uniques(text=True),
                    nodes=engine.nodes(),
                    options=engine.config_options(),
                )
        return self._loaded

    # ------------------------------------------------------------------------------------------

    def classes(self) -> dict[str, Any]:
        data = self._data
        return {
            "game": detect_game_from_info(data.info),
            "pobVersion": data.info["pobVersion"],
            "treeVersion": data.info["latestTreeVersion"],
            "classes": [
                {
                    "name": entry["name"],
                    "ascendancies": [a["name"] for a in entry["ascendancies"]],
                }
                for entry in data.classes["classes"]
            ],
            "bloodlines": [
                entry["name"] for entry in data.classes["secondaryAscendancies"]
            ],
        }

    def _ascendancy_labels(self) -> dict[str, str]:
        """What passives carry as their ascendancy, to the name the game shows."""
        labels = {}
        for entry in self._data.classes["classes"]:
            for ascendancy in entry["ascendancies"]:
                labels[ascendancy["internalName"]] = ascendancy["name"]
        for bloodline in self._data.classes["secondaryAscendancies"]:
            labels[bloodline["internalName"]] = bloodline["name"]
        return labels

    def ascendancy(self, name: str) -> dict[str, Any]:
        labels = self._ascendancy_labels()
        wanted = name.strip().lower()
        internal = next(
            (
                label
                for label, shown in labels.items()
                if wanted in (label.lower(), shown.lower())
            ),
            None,
        )
        if internal is None:
            raise ToolError(
                f"there is no ascendancy or bloodline named '{name}'; "
                f"the names are {sorted(set(labels.values()))}"
            )
        passives = [
            self._passive(node, labels)
            for node in self._data.nodes
            if node.get("ascendancy") == internal and node["type"] not in START_TYPES
        ]
        passives.sort(key=lambda node: (node["type"] != "Notable", node["name"]))
        return {"ascendancy": labels[internal], "passives": passives}

    def _passive(self, node: dict[str, Any], labels: dict[str, str]) -> dict[str, Any]:
        described: dict[str, Any] = {
            "id": node["id"],
            "name": node["name"],
            "type": node["type"],
        }
        if "ascendancy" in node:
            described["ascendancy"] = labels.get(node["ascendancy"], node["ascendancy"])
        if node["type"] == "Mastery":
            described["effects"] = [
                {"id": effect["id"], "stats": effect["stats"]}
                | ({"unmodelled": True} if effect["unsupported"] else {})
                for effect in node.get("effects", [])
            ]
        else:
            described["stats"] = node["stats"]
            if node["unsupported"]:
                # Path of Building leaves these lines out of its calculation.
                described["unmodelled"] = node["unsupportedLines"]
        return described

    def passives(
        self, query: str | None, types: list[str] | None, limit: int
    ) -> dict[str, Any]:
        terms = _terms(query)
        wanted = set(types or ("Keystone", "Notable"))
        labels = self._ascendancy_labels()
        found = []
        for node in self._data.nodes:
            if node["type"] not in wanted:
                continue
            texts = [node["name"], node.get("stats", [])]
            for effect in node.get("effects", []):
                texts.append(effect["stats"])
            if _matches(terms, *texts):
                found.append(node)
        found.sort(key=lambda node: (node["name"], node["id"]))
        return {
            "total": len(found),
            "passives": [self._passive(node, labels) for node in found[:limit]],
        }

    def passive_by_name(self, name: str) -> list[dict[str, Any]]:
        """Keystones and notables with exactly that name (masteries share names and go by id)."""
        wanted = name.strip().lower()
        return [
            node
            for node in self._data.nodes
            if node["name"].lower() == wanted
            and node["type"] in ("Keystone", "Notable")
        ]

    def passive_id(self, passive: int | str) -> int:
        """The id of a passive given by id or by the exact name of a keystone or notable.

        An id is taken as it is: passives that a cluster jewel adds exist in a build only.
        """
        if isinstance(passive, int):
            return passive
        found = self.passive_by_name(passive)
        if len(found) == 1:
            return found[0]["id"]
        if not found:
            raise ToolError(
                f"no keystone or notable is named exactly '{passive}'; search with find_passives, "
                "and give masteries and small passives by id"
            )
        choices = [
            f"{node['id']} ({node.get('ascendancy', 'main tree')})" for node in found
        ]
        raise ToolError(
            f"several passives are named '{passive}'; give the id of the one you mean: {choices}"
        )

    def node(self, node_id: int) -> dict[str, Any] | None:
        return next((node for node in self._data.nodes if node["id"] == node_id), None)

    # ------------------------------------------------------------------------------------------

    def gems(
        self, query: str | None, tags: list[str] | None, kind: str | None, limit: int
    ) -> dict[str, Any]:
        terms = _terms(query)
        wanted_tags = {tag.lower() for tag in tags or ()}
        found = []
        for gem in self._data.gems:
            if gem["legacy"] or gem["unsupported"]:
                continue
            if kind is not None and gem["support"] != (kind == "support"):
                continue
            if not wanted_tags <= set(gem["tags"]):
                continue
            if _matches(terms, gem["name"], gem.get("description", "")):
                found.append(gem)
        # A name that starts with the query comes before one that only mentions it.
        first = terms[0] if terms else ""
        found.sort(
            key=lambda gem: (not gem["name"].lower().startswith(first), gem["name"])
        )
        return {
            "total": len(found),
            "gems": [self._gem(gem) for gem in found[:limit]],
        }

    def _gem(self, gem: dict[str, Any]) -> dict[str, Any]:
        described: dict[str, Any] = {
            "name": gem["name"],
            "kind": "support" if gem["support"] else "skill",
            **({"parts": gem["parts"]} if gem.get("parts") else {}),
            "tags": sorted(set(gem["tags"]) - _ATTRIBUTE_TAGS),
            "levelReq": gem["levelReq"],
        }
        if gem.get("description"):
            described["description"] = gem["description"]
        if gem["exceptional"]:
            described["exceptional"] = True
        if gem["vaal"]:
            described["vaal"] = True
        if gem["support"] and DELIVERY_TAGS & set(gem["tags"]):
            # Changes how the supported skill is used; the search never links or replaces these.
            described["changesHowSkillIsUsed"] = True
        return described

    def support_names(self) -> set[str]:
        return {gem["name"] for gem in self._data.gems if gem["support"]}

    def unique_titles(self) -> set[str]:
        return {unique["title"] for unique in self._data.uniques}

    # ------------------------------------------------------------------------------------------

    def uniques(
        self, query: str | None, item_type: str | None, limit: int
    ) -> dict[str, Any]:
        terms = _terms(query)
        types = sorted({unique["type"] for unique in self._data.uniques})
        if item_type is not None and item_type not in types:
            raise ToolError(
                f"there is no item type '{item_type}'; the types are {types}"
            )
        found = [
            unique
            for unique in self._data.uniques
            if (item_type is None or unique["type"] == item_type)
            and _matches(
                terms, unique["title"], unique["implicits"], unique["explicits"]
            )
        ]
        first = " ".join(terms)
        found.sort(
            key=lambda unique: (first not in unique["title"].lower(), unique["title"])
        )
        return {
            "total": len(found),
            "uniques": [self._unique(unique) for unique in found[:limit]],
        }

    def _unique(self, unique: dict[str, Any]) -> dict[str, Any]:
        described: dict[str, Any] = {
            "title": unique["title"],
            "base": unique["baseName"],
            "type": unique["type"],
            "levelReq": unique["levelReq"],
            "lines": [*unique["implicits"], *unique["explicits"]],
        }
        if unique["unsupported"]:
            # Path of Building leaves these lines out of its calculation.
            described["unmodelled"] = unique["unsupported"]
        if unique.get("altVariantSlots"):
            described.update(
                {
                    key: unique[key]
                    for key in ("variants", "altVariantSlots", "altVariants")
                }
            )
        return described

    # ------------------------------------------------------------------------------------------

    def config_options(self, query: str | None, limit: int) -> dict[str, Any]:
        terms = _terms(query)
        found = [
            option
            for option in self._data.options
            if _matches(
                terms, option["var"], option.get("label", ""), option.get("section", "")
            )
        ]
        return {
            "total": len(found),
            "options": [self._option(option) for option in found[:limit]],
        }

    def _option(self, option: dict[str, Any]) -> dict[str, Any]:
        described = {
            key: option[key]
            for key in ("var", "label", "section", "type", "default")
            if key in option
        }
        if option.get("choices"):
            described["choices"] = [choice["value"] for choice in option["choices"]]
        return described

    def option(self, var: str) -> dict[str, Any] | None:
        return next(
            (option for option in self._data.options if option["var"] == var), None
        )
