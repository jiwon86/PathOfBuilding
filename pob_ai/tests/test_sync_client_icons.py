"""Contracts shared by the client artwork producer and the DB/build image service."""

from io import BytesIO
import json
from urllib.parse import unquote
from zipfile import ZIP_STORED, ZipFile

from PIL import Image
import pytest

from pob_ai.scripts.ggpk_runtime import GgpkRuntimeError, read_json
from pob_ai.scripts.sync_client_icons import (
    DATA,
    MAPS,
    Base,
    _historical_bases,
    audit_coverage,
    build_pack,
    collect_targets,
)
from pob_ai.web.db_history import load_archive
from pob_ai.web.item_assets import ItemAssets, _webp_header


def _pack(game):
    tree = {"poe1": "3_30", "poe2": "1_0"}[game]
    return DATA / "item_assets" / f"{game}_client_icons_{tree}.zip"


@pytest.mark.parametrize(
    ("game", "item_count", "gem_count", "socketable_count"),
    [("poe1", 16, 191, 0), ("poe2", 111, 447, 3)],
)
def test_release_pack_covers_missing_rows_and_serves_real_webps(
    tmp_path, game, item_count, gem_count, socketable_count
):
    # Counts are distinct published row IDs, including PoE2's 16 removed bases and one removed skill.
    assets = ItemAssets(cache_dir=tmp_path, bundled_dir=_pack(game).parent)
    with ZipFile(_pack(game)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["game"] == game
        assert (
            manifest["targetGameVersion"] == {"poe1": "3.30.0", "poe2": "1.0.0"}[game]
        )
        assert manifest["source"] == "client_ggpk"
        assert manifest["schemaVersion"] == 1 and manifest["capturedAt"] > 0
        assert not manifest["unresolved"]
        assert archive.testzip() is None
        assert all(member.compress_type == ZIP_STORED for member in archive.infolist())
        assert len(archive.namelist()) == len(set(archive.namelist()))

        images = set(archive.namelist()) - {"manifest.json"}
        ids = manifest["byId"]
        assert (len(ids["items"]), len(ids["gems"])) == (item_count, gem_count)
        assert len(ids.get("socketables", {})) == socketable_count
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
        "base--ornate-buckler-level-52": "Buckler11",
        "base--ornate-buckler-level-54": "Buckler11",
        "base--ornate-buckler-level-65": "Buckler03",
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
        "demon-magus": "SpellcastingMinionSupport",
        "pyromantic-pact": "PyromanticPactSkill",
        "parry": "HuntressBucklerParry",
        "parry--active": "DuelistParry",
        "parry--active--2": "DuelistParry",
        "parry--active--3": "DuelistTwoHandParry",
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
    additions = read_json(DATA / "db_history/poe2/client_new_gems_1_0.json.gz")
    assert (
        additions["provenance"]["gemSources"].keys() <= manifest["byId"]["gems"].keys()
    )
    for gem in additions["gems"]:
        if gem.get("fromTree"):
            assert assets.gem_icon_url("poe2", {"name": gem["name"], "isGem": False})


def test_granted_skill_icons_resolve_by_db_id_and_native_skill_name(tmp_path):
    assets = ItemAssets(cache_dir=tmp_path, bundled_dir=_pack("poe2").parent)
    for game, db_id, name, icon in [
        ("poe1", "primal-aegis", "Primal Aegis", "PrimalAegis"),
        ("poe1", "abberaths-fury", "Abberath's Fury", "AbberathsHooves"),
        (
            "poe2",
            "naviras-well",
            "Navira's Well",
            "SorceressWaterDjinnESRechargeCommand",
        ),
        ("poe2", "untether", "Untether", "AbyssalLivingBomb"),
        ("poe2", "living-bomb", "Living Bomb", "LivingBombWeaponSkill"),
        ("poe2", "requiem", "Compose Requiem", "RequiemChargeSkillCrossbow"),
        ("poe2", "skeletal-warrior", "Skeletal Warrior Minion", "WitchWarriorSkeleton"),
    ]:
        by_name = assets.gem_icon_url(game, {"name": name, "isGem": False})
        by_id = assets.gem_icon_url(
            game, {"name": "unlisted", "dbId": db_id, "isGem": False}
        )
        assert by_name == by_id
        assert by_name and by_name.endswith(f"/{icon}.webp")

    # 같은 표시 이름의 장갑 인챈트와 고유 아이템 효과는 서로 다른 아이콘이다.
    for suffix, icon in [("", "Ascendancy"), ("--2", "FirestormV2")]:
        url = assets.gem_icon_url(
            "poe1",
            {
                "name": "Commandment of Inferno",
                "dbId": f"commandment-of-inferno--active{suffix}",
                "fromItem": True,
            },
        )
        assert url and url.endswith(f"/{icon}.webp")


def test_granted_skill_targets_keep_exact_effect_despite_existing_art():
    old = "Art/2DArt/SkillIcons/Old.webp"
    index = {
        "game": "poe2",
        "gems": [
            {
                "id": "naviras-well",
                "name": "Navira's Well",
                "fromTree": True,
                "effectId": "CommandWaterDjinnESRechargePlayer",
                "iconEffectId": "ESRechargeForceRestartWaterDjinn",
                "iconUrl": f"/api/item-assets/poe2/image/{old}",
            },
            {
                "id": "untether",
                "name": "Untether",
                "fromItem": True,
                "effectId": "AbyssalLivingBomb",
            },
            {"id": "living-bomb", "name": "Living Bomb"},
            {
                "id": "requiem",
                "name": "Requiem",
                "fromItem": True,
                "lookupAliases": ["Compose Requiem"],
            },
        ],
    }
    previous = {
        "skills": {"living bomb": old},
        "byId": {"gems": {"living-bomb": old, "untether": old}},
    }
    targets = collect_targets(
        index, {"currentSnapshotId": "current"}, previous, cold_missing=set()
    )
    assert [(t["map"], t["effectIds"], t.get("referenceFile")) for t in targets] == [
        ("skills", ["ESRechargeForceRestartWaterDjinn"], None),
        ("skills", ["AbyssalLivingBomb"], None),
        ("skills", [], "Art/2DArt/SkillIcons/Old.dds"),
        ("skills", [], None),
    ]
    assert targets[0]["runtimeEffectId"] == "CommandWaterDjinnESRechargePlayer"
    assert targets[-1]["lookupAliases"] == ["Compose Requiem"]


def test_granted_skills_use_local_art_even_for_regular_gems_and_unlisted_attacks(
    tmp_path,
):
    def no_fetch(url, limit):
        pytest.fail(f"부여 스킬이 외부 카탈로그를 조회함: {url}")

    assets = ItemAssets(
        cache_dir=tmp_path, bundled_dir=_pack("poe2").parent, fetch_bytes=no_fetch
    )
    for game, name, effect, icon in [
        ("poe1", "Default Attack", "Melee", "iconbasicattack"),
        ("poe1", "Bear Trap", "BearTrap", "beartrap"),
        ("poe1", "Hatred", "Hatred", "auracold"),
        ("poe1", "Petrification Statue", None, "SummonPetrificationStatue"),
        ("poe2", "Spark", "SparkPlayer", "SorceressSpark"),
        ("poe2", "Blink", "BlinkReservationPlayer", "SorceressBlinkReservation"),
        ("poe2", "Basic Bolt", "UnloadAmmoPlayer", "StandardBolts"),
        ("poe2", "Unleash", "UnleashPlayer", "SorceressTemporalistUnleash"),
        (
            "poe2",
            "Fire Spell on Melee Hit",
            "MetaCastFireSpellOnHitPlayer",
            "SmithOfKitavaTriggerFireballsSkillIcon",
        ),
        (
            "poe2",
            "Kelari's Judgment",
            "CommandSandDjinnHandSlamPlayer",
            "SorceressSandDjinnDaggerslamSkill",
        ),
        (
            "poe2",
            "Ruzhan's Trap",
            "CommandFireDjinnFireRunesPlayer",
            "SorceressFireDjinnFlameRunes",
        ),
    ]:
        url = assets.gem_icon_url(game, {"name": name, "fromItem": True})
        assert url and url.endswith(f"/{icon}.webp")
        if effect:
            assert (
                assets.gem_icon_url(
                    game, {"name": "unlisted", "isGem": False, "effectId": effect}
                )
                == url
            )
    for effect, icon in [
        ("MeleeSpearPlayer", "TwoHandSpearDefaultSkill"),
        ("MeleeSpearOffHandPlayer", "SpearDefaultSkill"),
    ]:
        url = assets.gem_icon_url(
            "poe2", {"name": "Spear Stab", "effectId": effect, "isGem": False}
        )
        assert url and url.endswith(f"/{icon}.webp")
    assert (
        assets.gem_icon_url("poe2", {"name": "Bloodbarrier", "fromItem": True}) is None
    )


def test_skill_and_buff_art_is_visible_as_grants_without_overwriting_other_variants():
    with ZipFile(_pack("poe2")) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    gems, skills = manifest["gems"], manifest["skills"]
    for folder, count in [("SkillIcons", 85), ("BuffIcons", 3)]:
        shared = {k: v for k, v in gems.items() if f"/{folder}/" in v and k != "parry"}
        assert len(shared) == count
        assert shared.items() <= skills.items()
    assert gems["parry"].endswith("/DuelistParry.webp")
    assert skills["parry"].endswith("/HuntressBucklerParry.webp")
    assert gems["unleash"].endswith("/UnleashSupportGem.webp")
    assert skills["unleash"].endswith("/SorceressTemporalistUnleash.webp")


def test_pack_rejects_conflicting_art_for_one_runtime_effect(tmp_path):
    rows = [
        {
            "map": "skills",
            "category": "gems",
            "id": db_id,
            "key": "parry",
            "label": "parry",
            "runtimeEffectId": "ParryPlayer",
            "file": f"Art/2DArt/SkillIcons/{icon}.dds",
            "digest": icon,
        }
        for db_id, icon in [
            ("parry", "HuntressBucklerParry"),
            ("parry--active", "DuelistParry"),
        ]
    ]
    with pytest.raises(ValueError, match="Inconsistent artwork for effect ParryPlayer"):
        build_pack({"game": "poe2", "sources": {}, "records": rows}, tmp_path, 1, "1_0")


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


def test_new_same_name_bases_require_exact_art_even_when_catalogue_resolves():
    index = {
        "game": "poe2",
        "items": [
            {
                "id": f"base--ornate-buckler-level-{level}",
                "name": f"Ornate Buckler (Level {level})",
                "baseName": "Ornate Buckler",
                "iconUrl": "/image/Buckler03.webp",
            }
            for level in (54, 65)
        ],
        "gems": [],
    }
    targets = collect_targets(
        index, {"currentSnapshotId": "current"}, {}, cold_missing=set()
    )
    assert [t["id"] for t in targets] == [r["id"] for r in index["items"]]


def test_pack_retains_removed_ids_after_the_latest_diff_moves_on():
    index = {"game": "poe2", "items": [], "gems": [], "socketables": []}
    history = {
        "currentSnapshotId": "poe2-0.25.0-1_0",
        "snapshots": load_archive(DATA / "db_history", "poe2"),
    }
    assert collect_targets(index, history, {}) == []
    previous = {
        "byId": {"items": {"base--ascetic-garb": "Art/2DItems/BodyDexInt01.webp"}}
    }
    targets = collect_targets(index, history, previous, cold_missing=set())
    assert [(r["id"], r["historical"], r["snapshot"]) for r in targets] == [
        ("base--ascetic-garb", True, "poe2-0.24.0-0_5")
    ]


def test_removed_buckler_matches_its_archived_level_before_current_bases():
    implicit = ("Grants Skill: Parry",)
    original = Base("FourShieldDex11", 52, implicit, False)
    high = Base("FourShieldDex3Endgame", 65, implicit, False)
    current = Base("FourShieldDex11", 54, implicit, False)
    record = {
        "fields": {"requirements.level": 52},
        "lines": {"implicits": list(implicit)},
    }
    assert _historical_bases({original, high}, {current, high}, record) == {original}
    assert _historical_bases(set(), {original, high}, record) == {original}


def test_unsafe_artwork_cannot_become_a_zip_member(tmp_path):
    row = {
        "category": "items",
        "map": "bases",
        "id": "bad",
        "key": "bad",
        "file": "Art/2DItems/../bad.dds",
    }
    with pytest.raises(ValueError, match="Invalid client DDS path"):
        build_pack(
            {"game": "poe2", "sources": {}, "records": [row]}, tmp_path, 1, "1_0"
        )


def test_cold_catalogue_overrides_stale_urls_and_checks_both_history_views(tmp_path):
    data = {
        "belt": {
            "name": "Leather Belt",
            "visual_identity": {"dds_file": "Art/2DItems/Belts/Belt1.dds"},
        }
    }
    assets = ItemAssets(
        cache_dir=tmp_path, fetch_bytes=lambda *_: json.dumps(data).encode()
    )
    index = {
        "game": "poe2",
        "treeVersion": "1_1",
        "items": [
            {
                "id": "base--old-belt",
                "name": "Old Belt",
                "iconUrl": "/api/item-assets/poe2/image/Art/2DItems/Belts/Belt1.webp",
            },
            {
                "id": "base--leather-belt",
                "name": "Leather Belt",
                "iconUrl": "/image/present.webp",
            },
        ],
        "gems": [],
        "socketables": [],
    }
    history = {
        "currentSnapshotId": "current",
        "clientGemDiff": {
            "entries": [
                {
                    "category": "gems",
                    "id": "new-gem",
                    "name": "New Gem",
                    "direction": "added",
                    "iconUrl": "/image/BlankGem.webp",
                }
            ]
        },
        "latestDiff": {
            "fromSnapshotId": "old",
            "entries": [
                {
                    "category": "items",
                    "id": "base--leather-belt",
                    "name": "Leather Belt",
                    "iconUrl": None,
                }
            ],
        },
    }
    report = audit_coverage(index, history, assets)
    assert (
        report["missingCount"],
        report["coldMissingCount"],
        report["publishedMissingCount"],
    ) == (3, 2, 2)
    cold = {(r["category"], r["id"]) for r in report["missing"] if r["cold"]}
    targets = collect_targets(index, history, {}, cold_missing=cold)
    assert [r["id"] for r in targets] == ["base--old-belt", "new-gem"]
    assert targets[0]["referenceFile"] == "Art/2DItems/Belts/Belt1.dds"
    assert "referenceFile" not in targets[1]
    failed = ItemAssets(cache_dir=tmp_path / "empty", fetch_bytes=lambda *_: b"{}")
    with pytest.raises(GgpkRuntimeError, match="catalogues are incomplete"):
        audit_coverage(index, history, failed)


def test_rune_ids_and_names_serve_retained_client_textures(tmp_path):
    assets = ItemAssets(
        cache_dir=tmp_path,
        bundled_dir=_pack("poe2").parent,
        fetch_bytes=lambda *_: b"{}",
    )
    for name, db_id, native in [
        (
            "Legacy of A Worthy Foe",
            "rune--legacy-of-a-worthy-foe",
            "GameWarpRuneUniqueFragment",
        ),
        (
            "Legacy of Horns of Bynden",
            "rune--legacy-of-horns-of-bynden",
            "GameWarpRuneUniqueFragment",
        ),
        ("Rune of Acrobatics", "rune--rune-of-acrobatics", "EarlyMythicRune3"),
    ]:
        url = assets.rune_icon_url("poe2", name, db_id=db_id)
        assert url == assets.rune_icon_url("poe2", name)
        assert url.endswith(f"/Expedition2/{native}.webp")
