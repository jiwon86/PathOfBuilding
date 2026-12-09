# pob_ai.discover

Finding build ideas: what fits a skill unusually well and is not what the characters using it do.
The searches maximise a number around an idea; this package looks for the idea. The user's aim is
builds on novel ideas that work, not the most damage.

## Layout and ownership

The interaction catalogue carries its game and tree version. PoE2 Spirit puzzles match native Spirit suppliers to per-Spirit payoff modifiers. A reported interaction must increase a scaling tier and lose fitness when the payoff modifier is removed. Reports include both single-item measurements.

| Path | Owns |
|---|---|
| `__init__.py` | Public API. Other packages import from here only. |
| `interactions.py` | `InteractionIndex.explore` browses mechanics before choosing a character. The overview groups native PoB topics and shows named modifier inputs leading to outputs. Evidence preserves the source line, variant, skill-type rules, configuration visibility and parser status. |
| `uniques.py` | `survey_uniques`: every modelled unique for the armour and jewellery slots put on every kept character, ranked for one skill against the others (`UniqueFit`, `UniqueSurvey`). |
| `reasons.py` | `explain`: what each line of a unique is worth on the characters using the skill (the build without the line), and what the line reacts to (`reacts_to`, from Path of Building's parse: conditions, multipliers, stats, skill types). `line_worth`: the same on one build. |
| `ideas.py` | `try_idea`: a whole build searched with an idea (`Idea`: items pinned, skills added) and the same search without it, from the same start, both judged (`IdeaTrial`, `TrialBuild`). |
| `errors.py` | `DiscoverError`. |
| `portfolio.py` | `run_portfolio` scouts named archetypes on identical starting XML, develops the finalists and leaves the winner loaded. |
| `matrix.py` | `sweep_ascendancies` extracts a common item and skill core, scouts each ascendancy from zero points, then ranks and exports the finalists. |
| `_synergy_graph.py` | Matches parsed modifier inputs with equipment, current item variants and reachable passive effects. |
| `_synergy_puzzles.py` | Finds minimal incoming-damage conversion subsets and directed paths from maximum charge suppliers through equality and activation to per-charge rewards. |
| `synergy.py` | `synthesize_synergies` builds and measures joint hypotheses on an isolated copy of the loaded character. |
| `__main__.py` | `python -m pob_ai.discover uniques --skill <name> [--unworn] [--why N]`, and `try --class … --skill … --unique SLOT TITLE [--with-skills "GEM,GEM"]`. |

Depends on `pob_ai.engine`, `pob_ai.search` (the searches a trial runs), `pob_ai.ladder` (the kept
characters and their codes) and `pob_ai.validate` (the basis builds are compared on, which figure
tells a build's damage, the rules a finished build is judged by).

## Rules

- Ideas are measured on real characters, not on builds made here: those have the gear people could
  get, where a built character has whatever the rare tier allows.
- Every number is judged with nothing assumed (`validate.nothing_assumed`). An idea that rests on
  a condition the build does not produce itself shows as nothing; that is the point of the basis.
  The basis resets the configuration, not the flasks: a line that needs a flask in use (Prismweave)
  counts because the character's flasks are ticked (found by the second session).
- A unique is ranked among the uniques for its slot on each character (0 the worst, 1 the best),
  so how good the item it replaces was drops out. How well it fits a skill is told against the
  characters using other skills (`lead`: the median rank on the skill less the median elsewhere):
  a unique every build likes is no idea for one skill. A fit needs characters of both kinds.
- What Path of Building cannot model is left out and named (`unmodelled`), as everywhere else. So
  is a unique no other character could be measured with (`not_elsewhere`), and a character with no
  damage to weigh (`not_measured`: spectres exported without a spectre chosen).
- What a unique breaks is counted, not hidden (`breaks`, of `BREAKS`): on how many characters
  using the skill it leaves an attribute requirement short, more reserved than the mana or life
  holds, or a capped elemental resistance below the cap, where the character had them. Path of
  Building goes on counting gems and auras as they are, so the numbers are its own before
  anything is fixed; what breaks is a cost of the idea, and nothing here says it can be made up.
  Leaving such characters out hid the ideas themselves: the archers'
  amulets carry their reservation, and in their place 62 and 55 of the 66 amulets on two of them
  reserved more than there was (Natural Hierarchy among them, found by the second session).
- Who wears a unique is read from the descriptions (`worn`, of those it was measured on).
- Why a unique fits is measured, not guessed: a line is worth what the build loses when the unique
  goes in without it (`Engine.item_modifiers` numbers the lines; a what-if item takes `without`),
  and what it reacts to is Path of Building's parse of it. A line Path of Building would replace by
  another option of its group cannot be taken out alone and says so; a unique whose parse the
  engine cannot put into words says that instead of its lines.

- An idea is tried as a whole build, not by a swap: a swap judges it by a build made without it,
  and an idea usually costs something first (resistances, attributes, room for what is reserved)
  and pays once the rest has moved. `try_idea` runs the same search twice from the same start, as
  it is and with the idea's items pinned and its skills added (what turns its conditions on), and
  judges both builds the same way. What the idea's lines are worth in the build made around it
  says whether the build stands on the idea. Both searches can run at once on two engines; the
  one without the idea is then the same build as that search alone (a test holds it to that).
- Putting the idea in may not empty a slot no search fills again (a pinned off hand under a
  two-handed weapon) or take passives away; that is refused, since the idea has to say what
  becomes of them.
- The `try` CLI defaults to the search package's honest combat basis for both runs. An idea's
  flask is pinned when assessing its other gear and skills. `--as-configured` uses the saved setup.
- A finished build is read as a player would, not by the goal's number alone: the trial shows the
  hit pool after being hit, the numbers with the flasks not in use, and what the search met only
  while the flasks are up.

## Ascendancy comparisons

`sweep_ascendancies(engine, goal, MatrixOptions(...))` starts every candidate on its
own class start at the original character level and tree version. The selected gem keeps
its native level, quality, variant and skill settings. Specify the linked supports, original
equipment slots or replacement item specs that belong to the core. The native template
discards previous allocations, item sets, other skills and combat settings.
Pass `combat_config` (CLI `--combat-config FILE`) to give all candidates the same native
combat assumptions during search, scoring and export. The summary records these values.
For an item-granted main skill, pin the granting equipment. Chosen supports physically
socketed in that equipment keep their native levels and qualities. Both search stages
check the active golem count and the linked sockets available to the resulting groups.

Each selected primary ascendancy scouts each applicable named archetype using the same
search budget. The default field comes from the native tree. A fixed bloodline and point
cap apply to every stage. A variant can require its own physical uptime or reservation.
Up to five entries advance. A required ascendancy advances its best scout; an exact
`Ascendancy / Variant` label advances that entry. Remaining places go to the highest
ranked distinct ascendancies, then other variants when places remain. Errors identify
the failed stage. A required finalist must finish.

The original build remains available until a winner can be loaded. Each worker has a
separate PoB process. `MatrixResult.export(directory)` publishes one summary and the
ranked finalist codes together in a new directory. The summary includes all scouts,
their starting point usage, four combat conditions and the actual validation findings.
Use `python -m pob_ai.discover matrix --help` for a new seed or a PoB export.

## Synthesized hypotheses

- Start with a loaded character and call `synthesize_synergies(engine, goal)`. An optional
  `SynergyOptions(query=..., topic=..., max_probes=..., limit=...)` narrows the evidence or the
  measurement budget. Six interleaved lanes share a default of 54 joint proposals. Every
  source supplies its PoB modifier text and selectors.
- Topics `damage taken as` and `charge chain` search for five to eight jointly equipped pieces.
  The worker measures hits and damage over time separately, checks the applicable native charge
  count, then replays the seed with each component removed. The returned measurements, removal
  trials and requirements can be replayed in a portfolio. An explicit resistance floor on the
  caller's goal still applies to a build that uses negative resistance offensively.
- All counterfactuals start on the same saved character, with manual combat assumptions cleared
  and the post-hit combat settings applied. The original worker retains its name, configuration
  and equipment. A flask contributes to the boss objective only with guaranteed full uptime.
  Temporary unpinned flasks are also switched off when measuring requirement floors.
- The survey measures each functional piece by itself. A physical arrangement such as a timeless
  jewel, its converted keystone and the empty slots it needs forms one independently replayable
  piece. The ranking subtracts the sum of positive individual gains from the joint gain.
  Results expose the required slots and passives, gem levels, causal inputs, both fitness values
  and the guaranteed uptime. The best measured variant of each composition is returned.
- Native main-skill flags guide the order of payoff candidates. Each proposed payoff passive
  must also lose measurable fitness when only that node is switched off, with its travel nodes
  still allocated. A path's attributes cannot establish a spell-only multiplier on an attack.
- `run_portfolio(engine, [Archetype("Seed"), b.archetype], b.with_requirements(goal))` replays a
  measured bundle. Item specs accept `{"remove": true}` to keep a slot empty during search.
  A supplied jewel activates and pins its reachable socket before transformed passives are resolved.
- Capability flags for a possible random shrine do not establish which shrine affects the player.
  The measured shrine route needs an active buff that changes the amplifier's input. Unavailable
  links, attribute or resource shortfalls, and hypotheses with no excess gain are reported among
  rejected probes. A survey can return zero bundles.

## The first survey

Lightning Arrow, November 2026: 11 characters against 23 using other skills; four spectre
characters could not be measured; 230 of the uniques for the seven slots were left out as
unmodelled. Six minutes for 38 characters.

- What the archers wear ranks high on them: The Taming, Hyrri's Ire and Yoke of Suffering ranked
  0.84 to 0.96 in a first version (which left out characters an item left short of attributes).
  The measure sees what players chose. Headhunter, The Fledgling and Nimis, which they also wear,
  are unmodelled.
- At the top of the list, worn by none of them: Gluttony (belt; 0.95 on the archers, 0.03 on the
  others), Replica Abyssus (helmet), Winds of Change and Oskarm (gloves). Natural Hierarchy ranks
  first among the amulets and weighs 15% more than what the archers wear there, but on six of
  eleven it leaves an attribute short, on three it reserves more than there is and on five it
  takes a resistance below the cap. 91 of the 436 uniques measured rank 0.75 or higher on the
  archers and are worn by none of them.
- Why, as the second session checked it by taking out what a line needs:
  - Gluttony's "Culling Strike against Cursed Enemies" is worth 10% of the damage. Every archer
    it was checked on curses with Sniper's Mark (cast on crit or through Manaforged Arrows, or
    Mark on Hit); without the mark gem the line is worth nothing.
  - Natural Hierarchy's gains are a chain: two neighbouring lines taken out together lose more
    than each alone, on five of five archers (1.5 and 1.4 points of the damage).
  - Replica Tasalio's Sign adds cold damage against chilled enemies, and with nothing assumed
    the enemy is chilled by Frostblink's chilled ground (eight of eleven archers use it); without
    Frostblink the line is worth nothing.
  - Ynda's Stand next to Hyrri's Ire turns armour and evasion into ward, 28% of the hit pool in
    the middle of five archers, with every flask off as well. The second session's first pick.

## The first trials

A Lightning Arrow Deadeye of level 90 from the search's start (`try`, two rounds, rare tier 2),
November 2026, three minutes with two engines. The build without an idea is the search's usual
one: 1,083,652 damage and 47,586 hit pool, of which 42% holds only until the first hit (Kintsugi),
resistances capped only while the flasks are up, mana kept by Mana Leech.

- Natural Hierarchy in the amulet: 1,237,477 damage (+14%), 28,380 hit pool after being hit
  against 27,633, the three elemental resistances capped without flasks, damage with the flasks
  not in use 868k against 697k. Its chain is what the build stands on: 10, 7, 7 and 1% of it
  lost without each line. The goal's number calls it 5% worse, because it counts Kintsugi's hit
  pool before the first hit. Its mana rests on a flask: the search linked Arrow Nova where Mana
  Leech was and took Lavianga's Spirit, so the skill costs nothing while the flask is up and 161
  mana a second against 15 regenerated when it is not. With Mana Leech back in place of Arrow
  Nova (the second session's measurement) it keeps its mana without the flask, and its damage
  with the flasks not in use is 711k against 697k: the honest gain is small.
- Gluttony with Sniper's Mark and Mark On Hit: 1,333,181 damage (+23%, +30% with the flasks not
  in use), the culling strike worth 10% because the mark curses the enemy, but 19,729 hit pool
  after being hit against 27,633.

Neither is a clean win, and both mechanisms work in the builds made around them. What a trial
showed that the goal does not see: a hit pool that holds until the first hit, and a cost a flask
pays.

The second session then tried Natural Hierarchy through the agent's `try_idea` with Mana Leech
kept and Lavianga's Spirit ruled out on both sides (a start with a bow in hand): 1,345,518 damage
without it against 1,134,355 with it (−16%), 35,383 hit pool after being hit against 41,782
(+18%), with the flasks not in use 910k against 883k damage. Its chain is worth 11, 7, 7 and 1% of
the damage of the build made around it, and a rare amulet of the second tier is still worth more:
judged honestly the idea trades damage for defence.

## Known limits

The trial CLI uses the same character-level options on both sides for anoints, weapon pairs,
rare crafting and auxiliary skills. Use `--no-skill-package` to isolate an idea's supplied groups.

- The measured unique survey covers Helmet, Body Armour, Gloves, Boots, Amulet, a ring and Belt. Weapons decide which skills
  can be used at all, and jewels and flasks are not measured yet.
- The survey puts one unique at a time in place of what is there, with the rest of the build as
  it is; an idea that needs the build changed around it is judged without those changes. That is
  what `try_idea` measures. Use `run_portfolio` to compare two to five proposed directions. Each
  finalist continues from its scout under the full search options. Playability and combat fitness
  use the seed's shared conditions. Each export keeps its own specified configuration.
- A trial's two builds are only as good as the search and its goal: the goal counts a hit pool
  that holds until the first hit and a cost a flask pays as if they lasted, and the search uses
  that (Lavianga's Spirit above).
- A third of the uniques for those slots have a line Path of Building cannot model, and the
  unusual ones are often among them.
- A line's worth is measured with the rest of the unique in place, so two lines that only work
  together are each worth all of it.
- The other characters are what the corpus holds: 38 characters of eleven skills.
