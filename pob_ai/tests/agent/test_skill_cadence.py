"""Report the same live evidence through the inspection and validation tools."""

from pathlib import Path

import pytest

from pob_ai.agent import ToolError, create_toolbox
from pob_ai.engine import default_poe2_repo_root
from pob_ai.ladder import Corpus


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_cadence_preview_is_local_to_each_case_and_keeps_native_stats(
    tmp_path: Path,
) -> None:
    corpus = Corpus(tmp_path)
    corpus.add("old PoE1 reference", "unused", {"descriptionVersion": 1})
    with create_toolbox(corpus=corpus) as box:
        box.call(
            "start_build",
            {
                "game": "poe2",
                "class_name": "Ranger",
                "ascendancy": "Deadeye",
                "level": 95,
                "main_skill": {
                    "gems": [{"name": "Spiral Volley", "level": 18}, "Fire Attunement"]
                },
            },
        )
        box.call(
            "equip_item", {"slot": "Weapon 1", "raw": "Rarity: NORMAL\nDualstring Bow"}
        )
        box.call("equip_item", {"slot": "Charm 1", "raw": "Rarity: NORMAL\nRuby Charm"})
        native = box.call("validate_build")
        assert native["cadence"]["costBasis"] == "pobContinuousUse"
        options = {"use_interval_sec": 4}
        report = box.call("build_report", options)
        validation = box.call("validate_build", options)
        queried = box.call("get_stats", {**options, "query": "ManaCost"})
        assert (
            queried["skillCoverage"]
            == report["skillCoverage"]
            == validation["skillCoverage"]
        )
        assert queried["cadence"] == report["cadence"] == validation["cadence"]
        assert any(
            row["main"] and row["skill"] == "Spiral Volley"
            for row in report["skillCoverage"]
        )
        mana = report["cadence"]["resources"]["Mana"]
        assert mana["averagePerSecond"] == queried["stats"]["ManaCost"] / 4
        assert (
            mana["pobPerSecond"]
            == native["cadence"]["resources"]["Mana"]["pobPerSecond"]
        )
        assert all(
            "minUptime" not in item
            for item in report["items"]
            if item["slot"] == "Charm 1"
        )
        change = box.call(
            "compare",
            {
                **options,
                "stats": ["ManaCost"],
                "changes": [{"gem": {"index": 3, "name": "Hourglass"}}],
            },
        )
        assert change["asItIs"]["cadence"] == report["cadence"]
        preview = change["changes"][0]
        assert set(preview["stats"]) == {"ManaCost"}
        scenario = preview["cadence"]
        assert scenario["effectiveIntervalSec"] == scenario["cooldownSec"] > 4
        assert scenario["ignite"]["maxUptime"] < 1
        assert box.call("validate_build") == native
        with pytest.raises(ToolError, match="use_interval_sec"):
            box.call("validate_build", {"use_interval_sec": 0})
        Corpus(tmp_path / "poe2", game="poe2").add(
            "stale PoE2 reference", "unused", {"game": "poe2", "descriptionVersion": 1}
        )
        with pytest.raises(ToolError, match="another version"):
            box.call("validate_build")
