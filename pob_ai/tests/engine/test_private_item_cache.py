"""Check what the native PoB parser retains after a clipboard comparison."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

import pytest

from pob_ai.engine import default_poe2_repo_root, default_repo_root
from pob_ai.engine.host import EngineHost


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_private_item_lines_stay_out_of_the_parser_cache(game: str) -> None:
    if (
        game == "poe2"
        and not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()
    ):
        pytest.skip("PathOfBuilding-PoE2 checkout required")
    # Native parser state is visible only inside its worker process.
    probe = subprocess.run(
        [sys.executable, "-m", __name__, game],
        cwd=default_repo_root(),
        timeout=90,
        check=True,
        capture_output=True,
    )
    assert b"3141592" not in probe.stderr


def _probe_parser(game: str) -> None:
    root = default_repo_root() if game == "poe1" else default_poe2_repo_root()
    host = EngineHost(root, game)

    def dispatch(command: str, **params: Any) -> dict[str, Any]:
        request = json.dumps({"command": command, "params": params})
        return json.loads(host.dispatch(request.encode()))

    host.boot()
    try:
        runtime = host._runtime
        assert runtime
        assert dispatch("build.new")["ok"]
        line = "+3141592 to maximum Life"
        raw = "Rarity: RARE\nPrivate Band\nIron Ring\n" + line
        runtime.execute(
            "function retained(line) return tostring(modLib.parseModCache[line] ~= nil) end",
            "@cache-probe",
        )
        assert runtime.call("retained", line.encode()) == b"false"
        assert dispatch("items.preview", raw=raw, noInputCache=True)["ok"]
        result = dispatch(
            "calc.what_if",
            cases=[{"item": {"slot": "Ring 1", "raw": raw}}],
            stats=["Life"],
            noInputCache=True,
        )
        assert (
            result["ok"] and result["result"]["results"][0]["stats"]["Life"] > 3141592
        )
        # An incomplete group tag makes native Item.lua print the entire line.
        rejected = dispatch(
            "items.preview",
            raw=raw.replace(line, "{group:1}" + line),
            slot="Gloves",
            noInputCache=True,
        )
        assert rejected["error"]["code"] == "invalid_slot"
        assert runtime.call("retained", line.encode()) == b"false"
        # A regular request still populates the real cache after an error.
        assert dispatch("items.preview", raw=raw)["ok"]
        assert runtime.call("retained", line.encode()) == b"true"
    finally:
        host.close()


if __name__ == "__main__":
    _probe_parser(sys.argv[1])
