# pob_ai.agent

Path of Building for a language model. The model decides what kind of build this is; the tools let it
look the game up, set the build up, run the searches and read the result. The package holds the tools
and what a model is told about them, and serves them over the Model Context Protocol.

## Layout and ownership

| Path | Owns |
|---|---|
| `__init__.py` | Public API: `create_toolbox`, `Toolbox`, `Tool`, `ToolError`, `INSTRUCTIONS`. |
| `toolbox.py` | A tool (name, description, JSON schema, handler) and the toolbox: argument checks, and failures turned into messages a model can act on. Knows nothing about MCP or any model API. |
| `tools/lookup.py` | Looking the game up: classes, ascendancies, gems, uniques, passives, configuration options. |
| `tools/setup.py` | What the model decides: the character, its skills, pinned items and passives. |
| `tools/searching.py` | Starting a build search in the background and following it. |
| `tools/ideas.py` | The agent's idea input, comparison of both finished builds and paired share code export. |
| `tools/inspection.py` | The build report, stats, comparing a change without making it, exporting. |
| `tools/validation.py` | Judging a build (`pob_ai.validate`), and real characters to set it next to (`pob_ai.ladder`). |
| `tools/common.py` | The context the tools share and schema helpers. |
| `gamedata.py` | The static game data behind the lookups, read from an engine once. |
| `builds.py` | The builds being worked on: one engine each, pins, goal, steering, the running search. |
| `goalspec.py` | Goals as a model states them: the balanced goal, adjusted. |
| `steering.py` | What a model tells the searches to keep and not to use: the lists, how a tool takes them, and the checks against the build. |
| `report.py` | The build report. |
| `instructions.py` | What a model is told before it starts, and the `design_build` prompt. |
| `mcp_server.py`, `__main__.py` | The MCP server over stdio: `python -m pob_ai.agent`. |

Depends on `pob_ai.discover`, `pob_ai.search`, `pob_ai.validate`, `pob_ai.ladder` and `pob_ai.engine` through what
they export, and on the `mcp` and `jsonschema` packages (`pob_ai/requirements.txt`).
The server uses the low-level `Server.list_tools` and `Server.call_tool` APIs from the 1.x MCP SDK,
so the dependency range is `mcp>=1.27,<2`.

## Rules

- The division of labour is the design. A search maximises a number; the model decides what a number
  cannot: what kind of build this is and whether the result could be played. Do not move such
  decisions into the tools as defaults or rules of thumb, and do not make the model do by hand what
  a search does.
- The model's judgement reaches a search as pins (`equip_item`, `allocate_passive`), configuration,
  the goal, and the keep and avoid lists of `search_build`. All of them belong to the build and
  stay until the model changes them; a search says back which are in force.
- A correction has to work on the build as it stands. A model reads a result and says "not this":
  the next search has to take that out of the build, not merely leave it out of what it considers.
  Test steering on a build that has been searched already, without starting it anew.
- A tool does what it was asked or raises `ToolError` with a message that says what to change.
  Refusals from the engine and the searches are passed on in their own words. A defect is not
  dressed up as the caller's mistake: anything else propagates.
- Tools return facts, not verdicts. The report shows what the skill costs and what recovers; it does
  not say "mana is fine".
- What Path of Building cannot model is named wherever it shows up (`unmodelled`), with the lines.
- No tool call may take minutes: a client moves calls over two minutes to the background. Long work
  is a job started by `search_build` or `try_idea` and polled through `search_status`.
- An idea trial searches the same starting XML twice on the session engine. The second run equips
  the proposed items, adds the proposed skill groups and keeps its build in the session. Its
  item slots stay pinned. A failure restores the starting XML and the previous pins, goal and
  steering. Each successful trial publishes both PoB share codes together in its own export folder.
- Answers have to be read whole. Keep them compact, cap lists (`limit`, a few examples and a count),
  and stay far below 25,000 tokens, where Claude Code cuts tool results off.
- Tool descriptions and `INSTRUCTIONS` say what a tool is for and what the model cannot know (PoB's
  pitfalls, what is searched and what is not). They do not prescribe steps. Claude Code cuts both
  off at 4,096 characters; a test holds them to that.
- The toolbox stays independent of how a model is reached. An adapter lists tools, passes calls on
  and hands over the instructions; it adds no behaviour.
- The MCP adapter encodes tool results as strict JSON (`allow_nan=False`). It uses the report's
  strings `"inf"`, `"-inf"` and `"nan"` for non-finite numbers and preserves the precision of
  finite values at serialization.

## Using it

`.mcp.json` in the repository root registers the server for Claude Code as `pob-ai`. A new session
asks once whether to use it. The tools then appear as `mcp__pob-ai__<name>`, and
`/mcp__pob-ai__design_build <request>` starts a design.

From Python, without MCP:

```python
from pob_ai.agent import create_toolbox

with create_toolbox() as toolbox:
    toolbox.call("start_build", {"class_name": "Witch", "ascendancy": "Elementalist",
                                 "level": 90, "main_skill": {"gems": ["Arc"]}})
```

Exported builds go to `pob_ai/out/` (ignored by git), or to the folder `POB_AI_OUT` names. Real
characters brought in with `import_character` are kept in `pob_ai/corpus/` (ignored by git), or in
the folder `POB_AI_CORPUS` names, together with the ones `python -m pob_ai.ladder add` kept.

## After changing a tool, the instructions or a search

Use the tools the way a model does, from a session that has the server connected, on a character you
know: several searches in a row on one build, each answering what the report of the one before
showed. The tests pass on things that only this shows. A first build came out as a poison Lightning
Arrow; an armour made the skill cost energy shield that nothing recovered; a search could not be told
"not this support"; and when it could, the support stayed linked, because it was only kept out of
the candidates.

## Known limits

- No program here calls a model. The model is whoever connects: Claude Code or another MCP client.
  A loop over a model API would be a second adapter next to `mcp_server.py`; this machine has no API
  credentials, so none was written.
- At most three builds at a time, each with an engine of about 0.5 GB.
- A build lives as long as the server process. `export_build` is how it is kept.
- A search cannot be paused or cancelled, only ended by `discard_build`.
- Supports, uniques and passives can be ruled out; item bases and modifiers of rares cannot.
- `import_character` is the only tool that uses the network: one request to poe.ninja per
  character. Which characters exist it cannot ask; the model needs a browser or the user for that.
- `validate_build` compares with characters whose main skill has the same name, as many as were
  imported. A model that imports three characters from the top of a ladder compares with those.
  The answer says which ones (`peers`): those within five levels of the build when there are three,
  otherwise all of them; the rest are shown apart (`outsideLevelBand`).
- Kept characters that another version of the description made are refused by `validate_build`
  and `reference_characters` until the user describes them again
  (`python -m pob_ai.ladder --corpus <folder> describe`; the message names the folder). No tool
  does it: that is half a minute of engine work per forty characters.
- Custom modifiers (`custom_mods` of `start_build` and `set_config`) are counted as the build is
  set up, are a caution in `validate_build`, and are left out when it compares with real
  characters.
- `equip_item` takes a unique or item text. An idea trial can also specify a rare by its base and affixes.
- What the searches leave out is the model's to add by hand or absent from the build: cluster and
  timeless jewels, auras and curses, anoints, enchants. See `search/AGENTS.md`. Flasks and jewels
  are searched; a flask or jewel put in with `equip_item` is pinned like any item, and
  `unequip_item` with `pin` keeps a slot empty for good.
- On Mageblood the flasks cannot be searched; `search_build` fails with that message until the
  flasks are pinned or `parts` leaves them out.
- A search reports the requirements met only while the flasks are up
  (`requirementsMissedWithoutFlasks`); nothing keeps a search from meeting them that way.
- A goal is checked against the stats the build reports (`Goal.required_stats`); the net
  regeneration the default goal reads is reported only for a build that damages itself and is not
  asked for.
