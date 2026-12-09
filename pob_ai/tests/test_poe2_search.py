"""Search contracts exercised on the actual PoB2 checkout."""

from collections.abc import Iterator

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root
from pob_ai.diagnose import audit_build
from pob_ai.ladder import PriceTable
from pob_ai.search import (
    BuildSearchOptions,
    GearSearchOptions,
    Goal,
    SearchError,
    SkillPackageOptions,
    SupportSearchOptions,
    TreeSearchOptions,
    search_build,
    search_skills,
    search_supports,
    search_tree,
)
from pob_ai.search.budget import AcquisitionBudget
from pob_ai.validate import passive_refund_reasons, passive_utility_losses


@pytest.fixture
def caster() -> Iterator[Engine]:
    if not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file():
        pytest.skip("requires a PoB2 checkout")
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        engine.equip(
            "Ring 1",
            raw="Rarity: Rare\nLoop\nGold Ring\nImplicits: 0\n+50 to Intelligence\n+50 to Strength\n+50 to Dexterity\n200% increased Mana Regeneration Rate",
        )
        engine.set_skills([{"gems": [{"name": "Spark", "level": 1}]}])
        yield engine


def test_branch_audit_preserves_poe2_radius_and_deflection_utility(
    caster: Engine,
) -> None:
    caster.set_class("Warrior", "Titan")
    caster.set_config(
        custom_mods="20% increased Presence Area of Effect\n+200 to Deflection Rating"
    )
    paranoia = next(node["id"] for node in caster.nodes() if node["name"] == "Paranoia")
    caster.allocate(paranoia)
    result = caster.what_if(
        [{"removeNodes": [paranoia]}, {"customMods": False}, {}],
        stats=(
            "CombinedDPS",
            "TotalEHP",
            "SurroundedRadius",
            "SurroundedRadiusMetres",
            "PresenceRadius",
            "PresenceRadiusMetres",
            "DeflectionRating",
        ),
    )
    base = result["base"]["stats"]
    refunded, without_mods, unchanged = (row["stats"] for row in result["results"])
    assert refunded["CombinedDPS"] == base["CombinedDPS"]
    assert refunded["TotalEHP"] == base["TotalEHP"]
    assert (base["SurroundedRadius"], refunded["SurroundedRadius"]) == (36, 30)
    assert (base["SurroundedRadiusMetres"], refunded["SurroundedRadiusMetres"]) == (
        3.6,
        3.0,
    )
    assert (base["PresenceRadius"], without_mods["PresenceRadius"]) == (43, 40)
    assert (base["DeflectionRating"], without_mods["DeflectionRating"]) == (200, 0)

    audit = audit_build(caster, top_n=90)["branch_audit"]
    assert paranoia not in {row["root"] for row in audit["weakest"]}
    branch = next(row for row in audit["protected"] if row["root"] == paranoia)
    assert branch["utility_losses"] == ("SurroundedRadius",)
    assert set(passive_utility_losses(base, without_mods)) == {
        "PresenceRadius",
        "DeflectionRating",
    }
    assert not passive_utility_losses(base, unchanged)


def test_tree_refunds_preserve_utility_and_inactive_conditions(caster: Engine) -> None:
    caster.set_config(
        custom_mods="+1000 to maximum Energy Shield\nRegenerate 100 Life per second"
    )
    names = (
        "Abasement",
        "Rapid Recharge",
        "Echoing Thunder",
        "Infused Spell Damage",
        "Adverse Growth",
    )
    targets = {}
    available = caster.nodes()
    for name in names:
        node = next(n for n in available if n["name"] == name and "pathDist" in n)
        caster.allocate(node["id"])
        targets[name] = node["id"]
    irrelevant = next(
        n["id"]
        for n in caster.nodes(allocated=False, max_path_dist=1)
        if n["name"] == "Minion Life"
    )
    caster.allocate(irrelevant)
    original = caster.save_xml()

    report = audit_build(caster, top_n=90)["branch_audit"]
    protected = {row["root"]: row for row in report["protected"]}
    assert "StunThreshold" in protected[targets["Abasement"]]["utility_losses"]
    assert (
        "EnergyShieldRechargeDelay"
        in protected[targets["Rapid Recharge"]]["utility_losses"]
    )
    assert "ManaRecoup" in protected[targets["Adverse Growth"]]["utility_losses"]
    for name in ("Echoing Thunder", "Infused Spell Damage"):
        node = targets[name]
        assert protected[node]["damage_loss_per_point"] == 0
        assert str(node) in protected[node]["refund_protection"]

    caster.set_config(
        {
            "conditionShockedEnemyRecently": True,
            "conditionInfusionConsumedRecently": True,
        }
    )
    active = {n["id"]: n for n in caster.nodes(allocated=True, refund_metadata=True)}
    assert not passive_refund_reasons(active[targets["Echoing Thunder"]])
    assert not passive_refund_reasons(active[targets["Infused Spell Damage"]])
    caster.load_xml(original)

    excluded = frozenset(node["id"] for node in caster.nodes(allocated=False))
    options = TreeSearchOptions(refinements=0, excluded=excluded)
    goal = Goal({"CombinedDPS": 1, "TotalEHP": 0.5})
    search_tree(caster, goal, options)
    held = {node["id"] for node in caster.nodes(allocated=True)}
    assert set(targets.values()) <= held and irrelevant not in held

    # A forced exclusion still overrides automatic safeguards when no explicit lock is set.
    caster.load_xml(original)
    echo = targets["Echoing Thunder"]
    explicitly_ruled_out = search_tree(
        caster, goal, TreeSearchOptions(refinements=0, excluded=excluded | {echo})
    )
    assert (echo, "Echoing Thunder") in explicitly_ruled_out.ruled_out

    caster.load_xml(original)
    search_tree(
        caster,
        goal,
        TreeSearchOptions(
            refinements=0, excluded=excluded, preserve_passive_utility=False
        ),
    )
    assert echo not in {node["id"] for node in caster.nodes(allocated=True)}


def test_tree_refunds_keep_passives_in_the_inactive_weapon_set(caster: Engine) -> None:
    target = next(
        node["id"]
        for node in caster.nodes(allocated=False, max_path_dist=1)
        if node.get("cost") == {"passive": 1} and not node.get("isAttribute")
    )
    caster.allocate(target, weapon_set=2)
    excluded = frozenset(node["id"] for node in caster.nodes(allocated=False))
    search_tree(
        caster,
        Goal({"CombinedDPS": 1}),
        TreeSearchOptions(refinements=0, excluded=excluded),
    )
    node = next(node for node in caster.nodes(allocated=True) if node["id"] == target)
    assert node["allocMode"] == 2
    assert caster.summary()["activeWeaponSet"] == 1


def test_support_families_and_lineage_limits_follow_the_character(
    caster: Engine,
) -> None:
    ordinary, lineage = "Rapid Casting II", "Rakiata's Flow"

    def skills() -> None:
        caster.set_skills(
            [
                {"gems": [{"name": "Spark", "level": 1}]},
                {
                    "gems": [
                        {"name": "Arc", "level": 1},
                        {"name": ordinary},
                        {"name": lineage},
                    ]
                },
            ]
        )

    skills()
    goal = Goal({"CombinedDPS": 1})
    options = SupportSearchOptions(
        links=9,
        excluded=frozenset(
            g["name"]
            for g in caster.gems(support=True)
            if g["name"] not in {ordinary, "Rapid Casting I", lineage}
        ),
    )
    search_supports(caster, goal, options)

    def linked() -> list[str]:
        return [gem["name"] for gem in caster.get_skills()["groups"][0]["gems"][1:]]

    assert linked() == [ordinary]
    caster.equip(
        "Ring 2",
        raw="Rarity: Rare\nLegacy\nGold Ring\nImplicits: 0\nYou can Socket an additional copy of each Lineage Support Gem, in different Skills",
    )
    skills()
    assert caster.get_skills()["maxLineageCount"] == 2
    assert not search_supports(caster, goal, options).warnings
    assert lineage in linked()


def test_skills_have_five_supports_independent_of_equipment(caster: Engine) -> None:
    supports = [
        "Rapid Casting I",
        "Controlled Destruction",
        "Considered Casting",
        "Projectile Acceleration I",
        "Pierce I",
    ]
    caster.set_skills(
        [{"gems": [{"name": "Spark", "level": 1}, *({"name": s} for s in supports)]}]
    )
    search_supports(
        caster,
        Goal({"CombinedDPS": 1}),
        SupportSearchOptions(links=12, kept=frozenset(supports)),
    )
    assert [g["name"] for g in caster.get_skills()["groups"][0]["gems"]] == [
        "Spark",
        *supports,
    ]


def test_seed_uses_an_engravable_level_for_its_character(caster: Engine) -> None:
    caster.set_level(35)
    caster.set_skills([{"gems": [{"name": "Spark"}, {"name": "Unleash"}]}])
    spark = next(
        g for g in caster.gems(types=True, requirements=True) if g["name"] == "Spark"
    )
    levels = [r["level"] for r in spark["requirements"] if r["character"] <= 35]
    main, linked = caster.get_skills()["groups"][0]["gems"]
    assert main["level"] == max(levels)
    assert linked["name"] == "Unleash" and linked["support"]
    with pytest.raises(EngineCommandError, match="higher character level"):
        caster.change_gem(1, 1, "Archmage")


def test_spirit_package_spends_only_unreserved_spirit(caster: Engine) -> None:
    goal = Goal({"CombinedDPS": 1})
    caster.equip(
        "Amulet",
        raw="Rarity: Rare\nLocket\nAmber Amulet\nImplicits: 0\n+50 to Intelligence",
    )
    options = SkillPackageOptions(
        excluded=frozenset(
            g["name"]
            for g in caster.gems(support=False)
            if g["name"] not in {"Archmage", "Into the Breach", "Discipline"}
        )
    )
    seed = caster.save_xml()
    package = search_skills(caster, goal, options)
    assert [move.name for move in package.moves] == ["Archmage"]
    assert package.moves[0].level >= 14
    assert package.fitness > package.fitness_before
    assert caster.evaluate(["SpiritUnreserved"])["stats"]["SpiritUnreserved"] == 0
    assert not caster.get_skills()["groups"][-1].get("slot")
    caster.load_xml(seed)
    caster.add_skill_groups([{"gems": [{"name": "Arctic Armour", "level": 4}]}])
    assert caster.evaluate(["SpiritUnreserved"])["stats"]["SpiritUnreserved"] == 70
    assert not search_skills(caster, goal, options).moves


def test_granted_main_skill_keeps_supports_on_its_native_group(caster: Engine) -> None:
    caster.equip(
        "Amulet",
        raw="Rarity: Rare\nLocket\nAmber Amulet\nImplicits: 0\n+50 to Intelligence",
    )
    caster.equip("Weapon 1", unique="Taryn's Shiver")
    granted = next(g for g in caster.get_skills()["groups"] if g.get("source"))
    caster.select_skill_group(granted["index"])
    options = SupportSearchOptions(
        links=2,
        excluded=frozenset(
            g["name"]
            for g in caster.gems(support=True)
            if g["name"] != "Rapid Casting II"
        ),
    )
    result = search_supports(caster, Goal({"CombinedDPS": 1}), options)
    assert result.fitness > result.fitness_before
    skills = caster.get_skills(applied_supports=True)
    group = skills["groups"][skills["mainSocketGroup"] - 1]
    assert group["source"] == granted["source"]
    assert [gem["name"] for gem in group["gems"]] == [
        "Freezing Shards",
        "Rapid Casting II",
    ]
    assert "Rapid Casting II" in skills["appliedSupports"]
    with pytest.raises(EngineCommandError, match="only supports"):
        caster.change_gem(granted["index"], 1, None)
    lineage = "Rakiata's Flow"
    book = PriceTable(
        "Example",
        {"LineageSupportGems": [{"name": lineage, "divineValue": 2}]},
        game="poe2",
    )
    market = AcquisitionBudget(caster, book, 2, None, owned=True)
    caster.change_gem(group["index"], 3, lineage)
    cost, purchases = market.receipt()
    assert cost == 2
    assert [p.name for p in purchases] == [lineage]


def test_whole_build_prices_real_rune_sockets_and_preserves_them_on_export(
    caster: Engine,
) -> None:
    caster.equip(
        "Body Armour", raw="Rarity: Normal\nIron Cuirass\nSockets: S S\nImplicits: 0"
    )
    book = PriceTable(
        "Example",
        {"Runes": [{"name": "Perfect Body Rune", "divineValue": "0.3"}]},
        game="poe2",
    )
    gear = GearSearchOptions(
        slots=("Body Armour",), uniques=False, rares=None, rounds=1
    )
    options = BuildSearchOptions(
        parts=("gear", "flasks"),
        gear=gear,
        flasks=GearSearchOptions(
            slots=BuildSearchOptions().flasks.slots, uniques=False, rares=None
        ),
        rounds=1,
        endgame=True,
        prices=book,
        max_divines=0.3,
    )
    result = search_build(caster, Goal({"Life": 1}), options, existing_items_owned=True)
    assert result.fitness > result.fitness_before
    assert [(p.kind, p.name, p.divines) for p in result.purchases] == [
        ("rune", "Perfect Body Rune", 0.3)
    ]
    caster.import_code(result.code)
    item = caster.get_item("Body Armour")["item"]
    assert item["runeSockets"] == 2
    assert [r for r in item["runes"] if r != "None"] == ["Perfect Body Rune"]
    assert caster.evaluate(["Life"])["stats"]["Life"] == result.fitness
    with pytest.raises(SearchError, match="poe2"):
        search_build(
            caster,
            Goal({"Life": 1}),
            BuildSearchOptions(prices=PriceTable("Other", {})),
            existing_items_owned=True,
        )
