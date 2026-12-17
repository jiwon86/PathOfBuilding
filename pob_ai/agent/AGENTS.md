# pob_ai.agent

Path of Building for a language model. The model decides what kind of build this is; the tools let it
look the game up, set the build up, run the searches and read the result. The package holds the tools
and what a model is told about them, and serves them over the Model Context Protocol.

## Layout and ownership

| Path | Owns |
|---|---|
| `__init__.py` | Public API: `create_toolbox`, `Toolbox`, `Tool`, `ToolError`, `INSTRUCTIONS`. |
| `toolbox.py` | A tool (name, description, JSON schema, handler) and the toolbox: argument checks, and failures turned into messages a model can act on. Knows nothing about MCP or any model API. |
| `tools/lookup.py` | Game lookups and the build-independent mechanic overview, topics and evidence from `pob_ai.discover`. |
| `tools/setup.py` | Character setup, importing existing PoB builds, skills, and pins. |
| `tools/searching.py` | Starting and following build searches, and measuring causal combinations on a copy of the loaded build through `synthesize_synergies`. |
| `tools/improve.py` | Translating the upgrade budget and publishing both codes before updating the session. |
| `tools/ideas.py` | The agent's idea input, comparison of both finished builds and paired share code export. |
| `tools/inspection.py` | Build reports, compact diagnosis, stats, comparisons, and exports. |
| `tools/guides.py` | Guide draft edits, validation, publishing, and the author's list. |
| `guide_client.py` | HTTP transport for guide operations and public catalogue reads. |
| `guide_entities.py`, `leveling.py` | Guide links in three languages and verified leveling stages on temporary engines. |
| `tools/validation.py` | Judging a build (`pob_ai.validate`), and real characters to set it next to (`pob_ai.ladder`). |
| `tools/companion.py` | Starting a two-character Luminary job and publishing the resulting PoB codes with their shared report. |
| `tools/common.py` | The context the tools share and schema helpers. |
| `gamedata.py` | The static game data behind the lookups, read from an engine once. |
| `builds.py` | The builds being worked on: one engine each, pins, goal, steering, the running search. |
| `goalspec.py` | Goals as a model states them: the balanced goal, adjusted. |
| `steering.py` | What a model tells the searches to keep and not to use: the lists, how a tool takes them, and the checks against the build. |
| `report.py` | The build report. |
| `instructions.py` | What a model is told before it starts, and the `design_build` prompt. |
| `mcp_server.py`, `__main__.py` | The MCP server over stdio: `python -m pob_ai.agent`. |

Depends on `pob_ai.diagnose`, `pob_ai.discover`, `pob_ai.search`, `pob_ai.validate`, `pob_ai.ladder` and `pob_ai.engine` through what
they export, and on the `mcp` and `jsonschema` packages (`pob_ai/requirements.txt`).
The server uses the low-level `Server.list_tools` and `Server.call_tool` APIs from the 1.x MCP SDK,
so the dependency range is `mcp>=1.27,<2`.

## Rules

- `load_build` takes exactly one PoB share `code` or `xml` string and defaults to build `main`.
  A separate engine loads the character, its changed config, and its overview before publishing
  the session. A failed import preserves the existing build, pins and steering. By default, core
  slots and passives are pinned and delivery supports are kept. `lock_core: false` imports with
  empty pins and steering. A running search must finish before the session can be replaced.
- `diagnose_build` is read-only. Its `limit` caps each list (default 5, maximum 12). The result
  includes validation findings, ranked probes, core locks, and slot and branch audits. Partial
  measurements and refusals are visible alongside the ranked candidates.
- `improve_build` uses diagnosis to budget changes to an imported character. Its default goal
  follows the character's damage metric and elemental damage conversion. A partial goal spec
  inherits these requirements. The session's goal and steering carry over unless replaced.
  Existing session pins still apply with `preserve_core=false`. Import with `lock_core=false`
  to start with only the pins the caller adds later.
  Poll `search_status` for `improvement`, including both code paths, the plan, per-phase fitness,
  and retained changes. A failed export restores the starting character and session settings.
- `improve_build`, `search_build` and `try_idea` default to `honest=true`. Missing combat settings use the post-hit
  basis. Permanent choices face requirements without temporary unpinned flasks. Pinned flasks
  (including a flask proposed by an idea) keep their state. `honest=false` scores the saved setup.
  The result identifies the basis. Goal shortfalls in the final report and the search result
  use the restored build and retain the same numeric precision.
- `search_build` and `improve_build` accept `prices` (a saved league snapshot),
  `max_divines` and `max_item_divines`. Their finished results list `spent_divines` and
  individual `purchases`. Search prices the loadout. Upgrades charge for additions to
  the imported inventory. Granted skills are part of their source item or passive.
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
  is a job started by `search_build`, `improve_build`, `try_idea` or `run_portfolio` and polled through `search_status`.
- `run_portfolio` accepts two to five named hypotheses. Each starts from the same saved character.
  Compare the four measurement conditions and validation findings in the `portfolio` result.
  The winning pins, equipment, configuration and supports become the session's starting point
  for subsequent work. Finalists' import codes publish together under `portfolio-<uuid>/`.
- `run_ascendancy_matrix` keeps only the named core and linked supports. Poll `search_status`
  for all scouts, the JSON summary and each finalist's share code. The winning core pins and
  any variant-specific requirements become the session state when the export succeeds.
  Its optional `combat_config` applies the same native conditions throughout the comparison.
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

### Guides

Set `POB_AGENT_URL` to the site origin (HTTPS, or HTTP on loopback) and
`POB_AGENT_API_KEY` to a personal token with `guides:write` in the server environment.
Never put the token in prompts or tool inputs. Public catalogue reads and external PoB
links do not receive it. Install `pob_ai/web/requirements.txt` for the local web data
readers and external build URL support.

- `resolve_guide_entities` looks up item, gem, socketable and versioned passive links.
  Verify the returned candidates before inserting an ambiguous match.
- `derive_leveling_stage` uses a temporary engine. A no-refund result requires verified
  containment of the previous allocation in the stage and the stage in the final tree.
  Review equipment, gem and requirement warnings separately.
- `list_my_guides`, `upsert_guide_draft` and `patch_guide_sections` use the author's draft.
  Captures persist individually. After a failure inspect the returned guide ID and
  completed steps before resuming. Preserve existing snapshot references and stop on
  revision conflicts.
- `audit_guide_quality` checks the draft without publishing. Use `publish_guide` or
  patch with `republish` only when requested. Visibility `draft` withdraws the published copy.

### Running the server and toolbox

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
- A session keeps at most three named builds, each with an engine of about 0.5 GB.
  Concurrent imports share one additional temporary worker slot while validating a replacement.
- A build lives as long as the server process. `export_build` is how it is kept.
- A search cannot be paused or cancelled, only ended by `discard_build`.
- Supports, uniques and passives can be ruled out; item bases and modifiers of rares cannot.
- `import_character` makes one request to poe.ninja per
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
  Use `unique_base` to distinguish same-title uniques and `variant_groups` for native grouped choices.
  `flask_in_use` is applied atomically with equipping. The result includes applied passive grants and
  jewel radius summaries when present. Both item edits report allocation and slot changes made by PoB.
- Use `variant` and ordered `alt_variants` together in `equip_item`, `compare`, idea trials and
  portfolio entries. For boss flask sustain, query `Flask1MinUptime` and `Flask1AvgUptime`
  for the relevant slot. `list_slots` and `build_report` expose the slot's sustained status.
- The model supplies timeless jewels, medium and small clusters and other enchants. The full search compares
  crafted eight-passive large clusters with actual refunds and inner sockets, alongside
  anoints, weapons as a pair, bench and Eldritch crafts, and auxiliary skills. `skill_package`
  controls the last option. See `search/AGENTS.md`. Flasks and jewels
  are searched; a flask or jewel put in with `equip_item` is pinned like any item, and
  `unequip_item` with `pin` keeps a slot empty for good.
- 엔드게임 모드는 마법사의 피와 상시 플라스크를 묶어 왼쪽 네 칸의 실제 적용을 검증한다. 각 교체 가능한
  마법 유틸리티 플라스크에 효과 25% 접두와 Enkindling Orb의 효과 70% 인챈트를 적용한다.
  기본 모드에서 마법사의 피를 사용할 때는 플라스크를 고정하거나 `parts`에서 제외한다.
- `requirementsMissedWithoutFlasks` shows which requirements depend on an active flask in the
  exported build, including dependencies the caller chose by pinning a flask.
- A goal is checked against the stats the build reports (`Goal.required_stats`); the net
  regeneration the default goal reads is reported only for a build that damages itself and is not
  asked for.
