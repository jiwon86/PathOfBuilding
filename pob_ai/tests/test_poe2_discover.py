"""PoB2 catalogue, source attribution and the public economy through their normal entry points."""

from decimal import Decimal
from pathlib import Path

import pytest

from pob_ai.discover import InteractionIndex, SynergyOptions, synthesize_synergies
from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.ladder import Corpus, LadderError, PoeNinja, PriceTable, parse_character_url
from pob_ai.ladder.__main__ import main as ladder
from pob_ai.search import BuildSearchOptions, Goal


def test_measured_spirit_bundle_and_character_import(tmp_path: Path) -> None:
    if not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file():
        pytest.skip("requires a PoB2 checkout")
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        engine.equip(
            "Ring 1",
            raw="Rarity: Rare\nLoop\nGold Ring\nImplicits: 0\n+50 to Intelligence\n+50 to Strength\n+50 to Dexterity",
        )
        engine.set_skills([{"gems": [{"name": "Spark", "level": 1}]}])
        code = engine.export_code()
        index = InteractionIndex(engine)
        assert index.version["game"] == "poe2"
        assert any(r["name"] == "Threaded Light" for r in index.modifier_rows("Spirit"))
        survey = synthesize_synergies(
            engine,
            Goal({"CombinedDPS": 1}),
            SynergyOptions(
                query="Enfolding Dawn",
                topic="Threaded Light",
                max_probes=3,
                search=BuildSearchOptions(parts=("supports",)),
            ),
            index=index,
        )
        bundle = next(b for b in survey.bundles if "Enfolding Dawn" in b.without_piece)
        assert (
            bundle.measured_stats["Spirit"]
            > bundle.without_piece["Enfolding Dawn"]["Spirit"]
        )
        assert bundle.bundle_fitness > max(
            p["fitness"] for p in bundle.without_piece.values()
        )
        assert bundle.synergy_excess > 0
        assert engine.export_code() == code

    source = "https://poe.ninja/poe2/builds/standard/character/Example%230001/Spark"
    ref = parse_character_url(source)
    assert ref.game == "poe2" and ref.url == source
    with pytest.raises(LadderError, match="exported build"):
        PoeNinja().build_code(ref)
    filename = tmp_path / "spark.txt"
    filename.write_text(code, encoding="ascii")
    directory = tmp_path / "corpus"
    assert (
        ladder(
            [
                "--game",
                "poe2",
                "--corpus",
                str(directory),
                "import",
                source,
                str(filename),
            ]
        )
        == 0
    )
    corpus = Corpus(directory, game="poe2")
    [character] = corpus.characters()
    assert character.source == source and corpus.code(character.key) == code
    assert character.profile["mainSkill"]["name"] == "Spark"
    with pytest.raises(LadderError, match="poe1"):
        Corpus(directory).characters()


def test_public_poe2_price_categories_and_conversion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import json
    from urllib.parse import parse_qs, urlsplit
    from urllib.request import Request
    from pob_ai.ladder import economy

    def response(request: Request, *, timeout: int) -> io.BytesIO:
        url = urlsplit(request.full_url)
        assert url.hostname == "poe.ninja"
        category = parse_qs(url.query)["type"][0]
        core = {"primary": "exalted", "rates": {"divine": 0.01}}
        if "/exchange/" in url.path:
            assert url.path == "/poe2/api/economy/exchange/current/overview"
            assert category in {
                "Currency",
                "Runes",
                "SoulCores",
                "Idols",
                "LineageSupportGems",
            }
            names = {"Runes": "Iron Rune", "LineageSupportGems": "Rakiata's Flow"}
            rows = [{"id": "key", "primaryValue": 20}] if category in names else []
            body = {
                "core": core,
                "items": [{"id": "key", "name": names.get(category)}],
                "lines": rows,
            }
        else:
            assert url.path == "/poe2/api/economy/stash/current/item/overview"
            body = {
                "core": {"primary": "divine"},
                "lines": [
                    {
                        "name": "Threaded Light",
                        "primaryValue": 3.5,
                        "sparkLine": {"totalChange": 10, "data": [0, 10]},
                    }
                ]
                if category == "UniqueArmours"
                else [],
            }
        return io.BytesIO(json.dumps(body).encode())

    monkeypatch.setattr(economy, "urlopen", response)
    path = tmp_path / "prices.json"
    assert ladder(["--game", "poe2", "prices", "Sample", "--out", str(path)]) == 0
    [armour] = json.loads(path.read_text(encoding="utf-8"))["categories"][
        "UniqueArmours"
    ]
    assert not {"priceChange7d", "sparkline", "sparkLine"}.intersection(armour)
    table = PriceTable.load(path)
    assert table.game == "poe2"
    assert table.unique("Threaded Light") == Decimal("3.5")
    assert table.rune("Iron Rune") == Decimal("0.20")
    assert table.gem("Rakiata's Flow", 1, 0) == Decimal("0.20")
    assert table.gem("Rakiata's Flow", 2, 0, 20) is None
    assert table.gem("Spark", 1, 0) is None and table.base("Iron Cuirass") is None
