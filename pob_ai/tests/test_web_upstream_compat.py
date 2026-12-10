"""Compare the dictionaries served by a release with the installed native games."""

from __future__ import annotations

import re
from collections.abc import Callable

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.games import GameId
from pob_ai.web import create_app
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR

_REQUIRES_POE2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)


def _equipment_socketables(engine: Engine) -> set[str]:
    # PoB varies the socket pool by both type and subtype. Use its craft keys,
    # including variants whose display names are shared by several bases.
    bases: dict[tuple[str, str | None], str] = {}
    for slot in engine.item_slots():
        if slot["kind"] == "equipment":
            for row in engine.item_bases(slot["name"]):
                bases.setdefault((row["type"], row.get("subType")), row["name"])

    names: set[str] = set()
    for base in bases.values():
        pool = engine.runes(base=base)
        if pool["sockets"]:
            assert pool["runes"], base
            names.update(row["name"] for row in pool["runes"])
    assert names
    return names


@pytest.mark.parametrize("game", ["poe1", pytest.param("poe2", marks=_REQUIRES_POE2)])
def test_served_korean_names_match_the_installed_tree(
    game: GameId,
    engine_for_game: Callable[[GameId], Engine],
) -> None:
    with TestClient(create_app(i18n_bundle_dir=DEFAULT_BUNDLE_DIR)) as client:
        response = client.get(f"/api/i18n/{game}/ko")
        response.raise_for_status()
        dictionary = response.json()

    engine = engine_for_game(game)
    assert dictionary["game"] == engine.info["game"] == game
    assert dictionary["treeVersion"] == engine.info["latestTreeVersion"]
    classes = engine.classes()["classes"]
    assert classes
    missing_classes = [
        row["name"]
        for character in classes
        for row in (character, *character["ascendancies"])
        if not (
            dictionary["classes"].get(row["name"])
            or dictionary["classes"].get(row.get("internalName"))
        )
    ]
    assert not missing_classes, (
        f"{game} missing Korean character names: {missing_classes}"
    )
    gems = dictionary["gems"]
    items = dictionary["items"]
    if game == "poe1":
        supports = engine.gems(support=True)
        assert supports
        missing = [
            row["name"]
            for row in supports
            if not re.search("[가-힣]", gems.get(row["name"], ""))
        ]
        assert not missing, f"Missing Korean names for native PoE1 supports: {missing}"
        # Some support names are also item names. The native gem must select
        # the published support translation even when the item differs.
        for row in supports:
            name = row["name"]
            full_name = name + " Support"
            support_label = gems.get(full_name) or items.get(full_name)
            if name in items and support_label and items[name] != support_label:
                assert gems[name] == support_label, name
    else:
        # Tier zero includes granted active skills, but also socketable
        # lineage supports. Only the latter belong in the gem check.
        selectable = [
            row
            for row in engine.gems(types=True)
            if not row.get("fromItem")
            and not row.get("fromTree")
            and (row["support"] or row.get("tier") != 0)
        ]
        assert {row["support"] for row in selectable} == {False, True}
        missing_gems = [
            row["name"]
            for row in selectable
            if not re.search("[가-힣]", gems.get(row["name"], ""))
        ]
        missing_runes = sorted(
            name
            for name in _equipment_socketables(engine)
            if not re.search("[가-힣]", items.get(name, ""))
        )
        assert not (missing_gems or missing_runes), (
            f"Missing Korean PoE2 gems: {missing_gems}, socketables: {missing_runes}"
        )
