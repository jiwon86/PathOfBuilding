import json
from collections.abc import Callable
from typing import Any

import pytest

from pob_ai.diagnose import diagnose
from pob_ai.engine import Engine, decode_build, default_poe2_repo_root
from pob_ai.improve import (
    UpgradeBudget,
    improve_build,
    recommend_one,
    recommend_variants,
)
from pob_ai.ladder import PriceTable
from pob_ai.search import BuildSearchOptions, Goal, SupportSearchOptions


def test_three_priced_variants_start_from_original_and_export_the_reported_stats(
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    engine.set_level(1)
    engine.set_skills([{"gems": [{"name": "Fireball", "level": 1}]}])
    stats = ("CombinedDPS", "TotalEHP")
    baseline = engine.evaluate(stats)["stats"]
    starts = []

    def progress(variant: str, message: str) -> None:
        if message == "Starting from the original build":
            starts.append((variant, engine.evaluate(stats)["stats"]))

    result = recommend_variants(
        engine, progress=progress, prices=PriceTable("Test", {}), max_divines=0
    )
    assert starts == [(key, baseline) for key in ("safe", "balanced", "endgame")]
    assert engine.evaluate(stats)["stats"] == baseline
    assert [v["scope"] for v in result["variants"]] == ["surgical", "moderate", "full"]
    assert decode_build(result["original"]["code"])[0] == "poe1"
    json.dumps(result, allow_nan=False)
    for variant in result["variants"]:
        assert variant["spent_divines"] == 0
        engine.import_code(variant["code"])
        measured = engine.evaluate(stats)["stats"]
        assert variant["stats"]["damage"] == pytest.approx(measured["CombinedDPS"])
        assert variant["delta"]["TotalEHP"] == pytest.approx(
            measured["TotalEHP"] - baseline["TotalEHP"]
        )
        if not variant["improved"]:
            assert variant["reason"] and variant["code"] == result["original"]["code"]


def test_single_direction_reimports_the_retained_build(engine: Engine) -> None:
    engine.set_class("Witch")
    engine.set_level(1)
    engine.set_skills([{"gems": [{"name": "Fireball", "level": 1}]}])
    summary = engine.summary()
    result = recommend_one(
        engine, direction="defence", prices=PriceTable("Test", {}), max_divines=0
    )

    assert engine.summary() == summary
    assert result["mode"] == "single" and result["direction"] == "defence"
    assert {"damage", "defence", "efficiency"} <= {
        d["id"] for d in result["directions"]
    }
    json.dumps(result, allow_nan=False)
    (variant,) = result["variants"]
    assert variant["id"] == "balanced" and variant["spent_divines"] == 0
    if not variant["improved"]:
        assert variant["reason"] and variant["code"] == result["original"]["code"]
    engine.import_code(variant["code"])
    metric = result["original"]["damageStat"]
    stats = engine.evaluate((metric, "TotalEHP"))["stats"]
    assert variant["stats"]["damage"] == pytest.approx(stats[metric])
    assert variant["delta"]["TotalEHP"] == pytest.approx(
        stats["TotalEHP"] - result["original"]["stats"]["TotalEHP"]
    )


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src/HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_poe2_diagnosis_and_granted_skill_upgrade_use_native_rules() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        engine.set_skills([{"gems": [{"name": "Spark", "level": 1}]}])
        engine.equip("Weapon 1", unique="Taryn's Shiver")
        engine.equip(
            "Ring 1",
            raw="Rarity: Rare\nLoop\nGold Ring\nImplicits: 0\n+120 to Intelligence",
        )
        group = next(g for g in engine.get_skills()["groups"] if g.get("source"))
        engine.select_skill_group(group["index"])
        audit = diagnose(engine)
        lines = {r["line"] for r in audit["sensitivity"]["probes"]}
        assert {"100% increased Critical Hit Chance", "+20 to Spirit"} <= lines
        assert not any("Suppress Spell Damage" in line for line in lines)
        assert not any(r["slot"] == "Arm 1" for r in audit["slot_audit"])
        layout = engine.tree_layout()
        assert (
            layout["game"] == "poe2"
            and layout["treeVersion"] == engine.summary()["treeVersion"]
        )
        assert all(n["id"] != other for n in layout["nodes"] for other in n["linked"])
        upgrades = improve_build(
            engine,
            UpgradeBudget.for_scope("surgical"),
            Goal({"CombinedDPS": 1}),
            options=BuildSearchOptions(
                parts=("supports",),
                supports=SupportSearchOptions(
                    links=2,
                    excluded=frozenset(
                        g["name"]
                        for g in engine.gems(support=True)
                        if g["name"] != "Rapid Casting II"
                    ),
                ),
            ),
        )
        assert upgrades.improved and upgrades.plan["links"] == 2
        assert upgrades.changes["supports"]["added"] == ["Rapid Casting II"]
        assert upgrades.changes["items"] == []
        engine.import_code(upgrades.after_code)
        assert engine.get_skills(applied_supports=True)["appliedSupports"] == [
            "Rapid Casting II"
        ]


@pytest.mark.parametrize(
    ("recommend", "first_variant"),
    [(recommend_variants, "safe"), (recommend_one, "balanced")],
)
def test_variant_cancellation_restores_the_supplied_build(
    engine: Engine, recommend: Callable[..., dict[str, Any]], first_variant: str
) -> None:
    engine.set_class("Witch")
    engine.set_level(12)
    engine.set_skills([{"gems": [{"name": "Fireball", "level": 1}]}])
    original = engine.summary(), engine.get_skills()

    def cancel(variant: str, message: str) -> None:
        assert variant == first_variant
        raise InterruptedError("job cancelled")

    with pytest.raises(InterruptedError, match="job cancelled"):
        recommend(engine, progress=cancel)
    assert (engine.summary(), engine.get_skills()) == original
