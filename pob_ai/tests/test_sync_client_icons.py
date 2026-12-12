"""Contracts shared by the client artwork producer and the DB/build image service."""

from io import BytesIO
import json
from urllib.parse import unquote
from zipfile import ZIP_STORED, ZipFile

from PIL import Image
import pytest

from pob_ai.scripts.sync_client_icons import (
    DATA,
    GAMES,
    MAPS,
    build_pack,
    collect_targets,
)
from pob_ai.web.item_assets import ItemAssets, _webp_header


def _pack(game):
    return DATA / "item_assets" / f"{game}_client_icons_{GAMES[game][1]}.zip"


@pytest.mark.parametrize(
    ("game", "item_count", "gem_count"), [("poe1", 16, 1), ("poe2", 38, 296)]
)
def test_release_pack_covers_missing_rows_and_serves_real_webps(
    tmp_path, game, item_count, gem_count
):
    # Counts are distinct published row IDs, including PoE2's 16 removed bases and one removed skill.
    assets = ItemAssets(cache_dir=tmp_path, bundled_dir=_pack(game).parent)
    with ZipFile(_pack(game)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["game"] == game
        assert manifest["targetGameVersion"] == GAMES[game][0]
        assert manifest["source"] == "client_ggpk"
        assert manifest["schemaVersion"] == 1 and manifest["capturedAt"] > 0
        assert not manifest["unresolved"]
        assert archive.testzip() is None
        assert all(member.compress_type == ZIP_STORED for member in archive.infolist())
        assert len(archive.namelist()) == len(set(archive.namelist()))

        images = set(archive.namelist()) - {"manifest.json"}
        ids = manifest["byId"]
        assert (len(ids["items"]), len(ids["gems"])) == (item_count, gem_count)
        paths = {path for category in ids.values() for path in category.values()}
        for section in MAPS:
            assert all(key == key.strip().casefold() for key in manifest[section])
            paths.update(manifest[section].values())
        assert paths == images
        assert manifest["counts"]["files"] == len(images)
        for path in images:
            assert not path.casefold().endswith("/blankgem.webp")
            content = archive.read(path)
            assert _webp_header(content[:20], len(content))
            assert assets.get_image(game, path).read_bytes() == content
            with Image.open(BytesIO(content), formats=["WEBP"]) as image:
                image.load()
                assert max(image.size) <= 256 and image.getbbox() is not None


def test_native_variants_and_bound_skills_resolve_by_db_identity(tmp_path):
    assets = ItemAssets(cache_dir=tmp_path, bundled_dir=_pack("poe2").parent)
    items = {
        "base--ascetic-garb": "BodyDexInt01",
        "base--ascetic-garb-level-51": "BodyDexInt08",
        "base--shrine-sceptre-purity-of-cold": "Sceptre06b",
        "base--shrine-sceptre-purity-of-lighting": "Sceptre06c",
        "guiding-palm": "GuidingPalmLightning",
    }
    for db_id, native in items.items():
        assert unquote(assets.icon_url("poe2", {"dbId": db_id})).endswith(
            f"/{native}.webp"
        )
    skills = {
        "mace-strike--active": "OneHandMaceDefaultSkill",
        "mace-strike--active--2": "TwoHandMaceDefaultSkill",
        "mace-strike--active--3": "DualWieldMaceDefaultSkill",
        "spear-stab--active": "TwoHandSpearDefaultSkill",
        "spear-stab--active--2": "SpearDefaultSkill",
        "summon-spectre": "WitchSpectreSkillGem",
        "tamed-companion": "SummonCompanionSkillGem",
        "consecrate": "consecrated",
        "cackling-companions": "HandoftheClanSkill",
        "coiling-bolts": "CoilOfUndoingSkill",
    }
    for db_id, native in skills.items():
        url = assets.gem_icon_url(
            "poe2", {"dbId": db_id, "name": db_id.split("--")[0].replace("-", " ")}
        )
        assert unquote(url).endswith(f"/{native}.webp")
    with ZipFile(_pack("poe2")) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    for element in ("Fire", "Cold", "Lightning"):
        for suffix in ("", " (Pre 0.2.1 )"):
            key = f"Guiding Palm ({element}{suffix})".casefold()
            assert manifest["uniques"][key].endswith(f"/GuidingPalm{element}.webp")
    from pob_ai.scripts.ggpk_runtime import read_json

    additions = read_json(DATA / "db_history/poe2/client_new_gems_1_0.json.gz")
    assert (
        additions["provenance"]["gemSources"].keys() <= manifest["byId"]["gems"].keys()
    )


def test_target_selection_preserves_served_pack_rows_and_ignores_existing_art():
    existing = "Art/2DArt/SkillIcons/Shared Art.webp"
    index = {
        "items": [],
        "gems": [
            {
                "id": "strike--active",
                "name": "Strike",
                "fromItem": True,
                "iconUrl": "/image/Art/2DArt/SkillIcons/Shared%20Art.webp",
            },
            {
                "id": "strike--active--2",
                "name": "Strike",
                "fromItem": True,
                "iconUrl": None,
            },
            {
                "id": "blank",
                "name": "Blank",
                "iconUrl": "/image/Art/2DItems/Gems/BlankGem.webp",
            },
            {
                "id": "healthy",
                "name": "Healthy",
                "iconUrl": "/image/Art/2DItems/Gems/Healthy.webp",
            },
        ],
    }
    history = {
        "currentSnapshotId": "current",
        "latestDiff": {
            "fromSnapshotId": "old",
            "entries": [
                {
                    "id": "strike",
                    "name": "Strike",
                    "category": "gems",
                    "direction": "removed",
                },
            ],
        },
    }
    targets = collect_targets(
        index, history, {"byId": {"gems": {"strike--active": existing}}}
    )
    assert [(row["id"], row["map"], row["historical"]) for row in targets] == [
        ("strike--active", "skills", False),
        ("strike--active--2", "skills", False),
        ("blank", "gems", False),
        ("strike", "skills", True),
    ]


def test_unsafe_artwork_cannot_become_a_zip_member(tmp_path):
    row = {"map": "bases", "id": "bad", "key": "bad", "file": "Art/2DItems/../bad.dds"}
    with pytest.raises(ValueError, match="Invalid client DDS path"):
        build_pack({"game": "poe2", "sources": {}, "records": [row]}, tmp_path, 1)
