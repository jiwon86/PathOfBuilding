# pob_ai.validate

Judging finished builds: can this be played as it was calculated, and how does it stand next to real
characters that use the same skill?

## Layout and ownership

| Path | Owns |
|---|---|
| `__init__.py` | Public API. Other packages import from here only. |
| `profile.py` | `describe`: what a build is, read from the engine once. The numbers as the build is set up, and the same numbers with its flasks not in use, without its custom modifiers, on the basis builds are compared on (`nothingAssumed`), and after being hit. Which figure tells a build's damage (`damage`). |
| `rules.py` | `judge`: what the rules find in a description, as `Finding`s that weigh `error`, `caution` or `note`. |
| `compare.py` | `compare`: a description next to those of real characters; `similar` chooses them, `comparison_findings` puts the outcome in words. |

Depends on `pob_ai.engine` only. Where the real characters come from is `pob_ai.ladder`'s business;
this package takes their descriptions as plain data.

`AFTER_BEING_HIT` sets the two recent-hit conditions. `COUNTED_ALIKE` excludes recovery on hit
from the EHP calculation. `HONEST_COMBAT_CONFIG` combines these settings for whole-build search.
`temporary_flask_slots(slots, pinned_slots=())` selects ticked flasks that rely on their checkbox.
Tinctures, explicitly pinned slots and flasks kept up by equipment retain their state. The
equipment rule applies even when the player also ticked the flask.

Version 8 profiles record whether each elemental resistance mitigates incoming hits and damage
over time. The engine reads all source types in both native conversion tables and PoB's
self-ignore flag. The resistance and temporary-flask rules use the relevant state's values.

Each equipped flask's profile also records `minUptime`, `avgUptime` and `flaskSustained` from
the current PoB setup. A manually activated flask can sustain its effect while relying on
periodic charges. The checkbox-off comparison still measures what happens when it is turned off.
For an active flask whose parsed modifiers protect energy shield from chaos, the profile checks
the maximum chaos hit with unreliable protection switched off. `chaos-flask-uptime` is a caution
when a low-life character loses that protection. Its evidence includes both uptime figures,
unreserved life and both maximum hits. Version 7 records the charge and chaos evidence.
Rebuild earlier corpus descriptions from their saved codes with `python -m pob_ai.ladder describe`.

## Rules

- Only `describe` touches the engine, and it leaves the build as it is. Rules and comparison are
  functions of descriptions, so a character described months ago is judged without an engine, and a
  rule can be tried on every kept character in a second.
- A build is described as it is set up: flasks in use, configuration as set. A build can be made
  around a flask being up or a condition holding (the user's example: one that stands on Coruscating
  Elixir). What the numbers owe to flasks and to the configuration is a `note` with the shares and
  the names, never a fault by itself, and "flasks off" is never the baseline.
- The weight of a rule is decided on real characters, not by what seems reasonable.
  `python -m pob_ai.ladder judge` counts what every rule finds in the kept characters. A rule that
  real characters break does not weigh as an error: "resistances below 75%" was meant as one until a
  quarter of the first forty characters broke it.
- An `error` is about the build as it is described: more reserved than there is, a main skill used
  again and again that cannot be paid for, attributes below what gear asks for. An export from a
  ladder site describes a character incompletely (it shows gems, not which auras are switched on),
  so a real character can have one; say so rather than weaken the rule.
- Findings state facts with their numbers. They do not advise.
- A warning of Path of Building is left out only when a rule states the same thing with numbers.
  Leaving out every warning of a kind because a rule covers the kind hid a real one: a requirement
  of omniscience was no attribute the rule knew.
- Switching a limit of the game off in the configuration (`ignoreItemDisablers`,
  `ignoreJewelLimits`, `EVBypass`, which takes away Emperor's Vigilance's drawback) is an
  assumption, not a way of counting. It is reset with the others and is a caution of its own.
- A flask counts where the calculation applies it (`applied`): with its in-use box ticked, or kept
  up by Mageblood whatever the box says. "With the flasks off" means with the boxes unticked: what
  Mageblood keeps up stays, as it does in the game. A resistance capped only while the flasks are
  up is a caution (`resistances-without-flasks`); three of the first forty real characters have
  one, so it is no error.
- Tinctures go into flask slots too, but they are no flasks (`tincture`): with the flasks off they
  stay active, the flask note names them apart, and real characters are set next to a build by
  their flasks alone. None of the first forty real characters carries one; the rule was tried on
  a build made for it.
- Modifiers added by hand in the configuration (custom modifiers) are nothing the character has.
  They are a caution with what they are worth, and the basis of comparison leaves them out: a
  build made here could otherwise pass for stronger than real characters on lines no item gives.
- A build that loses life to what it does to itself (Righteous Fire, say) faster than
  regeneration and leech return it is an error (`degeneration`): it dies. PoB shares that damage
  out between energy shield, mana (Mind over Matter) and life as though no pool ran dry, and
  works each pool's net regeneration out, without leech, only for a build that damages itself.
  A pool given more than it gets back runs dry, and what it cannot take goes on to life. That
  counts against life where nothing else can take it: the pool would hold without the damage,
  and for energy shield, no damage is taken from mana before life. A Chieftain with 100 energy
  shield regenerating 10 a second has all of its 1,746 burning put on the shield, and PoB shows
  life gaining 1,500; life loses 236. A pool running dry otherwise is a caution with its
  numbers. A drain of a pool's own is no damage and goes nowhere: PoB takes The Agnostic's
  sacrifice from the mana's regeneration. The second session found both that and a shield whose
  overflow Mind over Matter and Eldritch Battery give to mana, where adding every dry pool to
  life called a playable build dead. Twelve of the first forty real characters damage
  themselves; four regenerate less than that and all four make it up with leech; the three on
  Righteous Fire keep 1,436 to 2,751 life a second. A generated Righteous Fire build passed every
  other rule while it lost 1,519 a second.
- What the skill costs per second is set against what returns to the pool: its net regeneration
  where PoB works one out, and leech (`upkeep`, a caution). The search's default goal counts the
  same way. On the first forty real characters that changed nothing: ten of 38 have the caution
  either way, none of them among the twelve that damage themselves.
- A skill that cannot be paid for out of what is left is an error when it is the main skill and
  is used again and again: it deals its damage itself, or its minions do not stay (Path of
  Building's `permanentMinion`). A summon whose minions stay, or an aura, is used once and can be
  paid for before the rest is reserved, so that is a caution.
- Numbers are compared like for like. A character from a ladder site carries the site's assumptions
  about the fight; with those it deals five to ten times what it deals with nothing assumed. Both
  comparisons are shown and labelled, and conclusions are drawn from the basis builds are compared
  on (`nothingAssumed`): every option about the fight at its default, which includes the enemy (a
  pinnacle boss), and every build counted the same way.
- Counting the same way means Path of Building's own ways of counting (the options named "...Mode",
  `EHPUnluckyWorstOf`) and nothing gained when hit counted into the hit pool: not on block, not on
  suppression, not from Defiance of Destiny (`DisableEHPGainOnBlock`). poe.ninja sets that for
  every character, a build made here does not, and counted in, the gains make the pool of a
  character behind full block boundless. Every build has the basis, one that assumes nothing
  included.
- A build's damage is read from the figure that covers the most of it as it is set up: Full DPS,
  the main skill's, or that of its minion (`Minion.CombinedDPS`). Every basis reads that same
  figure. Until minions were read, two Herald of Agony characters counted as dealing nothing.
- A description says which version of `describe` made it (`descriptionVersion`), and descriptions
  of different versions are not compared. Raise `DESCRIPTION_VERSION` whenever what a description
  holds or how a basis is counted changes; kept characters are then described again
  (`python -m pob_ai.ladder describe`).
- A build is set next to its peers: the characters within five levels of it, when there are at
  least three. The rest, below the build's level or above it, are summed up apart as outside the
  level band, and when the band is not used the comparison says why (`levelBand`,
  `peers_in_words`). Eleven Lightning Arrow characters were five of level 93 and six of level 100,
  and the six deal three times what the five do. Level is not budget, though; nothing here knows
  what gear cost.
- A character whose damage Path of Building does not show is left out of the damage it is ranked
  by, and the number of characters that have a figure is shown (`of`).
- How often something is used among real characters is a hint at what to try. Whether it is good
  for a build is for Path of Building to calculate.

## What the first forty real characters showed

Covens league (3.30), 38 characters with eleven main skills, November 2026.

- The engine reproduces what the exports state in every number, once a calculation that upstream
  repaired after the exports were made is set aside (two characters; see `engine/AGENTS.md`).
- With no flask in use they keep between 4% and 100% of their effective hit pool and between 61%
  and 100% of their damage. A Soulrend character on Coruscating Elixir keeps a quarter of its pool.
- With nothing assumed in the configuration they keep 10% to 72% of their damage, the fourteen
  archers among them 10% to 21%, and the two Herald of Agony characters below 1%.
- Life is no rule: an archer of level 100 has 2,800, and three characters have 1 (Chaos
  Inoculation).
- Nine of 38 are below 75% in an elemental resistance, one of them at -190% on purpose.
- Four show no damage at all: Raise Spectre exports without a spectre chosen. Two Herald of Agony
  characters deal theirs through the Agony Crawler and keep 1% of it with nothing assumed: it
  stands on the virulence the configuration says they have.
- One has an error: its export reserves more mana than it has.
- Three keep a resistance capped only while their flasks are up: the Soulrend character falls
  from 80% fire and 81% lightning to 59% and 64% with its boxes unticked.
- Seven wear Mageblood. Their exports tick every flask, so nothing there tells ticked from kept
  up; a build with its boxes unticked does (`applied`).
- Every one of them has `DisableEHPGainOnBlock` set and no way of counting changed, so counting
  every build alike changed none of their numbers. A Lightning Arrow Deadeye made here lost 3% of
  its hit pool by it (29,003 to 28,203).

## What comes next

Worked out with a second session reviewing the first version; none of it is built.

- **A fight both sides are judged in.** "Nothing assumed" is the floor, and real characters do
  have charges and shock. What can be assumed for a build has to come with evidence: the enemy is
  the pinnacle boss, nothing is stacked before the fight, and having something is kept apart from
  keeping it up. What the engine already works out counts (minimum charges, states forced by gear
  or reservation); "gain a charge on hit" does not make maximum charges, and ticking
  `usePowerCharges` gives three charges to a build with no way of getting one.
- **Flasks staying up.** Path of Building's item tooltip works an estimate out from duration,
  charges used and charges gained per second (`ItemsTab`, flask section); those inputs can be read
  and the mean kept apart from the worst case. Charges from kills, crits and hits are not in it.
- **Supports that need a configured state**, Trinity first: see `search/AGENTS.md`.
- A separate set of characters for judging, picked by rule beforehand (league, skill, ascendancy,
  level band) and kept in a corpus of its own, so that what the rules were tuned on is not what
  they are tested on.

## Known limits

- Whether a flask really stays up is not worked out. The description lists what the flask says about
  being used ("Used when Charges reach full", "Reused at the end of this Flask's effect") and
  whether Mageblood is worn; charge gain against charges used is not compared.
- The basis of comparison resets every option that is not about the character (bandit, pantheon,
  resistance penalty, socket counts; listed in `profile.py`). A build whose point is a condition set
  there, such as "always on low life", loses it on that basis; the note says how much.
- The first-hit rule only knows "been hit recently". Other bonuses that hold until something
  happens are not looked for.
- A minion skill deals what Path of Building shows for its minion: nothing for spectres that were
  not chosen. Whether minions stay is Path of Building's flag, and it counts Raise Zombie of
  Falling as staying although its zombie dies on impact: a cost that build cannot pay is only a
  caution.
- None of the 38 real characters has custom modifiers or a main skill whose minions do not stay,
  so neither rule was tried on what people play.
- Where energy shield runs dry under Mind over Matter, how much of its share mana takes is not
  worked out, and neither is how much damage a pool that drains of itself still takes: both are
  cautions, with life's own gain beside them. None of the 38 real characters has either.
- A comparison needs kept characters that use the same main skill by name; a transfigured version
  of a skill is another skill.
- Nothing here knows prices or how hard an item is to get.
