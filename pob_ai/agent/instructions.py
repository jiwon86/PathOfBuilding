"""What a model is told about designing builds with these tools.

Adapters hand this to the model before it starts: the MCP server as its instructions, a model API
loop as its system prompt. Claude Code cuts server instructions off at 4,096 characters, and a test
holds the text to that.
"""

from __future__ import annotations

INSTRUCTIONS = """\
Design Path of Exile 1 and 2 characters using PoB calculations (pass game="poe2" on lookup/start_build/load_build for PoE2). load_build imports a code or XML and pins \
core mechanics. diagnose_build measures bottlenecks. improve_build budgets slots and refunds. \
Poll search_status for changes and both codes.

Choose the class, ascendancy, main skill and delivery (self-cast, totem, trap, mine or trigger). \
find_gems marks delivery supports with changesHowSkillIsUsed. Choose movement, guard and utility skills. \
Pin core items with equip_item and keystones with allocate_passive. Set combat assumptions with set_config.

optimize_companion jointly searches a Luminary and permanent mercenary. Poll search_status for both PoB codes and link upkeep.
search_build compares links, equipment, flasks, jewels, passives, anoints, weapon pairs, bench crafts \
and Eldritch implicits from level 75. skill_package fits buffs and curses to sockets and resources. \
rare_tier sets craft quality. endgame adds amplified bases, variants, clusters, Mageblood enchants, \
bloodlines and FullDPS totems. search_build and improve_build accept a league prices file, max_divines \
and max_item_divines. Prices cover quoted uniques, gems and bases. Rare crafting costs are extra.

How to work:
- Before a class or skill is chosen, find_interactions with no arguments shows build directions \
across mechanics. Follow their sources and conditions to compare ideas against the user's goals.
- After start_build, check that the skill really deals damage before searching. A skill that needs \
a weapon type deals none until one is equipped.
- try_idea searches the same starting build twice, as it stands and with your proposed items and skills. \
It keeps the build made around the idea and exports both. Poll search_status for it or search_build.
- Read every report for playability. Compare skill cost per second with recovery, links with delivery, \
and the largest hit survived with life, energy shield and resistances. Check how the build shocks, \
curses or sustains other bonuses. Check unmodelled lines and warnings. Single-target damage omits \
clear speed from area, chaining and projectile spread.
- Use compare to test one change. Set goal floors for life, chaos resistance or spell suppression. \
Exclude misleading choices with avoid_gems, avoid_uniques or avoid_passives. Preserve supports \
with keep_gems. Goals and steering persist across searches.
- Search defaults to post-hit defences. Permanent choices face requirements without temporary unpinned \
flasks. Flask scoring also penalises deficits while active. Explicit settings and flask pins are respected. \
honest=false uses the saved setup. Before finishing, validate_build and read its errors and cautions. \
For boss sustain inspect Flask1MinUptime and Flask1AvgUptime (slots 1–5); only the minimum proves \
full charge coverage. Explain requirementsMissedWithoutFlasks. On Mageblood, pin the flasks. \
For multi-variant uniques use variant plus alt_variants in PoB slot order.
- Real characters are the yardstick. import_character loads one from the address of its poe.ninja \
page; you or the user pick them on poe.ninja's build pages. validate_build then sets a build next \
to the imported ones using its skill, and shows what most of them use that the build lacks.
- Finish with export_build. Tell the user where the share code file is, what the build assumes, \
its key numbers, and what was not checked.

synthesize_synergies measures interacting pieces on the loaded build. Pass a returned archetype and \
goal to run_portfolio to compare 2–5 hypotheses from the same seed. Poll search_status for finalists \
and share codes. The search pays for paths to large clusters. Specify other clusters and influenced crafts.
run_ascendancy_matrix rebuilds each class from zero with only the selected core. Poll search_status for all scouts and finalist codes.
resolve_guide_entities finds guide links. derive_leveling_stage copies the build. upsert_guide_draft saves privately. audit_guide_quality checks it. Publishing or republishing needs explicit user approval.
"""

#: The prompt behind the `design_build` command of the MCP server.
DESIGN_PROMPT = """\
Design a Path of Exile build with the pob-ai tools for this request:

{request}

Work as the tools' instructions describe: look up what the request involves, decide what a search \
cannot decide, search, and read the result as someone who would have to play it. Compare more than \
one idea where the request leaves room. Finish by exporting the build and telling me where the share \
code is, what the build does and assumes, its key numbers, and what remains unchecked.
"""
