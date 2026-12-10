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
| `clusters.py` | `search_clusters` screens large jewel enchants and legal notable affixes in one batch, then equips finalists and measures their real paths, refunds and socketed jewel. |
| `rares.py` | Composing a rare, or a magic flask, for a slot from PoB's affix pool; `RareQuality`. |
| `supports.py` | `search_supports`: the support gems of the main skill. |
| `anoints.py` | Compare every eligible oil recipe on the worn amulet in one batch. |
| `skills.py` | Append measured buffs and curses within the existing socket, reservation and sustain budgets. |
| `build.py` | `BuildSeed` and `search_build`: the five searches in rounds. |
| `_basis.py` | Temporarily applying combat settings and flask states and measuring goal fitness across the two states. |
| `warnings.py` | Which of PoB's warnings rule a change out. |
| `__main__.py` | `python -m pob_ai.search`: a build search from the command line. |

## Rules

- Gear, support and whole-build searches reuse a completed comparison only at the same engine
  revision and with the same inputs. A write, including a rejected trial followed by a restore,
  invalidates the comparison. Rare bases share a batch at each affix step and retain their own
  candidate order, fitness and stopping decision. The CLI accepts `--workers 1` through `--workers 12`.

- Use the public APIs of `pob_ai.engine` and `pob_ai.validate`. New PoB measurements belong
  in the engine bridge. Validation owns the post-hit settings and temporary-flask selection.
- PoE2 search reads the game profile and native skill-slot, Lineage and Spirit limits. Ordinary supports can recur across skills. A single skill can use five supports and each support family once. Gear search compares augments in the item's actual open sockets. PoB's editor socket cap also includes exceptional items. A composed rare takes runes one socket at a time while one still gains, and is scored and compared with them, in at most the sockets Artificer's Orbs give its base in the game (`Engine.item_bases` `runeSockets`: two on body armour and two-handed items, one on the others), never the further ones only corruption adds; under a budget only runes it admits.
- PoE2 auxiliary gem candidates must be engravable at the character's level. Item and passive grants come from their native source groups, which can have their own paid support gems.
- The goal supplies the objective and the requirement penalty. Every candidate, including
  crafted bases and affixes, uses the same score as the verification after actually equipping it.
- Every committed change is read back from the real build. If the prediction did not hold or PoB
  warns about something new, the change is undone, and it is recorded (`mispredictions`, `rejected`).
  A change is never kept on the strength of a prediction alone.
- What PoB cannot model is left out by default and reported: passives and uniques with unsupported
  lines. Their calculated value is not theirs.
- A search does not decide what kind of build this is. Class, skill, and supports that change how a
  skill is used (`DELIVERY_TAGS`: triggers, totems, traps, mines, brands) come from the seed.
- A price snapshot and optional total and per-item divine limits constrain the final loadout.
  The search screens candidates before comparison and prices the actual equipped slots and gems.
  Each copy costs its own unit price. Unquoted acquisitions are ineligible. Crafted items use
  base prices; crafting materials and linking are outside the snapshot. The CLI loads the
  snapshot through `pob_ai.ladder.PriceTable`. The search consumes its quote interface.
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
  what a build needs (The Traitor gains charges for every one). Occupied, unpinned flask slots
  also compete with removal. The engine must confirm a strict fitness gain before it is kept.
- The MCP tools and search CLIs enable `honest` by default. `BuildSearchOptions()` retains
  as-configured scoring for Python callers. `--as-configured` or MCP `honest=false` selects it.
- Honest search sets unspecified post-hit and EHP counting options for the search. Explicit
  true and false settings take precedence. Each permanent phase turns off temporary unpinned
  flasks and restores their checkboxes on exit. Tinctures and equipment-maintained flasks retain
  their effects. Pinned slots keep their item and its activation state.
- Flask candidates use the active objective and the smaller of the active requirement multiplier
  and the multiplier measured once with temporary flasks off. This counts deficits caused by a
  flask's own cast speed. The same two states determine initial, end-of-round and final fitness.
  Each candidate supplies its own minimum and average uptime for either multiplier. The other
  requirement inputs on the checkbox-off basis stay fixed throughout the flask phase.
  A part's score is specific to that phase. The saved build recovers
  its configuration before export and before measuring final shortfalls. `shortfalls_without_flasks`
  reports dependencies on all temporary flasks, including those the caller pinned.
- Where something the build wears applies flasks by itself (Mageblood), PoB reads the flasks from
  the slots as they really are, so no flask can be judged by a what-if. The engine refuses, and
  the flask search raises (`SearchError`) instead of judging flasks it cannot.
  An upgrade opts into `skip_unmeasurable_flasks` to preserve such slots throughout its rounds.
- Every prediction recomputes Full DPS when the goal reads that stat. Support changes edit the
  individual gem in its original group, preserving imported stage and minion choices. A jewel
  slot allowlist and `stand_in=False` restrict a budgeted search to the chosen sockets.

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
- `best_life_reservation` lets discovery compare buffs on physical links with the same
  resource and chaos checks as the auxiliary search. A socketed life-reserving item can host
  two reservation gems when their combined reservation is needed to reach low life.
- Auxiliary buff searches try both a single gem and a legal Arrogance link at the highest
  usable support level. A group must fit one physical link. If life reservation yields low
  life, score the resulting build and check chaos protection during gaps in flask coverage.
  A direct chaos hit must meet the configured maximum-hit floor or preserve the previous
  maximum hit, with at least 250 unreserved life. Full mana diversion must leave enough mana
  after skill cost to cover the life newly reserved. Later rounds recheck that protection.
- `search_build` runs supports, gear, flasks, jewels, tree (or the `parts` asked for) in rounds
  until a round gains less than 0.1%. The jewels come before the tree, which takes sockets by
  what they say. A round that took out what the caller ruled out may end below where it began and
  is still followed by another: the other parts have not seen what took its place. The `progress`
  callback gets a line whenever a part finishes (those carry `->`) and signs of life from the item
  and tree searches in between.

## Known limits

- The high-level search tries eight-passive large clusters after spending the ordinary passive
  budget. Set `clusters=False` in the MCP tool to disable it. Low-level `BuildSearchOptions`
  leaves it opt-in. The endgame preset compares 8- and 12-passive designs within the same
  point budget and measures small-passive affixes on the allocated native subgraph.
  It also compares radius and distance jewels by equipping them in unlocked sockets.
  Existing cluster and timeless jewels keep their sockets and allocations.
- The endgame preset adds affix-scaling bases, current unique variants, Foulborn replacements
  and exceptional supports. Aura jewels use the auras PoB actually applies. For large support
  pools, search measures each eligible support paired with a legal complementary selection.
  Mageblood and four distinct magic utility flasks compete as a single permanent equipment change.
- When a kept support applies to the main skill, equipment candidates must preserve its
  native support effect. This also applies to both weapons when compared as a pair.
- The caller supplies other cluster jewels, timeless jewels and jewels like Intuitive Leap, enchants
  other than anoints, conventional influenced modifiers, gem
  levels above 20, bandits, pantheon, configuration, and the four limb slots of the 3.30 league
  (Head, Body, Arm, Leg). They stay as the seed has them.
- Flasks and jewels were added after a searched build stood next to eleven Lightning Arrow
  characters with no flask where each of them had five in use, and no jewel. With them a Lightning
  Arrow Deadeye of level 90 went from 451,884 damage and 29,003 hit pool to 1,083,652 and 47,586,
  with four flasks and four jewels.
- PoB evaluates an active flask at full effect. Its objective can reward increased damage,
  maximum resistance or hit pool. Flask uptime and duration still need a separate judgement.
- Endgame measures the Mageblood package after a boss hit with temporary flasks off. It restores
  the saved enemy and hit conditions after the comparison. Ordinary flask search uses the
  replacement restrictions described in Rules.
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
- Each search is a hill climb. With both hands open the search measures shortlisted two-handers,
  bows and quivers, dual wield and one hand plus shield on the actual build. Next to each main hand
  the off hand gets what PoB accepts there (`slotMeta.allowedItemTypes`): a second two-handed weapon
  with Giant's Blood, a focus next to a staff with Instruments of Power. The shortlist keeps the
  leaders of each weapon form, or of each item type for PoE2's staves, wands, sceptres and foci,
  which are not weapons and have no form. Joint item and gem choices can still have a better
  combination outside those shortlists.
- No passive change the tree search or `refund_to_budget` makes empties an item slot. PoB2 takes an
  off-hand weapon out once no passive lets the build hold it there (Giant's Blood, Instruments of
  Power, Lord of the Wilds) and reports the slot in `displaced`; such a change is undone and its
  passives kept. Giving back an excluded passive that would empty one is a `SearchError`, with the
  build as it was. Path of Exile 1 passives empty no slot: a jewel stays in a socket the tree no
  longer reaches.
- High-level searches enable these equipment options and standalone skills. A bench craft consumes
  one open affix and its mod group. Rare tier 1 uses Exceptional Eldritch currency, tier 2 Grand,
  tier 3 Greater and lower budgets Lesser. Eldritch crafting starts at character level 75.
  Standalone skill groups use spare sockets and preserve existing groups. The socket budget assumes
  the spare sockets can be recoloured. The five `PARTS` names are stable.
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
- Other configured combat conditions still need checking. For example, a build can assume shock
  even though its links prevent it from shocking.
- No prices. `RareQuality.tier` stands in for a budget.
- One engine, no parallelism: a whole build search for a level 90 character takes about two and a
  half minutes (two rounds; gear 60 s, flasks 20 s, jewels 25 s, tree 35 s, supports 10 s). A
  what-if costs 1.5 to 3.5 ms depending on the build, more with an item stood in.
- The command line is run by hand, not by the test suite.

## Class-specific budgets and equipment

An ascendancy matrix can cap bloodline points across candidates. Its auxiliary skill search
also evaluates golems using the proposed build's native golem limit and physical links.
Auxiliary gem levels respect character level and PoB's attribute-requirement exemption.
엔드게임의 `search_bloodline`은 현재 트리가 제공하는 혈통과 주 전직 단독 투자를 같은 전직 예산으로 비교한다.
코어를 보존하는 반입 빌드와 혈통을 지정한 가설은 선택된 혈통을 유지한다.
`secondary_damage`와 `FullDPS` 목표를 함께 쓰면 독립 4~6링크에 주문 토템이나 쇠뇌를 비교한다.
아무 그룹도 합산에 지정되지 않은 시드는 주 그룹만 합산한 값에서 시작한다. 토템 수는 PoB의 실제
한도를 사용하며, 최소 지속 피해는 토템이 수명을 채우는 정지 전투에서 재설치 시간을 차감한 값이다.
주 스킬과 토템의 마나·생명력·에너지 보호막 비용, 신규 경고와 실제 링크를 함께 검사한다.
`balanced_goal`의 선택적 `max_hit_weight`는 물리와 가장 약한 원소 최대 피격량의 기하평균에 적용된다.
`min_phys_max_hit`, `min_ele_max_hit`, `min_chaos_max_hit`은 피격 하한이고 `movement_weight`는 실효 이동 속도의 지수다.
Whole-equipment power searches include the active Wickerman slots. Each part is measured
from PoB's Viscera catalogue. Explicitly restricted gear searches retain their slot list.
PoE1 item-granted skills use the support gems physically socketed in their source equipment.

## After changing a search or a goal

Passing tests are not enough: a search can maximise PoB's number into something nobody could play.
Run `python -m pob_ai.search` for a build you know, import the code into PoB or inspect it through
the engine, and check that it could be played: what the skill costs against what recovers, what the
links do to how the skill is used, what the items ask for. Then set it next to real characters
using the skill (`python -m pob_ai.ladder compare <file>`). Two such results got through the tests
before they were read: Arc linked to Cast when Stunned, and a build spending nine times the mana it
regenerates. A third was found by a model reading a report: a body armour that makes every use of
the skill cost energy shield the build could not recover.
