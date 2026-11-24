"""Publish the two PoB codes together on the destination filesystem."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from .errors import ImproveError
from .optimizer import UpgradeResult


def export_upgrade(result: UpgradeResult, out_dir: Path) -> dict[str, Any]:
    """Return the report with absolute before/after codeFile paths after both writes succeed."""
    folder = out_dir.resolve()
    destination = folder / f"improve-{uuid4().hex}"
    report = result.report()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=folder) as temporary:
            pair = Path(temporary) / "codes"
            pair.mkdir()
            for key, code in (
                ("before", result.before_code),
                ("after", result.after_code),
            ):
                filename = key + ".txt"
                (pair / filename).write_text(code, encoding="ascii")
                report[key] = {**report[key], "codeFile": str(destination / filename)}
            pair.rename(destination)
    except OSError as exc:
        raise ImproveError(
            f"could not export both PoB share codes to {folder}: {exc}"
        ) from exc
    return report
