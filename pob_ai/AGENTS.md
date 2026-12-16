# pob_ai

AI build generation on top of Path of Building (PoE1). The Path of Building sources are used
unmodified; everything this project adds lives in this directory, plus `.mcp.json` in the repository
root.

## Layers

| Package | Owns | Rules and details |
|---|---|---|
| `engine/` | A Python API over PoB's calculation engine. Each engine owns one build and can distribute read-only comparisons. | `engine/AGENTS.md` |
| `search/` | Searching passives, equipment and support gems for a goal, with the engine as the judge. | `search/AGENTS.md` |
| `validate/` | Judging a finished build: can it be played as calculated, what do its numbers rest on, how does it stand next to real characters. | `validate/AGENTS.md` |
| `diagnose/` | Measuring how a loaded character scales, which mechanics hold it together, and what each slot or passive branch contributes. | `diagnose/AGENTS.md` |
| `improve/` | Upgrading an imported character within slot and refund budgets, preserving its core and reporting the actual changes. | `improve/AGENTS.md` |
| `ladder/` | Real characters as the yardstick: taken from poe.ninja one at a time and kept on disk. | `ladder/AGENTS.md` |
| `discover/` | Finding build ideas: what fits a skill unusually well and is not what the characters using it do, measured on real characters, and why it fits; then a whole build made around an idea, next to the same search without it. | `discover/AGENTS.md` |
| `companion/` | Joint leader and mercenary search from native PartyTab buffs, allocated Luminary passives and the two characters' resources. | `python -m pob_ai.companion --help` |
| `agent/` | Tools for a language model to design builds with, served over MCP. The model decides what kind of build it is and whether the result could be played. | `agent/AGENTS.md` |
| `web/` | Public Web PoB app (FastAPI/Starlette API, React UI, worker-free static DB bundle & snapshot history, KO i18n bundle, session ownership). | `docs/HYBRID_DATA_PIPELINE.md`, `docs/BETA_LAUNCH_RUNBOOK.md` |
| `scripts/` | Hybrid GGPK client mining (`ggpk/lib.mjs`, `ggpk_runtime.py`, `sync_client_data.py`), upstream PoB1/PoB2 sync (`sync_upstream.py`), history backfill & deploy CLIs. | `docs/HYBRID_DATA_PIPELINE.md` |
| `tests/` | The pytest suite, one folder per package, with shared fixtures and helpers. | below |
| `out/` | Builds exported through the agent's tools. Ignored by git. | |
| `corpus/` | The real characters that were downloaded. Ignored by git. | |

Each package uses the public APIs of its dependencies.

`discover.run_portfolio` scouts two to five hypotheses from a common character and fully searches
the best one or two. Whole-build searches can craft eight-passive large cluster jewels and pay for
their paths and notables on the live tree.

`discover.sweep_ascendancies` compares the native ascendancies from their own class starts,
preserving the named equipment, the main skill and its explicitly kept supports. The matrix CLI
and the agent's `run_ascendancy_matrix` export the finalists and their four measured combat conditions.

The high-level build, trial and upgrade searches share equipment options for anoints, both weapon
slots, bench crafts and Eldritch implicits, plus an auxiliary skill package constrained by the
character's sockets and unreserved resources. The engine owns item and skill legality.

```
agent    → improve, diagnose, discover, search, ladder, validate, engine
improve  → diagnose, search, validate, engine
diagnose → validate, engine
discover → search, ladder, validate, engine
ladder   → validate, engine
search   → validate, engine
validate → engine
engine   → worker → PoB src/
```

`load_build` brings an existing character into a named agent session from PoB XML or a share code.
`diagnose_build` reads that character through `diagnose` and reports measurements under its current configuration.
`improve_build` searches its weakest eligible slots and passive branches, retains a strict gain
on the chosen combat basis, and publishes before and after PoB codes together.
Agent and CLI searches use validation's post-hit settings and check permanent choices without
temporary unpinned flasks. The exported build keeps the caller's combat configuration.

## Rules for the whole project

- Do not edit `src/`, `runtime/`, `spec/` or other upstream files. Upstream PoB is merged in for
  every league; whatever this project needs from PoB it reaches through `engine/`.
- Agent-ready architecture invariants (reproducible state unit, same-path preview & atomic commit,
  tree-changing jewel isolation, 6-state item lifecycle, canonical EN keys vs KO UI, fail-loud
  uncertainty propagation, read-only vs mutation boundaries, contract-first tests) are codified in
  `docs/AGENT_READY_ARCHITECTURE.md`.
- Fail loudly. A command, a search or a tool does what was asked or raises; nothing returns a
  default, a partial result or an approximation in place of the real thing.
- What PoB cannot model is reported, never counted as if it had been evaluated.
- PoB's number is not playability. A change to a search, a goal or a tool is checked by reading a
  build it produces (see `search/AGENTS.md`, "After changing a search or a goal").
- Real characters are the yardstick. A rule about what a build has to have is tried on what people
  play before it is believed (`python -m pob_ai.ladder judge`), and a build made here is set next
  to real characters using its skill before it is called good.
- Character imports use the site's single-character Path of Building link. Market snapshots use
  its public economy item overview. Preserve the site's browser-only character search boundary.
- Every behaviour gets a test on the latest tree, and a test that guards a fix has to fail without it.
  Nothing is mocked: the tests drive the real engine, and the MCP server through a real client.
- Lua files use tabs (repo `.editorconfig`); Python is formatted with `ruff format` defaults.
- **Local web preview port**: Always run the local web server on `http://127.0.0.1:8765` (`python -m pob_ai.web --host 127.0.0.1 --port 8765`) — this is the port allowlisted for Google OAuth sign-in and CORS. Do not spawn ad-hoc preview servers on alternate ports like `8766`/`8767`.

## Tests

- `tests/conftest.py`: the fixtures. `engine` is the shared engine holding a fresh empty build,
  `witch` a level 90 Elementalist casting Arc, `veteran` a finished character loaded from XML.
  `tests/agent/conftest.py` adds `toolbox`, the agent's tools with engines of their own.
- `tests/helpers.py`, `tests/complete_build.py`: shared lookups and comparisons; the finished
  character itself, assembled through the bridge with everything a real build has.
- `tests/real_characters.py`, `tests/fixtures/characters/`: eight characters of the Covens league
  (3.30) as downloaded from poe.ninja, build codes only. `described` holds their descriptions.
  They are test subjects for the engine (it has to reproduce the numbers their exports state), for
  the rules and for the comparison.
- `tests/ladder_site.py`: a stand-in for poe.ninja on this machine, a real HTTP server that knows
  those eight (`ladder_site`). No test talks to the internet.
- Every test builds its characters on the latest tree (`engine.info["latestTreeVersion"]`, 3_30 at the
  time of writing). The only data from another version are the five builds PoB ships in
  `spec/TestBuilds/3.13`: they load on tree 3_13 and serve as save/load fixtures written by PoB
  itself. PoB ships no finished build for a later version.

## Commands

Run from the repository root on Windows or Linux. See [Native worker prerequisites](engine/AGENTS.md#native-worker-prerequisites)
for the required Linux libraries. The engine and the search use the Python standard library.
The agent layer and the tools below are in `pob_ai/requirements.txt`.

```
python pob_ai/scripts/run_tests.py fast
python pob_ai/scripts/run_tests.py full
python pob_ai/scripts/run_tests.py unit
python -m pytest pob_ai/tests -n 6 --dist loadscope -q
python -m pytest pob_ai/tests -q
python -m ruff check pob_ai
python -m ruff format --check pob_ai
python -m mypy pob_ai --ignore-missing-imports
python -m pob_ai.search --class Witch --ascendancy Elementalist --skill Arc --level 90
python -m pob_ai.improve pob_ai/out/my-build.txt --scope surgical
python -m pob_ai.ladder compare pob_ai/out/<build>.txt
python -m pob_ai.discover uniques --skill "Lightning Arrow" --unworn
python -m pob_ai.discover try --class Ranger --ascendancy Deadeye --skill "Lightning Arrow" --unique Amulet "Natural Hierarchy"
python -m pob_ai.agent
python pob_ai/scripts/sync_upstream.py check
python pob_ai/scripts/sync_upstream.py check-icons
python pob_ai/scripts/sync_upstream.py sync --capture-history --commit
python pob_ai/scripts/sync_client_data.py check --game poe2 --json
python pob_ai/scripts/sync_client_data.py sync --game poe2 --force-extract --json
python -m pob_ai.scripts.sync_client_icons --game poe2 [--check]
python -m pob_ai.web --host 127.0.0.1 --port 8765
python -m pob_ai.web.build_db_bundle --out pob_ai/out/db [--capture-history] [--fresh-icon-cache --fail-on-missing-icons]
```

### Hybrid Data Pipeline, GGPK Mining, Upstream Sync & Independent Roadmap (Single Source of Truth)
- Long-term architecture, 5-state entity measurability vs per-case `what_if` status contracts, Option A+ → Conditional B/Partial C gates, Golden Corpus & GGG ToS 7(i) boundaries live in [`docs/INDEPENDENT_ROADMAP.md`](docs/INDEPENDENT_ROADMAP.md).
- Full architecture, schemas (`overlayPolicy`, `altQualityStats`, `db_history`), file ownership, and Day-0 playbooks live in [`docs/HYBRID_DATA_PIPELINE.md`](docs/HYBRID_DATA_PIPELINE.md). Read it before touching any mining, DB bundle, i18n, or upstream sync code.
- **Client patch day (GGPK overlay — PoB lagging)**: Do **not** write ad-hoc GGPK/Bundles2/CSD extraction scripts or duplicate loaders (shared cores are `pob_ai/scripts/ggpk/lib.mjs` and `pob_ai/scripts/ggpk_runtime.py`). Run the unified CLI:
  - `python pob_ai/scripts/sync_client_data.py check [--game poe2|poe1|all] [--targets i18n,gems] [--json]` — read-only audit of client archive, KO i18n/flavour/config coverage, PoB vs client gem diff, and `clientOnlyGems`.
  - `python pob_ai/scripts/sync_client_data.py sync [--game poe2|poe1|all] [--targets i18n,gems] [--force-extract] [--json]` — fail-loud sequential pipeline (`sync_client_i18n` → `sync_client_gems`) writing KO bundles, `unique_flavour.json.gz`, and `client_gems_*.json.gz` with `overlayPolicy` auto-retirement metadata.
- **Official PoB 1 / PoB 2 release day (Base layer update)**: Never hand-edit `POE2_REVISION` across files. Run `pob_ai/scripts/sync_upstream.py`:
  - `python pob_ai/scripts/sync_upstream.py check [--json]` — read-only inspection of PoB 1 (`upstream/dev`), PoB 2 (`origin/dev`), PoE 2 `TreeData`, `POE2_REVISION` pin consistency, and client overlay retirement status.
  - `python pob_ai/scripts/sync_upstream.py sync [--capture-history] [--commit] [--deploy]` — fail-loud pipeline: clean-tree check → PoB 1 merge → PoB 2 fast-forward → atomic `POE2_REVISION` pin update → KO i18n refresh → optional DB bundle rebuild & snapshot archive → compatibility pytest gate (including DB & history suites) → optional commit & Osaka deploy.
- **Static DB bundle & Gemling quality**: `build_db_bundle.py` exports PoE 2 Gemling Legionnaire `altQualityStats` alongside `qualityStats`, and automatically retires (`retiredOverlays`) any `client_gems_*.json.gz` once PoB reaches `overlayPolicy.retiresAtPobVersion`. User-facing UI/API text always uses `"DB"` (never `"도감"`).

The suite takes about eight minutes (378 tests, November 2026) and starts several engine workers
(about 2 s each).
`pob_ai.search` runs a whole build search from the command line and prints a share code for PoB's
"Import from code". `pob_ai.ladder` keeps real characters and judges and compares builds
(`ladder/AGENTS.md`). `pob_ai.discover` lists the uniques that fit a skill unusually well among
the kept characters and what their lines are worth, and `try` makes a whole build around an idea
next to the same search without it (`discover/AGENTS.md`). `pob_ai.agent` is the MCP server;
Claude Code starts it itself through `.mcp.json`.
