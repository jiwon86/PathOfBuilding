# pob_ai.ladder

Real characters as the yardstick for the builds this project makes: taken from poe.ninja one at a
time, kept on disk with a description of what they are.

## Layout and ownership

| Path | Owns |
|---|---|
| `__init__.py` | Public API. Other packages import from here only. |
| `poeninja.py` | What is asked of poe.ninja: the address of a character page, and the build code behind the link that page offers to Path of Building. |
| `economy.py` | `PriceTable` fetches and saves a league snapshot and looks up unique, gem and plain base prices in divines. |
| `corpus.py` | `Corpus`: characters kept in a folder, one build code each and an index with their descriptions. |
| `collect.py` | Bringing a character in: download, read with the engine, describe (`pob_ai.validate`), keep; handing kept characters out only if the current description made them. |
| `__main__.py` | `python -m pob_ai.ladder`: add, list, describe again, judge, compare. |

Use the global option `--game poe2` for the PoE2 corpus and economy. PoE2 character imports take a user-exported build code and its source page with `import <page-url> <code-file>`. The default PoE2 corpus is the `poe2` subdirectory of the corpus root. Legacy indices and price snapshots belong to PoE1.

PoE2 prices join exchange lines to item names for runes, soul cores, idols and Lineage gems. Unique item categories come from the stash overview. Missing listings remain unquoted, including cut active skill gems and rare bases. The allowed endpoints and currency units are documented in the [poe.ninja API reference](https://poe.ninja/docs/api).

Depends on `pob_ai.validate` and `pob_ai.engine`. Kept characters go to `pob_ai/corpus/` (ignored by
git), or to the folder `POB_AI_CORPUS` names.

## Rules

- Market snapshots use the public `/poe1/api/economy/stash/current/item/overview` endpoint.
  Run `python -m pob_ai.ladder prices Covens --out prices.json`. Load it once with
  `PriceTable.load("prices.json")`. For example, `unique("Mageblood", "4 Flasks")`,
  `gem("Awakened Empower", 5, 0, 3)` and `base("Simplex Amulet")` return decimal quotes.
  Names beginning with Foulborn have their own quotes. Unpriced rows remain in the saved
  snapshot and do not qualify a purchase. Lower-level uncorrupted gems can gain experience
  up to their natural maximum at the same quality.
- Character imports fetch the build code by the route its own page links for Path of Building
  (`pob://poeninja/overview/code?...`, which Path of Building turns
  into `poe.ninja/poe1/pob/raw/overview/code?...`; `src/Modules/BuildSiteTools.lua`). The site's
  build search and its character data sit behind `/api/protected/` and answer browsers only. That
  is bot protection: do not work around it with browser headers, cookies, or scripts run in a page.
- Which characters to take is chosen by a person, or by a model with a browser, on poe.ninja's
  pages. A list page takes its filters in the address
  (`poe.ninja/poe1/builds/<league>?class=Deadeye&skills=Lightning+Arrow&max-level=93`, `items=`,
  `keystones=`) and links twenty characters.
- A handful of characters at a time, two seconds apart (`REQUEST_INTERVAL`), each kept so it is
  never asked for twice. The client says what it is in its User-Agent; it does not pass for a
  browser or for Path of Building.
- A build code holds no account or character name. The index of a corpus does, in the page address
  it keeps as the source; keep those out of anything that is committed (the test fixtures are codes
  only).
- What is kept is what was downloaded. Descriptions are made by `pob_ai.validate.describe` and made
  again with `python -m pob_ai.ladder describe` when Path of Building or the description changes.
  Kept characters are handed out through `described_characters`, which refuses a corpus that
  another version of the description made (`validate.DESCRIPTION_VERSION`): judging or comparing
  such characters would mix two kinds of numbers. `list` and `describe` read them as they are.

## Commands

```
python -m pob_ai.ladder add <page address>... [--from FILE]
python -m pob_ai.ladder list
python -m pob_ai.ladder describe
python -m pob_ai.ladder judge [--show]
python -m pob_ai.ladder compare <share code or XML file>
```

`judge` is how the weight of a rule is settled (see `validate/AGENTS.md`). `compare` judges a build
file and sets it next to the kept characters using its main skill. `add` is the only command that
uses the network, and the test suite does not run it: the tests fetch from a stand-in on this
machine (`tests/ladder_site.py`).

## Known limits

- Experience ladders only (`type=exp`); the character has to be in the current snapshot of its
  league.
- A corpus is as good as the choice of characters in it. The top of a ladder is level 100 with the
  best gear there is; take characters of the level a build is made for (`max-level=`).
- An export shows a character as the site saw it: every aura gem counts as switched on, minions are
  not chosen, and the configuration is the site's.
