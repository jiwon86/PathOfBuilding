import json
from dataclasses import asdict

import pytest

from pob_ai.diagnose import audit_build
from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.improve.directions import recommendation_directions
from pob_ai.validate import describe, judge


def test_directions_use_measured_scaling_and_keep_core_slots(witch: Engine) -> None:
    witch.equip("Weapon 1", unique="The Whispering Ice")
    profile = describe(witch)
    audit = audit_build(witch, include_core=True)
    assert any(row["slot"] == "Weapon 1" for row in audit["core_locks"]["slots"])
    original = witch.save_xml()

    rows = recommendation_directions(
        witch, profile["stats"], audit, [asdict(row) for row in judge(profile)]
    )

    assert [row["id"] for row in rows] == ["damage", "defence", "sustain", "efficiency"]
    damage, _, sustain, efficiency = rows
    assert damage["evidence"][0]["value"] == profile["stats"][audit["damage_stat"]]
    assert any(
        row["kind"] == "probe" and row["value"] > 0 for row in damage["evidence"]
    )
    assert any(
        "Keep the core equipment in Weapon 1" in target
        for target in efficiency["targets"]
    )
    assert not any("Weapon 1" in row["label"] for row in efficiency["evidence"])
    assert not any("Spirit" in row["label"] for row in sustain["evidence"])
    json.dumps(rows, allow_nan=False)
    assert witch.save_xml() == original


def test_inactive_build_has_no_resource_direction(engine: Engine) -> None:
    rows = recommendation_directions(engine, {}, {}, ())
    assert [row["id"] for row in rows] == ["damage", "defence", "efficiency"]


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src/HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_directions_report_native_poe2_spirit_reservation() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        engine.set_skills(
            [
                {"gems": [{"name": "Spark", "level": 1}]},
                {"gems": [{"name": "Arctic Armour", "level": 4}]},
            ]
        )
        profile = describe(engine)
        assert profile["stats"]["SpiritUnreserved"] < profile["stats"]["Spirit"]
        rows = recommendation_directions(
            engine,
            profile["stats"],
            audit_build(engine),
            [asdict(row) for row in judge(profile)],
        )

    sustain = next(row for row in rows if row["id"] == "sustain")
    spirit = next(
        row for row in sustain["evidence"] if row["label"] == "Unreserved Spirit"
    )
    assert spirit == {
        "label": "Unreserved Spirit",
        "value": profile["stats"]["SpiritUnreserved"],
        "unit": "Spirit",
        "kind": "baseline",
    }
