"""Read-only update audits, using local files and a pair of real Git repositories."""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

import pytest

from pob_ai.scripts import sync_client_data, sync_client_i18n as i18n
from pob_ai.scripts import watch_game_updates as watch


@pytest.mark.parametrize("signal", ["index", "version", "hashCache", "keywords"])
def test_in_place_update_with_unchanged_archive_mtime(tmp_path: Path, signal: str):
    archive = tmp_path / "Bundles2/_.index.bin"
    archive.parent.mkdir()
    archive.write_bytes(b"old")
    log = tmp_path / "logs/LatestClient.txt"
    log.parent.mkdir()
    log.write_text("poe2_production/tags/1.0.0\n", encoding="utf-8")
    cache = tmp_path / "HashCache.dat"
    cache.write_bytes(b"a")
    export = tmp_path / "pob-ai-i18n/ko.json"
    inputs = i18n.LocalInputs("poe2", archive, export)
    ko, kw = i18n.compile_raw_extraction(
        {
            "gems": {"Arc": "연쇄 번개"},
            "keywords": {
                "shock": {"termEn": "Shock", "definitionEn": "Lightning ailment"}
            },
        },
        "poe2",
    )
    i18n.write_local_exports(tmp_path, "poe2", ko, kw)
    legacy = i18n.client_export_status("poe2", inputs=inputs)
    assert legacy["fingerprintStatus"] == "unverified" and legacy["exportStale"]
    fingerprint = legacy["clientFingerprint"]
    assert fingerprint["indexSha256"] == sha256(b"old").hexdigest()
    i18n.write_local_exports(tmp_path, "poe2", ko, kw, client_fingerprint=fingerprint)
    before = i18n.client_export_status("poe2", inputs=inputs)
    assert before["fingerprintStatus"] == "current"
    assert not before["exportStale"] and not before["keywordsExportStale"]
    if signal == "index":
        archive.write_bytes(b"new")
        os.utime(
            archive, ns=(archive.stat().st_atime_ns, fingerprint["archiveMtimeNs"])
        )
    elif signal == "version":
        with log.open("a", encoding="utf-8") as stream:
            stream.write("poe2_production/tags/1.0.0b\n")
    elif signal == "hashCache":
        os.utime(
            cache,
            ns=(cache.stat().st_atime_ns, cache.stat().st_mtime_ns + 2_000_000_000),
        )
    else:
        (export.parent / "keywords_ko.json").write_bytes(b"{}")
    after = i18n.client_export_status("poe2", inputs=inputs)
    assert after["clientFingerprint"]["archiveMtimeNs"] == fingerprint["archiveMtimeNs"]
    assert after["clientFingerprint"]["archiveSize"] == fingerprint["archiveSize"]
    assert after["fingerprintStatus"] == "changed"
    assert after["exportStale"] is (signal != "keywords")
    assert after["keywordsExportStale"]
    if signal == "version":
        assert after["clientFingerprint"]["latestClient"] == "1.0.0b"


def test_gem_cache_is_bound_to_its_own_extraction(tmp_path: Path):
    fp = {"indexSha256": "a", "archiveMtimeNs": 1, "hashCacheMtimeNs": None}
    cache = tmp_path / "raw_poe2_gems.json"
    cache.write_bytes(b"{}")
    assert sync_client_data._gem_cache_status(tmp_path, fp) == "unverified"
    watch.runtime.write_json(
        tmp_path / "raw_poe2_gems.fingerprint.json",
        {
            "clientFingerprint": fp,
            "clientExtractionSha256": sha256(cache.read_bytes()).hexdigest(),
        },
    )
    assert sync_client_data._gem_cache_status(tmp_path, fp) == "current"
    assert (
        sync_client_data._gem_cache_status(tmp_path, dict(fp, indexSha256="b"))
        == "changed"
    )
    cache.write_bytes(b'{"other":true}')
    assert sync_client_data._gem_cache_status(tmp_path, fp) == "changed"


def test_generated_items_aliases_and_same_title_different_base(tmp_path: Path):
    folder = tmp_path / "Uniques"
    (folder / "Special").mkdir(parents=True)
    (folder / "Special/Generated.lua").write_text(
        'local ignore = {"Other","Ring"}\nlocal prism = {"Prism of Belief", "Diamond", "Source: Drop"}\n'
        'table.insert(data.uniques.generated, table.concat(prism, "\\n"))',
        encoding="utf-8",
    )
    (folder / "dagger.lua").write_text(
        "return {[[\nRarity: Unique\nWinter's Bite\nGlass Shank\n]],[[Other\nRuby\n]]}",
        encoding="utf-8",
    )
    overlay = tmp_path / "overlay.lua"
    overlay.write_text(
        """return {
        {title = "Winter's Bite", base = "Glass Shank"},
        {title = "Other", base = "Ring"},
        {title = "Prism of Belief", base = "Diamond"},
    }""",
        encoding="utf-8",
    )
    assert watch.retired_uniques(watch.overlay_entries(overlay), folder) == [
        "Prism of Belief / Diamond",
        "Winter's Bite / Glass Shank",
    ]
    tables = {
        "Words": [
            {"Wordlist": 6, "Text": a, "Text2": b}
            for a, b in [
                ("Prism of Belief", "Prism of Belief"),
                ("Brynabas", "Byrnabas"),
                ("Kingsguard", "The Biting Gale"),
                ("Mjölner", "Mjölner"),
                ("New", "New"),
                ("Alternate", "Alternate"),
                ("Unused", "Unused"),
            ]
        ],
        "UniqueStashLayout": [
            {"WordsKey": i, "IsAlternateArt": i == 5} for i in [0, 1, 2, 3, 4, 4, 5]
        ],
    }
    items = [
        {"kind": "unique", "name": s}
        for s in ("Prism of Belief", "Byrnabas", "Kingsguard", "Mjolner")
    ]
    info = watch.unique_gaps(tables, items, {"Kingsguard", "Caged Mammoth"})
    assert info["total"] == 5 and info["missing"] == ["Caged Mammoth", "New"]
    assert info["outsideStash"] == ["Caged Mammoth"]


def test_only_equipment_and_obtainable_typed_gem_candidates_alert():
    base = {"Id": "Metadata/Items/Blade", "Name": "Energy Blade", "ItemClass": 0}
    items = [
        base,
        dict(base, Id="Metadata/Items/New", Name="New Sword"),
        dict(base, Id="Metadata/Items/Test", Name="[DNT] Test Sword"),
    ]
    tables = {"BaseItemTypes": items, "ItemClasses": [{"Id": "One Hand Sword"}]}
    db = {"items": [], "hiddenBases": [{"baseName": "Energy Blade One Handed"}]}
    result = watch.base_gaps(tables, db, {base["Id"].casefold()})
    assert result["missing"] == ["New Sword (Metadata/Items/New)"]

    names = ["New", "Unavailable", "Oisín", "Lineage", "Internal", "Old"]
    tables = {
        "ItemClasses": [
            {"Id": v}
            for v in (
                "Support Skill Gem",
                "UncutSupportGemStackable",
                "UncutSkillGemStackable",
            )
        ],
        "UncutGemTiers": [
            {"BaseItemTypes": 0, "ItemClass": v, "Tier": 1} for v in (1, 2)
        ],
        "BaseItemTypes": [
            {
                "Id": "Metadata/Items/Gems/" + name,
                "Name": name,
                "ItemClass": 0,
                "DropLevel": 1,
            }
            for name in names
        ],
        "SkillGems": [
            {
                "BaseItemType": i,
                "CraftingLevel": 1,
                "CraftingTypes": [] if i in (1, 3) else [0],
                "GemEffects": [i],
            }
            for i in range(len(names))
        ],
        "GemEffects": [
            {
                "Id": name,
                "GrantedEffect": i,
                "SupportText": "DNT-UNUSED" if i == 4 else "Text",
            }
            for i, name in enumerate(names)
        ],
        "GrantedEffects": [
            {"Id": name, "IsSupport": True, "ActiveSkill": None} for name in names
        ],
        "Characters": [{"Name": "Witch"}],
        "SkillCraftingData": [{"Character": 0}],
        "SupportGems": [{"SkillGem": 3, "IsLineage": True}],
    }
    known = [{"name": "Oisin", "support": True}, {"name": "New", "support": False}]
    identities = [watch.gems.PobIdentity("Renamed", True, "legacy", "Old")]
    result = watch.gem_gaps(tables, known, identities, {"Witch"})
    assert result == {
        "total": 4,
        "missing": [
            "Lineage (Metadata/Items/Gems/Lineage)",
            "New (Metadata/Items/Gems/New)",
        ],
    }


def _row(*, gaps=None, version="1.0.0", git=None):
    return {
        "client": {
            "clientFingerprint": {"latestClient": version},
            "fingerprintStatus": "current",
        },
        "upstream": git
        or {
            "head": "a",
            "local": "a",
            "ref": "origin/dev",
            "remote": None,
            "pending": False,
        },
        "gaps": gaps or {},
        "errors": {},
    }


def test_alerts_track_new_identities_and_patch_changes(tmp_path: Path):
    def run(gaps=None, *, version="1.0.0", delta=True):
        return watch.save_report(
            {"poe2": _row(gaps=gaps, version=version)},
            tmp_path,
            offline=True,
            delta_only=delta,
        )

    assert run()["exitCode"] == 0
    assert run({"uniques": ["One"]})["exitCode"] == 2
    assert run({"uniques": ["One"]})["exitCode"] == 0
    assert run({"uniques": ["One"]}, delta=False)["exitCode"] == 2
    replacement = run({"uniques": ["Two"]})
    assert replacement["exitCode"] == 2
    change = replacement["games"]["poe2"]["delta"]
    assert change["added"] == {"uniques": ["Two"]}
    assert change["resolved"] == {"uniques": ["One"]}
    assert run()["exitCode"] == 0
    patch = run(version="1.0.0b")
    assert patch["exitCode"] == 2
    assert patch["games"]["poe2"]["delta"]["clientFields"] == ["latestClient"]
    assert (
        json.loads((tmp_path / "latest_report.json").read_text(encoding="utf-8"))
        == patch
    )
    assert "1.0.0b" in (tmp_path / "latest_report.md").read_text(encoding="utf-8")


def test_other_games_and_last_good_state_survive_partial_runs(tmp_path: Path):
    def save(rows):
        return watch.save_report(rows, tmp_path, offline=True, delta_only=True)

    save({"poe1": _row()})
    save({"poe2": _row()})
    state = tmp_path / "last_state.json"
    before = state.read_bytes()
    assert set(json.loads(before)) == {"poe1", "poe2"}
    result = save(
        {"poe2": _row(version="1.0.0b"), "poe1": {"errors": {"client": "missing"}}}
    )
    assert result["exitCode"] == 1 and state.read_bytes() == before
    state.write_bytes(b"not JSON")
    assert save({"poe2": _row()})["exitCode"] == 1
    assert state.read_bytes() == b"not JSON"


def test_git_remote_check_never_fetches_or_alerts_again_after_offline(tmp_path: Path):
    original = tmp_path / "original"
    fork = tmp_path / "fork"

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                *args,
            ],
            cwd=tmp_path,
            encoding="utf-8",
        ).strip()

    git("init", "-q", "-b", "dev", str(original))
    git("-C", str(original), "commit", "-q", "--allow-empty", "-m", "base")
    git("clone", "-q", str(original), str(fork))
    git("-C", str(fork), "commit", "-q", "--allow-empty", "-m", "local")
    git("-C", str(original), "commit", "-q", "--allow-empty", "-m", "patch")
    local = watch.upstream_status(fork, "origin", offline=True)
    assert not local["pending"] and local["remote"] is None
    remote = watch.upstream_status(fork, "origin", offline=False)
    assert remote["remote"] != remote["local"] and remote["pending"]
    assert watch.upstream_status(fork, "origin", offline=True) == local
    assert not (fork / ".git/FETCH_HEAD").exists()
    state, first = watch.delta({}, _row(git=remote))
    assert first["upstream"]
    state, offline = watch.delta(state, _row(git=local))
    assert not offline["upstream"]
    _, again = watch.delta(state, _row(git=remote))
    assert not again["upstream"]
