import json
from xml.etree import ElementTree
from pathlib import Path

import pytest

from pob_ai.discover import Archetype, DiscoverError, MatrixOptions, sweep_ascendancies
from pob_ai.discover.__main__ import main
from pob_ai.engine import Engine
from pob_ai.search import (
    BuildSearchOptions,
    Goal,
    SkillPackageOptions,
    SupportSearchOptions,
    TreeSearchOptions,
    search_skills,
)
from pob_ai.validate import REFUND_UTILITY_STATS, passive_utility_losses
from ..helpers import spell_synergy_seed


LIMITED = BuildSearchOptions(
    parts=("supports",), rounds=1, supports=SupportSearchOptions(links=2, passes=0)
)


def test_matrix_discards_imported_allocations_and_groups_and_replays_each_finalist(
    witch: Engine, tmp_path: Path
) -> None:
    engine = witch
    engine.set_skills(
        [
            {
                "slot": "Weapon 1",
                "gems": [
                    {"name": "Arc", "level": 16, "quality": 12},
                    {"name": "Arcane Surge", "level": 3},
                    {"name": "Added Cold Damage"},
                ],
            },
            {"gems": [{"name": "Summon Flame Golem"}]},
            {"gems": [{"name": "Summon Stone Golem"}]},
        ]
    )
    engine.equip("Amulet", unique="Astramentis")
    engine.equip("Flask 2", unique="Coruscating Elixir")
    engine.set_flask_active("Flask 2", True)
    engine.equip("Helmet", unique="Goldrim")
    node = min(
        (n for n in engine.nodes(types=["Socket"]) if "pathDist" in n),
        key=lambda n: n["pathDist"],
    )
    engine.allocate(node["id"])
    engine.equip(f"Jewel {node['id']}", unique="Clear Mind")
    engine.set_config({"usePowerCharges": True}, custom_mods="+100 to Strength")
    assert engine.summary()["points"]["used"] > 0
    primary, secondary = "Shaper: +1 Projectile", "Incarnation of Dread: Random Shrine"
    opts = MatrixOptions(
        ascendancies=("Berserker", "Assassin", "Elementalist"),
        bloodline="Lycia",
        bloodline_points=4,
        kept_supports=("Arcane Surge",),
        pinned_slots=("Amulet",),
        combat_config={"buffDiamondShrine": True},
        core_items={
            "Weapon 1": {
                "unique": "The Covetous Dark",
                "variant": primary,
                "alt_variants": [secondary],
            },
            "Flask 2": {"remove": True},
        },
        finalists=2,
        include_in_finals=("Elementalist",),
        search=LIMITED,
        workers=2,
    )
    result = sweep_ascendancies(engine, Goal({"Life": 1}), opts)
    assert len(result.candidates) == 3 and all(e.scout for e in result.candidates)
    assert len(result.finalists) == 2 and any(
        e.archetype.ascendancy == "Elementalist" for e in result.finalists
    )
    assert all(
        e.start_points["used"]
        == e.start_points["ascendancyUsed"]
        == e.start_points["secondaryAscendancyUsed"]
        == e.start_points["jewelSockets"]
        == 0
        for e in result.candidates
    )
    assert (
        result.winner.final
        and engine.summary()["ascendClassName"] == result.winner.archetype.ascendancy
    )
    report = result.export(tmp_path / "comparison")
    saved = json.loads(Path(report["summaryFile"]).read_text(encoding="utf-8"))
    assert len(saved["candidates"]) == 3 and set(report["codeFiles"]) == set(
        report["finalists"]
    )
    for candidate in result.finalists:
        engine.import_code(
            Path(report["codeFiles"][candidate.archetype.name]).read_text()
        )
        assert (
            engine.summary()["className"] == candidate.class_name
            and engine.summary()["points"]["used"] == 0
        )
        groups = engine.get_skills()["groups"]
        linked = next(g for g in groups if not g.get("source"))["gems"]
        assert [(g["name"], g["level"], g["quality"]) for g in linked] == [
            ("Arc", 16, 12),
            ("Arcane Surge", 3, 0),
        ]
        assert all("Golem" not in g["name"] for group in groups for g in group["gems"])
        assert engine.get_config()["customMods"] == "" and not engine.get_config()[
            "changed"
        ].get("usePowerCharges")
        assert engine.evaluate(["CritChance"])["stats"]["CritChance"] == 100
        assert engine.get_item("Amulet")["item"]["title"] == "Astramentis"
        claw = engine.get_item("Weapon 1")["item"]
        assert (claw["variant"], claw["altVariants"]) == (primary, [secondary])
        assert not any(
            s.get("item")
            for s in engine.item_slots()
            if s["kind"] == "jewel" or s["name"] in ("Helmet", "Flask 2")
        )


def test_required_matrix_finalist_with_excess_bloodline_points_restores_source(
    witch: Engine,
) -> None:
    xml, name = witch.save_xml(), witch.summary()["name"]
    opts = MatrixOptions(
        ascendancies=("Elementalist",),
        bloodline="Lycia",
        bloodline_points=0,
        variants=(
            Archetype("Clean"),
            Archetype("Over budget", passives=("Farewell to Flesh",)),
        ),
        finalists=1,
        include_in_finals=("Elementalist / Over budget",),
        search=LIMITED,
    )
    with pytest.raises(DiscoverError, match="required finalist"):
        sweep_ascendancies(witch, Goal({"CombinedDPS": 1}), opts)
    assert witch.save_xml() == xml and witch.summary()["name"] == name


def test_item_granted_main_keeps_its_equipped_support_after_class_reset(
    witch: Engine,
) -> None:
    witch.equip(
        "Ring 1",
        raw="Rarity: UNIQUE\nThe Hungry Loop\nUnset Ring\nSockets: W\n"
        "Socketed Gems are Supported by Level 20 Void Manipulation",
    )
    witch.set_skills([{"slot": "Ring 1", "gems": [{"name": "Essence Drain"}]}])
    witch.unequip("Ring 1")
    witch.equip("Body Armour", unique="Death's Oath")
    witch.equip("Amulet", unique="Astramentis")
    witch.equip("Gloves", unique="Meginord's Vise")
    skills = witch.set_skills(
        [
            {
                "slot": "Body Armour",
                "gems": [
                    {"name": "Void Manipulation", "level": 7},
                    {"name": "Increased Area of Effect", "level": 6},
                    {"name": "Added Fire Damage", "level": 2},
                ],
            }
        ]
    )
    granted = next(
        g
        for g in skills["groups"]
        if g.get("source") and g["gems"][0]["name"] == "Death Aura"
    )
    xml = ElementTree.fromstring(witch.save_xml())
    build = xml.find("Build")
    assert build is not None
    build.set("mainSocketGroup", str(granted["index"]))
    witch.load_xml(ElementTree.tostring(xml, encoding="unicode"))
    assert witch.evaluate([])["mainSkill"]["name"] == "Death Aura"
    applied = witch.get_skills(applied_supports=True)["appliedSupports"]
    assert "Void Manipulation" in applied and "Added Fire Damage" not in applied
    template = ElementTree.fromstring(
        witch.core_template(("Added Fire Damage",), ("Body Armour",))
    )
    assert any(
        g.get("nameSpec") == "Added Fire Damage" and g.get("level") == "2"
        for g in template.iter("Gem")
    )
    result = sweep_ascendancies(
        witch,
        Goal({"CombinedDPS": 1}),
        MatrixOptions(
            ascendancies=("Assassin",),
            pinned_slots=("Body Armour", "Amulet", "Gloves"),
            kept_supports=("Void Manipulation",),
            search=LIMITED,
        ),
    )
    assert (
        result.winner.final and witch.evaluate([])["mainSkill"]["name"] == "Death Aura"
    )
    actual = witch.get_skills(applied_supports=True)
    used = [gem for g in actual["groups"] if not g.get("source") for gem in g["gems"]]
    assert ("Void Manipulation", 7) in [(g["name"], g["level"]) for g in used]
    assert (
        len(actual["appliedSupports"]) == 2
        and "Increased Area of Effect" not in actual["appliedSupports"]
    )
    assert actual["groups"][actual["mainSocketGroup"] - 1]["includeInFullDPS"]


def test_matrix_cli_publishes_a_new_seed(tmp_path: Path) -> None:
    folder = tmp_path / "final"
    scenario = tmp_path / "combat.json"
    scenario.write_text('{"buffDiamondShrine": true}', encoding="utf-8")
    assert (
        main(
            [
                "matrix",
                "--skill",
                "Arc",
                "--ascendancy",
                "Assassin",
                "--parts",
                "supports",
                "--rounds",
                "1",
                "--links",
                "1",
                "--combat-config",
                str(scenario),
                "--out",
                str(folder),
            ]
        )
        == 0
    )
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["core"]["combatConfig"] == {"buffDiamondShrine": True}
    assert summary["winner"] == "Assassin"
    code = (folder / summary["codeFiles"]["Assassin"]).read_bytes()
    assert code and b"\r" not in code and b"\n" not in code


def test_rebuilt_golem_package_spends_only_the_actual_golem_limit(
    engine: Engine,
) -> None:
    spell_synergy_seed(engine)
    names = {"Summon Flame Golem", "Summon Lightning Golem", "Summon Ice Golem"}
    excluded = frozenset(
        g["name"] for g in engine.gems(support=False) if g["name"] not in names
    )
    opt = SkillPackageOptions(excluded, golems=True)
    first = search_skills(engine, Goal({"CombinedDPS": 1}), opt)
    assert (
        len(first.moves) == 1
        and engine.evaluate(["ActiveGolemLimit"])["stats"]["ActiveGolemLimit"] == 1
    )
    assert engine.get_skills()["activeGolems"] == 1
    engine.allocate(
        next(
            n["id"]
            for n in engine.nodes(types=["Notable"])
            if n["name"] == "Golem Commander"
        )
    )
    second = search_skills(engine, Goal({"CombinedDPS": 1}), opt)
    assert len(second.moves) == 1 and second.moves[0].name != first.moves[0].name
    assert engine.evaluate(["ActiveGolemLimit"])["stats"]["ActiveGolemLimit"] == 2
    assert engine.get_skills()["activeGolems"] == 2


def test_matrix_cannot_promote_an_impossible_golem_variant(witch: Engine) -> None:
    variants = (
        Archetype("Core"),
        Archetype(
            "Two golems",
            skills=(
                {
                    "gems": [
                        {"name": "Summon Flame Golem"},
                        {"name": "Summon Ice Golem"},
                    ]
                },
            ),
        ),
    )
    result = sweep_ascendancies(
        witch,
        Goal({"CombinedDPS": 1}),
        MatrixOptions(
            ascendancies=("Assassin",),
            variants=variants,
            finalists=2,
            search=LIMITED,
        ),
    )
    eligible, impossible = result.candidates
    assert result.finalists == (eligible,) and eligible.final
    assert any(
        f.rule == "socket-capacity" and f.weight == "error"
        for f in eligible.final.findings
    )
    assert (
        impossible.scout is None
        and impossible.error
        and "2 active golems" in impossible.error
    )


def test_auxiliary_search_uses_native_attribute_requirement_exemption(
    engine: Engine,
) -> None:
    spell_synergy_seed(engine)
    engine.unequip("Amulet")
    engine.set_skills([{"slot": "Weapon 1", "gems": [{"name": "Arc", "level": 1}]}])
    excluded = frozenset(
        gem["name"]
        for gem in engine.gems(support=False)
        if gem["name"] != "Summon Flame Golem"
    )
    options = SkillPackageOptions(excluded, golems=True)
    goal = Goal({"CombinedDPS": 1})
    assert not engine.get_skills()["ignoreAttributeRequirements"]
    assert not search_skills(engine, goal, options).moves
    engine.set_config({}, custom_mods="Ignore Attribute Requirements")
    assert engine.get_skills()["ignoreAttributeRequirements"]
    result = search_skills(engine, goal, options)
    assert [(m.name, m.level) for m in result.moves] == [("Summon Flame Golem", 20)]


def test_matrix_finalist_refunds_scout_only_utility_passives(witch: Engine) -> None:
    # 전직 비교(matrix)는 빈 트리에서 다시 시작하므로 예선이 stack_stats로 찍은 유틸리티 가지를
    # 결선이 사용자 노드로 잠그지 않고 모두 회수할 수 있어야 한다.
    witch.set_level(30)
    goal = Goal({"CombinedDPS": 1.0})
    result = sweep_ascendancies(
        witch,
        goal,
        MatrixOptions(
            ascendancies=("Elementalist",),
            variants=(Archetype("Mana", stack_stats={"Mana": 1.0}),),
            finalists=1,
            search=BuildSearchOptions(
                parts=("tree",),
                rounds=1,
                tree=TreeSearchOptions(horizon=4, refinements=2),
            ),
        ),
    )
    entry = result.winner
    assert entry.scout is not None and entry.final is not None
    final_tree = entry.final.build.search.rounds[0].tree
    assert final_tree is not None

    witch.import_code(entry.scout.build.code)
    branches = [
        n
        for n in witch.nodes(allocated=True)
        if n["type"] not in ("ClassStart", "AscendClassStart")
    ]
    answer = witch.what_if(
        [{"removeNodes": [n["id"]], "includeDependents": True} for n in branches],
        stats=sorted({*goal.stats, *REFUND_UTILITY_STATS}),
    )
    base = answer["base"]["stats"]
    idle = {
        n["id"]
        for n, out in zip(branches, answer["results"], strict=True)
        if goal.fitness(out["stats"]) >= goal.fitness(base)
        and passive_utility_losses(base, out["stats"])
    }
    assert idle
    given_back = {
        node
        for move in final_tree.moves
        if move.kind == "remove"
        for node in move.nodes
    }
    assert idle <= given_back
    assert entry.final.fitness > entry.scout.fitness
