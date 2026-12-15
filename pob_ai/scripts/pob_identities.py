"""Read native base and gem identities from one immutable PoB revision."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
import subprocess
import tarfile

from pob_ai.scripts.sync_client_gems import LUA_EFFECT


@dataclass(frozen=True)
class Base:
    id: str
    level: int
    implicits: tuple[str, ...]
    hidden: bool


# (negative tier, PoB gem key, game ID, granted effect ID) in catalogue sort order.
_GemVariant = tuple[int, str, str, str]
_GemIndex = defaultdict[tuple[str, bool], set[_GemVariant]]


def pob_identities(
    repo: Path, revision: str
) -> tuple[defaultdict[str, set[Base]], _GemIndex]:
    """Read the exact snapshot's generated item and gem identities, including named base variants."""
    from lupa import LuaRuntime

    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("The DB snapshot has no full PoB source revision.")
    data = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "archive",
            revision,
            "src/Data/Bases",
            "src/Data/Gems.lua",
            "src/Data/Skills",
        ],
        capture_output=True,
        check=True,
    ).stdout
    lua = LuaRuntime(register_eval=False, register_builtins=False)
    load_data = lua.eval(
        "function(s) return assert(load(s, 'PoB data', 't', {}))() end"
    )
    bases: defaultdict[str, set[Base]] = defaultdict(set)
    gems: _GemIndex = defaultdict(set)
    granted: set[str] = set()
    with tarfile.open(fileobj=BytesIO(data)) as archive:
        for member in archive:
            if not member.isfile() or not member.name.endswith(".lua"):
                continue
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError(f"Unreadable PoB archive member: {member.name}")
            with stream:
                source = stream.read().decode("utf-8-sig")
            if member.name.startswith("src/Data/Skills/"):
                granted.update(
                    effect
                    for effect, body in LUA_EFFECT.findall(source.replace("\r\n", "\n"))
                    if re.search(r"^\tfrom(?:Tree|Item) = true,", body, re.M)
                )
                continue
            if member.name.endswith("/Gems.lua"):
                for key, row in load_data(source).items():
                    if not row.name or not row.grantedEffectId:
                        continue
                    support = row.gemType == "Support" or bool(
                        row.tags and row.tags["support"]
                    )
                    # PoB2's Data/Uniques/Special/Generated.lua names these bound-minion templates.
                    name = {
                        "Spectre: {0}": "Summon Spectre",
                        "Companion: {0}": "Tamed Companion",
                    }.get(row.name, row.name)
                    gems[name.casefold(), support].add(
                        (-(row.Tier or 0), key, row.gameId or key, row.grantedEffectId)
                    )
                continue
            entries = lua.table()
            load_data(source)(entries)
            for key, row in entries.items():
                native = row.baseId or key
                if native.lower().startswith("metadata/"):
                    base = Base(
                        native,
                        int(row.req.level or 0) if row.req else 0,
                        tuple((row.implicit or "").splitlines()),
                        bool(row.hidden),
                    )
                    bases[(row.name or key).casefold()].add(base)
                    bases[key.casefold()].add(base)
    # db.export_gems omits same-name granted skills if a regular gem is offered.
    for key, variants in gems.items():
        regular = {v for v in variants if v[3] not in granted}
        gems[key] = regular or variants
    return bases, gems
