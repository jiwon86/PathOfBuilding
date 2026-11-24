"""두 코드와 동일한 측정 보고서를 한 디렉터리로 발행한다."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any


def export_pair(result: dict[str, Any], directory: Path) -> dict[str, str]:
    directory = directory.resolve()
    directory.parent.mkdir(parents=True, exist_ok=True)
    if directory.exists():
        raise FileExistsError(directory)
    with TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / "pair"
        stage.mkdir()
        for actor in ("leader", "mercenary"):
            (stage / (actor + ".txt")).write_text(
                result[actor + "_code"], encoding="ascii"
            )
        (stage / "report.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False),
            encoding="utf-8",
        )
        stage.rename(directory)
    return {
        k: str(directory / v)
        for k, v in (
            ("leaderFile", "leader.txt"),
            ("mercenaryFile", "mercenary.txt"),
            ("reportFile", "report.json"),
        )
    }
