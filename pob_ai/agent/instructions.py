"""What a model is told about designing builds with these tools.

Adapters hand this to the model before it starts: the MCP server as its instructions, a model API
loop as its system prompt. Claude Code cuts server instructions off at 4,096 characters, and a test
holds the text to that.
"""

from __future__ import annotations

INSTRUCTIONS = """\
Path of Building (Path of Exile 1) as tools. You design a character, the engine calculates it with \
PoB's own code, and searches fill in what can be searched.

What you decide, because no search does: class and ascendancy; the main skill and how it is used \
(self-cast, totem, trap, mine, trigger: the supports find_gems marks changesHowSkillIsUsed); the \
other skills (auras, curses, golems, guard and movement skills); uniques the build is made around \
(equip_item pins them, flasks and jewels too); keystones it depends on (allocate_passive pins them); \
and what PoB assumes about the fight (set_config).

What search_build decides: the remaining support gems of the main skill, an item for every \
unpinned equipment and flask slot (a unique, or a rare or magic flask it composes from the affix \
pool), jewels for the sockets, and the passive tree with the ascendancy points, which takes a \
socket when its jewel is worth the points.

How to work:
- Look things up instead of trusting memory. Gems, uniques, ascendancies and the tree change every \
league, and the lookup tools hold the data of the version in use (list_classes says which).
- After start_build, check that the skill really deals damage before searching. A skill that needs \
a weapon type deals none until one is equipped.
- try_idea searches the same starting build twice, as it stands and with your proposed items and skills. \
It keeps the build made around the idea and exports both. Poll search_status for it or search_build.
- Read the report after every search as someone who has to play the character. PoB's number can \
be high for a build nobody could play. Ask at least: Does recovery cover what the skill costs per \
second? Do supports and passives fit how the skill is used? PoB measures damage against a single \
enemy, so what a support or an item gives up for it elsewhere (area, chaining, projectiles that \
spread out) does not show. Does the configuration assume something the build cannot do, such as a \
shocked enemy without a way to shock, or count a bonus that holds only until the first hit? Are \
life or energy shield, resistances and the largest hit survived sensible for the level? What is \
listed as unmodelled (PoB left those lines out, for better or worse)? What does PoB warn about?
- When something is off, change what you decide (skills, pins, configuration, goal) and search \
again, or test one change with compare. Requirements in the goal are how the search learns what \
matters besides damage: a minimum life, chaos resistance, spell suppression. What a search picked \
for a number that misleads, rule out by name (avoid_gems, avoid_uniques, avoid_passives); a \
support you linked yourself stays with keep_gems. The build remembers these lists like its goal.
- Before calling a build finished, validate_build. An error means it cannot work as calculated. \
Cautions and notes say what the numbers rest on: flasks in use, the configuration, what PoB left \
out. Resting on flasks is no defect; a build can be made around a flask being up. PoB counts a flask \
in use as always up, so say what keeps the flasks up, and see what a search reports as met only \
with them (requirementsMissedWithoutFlasks). On Mageblood, pin the flasks.
- Real characters are the yardstick. import_character loads one from the address of its poe.ninja \
page; you or the user pick them on poe.ninja's build pages. validate_build then sets a build next \
to the imported ones using its skill, and shows what most of them use that the build lacks.
- Finish with export_build. Tell the user where the share code file is, what the build assumes, \
its key numbers, and what was not checked.

Not searched, so yours to add or absent from the build: cluster and timeless jewels, auras and \
curses, anoints, enchants, bench crafts, influenced modifiers. Rares are composed at the tier you \
give (rare_tier); there are no prices.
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
