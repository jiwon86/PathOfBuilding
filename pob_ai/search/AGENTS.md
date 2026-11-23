# pob_ai.search

Searching for good builds with the Path of Building engine as the judge. A search takes an `Engine`
holding a build and a `Goal`, changes the build in the engine, and returns what it did.

## Layout and ownership

| Path | Owns |
|---|---|
| `__init__.py` | Public API. Other packages import from here only. |
| `goal.py` | `Goal` and `Requirement`: what is maximised, what has to be met, the fitness a search climbs. `balanced_goal`. |
| `tree.py` | `search_tree`: passive and ascendancy points, and the jewel sockets worth taking. |
| `gear.py` | `search_gear`: one item per slot (equipment, flasks, jewel sockets), uniques against composed items. How an item counts depends on the kind of slot. |
| `jewels.py` | `search_jewels`: the jewels of the sockets that count, and the jewel an empty socket is judged by in the tree search. |
| `rares.py` | Composing a rare, or a magic flask, for a slot from PoB's affix pool; `RareQuality`. |
| `supports.py` | `search_supports`: the support gems of the main skill. |
| `build.py` | `BuildSeed` and `search_build`: the five searches in rounds. |
| `warnings.py` | Which of PoB's warnings rule a change out. |
| `__main__.py` | `python -m pob_ai.search`: a build search from the command line. |

## Rules

- Use only what `pob_ai.engine` exports. When the engine cannot answer something, add a bridge command
  there; do not work around it here.
- The engine is the only judge and `Goal.fitness` the only measure. No lists of good passives, items
  or gems, and no rule of thumb about what a build "should" have: that belongs in the goal.
- Every committed change is read back from the real build. If the prediction did not hold or PoB
  warns about something new, the change is undone, and it is recorded (`mispredictions`, `rejected`).
  A change is never kept on the strength of a prediction alone.
- What PoB cannot model is left out by default and reported: passives and uniques with unsupported
  lines. Their calculated value is not theirs.
- A search does not decide what kind of build this is. Class, skill, and supports that change how a
  skill is used (`DELIVERY_TAGS`: triggers, totems, traps, mines, brands) come from the seed.
- A search does not decide what the character can afford. How good rares are (`RareQuality`) and
  whether rare gems are allowed are options.
- What a number does not show about a support, a unique or a passive is the caller's to judge. What
  the caller rules out (`SupportSearchOptions.excluded`, `GearSearchOptions.excluded_uniques`,
  `TreeSearchOptions.excluded`) is not used, and it is taken out where the build already has it:
  ruling something out is usually a correction of what an earlier search chose. The results list
  what was taken out for that reason (`ruled_out`). What the caller keeps (`kept`, `locked`) is
  left alone, and keeping and ruling out the same thing is refused. If excluding a passive would
  remove a locked passive or disconnect a locked socket that holds a jewel, the tree search raises
  `SearchError` before it changes the tree.
- Searches are repeatable: ties are broken by id or name, never by iteration order.
- A search that cannot run says why (`SearchError`); it does not return the build unchanged. The
  item search puts the build back as it found it before raising: it may have taken off a ruled-out
  unique and filled slots already (found by the second session, with Mageblood).
- An item is judged where and how it counts. A flask is judged and put in as in use; a jewel only
  goes into a socket the build allocates or an item it wears has; an empty socket is the tree
  search's to take, as its path plus a jewel. Ties never fill a slot: an empty flask slot can be
  what a build needs (The Traitor gains charges for every one).
- A flask in use counts as up all the time, as Path of Building counts it and as the ladder
  exports have it. No uptime is assumed or discounted. `BuildSearchResult.shortfalls_without_flasks`
  reports the shortfalls that increase with the flask in-use boxes unticked. Tinctures also occupy
  flask slots and keep their activation state in that calculation.
- Where something the build wears applies flasks by itself (Mageblood), PoB reads the flasks from
  the slots as they really are, so no flask can be judged by a what-if. The engine refuses, and
  the flask search raises (`SearchError`) instead of judging flasks it cannot.

## How the searches work

- `search_tree` hands back passives that do nothing for the goal, then repeatedly takes the addition
  with the best fitness gain per point, the path to it included (`calc.what_if`). Notables, keystones
  and option passives are judged within `horizon` points, further out when nothing nearer helps;
  small passives and masteries where they touch the tree. Then it gives up its weakest small branch
  (`branch_limit` passives at most) and spends those points on something else, keeping the result
  when it is better. The limit matters: per point, the weakest branch is often the one the whole
  tree hangs on, and without the limit every attempt grew the tree all over.
- `search_gear` goes round the slots. For each it compares every usable unique with items composed
  on the best bases, affix by affix (rares; magic flasks, one prefix and one suffix), and equips the
  winner if the build improves. If equipping a candidate empties a slot outside the search,
  it restores the saved XML, records the candidate and affected slots in `rejected`, and tries
  the next improving candidate. Jewels that rewrite the tree (timeless, Intuitive Leap and the
  like) and cluster jewels are not considered: a what-if cannot judge them.
- `search_jewels` composes rare jewels once, on every base, for the nearest empty socket with the
  path to it, and tries them and the uniques in every socket that counts. Composing anew for each
  socket gave the same jewels at seven times the cost. The best of them is the jewel the tree
  search judges empty sockets by (`socket_jewel`): a socket is then worth its path plus that
  jewel, per point like any other addition, and taking it puts the jewel in. The jewel search of
  the next round looks at that socket again with everything it has.
- The tree search takes a socket and its jewel as one step and undoes them as one. It takes out
  only the jewels it put in, from sockets it gave up; a jewel the build had stays where it is.
- `search_supports` takes out supports that hurt, fills free links, then tries every support against
  every other for its place.
- `search_build` runs supports, gear, flasks, jewels, tree (or the `parts` asked for) in rounds
  until a round gains less than 0.1%. The jewels come before the tree, which takes sockets by
  what they say. A round that took out what the caller ruled out may end below where it began and
  is still followed by another: the other parts have not seen what took its place. The `progress`
  callback gets a line whenever a part finishes (those carry `->`) and signs of life from the item
  and tree searches in between.

## Known limits

- Not searched: cluster jewels, timeless jewels and jewels like Intuitive Leap, auras and curses,
  anoints, enchants (flask enchants included), bench crafts, influenced and eldritch modifiers, gem
  levels above 20, bandits, pantheon, configuration, and the four limb slots of the 3.30 league
  (Head, Body, Arm, Leg). They stay as the seed has them.
- Flasks and jewels were added after a searched build stood next to eleven Lightning Arrow
  characters with no flask where each of them had five in use, and no jewel. With them a Lightning
  Arrow Deadeye of level 90 went from 451,884 damage and 29,003 hit pool to 1,083,652 and 47,586,
  with four flasks and four jewels.
- Flask uptime is not modelled, so a flask search prefers more effect over more duration (the
  "Dabbler's" prefix) and counts every flask as up. A build can then cap resistances through
  resistance flasks: a quick test build had all three capped only that way. It is reported, not
  prevented; a goal that asks for the requirements without flasks would have to be judged so by
  every part alike, which doubles every evaluation.
- A build on Mageblood cannot have its flasks searched (see Rules).
- A tincture goes into a flask slot too, but the flask search leaves tinctures out: the mana they
  burn is in the numbers only as far as the configuration says it has burned, and their cooldown
  not at all. A Cyclone build took one before that (Sap of the Seasons), and with five stacks of
  mana burn it was 30 mana a second short.
- Sockets holding a jewel that rewrites the tree (cluster, timeless, Blightcore and the like) are
  left as they are and named in `JewelSearchResult.left_alone`; ruled out by name, such a jewel
  is taken out and its socket searched empty. Sockets the caller pins are the caller's: the tree
  search never gives up one that holds a jewel, and puts no jewel into one kept empty
  (`TreeSearchOptions.locked_sockets`).
- An abyssal socket is filled when an item the build wears has it. The gear search does not value
  new empty sockets. A replacement that lacks the socket clears its jewel, and PoB lists the slot
  in `displaced`. The gear search rejects that replacement when the occupied socket is outside
  the search, as when a Leather Belt would replace a Stygian Vise with a jewel in an unsearched
  socket.
- A unique jewel that works on the passives in its radius is judged in the socket it is tried in;
  the stand-in for an empty socket is a rare, so the tree search does not take a socket for the
  sake of such a jewel.
- A support that PoB only credits once the configuration says how it is used is never chosen. Every
  one of those eleven links Trinity, which does nothing in PoB until its resonance is configured.
  On the searched Lightning Arrow build, Trinity in place of the sixth link gives 342k damage at
  resonance 0, 452k at 25 and 511k at 50, against 452k as built: it only wins near full resonance,
  and whether a build keeps that up is not something a configured number proves. The evidence
  would be the hit ranges per element (each element has to be the highest now and then), which PoB
  only works out in its Calcs tab pass (`CalcOffence`, `env.mode == "CALCS"`); neither
  `evaluate` nor `what_if` has them.
- Each search is a hill climb and ends in a local optimum. Slots are judged one at a time, so a
  two-handed weapon is not compared with a one-handed weapon and shield as a pair. Where it ends
  depends on the order things were settled in: a Lightning Arrow build kept the bow it had taken
  early, and with that bow ruled out the same search found one with twice the damage.
- An excluded passive also keeps out the passives whose shortest way leads through it, until the
  tree has grown another way to them: paths are PoB's shortest paths.
- The tree search values an empty jewel socket only by the stand-in jewel, and judges a cluster of
  notables one notable at a time.
- The default goal asks that regeneration and leech cover what the main skill costs per second, in
  mana, life and energy shield, after what the build does to itself: PoB's net regeneration of the
  pool, when it works one out (a build that damages itself). Without it a Righteous Fire build came
  out burning 1,519 life a second more than it regenerated; with it the same search found one that
  keeps 185 a second (the second session's goal work). Other things a played character needs
  (movement, flask uptime, ailment immunity) are not in it, and neither is whether the kind of
  damage it found suits the skill: asked for `CombinedDPS`, it once made Lightning Arrow a poison
  skill.
- PoB's configuration is taken as given. A build that assumes a shocked enemy while its links prevent
  shocking is not caught. Neither is a bonus that holds only until the first hit: PoB counts "if
  you have not been hit recently" unless the configuration says the character has been, and for
  one build that was almost a third of its effective hit pool.
- No prices. `RareQuality.tier` stands in for a budget.
- One engine, no parallelism: a whole build search for a level 90 character takes about two and a
  half minutes (two rounds; gear 60 s, flasks 20 s, jewels 25 s, tree 35 s, supports 10 s). A
  what-if costs 1.5 to 3.5 ms depending on the build, more with an item stood in.
- The command line is run by hand, not by the test suite.

## After changing a search or a goal

Passing tests are not enough: a search can maximise PoB's number into something nobody could play.
Run `python -m pob_ai.search` for a build you know, import the code into PoB or inspect it through
the engine, and check that it could be played: what the skill costs against what recovers, what the
links do to how the skill is used, what the items ask for. Then set it next to real characters
using the skill (`python -m pob_ai.ladder compare <file>`). Two such results got through the tests
before they were read: Arc linked to Cast when Stunned, and a build spending nine times the mana it
regenerates. A third was found by a model reading a report: a body armour that makes every use of
the skill cost energy shield the build could not recover.
