"""Snapshot quotes, acquisition filters at the PoB boundary and the public budget tools."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from pob_ai.agent import ToolError, create_toolbox
from pob_ai.engine import Engine
from pob_ai.ladder import PriceTable
from pob_ai.search import (
    BuildSearchOptions,
    BuildSeed,
    GearSearchOptions,
    Goal,
    SupportSearchOptions,
    SearchError,
    search_build,
)


def quote(name: str, value: float | None, **attributes: Any) -> dict[str, Any]:
    return {"name": name, "divineValue": value, **attributes}


def test_cheapest_market_variant_can_be_cheaper_than_the_preferred_base_quote() -> None:
    book = PriceTable(
        "Test",
        {
            "UniqueJewel": [
                quote("Example", 5, variant="First"),
                quote("Example", 1, variant="Second", corrupted=True),
            ]
        },
    )
    assert book.unique("Example") == 5
    assert book.lowest_unique_price("Example") == 1
    assert book.lowest_unique_price("Absent") is None


def market() -> PriceTable:
    return PriceTable(
        "Test",
        {
            "UniqueAccessory": [
                quote("Kaom's Sign", 0.2),
                quote("Andvarius", 1),
                *(
                    quote("Mageblood", n * 100, variant=f"{n} Flasks")
                    for n in (2, 3, 4)
                ),
            ],
            "BaseType": [quote("Helical Ring", 20), quote("Simplex Amulet", 40)],
            "SkillGem": [
                quote("Arc", 0.1, gemLevel=1),
                quote(
                    "Added Lightning Damage Support", 0.1, gemLevel=20, gemQuality=20
                ),
                quote(
                    "Awakened Added Lightning Damage Support",
                    55,
                    gemLevel=5,
                    gemQuality=20,
                ),
            ],
        },
    )


def test_snapshot_uses_native_prices_and_distinguishes_variants(tmp_path: Path) -> None:
    book = PriceTable(
        "Covens",
        {
            "UniqueArmour": [
                quote("Cloak", 2),
                quote("Cloak", 0.4, links=6),
                quote("Cloak", 0.1, corrupted=True),
                quote("Foulborn Cloak", 8, variant="Fire"),
                quote("Foulborn Cloak", 6, variant="Cold"),
            ],
            "BaseType": [
                quote("Helical Ring", 0.5, variant="Hunter"),
                quote("Helical Ring", 20),
                quote("Helical Ring", 24),
                quote("Unquoted Base", None),
            ],
            "SkillGem": [
                quote("Awakened Empower Support", 48, gemLevel=1),
                quote("Awakened Empower Support", 218, gemLevel=5, corrupted=True),
            ],
        },
    )
    path = tmp_path / "league.json"
    book.save(path)
    prices = PriceTable.load(path)
    assert prices.league == "Covens"
    assert prices.unique("Cloak") == 2
    assert prices.unique("Foulborn Cloak") == 6
    assert prices.unique("Foulborn Cloak", "Fire") == 8
    assert prices.unique("Foulborn Cloak", "Current (Fire)") == 8
    assert prices.unique("Foulborn Cloak", "Missing") is None
    assert prices.base("Helical Ring") == 20 and prices.base("Unquoted Base") is None
    assert prices.gem("Awakened Empower", 3, 0, 3) == 48
    assert prices.gem("Awakened Empower", 5, 0, 3) == 218
    assert prices.gem("Awakened Empower", 4, 20, 3) is None


def test_actual_mageblood_roll_and_imported_inventory(engine: Engine) -> None:
    BuildSeed(
        "Witch", "Elementalist", 90, [{"gems": [{"name": "Arc", "level": 1}]}]
    ).start(engine)
    belt = engine.equip("Belt", unique="Mageblood", unique_roll=1)["item"]
    assert belt["leftFlaskCount"] == 4
    options = BuildSearchOptions(
        prices=market(),
        max_item_divines=350,
        parts=("supports",),
        supports=SupportSearchOptions(links=1),
    )
    original = engine.save_xml()
    with pytest.raises(SearchError, match="divine limits"):
        search_build(engine, Goal({"Life": 1}), options)
    assert engine.save_xml() == original
    kept = search_build(engine, Goal({"Life": 1}), options, existing_items_owned=True)
    assert kept.spent_divines == 0 and not kept.purchases


class TraceEngine(Engine):
    """Record the actual batches sent to a live worker, including unaffixed base screenings."""

    def what_if(
        self,
        cases: Sequence[Mapping[str, Any]],
        stats: Sequence[str] | str | None = None,
        full_dps: bool = False,
    ) -> dict[str, Any]:
        self.trials.extend(cases)
        return super().what_if(cases, stats, full_dps)

    trials: list[Mapping[str, Any]]


def test_budget_filters_before_measurement_and_spends_each_ring_once() -> None:
    prices = market()
    engine = TraceEngine(workers=1)
    with engine:
        engine.trials = []
        BuildSeed(
            "Witch", "Elementalist", 90, [{"gems": [{"name": "Arc", "level": 1}]}]
        ).start(engine)
        options = BuildSearchOptions(
            prices=prices,
            max_divines=0.3,
            max_item_divines=0.2,
            parts=("supports", "gear"),
            rounds=2,
            supports=SupportSearchOptions(links=2, exceptional=True),
            gear=GearSearchOptions(
                slots=("Belt", "Ring 1", "Ring 2", "Amulet"),
                rounds=2,
                scaling_bases=True,
            ),
        )
        result = search_build(engine, Goal({"Life": 1}), options)
        assert result.spent_divines == 0.3
        assert {p.name for p in result.purchases} == {"Arc", "Kaom's Sign"}
        assert sum(Decimal(str(p.divines)) for p in result.purchases) == Decimal("0.30")
        items = [case["item"] for case in engine.trials if "item" in case]
        assert [
            (i["slot"], i["unique"]) for i in items if i.get("unique") == "Kaom's Sign"
        ]
        assert not any(
            i.get("unique") in {"Mageblood", "Andvarius"}
            or i.get("slot") == "Ring 2"
            and i.get("unique") == "Kaom's Sign"
            or i.get("craft", {}).get("base") in {"Simplex Amulet", "Helical Ring"}
            for i in items
        )
        gems = {c["gem"].get("name") for c in engine.trials if "gem" in c}
        assert "Added Lightning Damage" in gems
        assert "Awakened Added Lightning Damage" not in gems
        engine.import_code(result.code)
        assert engine.get_item("Ring 1")["item"]["title"] == "Kaom's Sign"
        assert not engine.get_item("Ring 2").get("item")


def test_mcp_prices_apply_to_loadout_and_only_new_upgrade_purchases(
    tmp_path: Path,
) -> None:
    path = tmp_path / "prices.json"
    market().save(path)
    with create_toolbox(out_dir=tmp_path) as box:
        box.call(
            "start_build",
            {
                "class_name": "Witch",
                "ascendancy": "Elementalist",
                "level": 90,
                "main_skill": {"gems": [{"name": "Arc", "level": 1}]},
            },
        )
        for name in ("search_build", "improve_build"):
            with pytest.raises(ToolError, match="invalid"):
                box.call(name, {"prices": str(path), "max_item_divines": -1})
            with pytest.raises(ToolError, match="price snapshot"):
                box.call(name, {"max_divines": 1})
            options = {
                "prices": str(path),
                "max_divines": 0.1 if name == "search_build" else 0,
                "max_item_divines": 0.1,
                "parts": ["supports"],
                "links": 1,
                "rounds": 1,
                "skill_package": False,
            }
            box.call(name, options)
            while (status := box.call("search_status", {"wait_seconds": 30}))[
                "state"
            ] == "running":
                pass
            assert status["state"] == "finished", status
            details = status["search" if name == "search_build" else "improvement"]
            assert details["spent_divines"] == (0.1 if name == "search_build" else 0)
            assert [p["name"] for p in details["purchases"]] == (
                ["Arc"] if name == "search_build" else []
            )
