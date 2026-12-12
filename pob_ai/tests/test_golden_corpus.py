"""Golden CLI contracts exercised through both native engines."""

import json

from pob_ai.golden.__main__ import main
from pob_ai.golden.runner import load_cases


def test_all_reference_builds_replay_on_their_patch(capsys):
    assert main(["--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    cases = report["cases"]
    assert {c["gamePatch"] for c in cases} == {"1.0", "3.30"}
    assert {c["id"] for c in cases} == {c["id"] for c in load_cases()}
    assert report["verified"] == len(cases)
    assert report["diverged"] == 0
    assert any(c["holdout"] and c["game"] == "poe2" for c in cases)
    for case in cases:
        assert case["source"]["reference"]
        assert case["measurements"]
        assert all(
            m["status"] == "verified" and abs(m["difference"]) <= m["tolerance"]
            for m in case["measurements"].values()
        )


def test_changed_reference_reports_signed_error_and_fails_cli(tmp_path, capsys):
    case = next(
        c for c in load_cases(game="poe1") if c["id"] == "poe1-marauder-level-one"
    )
    case["expected"] = {
        "Str": {"value": 33, "absTol": 0.5},
        "Dex": {"value": 15, "relTol": 0.1},
    }
    (tmp_path / "perturbed.json").write_text(json.dumps([case]), encoding="utf-8")
    assert main(["--game", "poe1", "--corpus-dir", str(tmp_path), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    [result] = report["cases"]
    assert result["status"] == "diverged"
    assert report["diverged"] == 1
    assert result["measurements"]["Str"] == {
        "expected": 33,
        "measured": 32,
        "difference": -1,
        "tolerance": 0.5,
        "status": "diverged",
    }
    assert result["measurements"]["Dex"]["status"] == "verified"
