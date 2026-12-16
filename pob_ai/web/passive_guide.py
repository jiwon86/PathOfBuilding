"""Read-only passive map for the desktop's selected account build."""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Callable
from functools import cache, lru_cache
from typing import Any

from pob_ai.engine import EngineError
from pob_ai.games import GameId

from .i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle, StaleDictionaryError
from .localization_templates import INDEXED_SLOT, valid_stat_template
from .sessions import WebSession, WebSessionManager

_STARTS = {"ClassStart", "AscendClassStart"}
_MILESTONES = {"Notable", "Keystone", "Mastery", "Socket"}
_SETS = ("main", "set1", "set2", "set3")
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")


@cache
def _installed_bundle() -> I18nBundle | None:
    if DEFAULT_BUNDLE_DIR.is_dir():
        return I18nBundle(DEFAULT_BUNDLE_DIR)
    return None


@lru_cache(maxsize=4)
def _passive_labels(raw: bytes) -> dict[str, Any]:
    """Index only public dictionary data, never build contents."""
    data = json.loads(raw)
    field = "ko" if data["lang"] == "ko" else "text"
    templates: dict[str, str] = {}
    for row in data["statTemplates"]:
        key, text = row["en"], row[field]
        if templates.setdefault(key, text) != text:
            templates[key] = ""  # Multiple translations for the same English pattern.
    return {
        "classes": data["classes"],
        "nodesById": data["nodesById"],
        "nodeNames": data.get("nodeNames", {}),
        "exactStats": data["exactStats"],
        "templates": templates,
    }


def _labels(
    bundle: I18nBundle | None, game: GameId, tree: str, lang: str
) -> dict[str, Any]:
    if lang == "en":
        return {}
    bundle = bundle or _installed_bundle()
    if bundle is None:
        return {}
    try:
        payload = bundle.dictionary(game, "ja" if lang == "ja" else "ko").for_tree(tree)
    except (KeyError, StaleDictionaryError):
        # Optional locale unavailable or a saved build on a different tree.
        return {}
    return _passive_labels(payload.raw)


def _stat(line: str, labels: dict[str, Any]) -> str:
    if not labels:
        return line
    if exact := labels["exactStats"].get(line):
        return str(exact)
    key = _NUMBER.sub("#", line)
    template = labels["templates"].get(key)
    if not template or "#" in line or not valid_stat_template(key, template):
        return line
    values = _NUMBER.findall(line)
    if "{" in template:
        return INDEXED_SLOT.sub(lambda m: values[int(m[1])], template)
    captures = iter(values)
    return re.sub("#", lambda _: next(captures), template)


def _name(node: dict[str, Any], pos: dict[str, Any], labels: dict[str, Any]) -> str:
    english = node["name"]
    # A class branch, variant or jewel can change the meaning of a base node ID.
    for key in (node.get("variantEffect"), pos.get("variantId"), node["id"]):
        if key is not None:
            row = labels.get("nodesById", {}).get(str(key))
            if row and row.get("en") == english and row.get("name"):
                return str(row["name"])
    return str(labels.get("nodeNames", {}).get(english) or english)


def _visit_order(starts: list[int], neighbors: dict[int, set[int]]) -> list[int]:
    """Stable multi-source BFS for display. PoB does not store allocation chronology."""
    queue = deque(starts)
    seen = set(starts)
    ordered = []
    while queue:
        current = queue.popleft()
        ordered.append(current)
        for other in sorted(neighbors[current] - seen):
            seen.add(other)
            queue.append(other)
    # Jewel-granted access can leave nodes disconnected from every start.
    ordered.extend(sorted(neighbors.keys() - seen))
    return ordered


def build_passive_guide(
    sessions: WebSessionManager,
    session: WebSession,
    lang: str,
    build_handle: str,
    *,
    bundle: I18nBundle | None = None,
    expected_revision: int | None = None,
    revalidate: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Project one locked spec into a map, without exporting the web session ID."""
    with sessions.use_engine(
        session, expected_revision=expected_revision, revalidate=revalidate
    ) as engine:
        revision, build_name, game = (
            session.history.revision,
            session.name,
            session.game,
        )
        summary = engine.summary()
        allocated = {n["id"]: n for n in engine.allocated_tree()["nodes"]}
        # The spec layout includes cluster subgraphs and active class/variant IDs.
        layout = engine.tree_layout(include_dynamic=True)

    positions = {n["id"]: n for n in layout["nodes"] if n["id"] in allocated}
    starts = sorted(
        (i for i, n in allocated.items() if n["type"] in _STARTS),
        key=lambda i: (allocated[i]["type"] != "ClassStart", i),
    )
    if not starts or positions.keys() != allocated.keys():
        raise EngineError("The active passive tree has incomplete node geometry")

    neighbors: dict[int, set[int]] = {i: set() for i in allocated}
    for i, pos in positions.items():
        for j in pos["linked"]:
            # Native class-to-ascendancy links are internal, not drawn on the map.
            if (
                j in positions
                and i != j
                and pos["ascendancy"] == positions[j]["ascendancy"]
            ):
                neighbors[i].add(j)
                neighbors[j].add(i)

    labels = _labels(bundle, game, summary["treeVersion"], lang)
    classes = labels.get("classes", {})
    counts = dict.fromkeys(_SETS, 0)
    nodes = []
    for index, i in enumerate(_visit_order(starts, neighbors)):
        node, pos = allocated[i], positions[i]
        is_start = node["type"] in _STARTS
        mode = node.get("allocMode", 0)
        if not is_start:
            counts[_SETS[mode]] += 1
        asc = node.get("ascendancy")
        nodes.append(
            {
                "id": i,
                "x": pos["x"],
                "y": pos["y"],
                "name": _name(node, pos, labels),
                "nameEn": node["name"],
                "type": node["type"],
                "ascendancy": classes.get(asc, asc),
                "weaponSet": mode,
                "stats": [_stat(line, labels) for line in node["stats"]],
                "order": 0 if is_start else index - len(starts) + 1,
                "isStart": is_start,
                "isMilestone": node["type"] in _MILESTONES,
                "attributeChoice": node["name"] if node.get("isAttribute") else None,
                "masteryEffect": node.get("selectedEffect"),
            }
        )

    ascendancy = summary["ascendClassName"]
    return {
        "game": game,
        "buildHandle": build_handle,
        "buildName": build_name,
        "className": classes.get(summary["className"], summary["className"]),
        "ascendancyName": None
        if ascendancy == "None"
        else classes.get(ascendancy, ascendancy),
        "treeVersion": summary["treeVersion"],
        "revision": revision,
        "totalAllocated": len(nodes) - len(starts),
        "weaponSetCounts": counts,
        "bounds": {
            "minX": min(n["x"] for n in nodes),
            "maxX": max(n["x"] for n in nodes),
            "minY": min(n["y"] for n in nodes),
            "maxY": max(n["y"] for n in nodes),
        },
        "nodes": nodes,
        "edges": [
            [i, j] for i in sorted(neighbors) for j in sorted(neighbors[i]) if i < j
        ],
    }
