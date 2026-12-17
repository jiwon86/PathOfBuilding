# pob_ai.engine

A Python API over Path of Building's calculation engine. The primary LuaJIT worker owns the build.
Large read-only comparisons can use additional workers.

## Layout and ownership

| Path | Owns |
|---|---|
| `__init__.py` | Public API: `Engine`, the `Engine*Error` types, `blocking_warnings`, `case_refusal`. Other packages import from here only. |
| `warnings.py` | Which of PoB's warnings are more than advice. |
| `client.py` | `Engine` owns the authoritative build, serializes calls and raises typed errors. |
| `_batch.py` | Bounded what-if result cache, lazy replica synchronization and ordered batch assembly. |
| `what_if.py` | `case_refusal`: how a caller reads one per-case what-if result: measured, refused with a code it said it expects, or raised as the `EngineCommandError` the whole batch would have given. |
| `_workers.py` | Process-wide PoB worker admission and physical-memory headroom. |
| `lua/calculator.lua` | Batch-local native base modifiers, equivalent node sets and shared main / Full DPS calculation. |
| `worker.py` | Worker entry point (`python -m pob_ai.engine.worker`): JSON lines on stdin/stdout. |
| `host.py`, `lua_runtime.py` | Booting LuaJIT 5.1 via ctypes inside the worker. |
| `lua/boot.lua` | Host prelude that boots `src/HeadlessWrapper.lua` (see "Differences" below). |
| `lua/bridge.lua` | Request dispatcher and error envelope. |
| `lua/commands/*.lua` | One file per command group: `engine`, `build`, `config`, `skills`, `tree`, `items`, `craft`, `calc`. |
| `lua/{support,classes,passives,itemspec,gems,stats,zlib}.lua` | Helpers shared by command modules. |
| `lua/configspec.lua` | The options of PoB's Configuration tab: their values, their defaults, what counts as changed. |
| `lua/catalogue.lua` | Read-only unique and passive modifier lines from the latest game data, including alternate selectors, mastery effects and named inputs from PoB's parse. |
| `lua/party.lua` | Native PartyTab imports, exports and the named configuration group for a linked mercenary. |
| `lua/circumstances.lua` | What-ifs under other configuration or with other flasks in use: put in place around a calculation, then taken back. |
| `lua/allocation.lua` | Replacing a whole passive allocation exactly: request checks, apply, compare, restore. |
| `lua/crafting.lua` | Rares made from a base and affixes, as PoB's item editor makes them; flasks made magic, as its craft dialog makes them. |
| `lua/offhand.lua` | What an off hand may hold next to its main hand (`slotMeta`), and the off hands as a main-hand or weapon-keystone change really leaves them, for what-ifs. |
| `lua/poe2_weapon_set3.lua`, `lua/poe2_weapon_set3_{items,tree,skills,calc}.lua` | PoE 2 only: Manifold Master's third weapon set, through anchored changes to PoB2's sources at start-up (see "Differences" below). |
| `lua/poe2_release_tree.lua`, `lua/data/poe2_1_0.lua` | PoE 2 only: what PoB2's 1_0 release tree lacks, from GGG's tree export (see "Differences" below). |
| `lua/poe2_item_parser.lua` | PoE 2 only: validation in the native clipboard and XML item parser. |
| `lua/poe2_1_0_ascendancies.lua` | PoE 2 only: 1.0 ascendancy lines PoB2 does not parse yet, retired line by line once its parser reads them (see "Differences" below). |

Nothing outside this package may know that the engine is Lua, a process, or JSON.

`set_party` replaces the seven native party channels. `party_export` returns their text and the
donor's link effects. Golden Glory adds its share of net light radius before the native link
multiplier. Native import/export settings retain `exportParty` in desktop codes. Loyal Bodyguard
uses PoB's finite Sentinel of Radiance ally-life pool with the measured companion life.

Elemental `DamageFromHitsTakenAsOther` and `DamageOverTimeTakenAsOther` stats report the
percentage of incoming damage shifted away from its original type in each native calculation.
The modifier catalogue includes current group selections, numeric endpoints for resistance
and incoming conversion rolls, and effects granted directly by an equipped keystone item.

`Engine.change_gem` modifies one socket position using the same gem edit as a prediction.
Use `decode_build(text)` to select an engine for an uploaded native XML file or compressed share code.
`Engine.tree_layout()` reads native coordinates and links of the base tree. Cache it by game
and tree version. With `include_dynamic=True` it reads the current spec with jewel subgraphs.
`Engine.node_delta` previews a passive click with its actual path, dependent refunds,
weapon-set and attribute choices. Ordinary nodes use the native what-if calculation.
Changes to equipped jewel sockets, granted skills or an automatically scaled character
use a separate build snapshot. The web server uses `prepare_node_delta` to release the
session lock before acquiring that worker. Loading a build clears native calculation
caches, including modifiers a previous PoE2 Time-Lost jewel applied in its radius.
PoB2 keeps a granted skill in the first position of its native group. Its editable
support sockets follow that position. For a new PoE2 active gem with no explicit level,
the engine picks the highest engravable level allowed by the character's level.
Other gem instances retain their imported options. Recalculation follows the selected socket
group when PoB adds or removes a generated skill ahead of it. Item descriptions expose the
ordinary gem socket count and largest link. Flask slots identify whether PoB can compare a
replacement with the equipped flask, including when an automatically applied slot is empty.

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
  With `per_case_status=True` the batch keeps the other cases: an error raised while one case is
  prepared (`unsupported_what_if`, `invalid_argument`, `invalid_item`, `invalid_slot`) becomes that
  case's result, its reason without the engine's "case N: " prefix; any other error still refuses
  the batch. Read each result with `case_refusal(result, expected=...)`, naming the codes the
  caller reports as not measured. Any other refusal is a case built wrongly and is raised, never
  dropped.
- Side effects are reported: a command that makes PoB drop passives or empty another slot lists them
  (`deallocated`, `displaced`).
- PoB functions meant for input PoB trusts (its save files, the game's API) do not validate. Check a
  caller's input before handing it over and compare the outcome afterwards; see `allocation.lua`.
- If the engine lacks an entry point, add a bridge command that uses PoB's existing functions the way
  PoB's own UI code or `spec/` tests do, and say in a comment which PoB function it follows.
- The engine always runs in its own process: booting it changes the working directory to `src/`
  and a calculation cannot be interrupted from inside. Do not host it in the caller's process.

## Shared build cores and native equipment

`Engine.core_template` copies the selected main skill through PoB's skill-set serializer
into an empty tree of the same version. It keeps only the named support gems. A skill
granted by equipment requires its original source slot to be in the supplied core.
`skills.get` also reports the count of active golems from PoB's calculated skill list
and whether the character ignores attribute requirements.
`Engine.viscera(slot)` reads the native Wickerman database for that active slot.
`Engine.character_runes()` and `Engine.set_character_rune(slot, rune)` read and set PoE 2's five
character rune slots (Runic Meridians' tattoos) through PoB2's own dropdowns, so a saved build
keeps them as `<RuneSlot>`. PoB2 adds a tattooed rune's main lines, not its Bonded lines, and only
while the build has `SocketRunesOnCharacter`; the slots report that as `active`.

## Differences from stock headless PoB

All in `lua/boot.lua`, each with its reason next to it:

- `arg = {}` is defined (the standalone interpreter does this; `Modules/Main.lua` reads it).
- `print` and `io.stdout` go to stderr, because stdout carries the protocol.
- A failed start-up raises instead of waiting for Enter.
- `launch.main.disableDevAutoSave = true`, PoB's own setting; otherwise every build switch tries to
  write `<buildPath>/~~temp~~.xml`.
- `Inflate`/`Deflate` are real zlib (Windows `runtime/zlib1.dll` or Linux `libz.so.1`) through FFI.
  Build codes and timeless jewels depend on this.
- The timeless jewel loader is called with its "do not cache" flag, so workers never write
  `src/Data/TimelessJewelData/*.bin`.

PoE 2 workers also start through patches of their own, chained in `lua/boot.lua`. They wrap
`loadfile` only while PoB starts, never write a file under `src/`, and step aside once PoB2 has
what they add:

- `poe2_weapon_set3.lua` and its `_items`, `_tree`, `_skills` and `_calc` parts enable Manifold
  Master's third weapon set by changing PoB2's sources at anchors as they load. An anchor that no
  longer matches stops the start-up. On PoB2 0.25 the `poe2_native_sets.lua` adapter uses the
  native slots and calculation environments, preserves legacy XML and applies the unlock rules.
  The bridge steps aside when the entire contract is available upstream.
- `poe2_release_tree.lua` fills the node fields the 1_0 release tree lacks (`recipe`,
  `applyToArmour`, `sinister`, from GGG's tree export in `lua/data/poe2_1_0.lua`) only where the
  individual node has no native value, and gives the Duelist and the Shadow unarmed attacks if PoB2 has none
  (`completeWeapons`).
- `poe2_item_parser.lua` rejects truncated class and advanced modifier lines and checks local
  Spirit and Charm Slots against the resolved base before arithmetic. It compares custom name
  fragments literally. Each change requires a unique match in `Classes/Item.lua` at startup.
- `poe2_1_0_ascendancies.lua` supplies Manifold Master's martial weapon requirement reduction
  and free mastery when the native modifier cache marks them unsupported. It also handles Expert
  Planning's "+1 Cooldown Use" for non-instant skills with a cooldown, and Way of the Stonefist's
  "Ignore Attribute Requirements to equip Gloves". For the latter it also wraps `calcs.initEnv`
  for the worker's life and drops the gloves' entries from `env.requirementsTable`. A line the
  native parser reads completely is never replaced. Lines the patch supplies nothing for stay in
  `unsupportedLines`, such as Way of the Stonefist's two Fists of Stone lines. A start-up that
  never loads the modifier parser fails.

`poe2_quest_boons.lua` adds the expedition boons to the native Quest Rewards options before
the first PoE2 build. Config sets and XML use the same keys as the API.

`support.rebuild()` recalculates once more when PoB re-derives the character level in automatic level
mode, because PoB applies that level one calculation late.

## Native worker prerequisites

On Windows the worker uses the checkout's bundled LuaJIT and native runtime modules. On Linux
it needs `libluajit-5.1.so.2` with the LuaJIT 3 syntax backports, `libz.so.1`, and `lua-utf8.so`
built for the Lua 5.1 ABI. The upstream test image pins LuaJIT `2.1.1784580905` (commit
`2460b3ff93a1c955de3d62cfc825de7d68dc272e`) and `luautf8` 0.1.6-1.
Install the module in LuaJIT's default 5.1 C
module search path or add its containing directory with `LUA_CPATH='/path/to/modules/?.so;;'`.
Both platforms use the upstream checkout's `src/` and `runtime/lua/` files. `POB2_REPO_ROOT`
selects the PoE2 checkout if it lives outside `pob_ai/out/PathOfBuilding-PoE2`.

The checkout names its game: PoB2's `src/Modules/Build.lua` saves builds under the root element
`PathOfBuilding2`, which PoB1 never writes (`pob_ai.games.detect_game_from_checkout`). `Engine`
reads it before starting a worker, refuses a checkout of the other game, and starts the worker
with `--game`; the host hands it to Lua, where every module asks `support.game` or
`support.isPoE2`. Nothing tells the game from PoB's version strings: PoE2's leave 0.x behind with
1.0. A source scan in `tests/engine/test_game_detection.py` keeps it so.

## PoB behaviour the commands account for

- PoB refuses a build of a game version it does not support with a dialog: a tree version it does
  not know (`TreeTab:Load`, "Unknown Passive Tree Version") or a game version other than its own
  (`Build:Init` opens the conversion dialog). The load fails with PoB's own words, or with both
  versions. A tree refused that way leaves PoB a tree tab without a spec, and PoB2's import tab
  reads the outgoing build's sets as the next build starts (`ImportTab:RefreshBuildPlannerSets`)
  and fails on the empty list, on every later build. `build.new` and the loads drop such a tab
  first; `Build:Init` replaces it.
- `tree.anoints` lists oil recipes from the active tree. Item specs accept `anoint` on editable
  amulets. A multi-anoint item keeps its current allocations and uses a spare enchant slot.
- Craft specs accept one `bench` entry from `affixes(bench=True)` and one entry per Eldritch side
  from `affixes(eldritch_tier=...)`. `bench.mod` is a string index into the active PoB version's
  bench catalogue. Look up IDs on that version. Exported items store the actual modifier lines.
  The bridge checks the base, tier, item level and conflicting groups.
- 마법 유틸리티 플라스크의 `affixes({"base": "Granite Flask"})["enchants"]`는 오브별 PoB 원문 목록이다.
  크래프트의 `enchant`에 `orb` (`ENKINDLING` 또는 `INSTILLING`), 목록의 `mod`, 선택적 `range`(0~1)를 넣는다.
  한 인챈트의 효과와 충전 제한은 함께 파싱되고 공유 코드에 저장된다.
- A `gem` case at the next group index and gem index 1 adds a standalone group. `change_gem`
  commits the same operation. The what-if restores the original group list.

Found by testing on the latest tree; each has a test that fails without the handling.

- A build can hold several tree specs, skill sets, item sets and config sets. PoB's loadouts are
  the tree specs whose title a set of each other kind shares (a kind with a single set always
  matches), or that a link such as `{1}` in the titles ties to sets (`Build:SyncLoadouts`). A new
  build is the one loadout "Default".
  `Engine.presets` lists them as PoB's dropdown does, with the sets each one selects
  (`Build:GetLoadoutByName`). The active loadout is the one whose four sets are all active.
  `Engine.select_preset` switches to a loadout, to single sets by id, or to both, through the
  calls `Build:SetActiveLoadout` makes, and recalculates. An automatic level follows the new
  tree. `SyncLoadouts` selects its dropdown entry with `SetSel`, and that runs the callback for a
  user's pick. The callback applies that loadout's own sets. The dropdown also selects a loadout
  whose name only appears inside the active sets' titles, so a requested set would give way to
  one titled exactly like the loadout. The bridge syncs with that callback detached.
  `displaced` lists the slots whose item the new sets hold but PoB took out (`ItemSlot:Populate`,
  PoB2's `ValidateWeaponSlots`).
- PoB adds skills of its own that have stats but no description file, such as the explosion of an
  explode source (CalcSetup, `EnemyExplode`). `StatDescriber` cannot describe stats without that
  file. Gem tooltips list such stats by id and mark them `undescribed`.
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
- The calculator's item override keeps the off hand next to a main hand that leaves no room for it
  (a bow next to a shield, a sword next to a wand, a fishing rod), and takes any main hand that
  `weaponTypeInfo` does not call one-handed for two-handed and leaves out the off hands of both
  weapon sets, although skills granted by the set not in use still count. Equipping really empties
  only the off hand `ItemsTab:IsItemValidForSlot` no longer accepts. For such a case the what-if
  empties that off hand and calculates the new weapon from its slot (`offhand.lua`).
- PoB2 empties the active off hand in the main pass when the passives stop granting Giant's Blood,
  Instruments of Power or Lord of the Wilds (`CalcSetup`, `ItemsTab:ValidateWeaponSlots`). Its flag
  state comes from the passives only, so gloves granting Giant's Blood do not keep a two-handed off
  hand then. `tree.set`, `tree.allocate`, `tree.deallocate`, `build.set_class` and
  `build.set_weapon_set` report the emptied slots under `displaced`, and a what-if that removes such
  a keystone empties the off hand the same way.
- PoB2 calculates the weapon set of the main skill's socket group (`env.weaponSet`), which is not
  always the active one: a skill granted by weapon set I keeps set I in the calculation after a
  switch to set II. The off-hand slots' `slotMeta` (`mainHandSlot`, `allowedItemTypes`,
  `canDualWield`, `dualWieldActive`, `giantsBlood`, `reasonCode`, `reason`) puts dual wielding on
  the set PoB calculates. `allowedItemTypes` are the types of the bases the craft dialog offers there.
- Socket groups PoB creates for skills granted by passives or items are only completed when a build is
  loaded. `skills.get` reports the values PoB uses either way.
- PoB's own gem comparison swaps a gem's data in place and keeps the old gem's attribute requirements.
  A gem what-if here replaces the gem and runs `SkillsTab:ProcessSocketGroup`, as `skills.set` does.
- PoB marks shared support definitions when equipment grants those supports. The bridge clears
  the transient marks before each frame and each what-if case so earlier equipment cannot
  remove socketed supports from an item-granted skill in a later build.
- The PoE1 passive point budget uses the quest schedule local to `buildMode:EstimatePlayerProgress`.
  PoE2 exposes the schedule in `build.acts` and counts paired weapon-set allocations as one point.
  Both planners use PoB's eight-point ascendancy limit. Campaign trial completion requires player input.
- The cost warnings ("not enough Mana to use ...") are only computed for the real build, not in the
  what-if calculator. A what-if carries `ManaCost` and `ManaUnreserved` instead.
- A new build already holds values for some thirty configuration options: their defaults.
  `config.get` gives them under `values` and what was really set under `changed`. An unticked box
  and a count of zero are not changes (`ConfigTab:BuildModList` skips them).
- The calculator reads the configuration's modifier lists and which flasks are in use from the build
  every time it runs (`calcs.initEnv`), so a what-if under other circumstances changes those, runs
  and puts them back. Result reuse includes the complete request and ends at the next build write. Checked on real characters with triggered
  skills: the outcome equals really changing them. A flask that a case stands in for an empty slot
  can be counted as in use in the same case. Two flasks of one kind do not add up, so a second
  granite flask shows nothing.
- PoB's craft dialog only makes flasks magic: one prefix, one suffix, no name of their own
  (`ItemsTab:CraftItem`). A craft spec for a flask base makes it so, and a name for one is refused.
- PoB2 keys its item bases by GGG's base type id (from #2652, December 2026) and keeps the display
  name on the base; some display names belong to several bases a user can pick (three Two-Stone
  Rings, three Shrine Sceptres, two Ornate Bucklers). `craft.bases` lists every base under the
  name PoB's craft dialog shows (`data.itemBaseLists`), with the dialog's distinction where a
  name is shared, and gives the display name as `baseName`. A craft spec takes that name and
  refuses a shared display name alone. An item of such a base records its id ("Base Type Id"),
  so it survives a save, and item descriptions give `craftBase`, the listed name of their own
  base. PoB1 keys its bases by the listed name, as "Two-Stone Ring (Fire/Lightning)", so there
  `name`, `baseName` and `craftBase` agree.
- PoB2's item editor lets an item have up to `base.socketLimit` rune sockets: four on body armour
  and two-handed bases, three on the others that take them. That is the corrupted maximum; in the
  game Artificer's Orbs give two and one, and only corruption adds the rest. `craft.bases` gives
  the game's number as `runeSockets` (`crafting.runeSockets`), and an item description gives the
  editor's as `maxRuneSockets`. A craft spec with `runes` and no `runeSockets` gets a socket for
  each rune. PoE2's staves, wands, sceptres and foci are no weapons to PoB (`base.weapon` is
  absent), so they have no `weaponForm`; `items.candidates` gives every entry's item `type`.
- PoB 3.30 has supports a skill gem can only be imbued with, never socketed (`imbuedOnly`:
  Constriction, Destitution and ten more). PoB's gem dropdown leaves them out
  (`GemSelectControl:PopulateGemList`), but PoB calculates one placed in a socket group anyway:
  linked, Constriction switches the other supports off, so a totem's skill reads as self-cast.
  `gems.offered` is the dropdown's rule for every gem list of the bridge (`skills.gems`,
  `skills.compatible_supports`, the interaction catalogue), and a gem spec naming one is refused.
- Mageblood applies the magic utility flasks of the build whatever their in-use boxes say, and PoB
  reads those flasks from the item slots as they really are (`CalcPerform`, "Special handling of
  Mageblood"). When a what-if requests flask uptime, the bridge temporarily places the proposed
  flask in its physical slot and restores it after the calculation. Other flask replacement
  requests on Mageblood retain the existing `unsupported_what_if` response. `items.slots` says for every
  flask slot whether the box is ticked (`flaskActive`) and whether PoB selected the flask or
  tincture for the calculation (`flaskApplied`), Mageblood's included. `flaskPermanent` identifies
  flasks that equipment applies independently of the checkbox, using PoB's left/right order for
  magic utility flasks. Later rules of the
  calculation can still suppress or redirect the effect (Toad's Price, Umbilicus Immortalis).
  Mageblood's "Magic Utility Flasks cannot be Used" is a line PoB does not model: a third flask
  ticked by hand counts in PoB, not in the game.
- A what-if refuses cluster, timeless, Blightcore and other jewels classified by
  `itemspec.changesPassiveTree`. It also refuses a PoE2 From Nothing or Split Personality
  removal that would leave a dependent passive incorrectly allocated in the comparison.
  For those cases, measure the actual edit in `Engine.isolated_copy()`.
- Jewel slots expose their socket `nodeId` and `allocated` flag. Read `grantedPassives` on
  the equipped item for direct grants in the current calculation. `jewelRadius` (or
  `jewelRadii` for multiple centres) gives native tree coordinates and whether the effect
  is active. `allocatableNodeIds` in a radius are eligible for spending points.
  Equip and unequip report new passive IDs in `allocatedNodeIds` and refunds in `deallocated`.
- `Engine.isolated_copy()` opens a separate worker using the same PoB installation and loaded
  build. Discover uses it for reversible multi-step probes. `modifier_inputs(keys)` reads named
  player conditions, counters and stats from the main skill's native modifier database.
  PoE2 `evaluate` and `what_if` expose `SurroundedMinimum` as the enemy count used by
  CalcPerform, including its minimum of one. A comparison reads each case's modifier database.
- The modifier catalogue attaches native numeric coefficients, life-reserving supports and
  the parsed granted keystone to the corresponding item variant. A jewel's converted keystone
  still requires an allocated socket and a reachable node in the actual radius.
- Raw and unique item specs accept `alt_variants` in PoB's alternate slot order. Unknown names
  and excess selections raise `invalid_argument`. `unique` and equipped item details expose
  `altVariantSlots`, `altVariants` and the shared list of available `variants`.
  `uniques(choices=True)` exposes native variant groups and physical jewel properties.
  Unique specs support `variant_groups` by group and option ID, `foulborn` by original modifier
  ID, and `unique_roll` from zero to one. Mutations replace the matching selected modifiers.
- Supply `unique_base` when a catalogue title has multiple bases. An equip or preview whose
  catalogue default is a QoL test variant needs an explicit selection. To edit an imported
  jewel, pass its equipped `raw` text and the selectors from `get_item`. Their count follows
  the actual rolled lines when each option maps to one identifiable native modifier. Other
  lines and corruption are preserved. A changed numeric option uses the old roll's relative
  position in its native interval, or PoB's default when the old option had no numeric roll.
- `Flask1MinUptime` and `Flask1AvgUptime` through slot 5 measure sustained boss-fight charges
  in percent. The minimum counts complete three-second and five-second charge cycles.
  Flask slots expose both numbers and `flaskSustained` for active or permanently applied flasks.
  A what-if using these stats reads each case's own calculator environment and physical flask slots.
  Use `item={"slot":"Flask 3","remove":True}` to measure a newly empty slot.
- `calc.what_if` accepts `extraMods`, an array of individual PoB modifier lines. Each entry must
  contain one nonblank line that `modLib.parseMod` consumes completely. An unsupported entry raises
  `unsupported_modifier` and a wrong JSON type raises `invalid_argument` before the batch runs.
  The bridge appends an enabled block to the active config set for that case. `customMods: false`
  omits the existing blocks and still applies `extraMods`. After the calculation, including errors,
  the bridge restores the original block list and legacy `input.customMods` and rebuilds the config.
- `items.slots` describes the active skills a worn item grants (`grantedSkills`) and the lines
  that apply flasks permanently or change their recipient (`flaskApplicationRules`). Both come
  from PoB's parsed item and selected variant.
- `socketLinks` lists the usable gem socket count of each physical link group. `calc.what_if`
  accepts `addGroup` with the same linked gem list, slot and group settings as `skills.add_groups`.
  A preview restores existing groups and the selected main skill. Gem catalogue level requirements
  cover both active and support gems, using their respective native attribute formulas.
- Whether the main skill's minions stay is in PoB's skill data (`permanentMinion`, or the stat
  `infinite_minion_duration`: golems, spectres, zombies), not in a duration. `evaluate` passes the
  flags on (`mainSkill.minion`, `mainSkill.permanentMinion`). PoB counts Raise Zombie of Falling
  as staying, although its zombie dies on impact.
- PoB sets what a timeless jewel adds to a passive apart with a line of one space
  (`PassiveSpec:BuildAllDependsAndPaths`). That line is no stat and nothing PoB failed to model;
  node descriptions leave it out.

## Known limits

- Windows only (the engine DLL is a Windows build).
- One build per engine. The automatic pool waits for a sustained workload before starting replicas.
  It estimates candidate cost, worker startup and pending synchronization from native request timings.
  Automatic capacity is half the logical CPUs, at least two and at most four for the Python
  process: eight virtual CPUs give four. `POB_AI_MAX_WORKERS` sets the process limit (1–12);
  any other value raises `ValueError`. A build and its required independent copy can both run
  at limit one. `worker_limit()` gives the limit and `worker_status()` what the budget holds
  now (`limit`, `primaryLimit`, `active`, `starting`, `waiting`, `availableMemory`); a server
  sizes its own engines from these, not from a copy of the formula. Each optional worker needs 1 GiB above a 4 GiB free physical
  memory reserve. The existing workers finish all candidates when capacity is exhausted.
  Isolated copies retire their parent's warm replicas. Parallel matrix searches share the same
  budget across scouts and native calculations. Build replacement trims idle replicas below
  5 GiB free. Warm replicas can share batches of 48 cases and mirror successful
  mutations while the owner prepares its next comparison. `Engine(accelerated=False)` uses the serial calculator.
  Replicas replay successful mutations in order and close with the owner. Only the primary exports the build.
  Base modifiers retain their flat native precedence. For example, config and Loreweave can specify
  competing maximum resistances. Moving config into a parent DB changes which override wins.
  Passive comparisons check their actual modifier order, radius effects and allocation counts.
  Incompatible supports can share a calculation when socket colours and requirements also match.
- Cost on the finished test character: a what-if case 1 to 2.5 ms, a command that changes the build
  about 40 ms (PoB runs a whole frame, of which the calculation is a quarter), `tree.set` about 80 ms.
- Final hit ranges per damage type exist only in the pass PoB runs for its Calcs tab; `evaluate`
  (the main pass) and `what_if` (the calculator pass) do not have them.
- `cluster_options` returns native enchant counts, notables, small-passive affixes, groups,
  levels and parse status. Flask slots expose `minUptimeFraction` alongside percentage uptime.
  Pass `cluster={"skill": enchant_id, "nodes": count}` with the craft's base and affixes.
  `cluster_nodes` reads the actual subgraph attached to one outer socket after equipping the jewel.
  `add_skill_groups` preserves imported socket settings. `get_skills(applied_supports=True)` identifies
  the equipped support gems that PoB applies to the selected main skill.
- Not covered: what-ifs for jewels that
  change the tree, conventional influenced crafts, calculations on sets other than the active ones
  (switch to them with `select_preset` first), calculation breakdowns, importing a character from
  the game.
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
