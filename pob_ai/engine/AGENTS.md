# pob_ai.engine

A Python API over Path of Building's calculation engine. One `Engine` object drives one worker process
that hosts PoB's LuaJIT and holds one build.

## Layout and ownership

| Path | Owns |
|---|---|
| `__init__.py` | Public API: `Engine`, the `Engine*Error` types, `blocking_warnings`. Other packages import from here only. |
| `warnings.py` | Which of PoB's warnings are more than advice. |
| `client.py` | `Engine`: starts one worker process, sends commands, raises typed errors. |
| `worker.py` | Worker entry point (`python -m pob_ai.engine.worker`): JSON lines on stdin/stdout. |
| `host.py`, `lua_runtime.py` | Booting LuaJIT (`runtime/lua51.dll`, via ctypes) inside the worker. |
| `lua/boot.lua` | Host prelude that boots `src/HeadlessWrapper.lua` (see "Differences" below). |
| `lua/bridge.lua` | Request dispatcher and error envelope. |
| `lua/commands/*.lua` | One file per command group: `engine`, `build`, `config`, `skills`, `tree`, `items`, `craft`, `calc`. |
| `lua/{support,classes,passives,itemspec,gems,stats,zlib}.lua` | Helpers shared by command modules. |
| `lua/configspec.lua` | The options of PoB's Configuration tab: their values, their defaults, what counts as changed. |
| `lua/circumstances.lua` | What-ifs under other configuration or with other flasks in use: put in place around a calculation, then taken back. |
| `lua/allocation.lua` | Replacing a whole passive allocation exactly: request checks, apply, compare, restore. |
| `lua/crafting.lua` | Rares made from a base and affixes, as PoB's item editor makes them; flasks made magic, as its craft dialog makes them. |

Nothing outside this package may know that the engine is Lua, a process, or JSON.

## Rules

- A command does exactly what was asked or fails with `EngineCommandError` and leaves the build as it
  was. No fallbacks, no partial application, no silently ignored input. Validate first, then mutate.
- Commands that change the build finish with `support.rebuild()` so the next read is consistent.
- Anything PoB cannot model must stay visible (`unsupported`, `unsupportedLines`, `calc.diagnostics`).
  Never present an unmodelled effect as if it had been evaluated.
- `items.modifiers` indexes implicit and explicit lines separately within the selected variant.
  Nested modifiers use the same schema. Raw and unique specs use explicit indices in `without`
  for equip and what-if.
- A prediction (`calc.what_if`) has to equal what really applying the change gives. Where PoB's
  calculator cannot do that, the case is refused (`unsupported_what_if`), not approximated.
- Side effects are reported: a command that makes PoB drop passives or empty another slot lists them
  (`deallocated`, `displaced`).
- PoB functions meant for input PoB trusts (its save files, the game's API) do not validate. Check a
  caller's input before handing it over and compare the outcome afterwards; see `allocation.lua`.
- If the engine lacks an entry point, add a bridge command that uses PoB's existing functions the way
  PoB's own UI code or `spec/` tests do, and say in a comment which PoB function it follows.
- The engine always runs in its own process: booting it changes the working directory to `src/`
  and a calculation cannot be interrupted from inside. Do not host it in the caller's process.

## Differences from stock headless PoB

All in `lua/boot.lua`, each with its reason next to it:

- `arg = {}` is defined (the standalone interpreter does this; `Modules/Main.lua` reads it).
- `print` and `io.stdout` go to stderr, because stdout carries the protocol.
- A failed start-up raises instead of waiting for Enter.
- `launch.main.disableDevAutoSave = true`, PoB's own setting; otherwise every build switch tries to
  write `<buildPath>/~~temp~~.xml`.
- `Inflate`/`Deflate` are real zlib (`runtime/zlib1.dll` through FFI) instead of stubs returning `""`.
  Build codes and timeless jewels depend on this.
- The timeless jewel loader is called with its "do not cache" flag, so workers never write
  `src/Data/TimelessJewelData/*.bin`.

`support.rebuild()` recalculates once more when PoB re-derives the character level in automatic level
mode, because PoB applies that level one calculation late.

## PoB behaviour the commands account for

Found by testing on the latest tree; each has a test that fails without the handling.

- `build.set_class(connect=true)` follows the class dropdown's Connect Path through
  `PassiveSpec:ConnectToClass` before switching starts. It reports the final added and removed
  passive IDs (start nodes are implied) and the real point usage, including an over-budget path.
  CalcSetup removes groups granted by lost passives before resolving the numeric main skill group.
  The bridge reselects the surviving group and active skill and reports a change of main skill.
- `PassiveSpec:ImportFromNodeList` allocates every id it is given, including the start node of another
  class or ascendancy and two options of one multiple choice passive. `tree.set` refuses those.
- It also re-allocates cluster jewel passives it remembers (`allocExtendedNodes`), even ones deallocated
  since, and does not rebuild cluster jewel graphs. `allocation.apply` clears the memory, rebuilds the
  graphs, and `allocation.difference` checks that the result is exactly the request.
- `PassiveSpec:CreateUndoState` does not record the secondary (bloodline) ascendancy, so
  `RestoreUndoState` is not used; `allocation.capture` is.
- Under Intuitive Leap-like jewels PoB takes a covered passive alone, but `node.path` and
  `node.pathDist` still describe the long way. Use `passives.allocationPath` and `passives.pathDist`.
- `node.unknown` and `node.extra` are never reset. Unsupported passives are read from the node's
  current modifiers (`passives.unsupportedLines`).
- The calculator's item override does not rebuild the tree. PoB's own tooltips clone the tree for
  timeless and Intuitive Leap-like jewels in code that is local to `ItemsTab`; `calc.what_if` refuses
  those jewels and cluster jewels.
- Socket groups PoB creates for skills granted by passives or items are only completed when a build is
  loaded. `skills.get` reports the values PoB uses either way.
- PoB's own gem comparison swaps a gem's data in place and keeps the old gem's attribute requirements.
  A gem what-if here replaces the gem and runs `SkillsTab:ProcessSocketGroup`, as `skills.set` does.
- The passive point budget (quest rewards by act, 8 ascendancy points) is local to
  `buildMode:EstimatePlayerProgress`. `passives.lua` repeats the numbers; a test checks them against
  the level PoB derives in automatic level mode.
- The cost warnings ("not enough Mana to use ...") are only computed for the real build, not in the
  what-if calculator. A what-if carries `ManaCost` and `ManaUnreserved` instead.
- A new build already holds values for some thirty configuration options: their defaults.
  `config.get` gives them under `values` and what was really set under `changed`. An unticked box
  and a count of zero are not changes (`ConfigTab:BuildModList` skips them).
- The calculator reads the configuration's modifier lists and which flasks are in use from the build
  every time it runs (`calcs.initEnv`), so a what-if under other circumstances changes those, runs
  and puts them back; nothing is cached in between. Checked on real characters with triggered
  skills: the outcome equals really changing them. A flask that a case stands in for an empty slot
  can be counted as in use in the same case. Two flasks of one kind do not add up, so a second
  granite flask shows nothing.
- PoB's craft dialog only makes flasks magic: one prefix, one suffix, no name of their own
  (`ItemsTab:CraftItem`). A craft spec for a flask base makes it so, and a name for one is refused.
- Mageblood applies the magic utility flasks of the build whatever their in-use boxes say, and PoB
  reads those flasks from the item slots as they really are (`CalcPerform`, "Special handling of
  Mageblood"), not from a calculation's stand-in. A what-if that stands a flask in while the
  build applies flasks that way is refused (`unsupported_what_if`). `items.slots` says for every
  flask slot whether the box is ticked (`flaskActive`) and whether PoB selected the flask or
  tincture for the calculation (`flaskApplied`), Mageblood's included. Later rules of the
  calculation can still suppress or redirect the effect (Toad's Price, Umbilicus Immortalis).
  Mageblood's "Magic Utility Flasks cannot be Used" is a line PoB does not model: a third flask
  ticked by hand counts in PoB, not in the game.
- A what-if refuses every jewel that adds or rewrites passives, in the case or in the slot:
  cluster jewels, timeless jewels, Intuitive Leap and Impossible Escape, and Blightcore jewels
  (Putrid Seed), which add a subgraph once anointed (`itemspec.changesPassiveTree`).
- Custom modifiers live in groups of the configuration set (`customModsList`), and
  `ConfigTab:BuildModList` applies the enabled ones. A what-if case can switch all of them off
  (`customMods: false`); the groups are switched back on afterwards, as they were.
- Whether the main skill's minions stay is in PoB's skill data (`permanentMinion`, or the stat
  `infinite_minion_duration`: golems, spectres, zombies), not in a duration. `evaluate` passes the
  flags on (`mainSkill.minion`, `mainSkill.permanentMinion`). PoB counts Raise Zombie of Falling
  as staying, although its zombie dies on impact.
- PoB sets what a timeless jewel adds to a passive apart with a line of one space
  (`PassiveSpec:BuildAllDependsAndPaths`). That line is no stat and nothing PoB failed to model;
  node descriptions leave it out.

## Known limits

- Windows only (the engine DLL is a Windows build).
- One build per engine. Parallel work means several `Engine` objects (roughly 0.5 GB each).
- Cost on the finished test character: a what-if case 1 to 2.5 ms, a command that changes the build
  about 40 ms (PoB runs a whole frame, of which the calculation is a quarter), `tree.set` about 80 ms.
- Final hit ranges per damage type exist only in the pass PoB runs for its Calcs tab; `evaluate`
  (the main pass) and `what_if` (the calculator pass) do not have them.
- Not covered: composing cluster jewels (which notables and enchants exist), what-ifs for jewels that
  change the tree, bench crafts, influences and eldritch implicits on crafted rares, item sets and
  skill sets other than the active one, calculation breakdowns, importing a character from the game.
- Real characters: the suite loads eight of the Covens league (3.30) as poe.ninja exports them and
  compares every number the export states (about 95 each) with the engine's. Of 38 such characters
  looked at by hand, 36 came out the same in every number. The other two wear a limb item that
  scales the bonuses of the gloves or boots, which did nothing in Path of Building until upstream
  repaired it (#10484, 2026-11-18); the exports were calculated before that. With that item taken
  off, they come out the same as well. So a difference from an export is not by itself a defect of
  the bridge: the export says which Path of Building made it nowhere.
- `GetTime()` is 0 in headless PoB, so nothing in the engine may be timed from the Lua side.
- Item text is read as PoB reads pasted text: a base's implicit is there only when the text has
  it (an `Implicits:` count and the line, or the game's own copy). A tincture given as
  "Rarity: NORMAL" and its base name equips, can be ticked and counts as applied, and changes
  nothing.
