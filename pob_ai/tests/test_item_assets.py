"""Item artwork catalogue and WebP cache contracts."""

from __future__ import annotations

import json
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NoReturn
from zipfile import ZIP_STORED, ZipFile

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.games import GameId
from pob_ai.web import create_app
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR
from pob_ai.web.item_assets import (
    DEFAULT_BUNDLED_ITEM_ASSETS_DIR,
    InvalidItemAssetPath,
    ItemAssetNotFound,
    ItemAssets,
    ItemAssetUnavailable,
)

_ORIGIN = "https://repoe-fork.github.io/"
_BASE = "Art/2DItems/Belts/Leather.dds"
_UNIQUE = "Art/2DItems/Belts/Researcher's Belt.dds"
_WEBP = b64decode("UklGRh4AAABXRUJQVlA4TBEAAAAvAAAAAAdQmSIXqv+BiOh/AAA=")


def _row(name: str, art: str, **extra: str | bool) -> dict[str, object]:
    return {"name": name, "visual_identity": {"dds_file": art}, **extra}


class _Source:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.unavailable: set[str] = set()
        self.bases = {
            "base": _row("Leather Belt", _BASE),
            "bad-path": _row("Untrusted Belt", "Art/2DItems/../invalid.dds"),
            "old-base": _row(
                "Crown", "Art/2DItems/Helmets/Old.dds", release_state="unique_only"
            ),
            "live-base": _row(
                "Crown", "Art/2DItems/Helmets/New.dds", release_state="released"
            ),
        }
        self.uniques = {
            "alt": _row(
                "Invented Unique",
                "Art/2DItems/Belts/Alternate.dds",
                is_alternate_art=True,
            ),
            "normal": _row("Invented Unique", _UNIQUE, is_alternate_art=False),
            "ambiguous1": _row(
                "Ambiguous Unique",
                "Art/2DItems/Belts/Version1.dds",
                is_alternate_art=False,
            ),
            "ambiguous2": _row(
                "Ambiguous Unique",
                "Art/2DItems/Belts/Version2.dds",
                is_alternate_art=False,
            ),
        }
        self.image = _WEBP

    def fetch(self, url: str, limit: int) -> bytes:
        assert url.startswith(_ORIGIN)
        rel = url.removeprefix(_ORIGIN)
        self.calls.append(rel)
        if rel in self.unavailable:
            raise ItemAssetUnavailable("Fixture source unavailable")
        kind = rel.rsplit("/", 1)[-1]
        data = (
            json.dumps(self.bases).encode()
            if kind == "base_items.min.json"
            else json.dumps(self.uniques).encode()
            if kind == "uniques.min.json"
            else self.image
        )
        assert len(data) <= limit
        return data


def test_public_icon_lookup_resolves_localized_items_without_a_build(
    tmp_path: Path,
) -> None:
    def no_worker(game: str) -> NoReturn:
        raise AssertionError(f"unexpected engine for {game}")

    source = _Source()
    source.uniques["daresso"] = _row(
        "Daresso's Defiance", "Art/2DItems/Armours/DaressosDefiance.dds"
    )
    for name, path in (
        ("Gladiator Armour", "Armours/GladiatorArmour"),
        ("Iron Ring", "Rings/IronRing"),
        ("Chaos Orb", "Currency/CurrencyRerollRare"),
        ("Iron Rune", "Currency/Runes/EnhanceRune"),
        ("Soul Core of Azcapa", "Currency/SoulCores/GreaterSoulCoreWealthRarity"),
        ("Fireball", "Gems/Fireball"),
        ("Barricade Tower Shield", "Shields/Tower04"),
        ("Bulwark Tower Shield", "Shields/Tower06"),
    ):
        source.bases[name] = _row(name, f"Art/2DItems/{path}.dds")
    app = create_app(
        public_mode=True,
        engine_factory=no_worker,
        session_store_dir=tmp_path / "sessions",
        item_assets=ItemAssets(tmp_path / "artwork", fetch_bytes=source.fetch),
        i18n_bundle_dir=DEFAULT_BUNDLE_DIR,
    )
    with TestClient(app) as client:

        def resolve(game: str = "poe2", **params: str) -> str | None:
            response = client.get(f"/api/item-assets/{game}/resolve", params=params)
            assert response.status_code == 200
            assert response.headers["cache-control"] == "public, max-age=3600"
            assert set(response.json()) == {"iconUrl"}
            return response.json()["iconUrl"]

        assert resolve() is None
        assert not source.calls
        prefix = "/api/item-assets/poe2/image/Art/2DItems/"
        unique = resolve(name="다레소의 저항", base="검투사 방어구", rarity="unique")
        assert unique == prefix + "Armours/DaressosDefiance.webp"
        assert resolve(name="Daresso's Defiance", kind="unique") == unique
        assert resolve(name="다레소의 저항") == unique
        ring = resolve(
            name="룬 문자 손아귀", base="철제 반지", rarity="rare", kind="equipment"
        )
        assert ring == prefix + "Rings/IronRing.webp"
        assert resolve(name="방벽 거대 방패", base="철제 반지", rarity="unique") == ring
        assert resolve(base="방벽 거대 방패") is None
        assert resolve(name="알 수 없는 아이템") is None
        assert resolve(name="Not in catalogue") is None
        assert resolve(name="철제 반지", rarity="unknown") is None
        assert resolve(name="철제 반지", kind="other") is None
        assert (
            resolve(name="카오스 오브", rarity="currency")
            == prefix + "Currency/CurrencyRerollRare.webp"
        )
        assert (
            resolve(name="철 룬", kind="rune")
            == prefix + "Currency/Runes/EnhanceRune.webp"
        )
        assert (
            resolve(name="아즈카파의 영혼 핵", kind="soul_core")
            == prefix + "Currency/SoulCores/GreaterSoulCoreWealthRarity.webp"
        )
        assert resolve(name="화염구", kind="gem") == prefix + "Gems/Fireball.webp"
        assert resolve("poe1", name="카오스 오브", kind="currency") == (
            "/api/item-assets/poe1/image/Art/2DItems/Currency/CurrencyRerollRare.webp"
        )
        assert all(path.endswith(".json") for path in source.calls)
        image = client.get(unique)
        assert image.content == _WEBP
        assert image.headers["cache-control"] == "public, max-age=604800"


def test_icon_lookup_validates_query_before_catalogue_access(tmp_path: Path) -> None:
    source = _Source()
    app = create_app(
        public_mode=True,
        session_store_dir=tmp_path,
        item_assets=ItemAssets(tmp_path, fetch_bytes=source.fetch),
    )
    with TestClient(app) as client:
        for path in (
            "poe3/resolve?name=Ring",
            "poe2/resolve?name=Ring&name=Belt",
            "poe2/resolve?name=Ring%0D%0A",
            "poe2/resolve?base=%00Ring",
            "poe2/resolve?base=" + "x" * 129,
            "poe2/resolve?raw=clipboard",
        ):
            response = client.get("/api/item-assets/" + path)
            assert response.status_code == 400, path
            assert response.headers["cache-control"] == "no-store"
        assert not source.calls


def test_resolves_game_base_and_unique_art_without_guessing_ambiguous_names(
    tmp_path: Path,
) -> None:
    source = _Source()
    assets = ItemAssets(tmp_path, fetch_bytes=source.fetch)
    base = "/api/item-assets/poe1/image/Art/2DItems/Belts/Leather.webp"
    unique = "/api/item-assets/poe1/image/Art/2DItems/Belts/Researcher%27s%20Belt.webp"
    assert assets.icon_url("poe1", {"name": "LEATHER BELT"}) == base
    assert (
        assets.icon_url(
            "poe1", {"title": "Invented Unique", "baseName": "Leather Belt"}
        )
        == unique
    )
    assert (
        assets.icon_url("poe1", {"rarity": "RELIC", "name": "Invented Unique"})
        == unique
    )
    for rarity, title in (("UNIQUE", "Ambiguous Unique"), ("RARE", "Invented Unique")):
        assert (
            assets.icon_url(
                "poe1", {"rarity": rarity, "title": title, "baseName": "Leather Belt"}
            )
            == base
        )
    assert assets.icon_url("poe1", {"name": "Untrusted Belt"}) is None
    assert (
        assets.icon_url("poe1", {"name": "Crown"})
        == "/api/item-assets/poe1/image/Art/2DItems/Helmets/New.webp"
    )
    assert assets.icon_url("poe2", {"name": "Leather Belt"}) == base.replace(
        "poe1", "poe2"
    )
    assert source.calls == [
        "base_items.min.json",
        "uniques.min.json",
        "poe2/base_items.min.json",
        "poe2/uniques.min.json",
    ]


def test_persistent_catalogue_keeps_stale_source_during_partial_refresh(
    tmp_path: Path,
) -> None:
    source = _Source()
    item = {"title": "Invented Unique", "baseName": "Leather Belt"}
    assets = ItemAssets(tmp_path, fetch_bytes=source.fetch)
    expected = assets.icon_url("poe1", item)
    assert expected

    reader = ItemAssets(tmp_path, fetch_bytes=source.fetch)
    assert reader.icon_url("poe1", item) == expected
    assert len(source.calls) == 2
    cache = tmp_path / "poe1_icons.json"
    stale = json.loads(cache.read_bytes())
    for book in stale.values():
        book["updatedAt"] = 1
    cache.write_text(json.dumps(stale), encoding="utf-8")

    source.bases["base"] = _row("Leather Belt", "Art/2DItems/Belts/Replacement.dds")
    source.unavailable.add("uniques.min.json")
    refresher = ItemAssets(tmp_path, fetch_bytes=source.fetch)
    assert refresher.icon_url("poe1", item) == expected
    refreshed_base = refresher.icon_url("poe1", {"name": "Leather Belt"})
    assert refreshed_base and refreshed_base.endswith("/Replacement.webp")
    assert len(source.calls) == 4
    refreshed = json.loads(cache.read_bytes())
    assert refreshed["bases"]["updatedAt"] > 1
    assert refreshed["uniques"] == stale["uniques"]


@pytest.mark.parametrize(
    ("game", "item", "art"),
    [
        (
            "poe1",
            {"title": "Combat Focus", "baseName": "Crimson Jewel"},
            "ElementalHitCold",
        ),
        (
            "poe1",
            {"title": "Combat Focus", "baseName": "Viridian Jewel"},
            "ElementalHitLightening",
        ),
        (
            "poe1",
            {"title": "Combat Focus", "baseName": "Cobalt Jewel"},
            "ElementalHitFire",
        ),
        (
            "poe1",
            {"title": "Grand Spectrum", "baseName": "Cobalt Jewel"},
            "GrandSpectrum3_Blue",
        ),
        (
            "poe1",
            {
                "rarity": "UNIQUE",
                "title": "Grand Spectrum",
                "baseName": "Crimson Jewel",
                "variant": "Current - Maximum Life",
            },
            "GrandSpectrum2_red",
        ),
        (
            "poe1",
            {
                "title": "Grand Spectrum",
                "baseName": "Viridian Jewel",
                "choices": {"variant": "Pre 3.0.0"},
            },
            "GreenGrandSpectrum",
        ),
        (
            "poe1",
            {
                "rarity": "RELIC",
                "name": "Grand Spectrum",
                "baseName": "Cobalt Jewel",
                "explicits": [
                    "Minions have +10% to Critical Strike Multiplier per Grand Spectrum"
                ],
            },
            "GrandSpectrum2_blue",
        ),
        (
            "poe1",
            {
                "rarity": "UNIQUE",
                "title": "Lord of Steel",
                "baseName": "Viridian Jewel",
                "explicits": [
                    "Impale Damage dealt to Enemies Impaled by you Overwhelms 10% Physical Damage Reduction"
                ],
            },
            "CallofSteelDmg",
        ),
        (
            "poe2",
            {"title": "Grand Spectrum", "baseName": "Ruby"},
            "Uniques/GrandSpectrum_Ruby",
        ),
        (
            "poe2",
            {"title": "Grand Spectrum", "baseName": "Emerald"},
            "Uniques/GrandSpectrum_Emerald",
        ),
        (
            "poe2",
            {"title": "Grand Spectrum", "baseName": "Sapphire"},
            "Uniques/GrandSpectrum_Sapphire",
        ),
    ],
)
def test_unique_jewels_resolve_their_base_and_selected_appearance(
    tmp_path: Path, game: GameId, item: dict[str, object], art: str
) -> None:
    assets = ItemAssets(tmp_path, fetch_bytes=_Source().fetch)
    assert (
        assets.icon_url(game, item)
        == f"/api/item-assets/{game}/image/Art/2DItems/Jewels/{art}.webp"
    )


def test_jewel_art_uses_the_base_for_rares_and_unidentified_unique_variants(
    tmp_path: Path,
) -> None:
    source = _Source()
    source.bases["base-jewel"] = _row(
        "Viridian Jewel", "Art/2DItems/Jewels/basicdex.dds"
    )
    assets = ItemAssets(tmp_path, fetch_bytes=source.fetch)
    item = {"baseName": "Viridian Jewel", "title": "Grand Spectrum"}
    base_icon = "/api/item-assets/poe1/image/Art/2DItems/Jewels/basicdex.webp"
    assert assets.icon_url("poe1", {**item, "rarity": "RARE"}) == base_icon
    assert (
        assets.icon_url("poe1", {**item, "rarity": "UNIQUE", "variant": "Unknown"})
        == base_icon
    )
    assert (
        assets.icon_url("poe1", {**item, "rarity": "UNIQUE", "explicits": ["Unknown"]})
        == base_icon
    )


def test_gem_icons_prefer_exact_art_then_verified_naming_aliases(
    tmp_path: Path,
) -> None:
    source = _Source()
    source.bases.update(
        {
            "arc": _row("Arc", "Art/2DItems/Gems/Arc.dds"),
            "vaal": _row("Vaal Arc", "Art/2DItems/Gems/VaalGems/VaalArc.dds"),
            "rain": _row("Rain of Arrows", "Art/2DItems/Gems/Rain.dds"),
            "added": _row(
                "Added Lightning Damage Support",
                "Art/2DItems/Gems/Support/AddedLightningDamage.dds",
            ),
            "surge": _row("Arcane Surge", "Art/2DItems/Gems/New/Arcane Surge.dds"),
            "sparks": _row("Empowered Sparks", "Art/2DItems/Gems/New/Sparks.dds"),
            "sparks-tier": _row(
                "Empowered Sparks II", "Art/2DItems/Gems/New/SparksTwo.dds"
            ),
        }
    )
    assets = ItemAssets(tmp_path, fetch_bytes=source.fetch)
    poe1 = "/api/item-assets/poe1/image/Art/2DItems/Gems/"
    poe2 = "/api/item-assets/poe2/image/Art/2DItems/Gems/"

    assert assets.gem_icon_url("poe1", {"name": "  ARC  "}) == poe1 + "Arc.webp"
    assert (
        assets.gem_icon_url("poe1", {"name": "Vaal Arc"})
        == poe1 + "VaalGems/VaalArc.webp"
    )
    assert assets.gem_icon_url("poe1", {"name": "Arc of Surging"}) == poe1 + "Arc.webp"
    assert (
        assets.gem_icon_url("poe1", {"name": "Vaal Rain of Arrows of Artillery"})
        == poe1 + "Rain.webp"
    )
    assert (
        assets.gem_icon_url("poe1", {"name": "Added Lightning Damage", "support": True})
        == poe1 + "Support/AddedLightningDamage.webp"
    )
    assert (
        assets.gem_icon_url("poe2", {"name": "Arcane Surge Support", "support": True})
        == poe2 + "New/Arcane%20Surge.webp"
    )
    assert (
        assets.gem_icon_url("poe2", {"name": "Empowered Sparks II", "support": True})
        == poe2 + "New/SparksTwo.webp"
    )
    assert (
        assets.gem_icon_url(
            "poe2", {"name": "Empowered Sparks III Support", "support": True}
        )
        == poe2 + "New/Sparks.webp"
    )
    assert assets.gem_icon_url("poe2", {"name": "Arc of Surging"}) is None


def test_gem_icons_exclude_granted_effects_and_non_gem_art(tmp_path: Path) -> None:
    source = _Source()
    source.bases["arc"] = _row("Arc", "Art/2DItems/Gems/Arc.dds")
    source.bases["chain"] = _row("Chain Support", "Art/2DItems/Gems/Support/Chain.dds")
    assets = ItemAssets(tmp_path, fetch_bytes=source.fetch)

    assert assets.gem_icon_url("poe1", {"name": "Arc", "isGem": False}) is None
    assert assets.gem_icon_url("poe2", {"name": "Arc", "fromItem": True}) is None
    assert assets.gem_icon_url("poe2", {"name": "Arc", "fromTree": True}) is None
    assert source.calls == []
    assert assets.gem_icon_url("poe1", {"name": "Leather Belt"}) is None
    assert assets.gem_icon_url("poe1", {"name": "Chain", "support": False}) is None
    assert assets.gem_icon_url("poe1", {"name": "No Such Gem"}) is None
    assert (
        assets.gem_icon_url(
            "poe1",
            {"name": "Chain", "support": True, "isGem": True, "sourceSlot": "Weapon 1"},
        )
        == "/api/item-assets/poe1/image/Art/2DItems/Gems/Support/Chain.webp"
    )


@pytest.fixture
def bundled_assets(tmp_path: Path) -> ItemAssets:
    def no_fetch(url: str, limit: int) -> NoReturn:
        raise AssertionError(f"부여 스킬이 외부 카탈로그를 조회함: {url}")

    return ItemAssets(
        tmp_path, fetch_bytes=no_fetch, bundled_dir=DEFAULT_BUNDLED_ITEM_ASSETS_DIR
    )


def test_poe1_item_grant_keeps_native_effect_id(
    engine: Engine, bundled_assets: ItemAssets
) -> None:
    engine.equip("Boots", unique="Abberath's Hooves")
    (group,) = engine.get_skills(include_tooltips=True)["groups"]
    (skill,) = group["gems"]
    assert skill["name"] == "Abberath's Fury"
    assert skill["effectId"] == "RepeatingShockwave"
    assert bundled_assets.gem_icon_url("poe1", skill) == (
        "/api/item-assets/poe1/image/Art/2DArt/SkillIcons/AbberathsHooves.webp"
    )


def test_poe2_granted_skill_icon_prefers_db_row_over_effect(
    bundled_assets: ItemAssets,
) -> None:
    skill = {
        "name": "Parry",
        "isGem": False,
        "effectId": "ParrySwordPlayer",
        "dbId": "parry--active--3",
    }
    assert bundled_assets.gem_icon_url("poe2", skill) == (
        "/api/item-assets/poe2/image/Art/2DArt/SkillIcons/DuelistTwoHandParry.webp"
    )


@pytest.mark.parametrize(
    ("main", "off", "expected"),
    [
        ("Shortsword", None, {"Melee1HSwordPlayer": "OneHandSwordDefaultSkill"}),
        (
            "Shortsword",
            "Shortsword",
            {
                "MeleeSwordSwordPlayer": "DualWieldSwordDefaultSkill",
                "ParrySwordPlayer": "DuelistParry",
            },
        ),
        (
            "Shortsword",
            "Wooden Buckler",
            {
                "MeleeSwordShieldPlayer": "OneHandSwordDefaultSkill",
                "ParryPlayer": "HuntressBucklerParry",
            },
        ),
        (
            "Corroded Longsword",
            None,
            {"Melee2HSwordPlayer": "TwoHandSwordDefaultSkill"},
        ),
        ("Felled Greatclub", None, {"Melee2HMacePlayer": "TwoHandMaceDefaultSkill"}),
        ("Glass Shank", None, {"MeleeDaggerPlayer": "OneHandDaggerDefaultSkill"}),
        (
            "Glass Shank",
            "Glass Shank",
            {"MeleeDaggerDaggerPlayer": "TwoHandDaggerDefaultSkill"},
        ),
    ],
)
def test_poe2_default_attack_icons_follow_equipped_weapons(
    poe2_engine: Engine,
    bundled_assets: ItemAssets,
    main: str,
    off: str | None,
    expected: dict[str, str],
) -> None:
    for slot, base in (("Weapon 1", main), ("Weapon 2", off)):
        if base:
            poe2_engine.equip(
                slot, craft={"base": base, "prefixes": [], "suffixes": []}
            )

    # 같은 이름의 기본 공격과 패리도 무기 조합별로 실제 부여 효과가 다르다.
    groups = poe2_engine.get_skills(include_tooltips=True)["groups"]
    skills = [
        group["gems"][0] for group in groups if group.get("source") == "Default Attack"
    ]
    assert {skill["effectId"] for skill in skills} == expected.keys()
    for skill in skills:
        assert skill["isGem"] is False
        icon = expected[skill["effectId"]]
        assert bundled_assets.gem_icon_url("poe2", skill) == (
            f"/api/item-assets/poe2/image/Art/2DArt/SkillIcons/{icon}.webp"
        )


def test_socketable_icons_use_published_names_and_leave_missing_art_empty(
    tmp_path: Path,
) -> None:
    source = _Source()
    art = "Art/2DItems/Currency/Expedition2/GameWarpRuneUniqueFragment"
    source.bases["expedition-rune"] = _row("Legacy of Mjölner", art + ".dds")
    assets = ItemAssets(tmp_path, fetch_bytes=source.fetch)
    for name in (None, "", "None", " NONE "):
        assert assets.rune_icon_url("poe2", name) is None
    assert assets.rune_icon_url("poe1", "Legacy of Mjolner") is None
    assert source.calls == []
    assert (
        assets.rune_icon_url("poe2", " Legacy of Mjolner ")
        == f"/api/item-assets/poe2/image/{art}.webp"
    )
    assert assets.rune_icon_url("poe2", "Unpublished Rune") is None
    assert assets.rune_icon_url("poe2", "Leather Belt") is None


def test_cold_unavailable_catalogues_retry_on_a_bounded_schedule(
    tmp_path: Path,
) -> None:
    source = _Source()
    source.unavailable.update({"base_items.min.json", "uniques.min.json"})
    assets = ItemAssets(tmp_path, fetch_bytes=source.fetch)
    for _ in range(3):
        assert assets.icon_url("poe1", {"name": "Leather Belt"}) is None
    assert len(source.calls) == 2
    assert not (tmp_path / "poe1_icons.json").exists()


@pytest.mark.parametrize(
    "path",
    (
        "https://repoe-fork.github.io/Art/2DItems/Belts/item.webp",
        "/Art/2DItems/Belts/item.webp",
        "Art/2DItems/../Belts/item.webp",
        "Art/2DItems/Belts/..%2Fitem.webp",
        "Art/2DItems/Belts//item.webp",
        "Art/2DItems/Belts\\Inner/item.webp",
        "Art/2DItems/Belts/item.webp?or=svg",
        "Art/2DItems/Belts/item.svg",
        "Art/Other/Belts/item.webp",
    ),
)
def test_image_rejects_untrusted_paths_before_fetch(tmp_path: Path, path: str) -> None:
    source = _Source()
    with pytest.raises(InvalidItemAssetPath):
        ItemAssets(tmp_path, fetch_bytes=source.fetch).get_image("poe1", path)
    assert not source.calls


def test_caches_valid_webp_once_across_concurrent_requests(tmp_path: Path) -> None:
    source = _Source()
    relative = _UNIQUE.removesuffix(".dds") + ".webp"
    assets = ItemAssets(tmp_path, fetch_bytes=source.fetch)
    with ThreadPoolExecutor(max_workers=4) as workers:
        paths = list(
            workers.map(lambda _: assets.get_image("poe2", relative), range(4))
        )
    assert paths == [paths[0]] * 4
    assert paths[0].is_relative_to(tmp_path / "poe2" / "cache")
    assert paths[0].read_bytes() == _WEBP
    assert (
        ItemAssets(tmp_path, fetch_bytes=source.fetch).get_image("poe2", relative)
        == paths[0]
    )
    assert source.calls == ["poe2/Art/2DItems/Belts/Researcher%27s%20Belt.webp"]


def test_rejects_non_webp_and_does_not_publish_it(tmp_path: Path) -> None:
    source = _Source()
    source.image = b"<html>Not an image</html>"
    assets = ItemAssets(tmp_path, fetch_bytes=source.fetch)
    with pytest.raises(ItemAssetUnavailable, match="valid WebP"):
        assets.get_image("poe1", "Art/2DItems/Belts/Leather.webp")
    assert not tuple(tmp_path.glob("**/*.webp"))


def test_bundled_client_icon_pack_fills_missing_items_gems_and_granted_skills(
    tmp_path: Path,
) -> None:
    """번들된 GGPK 클라이언트 아이콘 ZIP이 누락 아이템·1.0 신규 젬·부여 스킬·BlankGem을 로컬 서빙으로 채운다."""
    bundled_dir = tmp_path / "bundled"
    bundled_dir.mkdir()
    base_rel = "Art/2DItems/Armours/BodyArmours/AsceticGarb.webp"
    base_lv51_rel = "Art/2DItems/Armours/BodyArmours/AsceticGarbAlt.webp"
    unique_rel = "Art/2DItems/Weapons/OneHandWeapons/Sceptres/Uniques/GuidingPalm.webp"
    unique_fire_rel = (
        "Art/2DItems/Weapons/OneHandWeapons/Sceptres/Uniques/GuidingPalmFire.webp"
    )
    gem_rel = "Art/2DItems/Gems/New/FireTrapSkillGem.webp"
    skill_rel = "Art/Textures/Interface/2D/2DArt/SkillIcons/AssassinsMark.webp"
    buff_rel = "Art/2DArt/BuffIcons/consecrated.webp"
    mace_2h_rel = "Art/Textures/Interface/2D/2DArt/SkillIcons/MaceStrike2H.webp"
    blank_override_rel = "Art/2DItems/Gems/New/CoilingBoltsReal.webp"
    rune_rel = "Art/2DItems/Currency/Expedition2/WorthyFoeRune.webp"
    manifest = {
        "schemaVersion": 1,
        "game": "poe2",
        "targetGameVersion": "1.0.0",
        "source": "client_ggpk",
        "bases": {
            "ascetic garb": base_rel,
            "ascetic garb (level 51)": base_lv51_rel,
        },
        "uniques": {
            "guiding palm": unique_rel,
            "guiding palm (fire)": unique_fire_rel,
        },
        "gems": {
            "fire trap": gem_rel,
            "coiling bolts": blank_override_rel,
        },
        "skills": {
            "assassin's mark": skill_rel,
            "consecrate": buff_rel,
        },
        "byId": {
            "items": {
                "base--ascetic-garb-level-51": base_lv51_rel,
                "guiding-palm": unique_rel,
            },
            "gems": {"mace-strike--2h": mace_2h_rel},
            "socketables": {"rune--legacy-of-a-worthy-foe": rune_rel},
        },
        "runes": {"legacy of a worthy foe": rune_rel},
    }
    with ZipFile(bundled_dir / "poe2_client_icons_1_0.zip", "w", ZIP_STORED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest).encode("utf-8"))
        for rel in (
            base_rel,
            base_lv51_rel,
            unique_rel,
            unique_fire_rel,
            gem_rel,
            skill_rel,
            buff_rel,
            mace_2h_rel,
            blank_override_rel,
            rune_rel,
        ):
            zf.writestr(rel, _WEBP)

    source = _Source()
    source.bases["coiling"] = _row("Coiling Bolts", "Art/2DItems/Gems/New/BlankGem.dds")
    assets = ItemAssets(
        tmp_path / "cache", fetch_bytes=source.fetch, bundled_dir=bundled_dir
    )

    # 괄호 변형이 붙은 베이스명과 누락 유니크, byId·craftBase 변형 우선 조회까지 모두 해석된다.
    assert (
        assets.icon_url(
            "poe2",
            {
                "rarity": "NORMAL",
                "name": "Ascetic Garb (Level 45)",
                "baseName": "Ascetic Garb",
            },
        )
        == f"/api/item-assets/poe2/image/{base_rel}"
    )
    assert (
        assets.icon_url(
            "poe2",
            {
                "dbId": "base--ascetic-garb-level-51",
                "rarity": "NORMAL",
                "name": "Ascetic Garb (Level 51)",
                "baseName": "Ascetic Garb",
            },
        )
        == f"/api/item-assets/poe2/image/{base_lv51_rel}"
    )
    assert (
        assets.icon_url(
            "poe2",
            {
                "rarity": "RARE",
                "name": "Custom Coat",
                "baseName": "Ascetic Garb",
                "craftBase": "Ascetic Garb (Level 51)",
            },
        )
        == f"/api/item-assets/poe2/image/{base_lv51_rel}"
    )
    assert (
        assets.icon_url(
            "poe2",
            {"rarity": "UNIQUE", "title": "Guiding Palm", "baseName": "Shrine Sceptre"},
        )
        == f"/api/item-assets/poe2/image/{unique_rel}"
    )
    assert (
        assets.icon_url(
            "poe2",
            {
                "dbId": "guiding-palm",
                "rarity": "UNIQUE",
                "title": "Guiding Palm",
                "baseName": "Shrine Sceptre",
                "variant": "Fire (Pre 0.2.1)",
            },
        )
        == f"/api/item-assets/poe2/image/{unique_fire_rel}"
    )
    # 1.0 신규 물리 젬, BlankGem 치환, byId 동명 변형 스킬, BuffIcons 경로
    assert (
        assets.gem_icon_url("poe2", {"name": "Fire Trap", "support": False})
        == f"/api/item-assets/poe2/image/{gem_rel}"
    )
    assert (
        assets.gem_icon_url("poe2", {"name": "Coiling Bolts", "support": False})
        == f"/api/item-assets/poe2/image/{blank_override_rel}"
    )
    assert (
        assets.gem_icon_url(
            "poe2", {"dbId": "mace-strike--2h", "name": "Mace Strike", "fromItem": True}
        )
        == f"/api/item-assets/poe2/image/{mace_2h_rel}"
    )
    # 전직 부여 스킬(fromTree) 및 BuffIcons는 RePoE 호출 없이 번들에서 반환한다.
    calls_before = list(source.calls)
    assert (
        assets.gem_icon_url("poe2", {"name": "Assassin's Mark", "fromTree": True})
        == f"/api/item-assets/poe2/image/{skill_rel}"
    )
    assert (
        assets.gem_icon_url("poe2", {"name": "Consecrate", "fromTree": True})
        == f"/api/item-assets/poe2/image/{buff_rel}"
    )
    assert source.calls == calls_before

    # get_image는 원격 RePoE 호출 없이 ZIP에서 바로 캐시로 꺼내 서빙한다.
    assert assets.get_image("poe2", skill_rel).read_bytes() == _WEBP
    assert assets.get_image("poe2", buff_rel).read_bytes() == _WEBP
    assert source.calls == calls_before

    # 번들 소켓 룬(byId.socketables + runes) 및 원격 카탈로그 로드 건수 확인
    assert (
        assets.rune_icon_url(
            "poe2", "Legacy of a Worthy Foe", db_id="rune--legacy-of-a-worthy-foe"
        )
        == f"/api/item-assets/poe2/image/{rune_rel}"
    )
    counts = assets.catalogue_counts("poe2")
    assert counts["bases"] > 0 and counts["uniques"] > 0

    # 번들에 없는 SkillIcons 경로는 RePoE로 우회하지 않고 404(ItemAssetNotFound)로 거절한다.
    with pytest.raises(ItemAssetNotFound):
        assets.get_image(
            "poe2", "Art/Textures/Interface/2D/2DArt/SkillIcons/MissingSkill.webp"
        )
    assert source.calls == calls_before
