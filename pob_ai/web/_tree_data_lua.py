"""Read generated passive-tree tables from the installed game checkout."""

from pathlib import Path
from typing import Any

from lupa import LuaRuntime


def read_tree_table(path: Path) -> Any:
    lua = LuaRuntime(register_eval=False, register_builtins=False)
    # Data files can return literals, without access to Python or Lua libraries.
    load = lua.eval('function(s, name) return assert(load(s, name, "t", {}))() end')
    return load(path.read_text(encoding="utf-8-sig"), f"@{path}")
