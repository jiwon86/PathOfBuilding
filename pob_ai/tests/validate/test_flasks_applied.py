"""Comparison counts Mageblood flasks even when their boxes are unticked."""

from pob_ai.engine import Engine
from pob_ai.validate import compare, describe

from .. import real_characters


def test_comparison_counts_flasks_that_mageblood_applies(engine: Engine) -> None:
    engine.import_code(real_characters.code(real_characters.SPECTRES))
    as_exported = describe(engine)
    for flask in as_exported["flasks"]:
        engine.set_flask_active(flask["slot"], False)
    unticked = describe(engine)
    assert not any(flask["inUse"] for flask in unticked["flasks"])

    comparison = compare(as_exported, [unticked])
    assert comparison["usual"]["flasksInUse"] == {
        "build": 5,
        "low": 4,
        "median": 4,
        "high": 4,
    }
