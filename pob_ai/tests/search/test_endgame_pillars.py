"""엔드게임 후보를 실제 PoB 아이템, 장착 상태와 패시브 예산으로 검증한다."""

from dataclasses import replace

import pytest

from pob_ai.engine import Engine
from pob_ai.improve import UpgradeBudget, improve_build
from pob_ai.ladder import PriceTable
from pob_ai.search import (
    BuildSearchOptions,
    ClusterSearchOptions,
    GearSearchOptions,
    Goal,
    JewelSearchOptions,
    RareQuality,
    search_build,
    search_clusters,
    search_jewels,
)
from pob_ai.search._uniques import unique_choices
from pob_ai.search.budget import AcquisitionBudget
from pob_ai.search._mageblood import search_mageblood
from pob_ai.search.rares import best_bases, compose_rare


def test_heist_base_survives_blank_ranking_and_can_roll_four_suffixes(
    witch: Engine,
) -> None:
    goal = Goal({"Int": 1, "Dex": 1, "Str": 1, "CombinedDPS": 1})
    plain = best_bases(witch, goal, "Amulet", 90, 1)
    enriched = best_bases(witch, goal, "Amulet", 90, 1, scaling_bases=True)
    assert enriched[:1] == plain
    assert {"Simplex Amulet", "Focused Amulet"} <= set(enriched)
    rings = best_bases(witch, goal, "Ring 1", 90, 1, scaling_bases=True)
    assert {"Cogwork Ring", "Helical Ring", "Manifold Ring"} <= set(rings)
    item = compose_rare(
        witch,
        goal,
        "Ring 1",
        "Helical Ring",
        90,
        RareQuality(tier=1, roll=1.0, item_level=86),
    )
    assert len(item.craft["suffixes"]) == 4
    assert witch.affixes(item.craft)["suffixes"] == {"used": 4, "limit": 4}
    witch.equip("Ring 1", craft=item.craft)
    assert goal.fitness(witch.evaluate(goal.stats)["stats"]) == pytest.approx(
        item.fitness
    )


def test_current_variants_foulborn_and_applied_aura_choices(witch: Engine) -> None:
    witch.add_skill_groups(
        [{"gems": [{"name": "Wrath"}, {"name": "Clarity", "enabled": False}]}]
    )
    slot = "Jewel 7960"
    wanted = {"Watcher's Eye", "Sublime Vision"}
    other = frozenset(
        r["title"] for r in witch.uniques(slot=slot) if r["title"] not in wanted
    )
    choices = list(
        unique_choices(
            witch, slot, 90, "Witch", other, False, set(), physical=False, variants=True
        )
    )
    assert {c.spec["unique"] for c in choices} == wanted
    assert all(
        v == "None" or v.startswith("Wrath")
        for c in choices
        for v in (c.spec["variant"], *c.spec.get("alt_variants", ()))
    )
    triple = next(
        c for c in choices if "None" not in c.spec.get("alt_variants", ("None",))
    )
    witch.allocate(7960)
    assert (
        witch.equip(slot, **triple.spec)["item"]["altVariants"]
        == triple.spec["alt_variants"]
    )
    witch.set_skills([{"gems": [{"name": "Arc"}]}])
    assert not list(
        unique_choices(
            witch, slot, 90, "Witch", other, False, set(), physical=False, variants=True
        )
    )

    other = frozenset(
        r["title"] for r in witch.uniques(slot="Amulet") if r["title"] != "Astramentis"
    )
    prices = PriceTable(
        "Test",
        {"UniqueAccessory": [{"name": "Foulborn Astramentis", "divineValue": 1}]},
    )
    market = AcquisitionBudget(witch, prices, 1, None, owned=True)
    choices = list(
        unique_choices(
            witch,
            "Amulet",
            90,
            "Witch",
            other,
            True,
            set(),
            physical=False,
            variants=True,
            market=market,
        )
    )
    mutation = next(c for c in choices if c.spec.get("foulborn"))
    assert market.item("Amulet", mutation.spec, mutation.info)
    assert (
        witch.equip("Amulet", **mutation.spec)["item"]["title"]
        == "Foulborn Astramentis"
    )
    assert witch.equip("Amulet", unique="Astramentis")["item"]["title"] == "Astramentis"
    title = "Doedre's Tongue"
    amulets = frozenset(
        r["title"] for r in witch.uniques(slot="Amulet") if r["title"] != title
    )
    grouped = list(
        unique_choices(
            witch,
            "Amulet",
            90,
            "Witch",
            amulets,
            True,
            set(),
            physical=False,
            variants=True,
        )
    )
    assert {
        c.spec["variant_groups"]["1"] for c in grouped if "foulborn" not in c.spec
    } == {1, 2, 3}
    witch.equip("Amulet", **grouped[-1].spec)
    assert (
        f"Selected Variant Group: 1={grouped[-1].spec['variant_groups']['1']}"
        in witch.get_item("Amulet")["item"]["raw"]
    )


def test_real_radius_jewel_beats_normal_then_restores_the_winning_socket(
    witch: Engine,
) -> None:
    witch.allocate(7960)
    slot = "Jewel 7960"
    witch.equip(
        slot, raw="Rarity: RARE\nSeed\nCobalt Jewel\nImplicits: 0\n+5 to maximum Life"
    )
    before_nodes = {n["id"] for n in witch.nodes(allocated=True)}
    available = witch.uniques(slot=slot, choices=True)
    physical = {r["title"] for r in available if r["choices"]["physical"]}
    assert {
        "The Light of Meaning",
        "Split Personality",
        "Emperor's Mastery",
        "Emperor's Might",
        "Emperor's Wit",
        "Emperor's Cunning",
        "Thread of Hope",
        "Unnatural Instinct",
    } <= physical
    opts = JewelSearchOptions(
        tree_jewels=True,
        all_variants=True,
        rares=None,
        stand_in=False,
        slots=frozenset({slot}),
        rounds=1,
        excluded_uniques=frozenset(
            r["title"] for r in available if r["title"] != "The Light of Meaning"
        ),
    )
    goal = Goal({"Life": 1})
    result = search_jewels(witch, goal, opts)
    assert result.moves and result.fitness > result.fitness_before
    assert witch.get_item(slot)["item"]["variant"] == "Life"
    expected = witch.get_item(slot)["item"]["raw"]
    assert not search_jewels(witch, goal, opts).moves
    assert not search_jewels(witch, goal, replace(opts, locked=frozenset({slot}))).moves
    assert witch.get_item(slot)["item"]["raw"] == expected
    assert {n["id"] for n in witch.nodes(allocated=True)} == before_nodes


def test_twelve_small_passives_beat_eight_at_the_same_point_budget(
    witch: Engine,
) -> None:
    witch.allocate(7960)
    start = witch.save_xml()
    goal = Goal({"Int": 1})
    opts = ClusterSearchOptions(
        node_counts=(8, 12), top_k=1, max_sockets=1, slots=frozenset({"Jewel 7960"})
    )
    catalog = witch.cluster_options()["skills"][0]
    assert {25, 35} <= {m.get("effect") for m in catalog["smallAffixes"]}
    result = search_clusters(witch, goal, opts)
    craft = result.moves[0].craft
    assert craft["cluster"]["nodes"] == 12
    assert "35% increased Effect" in witch.get_item("Jewel 7960")["item"]["raw"]
    graph = witch.cluster_nodes(7960)
    assert (
        result.moves[0].small_passives
        == sum(n["type"] == "Normal" and n["allocated"] for n in graph)
        >= 8
    )
    points = witch.summary()["points"]
    assert points["used"] <= points["available"]
    witch.load_xml(start)
    eight = search_clusters(witch, goal, replace(opts, node_counts=(8,)))
    assert result.fitness > eight.fitness
    witch.load_xml(start)
    budget = witch.summary()["points"]["available"]
    while (spare := budget - witch.summary()["points"]["used"] - 4) > 0:
        nodes = witch.nodes(
            allocated=False, types=["Normal"], max_path_dist=min(spare, 7), paths=True
        )
        chosen = max(
            (n for n in nodes if n.get("path") and not n.get("ascendancy")),
            key=lambda n: (len(n["path"]), -n["id"]),
        )
        witch.allocate(chosen["id"])
    partial = search_clusters(
        witch, goal, replace(opts, node_counts=(12,), max_refunds=0)
    )
    assert partial.moves and not partial.moves[0].refunded
    assert 0 < sum(n["allocated"] for n in witch.cluster_nodes(7960)) <= 4


def test_endgame_build_selects_four_permanent_distinct_magic_flasks_and_preserves_pin(
    witch: Engine,
) -> None:
    preset = BuildSearchOptions().with_power_search(90, endgame=True)
    assert preset.gear.rares == RareQuality(
        tier=1, roll=1.0, item_level=86, bench=True, eldritch=True
    )
    assert (
        preset.gear.scaling_bases
        and preset.gear.all_variants
        and preset.supports.exceptional
    )
    assert preset.jewels.tree_jewels and preset.jewels.all_variants and preset.clusters
    assert preset.clusters.node_counts == (8, 12)
    assert not BuildSearchOptions().with_power_search(90).endgame
    witch.equip(
        "Belt",
        raw="Rarity: RARE\nTest Belt\nLeather Belt\nImplicits: 0\n+25 to Armour\n+80 to maximum Life",
    )
    witch.equip("Flask 3", craft={"base": "Ruby Flask"})
    witch.set_flask_active("Flask 3", True)
    witch.equip("Flask 5", raw="Rarity: NORMAL\nPrismatic Tincture")
    witch.set_flask_active("Flask 5", True)
    pinned = witch.get_item("Flask 5")
    witch.set_config({"enemyIsBoss": "None", "conditionBeenHitRecently": False})
    config = witch.get_config()
    banned = frozenset(
        r["title"] for r in witch.uniques(slot="Belt") if r["title"] != "Mageblood"
    )
    options = replace(
        preset,
        parts=("gear", "flasks"),
        rounds=1,
        honest=True,
        gear=replace(
            preset.gear, slots=("Belt",), rares=None, excluded_uniques=banned, rounds=1
        ),
        flasks=GearSearchOptions(
            slots=("Flask 1", "Flask 2", "Flask 3", "Flask 4"),
            rares=preset.flasks.rares,
            bases=0,
            uniques=False,
            rounds=1,
        ),
        pinned_flasks=frozenset({"Flask 5"}),
    )
    assert (
        search_mageblood(
            witch,
            Goal({"Life": 1}),
            options.gear,
            options.flasks,
            options.pinned_flasks,
        )
        is None
    )
    assert (
        witch.get_item("Belt")["item"]["title"] == "Test Belt"
        and witch.get_item("Flask 3")["flaskActive"]
    )
    result = search_build(witch, Goal({"Armour": 1}), options)
    assert result.rounds[0].gear and any(
        m.name == "Mageblood" for m in result.rounds[0].gear.moves
    )
    assert witch.get_item("Belt")["item"]["title"] == "Mageblood"
    rows = [s for s in witch.item_slots() if s["name"] in options.flasks.slots]
    assert len({s["item"]["baseName"] for s in rows}) == 4
    assert all(
        s["item"]["rarity"] == "MAGIC"
        and s["flaskSustained"]
        and s["flaskApplied"]
        and not s["flaskActive"]
        and s["minUptime"] == 100
        and s["minUptimeFraction"] == 1.0
        for s in rows
    )
    assert all(
        "25% increased effect" in witch.get_item(s["name"])["item"]["raw"] for s in rows
    )
    still = witch.get_item("Flask 5")
    assert still["item"]["raw"] == pinned["item"]["raw"] and still["flaskActive"]
    assert witch.get_config() == config


def test_imported_endgame_jewel_preserves_complete_ailment_avoidance_across_sources(
    witch: Engine,
) -> None:
    slot = "Jewel 7960"
    witch.allocate(7960)
    witch.equip(slot, unique="Stormshroud")
    witch.set_config({}, custom_mods="100% chance to Avoid being Shocked")
    goal = Goal({"Int": 1})
    opts = BuildSearchOptions(
        parts=("jewels",),
        honest=True,
        jewels=JewelSearchOptions(
            slots=frozenset({slot}),
            uniques=False,
            stand_in=False,
            rounds=1,
        ),
    ).with_power_search(90, endgame=True, skill_package=False, clusters=False)
    budget = UpgradeBudget.for_scope("surgical", max_gear_slots=1, max_respec_points=0)
    seed = witch.save_xml()
    safe = improve_build(witch, budget, goal=goal, options=opts)
    assert (
        safe.plan["preserve_full_elemental_avoidance"]
        and witch.get_item(slot)["item"]["title"] == "Stormshroud"
    )
    unchecked = improve_build(
        witch, replace(budget, preserve_core=False), goal=goal, options=opts
    )
    assert (
        unchecked.improved
        and witch.evaluate(["IgniteAvoidChance"])["stats"]["IgniteAvoidChance"] == 0
    )
    witch.load_xml(seed)
    witch.add_skill_groups([{"gems": [{"name": "Purity of Elements"}]}])
    alternate = improve_build(witch, budget, goal=goal, options=opts)
    assert alternate.improved and witch.get_item(slot)["item"]["rarity"] == "RARE"
    assert witch.evaluate(["IgniteAvoidChance", "ChillAvoidChance"])["stats"] == {
        "IgniteAvoidChance": 100,
        "ChillAvoidChance": 100,
    }
