# pob_ai.improve

With a league price snapshot, the original items and gems are owned inventory. Additional
copies and replacements count against the divine limits. A rejected upgrade reports zero spend.

An upgrade starts with the build already loaded into the caller's engine. Use the public
APIs of `diagnose`, `search`, `validate` and `engine`. The agent owns session pins and steering.

| Scope | Equipment and jewel slots | Flask slots | Original passive points | Rounds |
|---|---:|---:|---:|---:|
| surgical | 2 | 2 | 12 | 1 |
| moderate | 5 | 5 | 35 | 2 |
| full | unlimited | unlimited | unlimited | 2 |

`UpgradeBudget.for_scope` accepts explicit limits, including zero and `None` for unlimited.
Moderate and full upgrades may use an eligible outer socket for a crafted large cluster.
The outer socket counts toward the shared equipment and jewel budget. Existing passive refunds
still come from the upgrade plan. Surgical upgrades skip cluster proposals.
The defaults protect detected core slots, keystones, tree-shaping jewels, delivery supports and
the existing sources of enabled granted skills, including effects triggered on kill. Allocated
passives with unmodelled lines are also protected. Their unmeasured contribution is unknown.
Caller pins apply in every scope. PoB must be able to measure a replacement. Equipment that
automatically applies flasks keeps its actual flasks by default. In endgame mode, a Mageblood
package may change the flask slots admitted by the budget and pins. Active tinctures stay in their imported
slots. An enabled exceptional support in the main link admits exceptional candidates.

An endgame upgrade with core preservation keeps a character's existing 100% avoidance of all
seven elemental ailments when that coverage also holds with temporary flasks off. The replacement
may supply it through different items. Check the final equipped character on both combat bases.

The default upgrade goal reads PoB's incoming hit conversions under the configured, post-hit
and temporary-flasks-off conditions. When a resistance cannot mitigate incoming hits, the goal
uses the character's maximum hit for that element. Accepted upgrades preserve its measured
maximum hit on each reported combat basis and an existing negative resistance applied to enemies.

`plan.py` applies the diagnosis's slot ordering once for the whole search. Excluded items
that must come off take a place in the budget. Each original passive outside the measured
refundable branches is locked. Overlapping branches share their nodes and free points may
still be invested. Equipment and jewel replacements share one budget. A finite budget admits
only the selected sockets across all rounds. The default link count uses the worn item's largest
link and subtracts sockets occupied by other groups. An unspecified slot allows six links.

`optimizer.py` chooses the offence stat with `validate.damage_stat` and refuses an inactive or
zero-damage main skill. It measures both characters on validation's four combat bases and compares
actual equipped item text, support links, granted skills and passive selections. Every retained change must fit
the plan. Honest combat scoring is the default. A tie or a loss restores the starting XML, while
the rounds still describe what was tried. Exceptions during the search also restore the build.

`export_upgrade` publishes `before.txt` and `after.txt` together in a fresh directory. The CLI
uses the selected gear budget for weapon pairs and amulet anoints. Added auxiliary groups appear
under `changes.auxiliary_skills.added` with their slot and level. `--no-skill-package` retains
the original auxiliary skills. The CLI
accepts XML or a share code, for example `python -m pob_ai.improve build.txt --scope surgical`.
The CLI detects the game from the exported build. PoE2 improvements share one consumable-slot
budget across flasks and charms and keep supports on the selected skill's own group.
`recommend_variants` restores the same XML before each survival, balanced and damage search
and restores the caller's build when it finishes or fails. Each result carries the actual
retained code, configured-stat deltas, gem groups, augments, passive IDs, validation and cost.
The optional progress callback receives the variant ID and message.
Test with `python -m pytest pob_ai/tests/improve pob_ai/tests/search pob_ai/tests/agent -q`.
