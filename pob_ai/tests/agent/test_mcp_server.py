"""The MCP server, reached the way a client reaches it: as a child process over stdio."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable, TypeVar

import mcp.types as types
import pytest
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from pob_ai.agent import INSTRUCTIONS
from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.search import balanced_goal

from .. import real_characters
from ..helpers import spell_synergy_seed
from .conftest import ARC

Result = TypeVar("Result")


def converse(
    repo_root: Path,
    out_dir: Path,
    conversation: Callable[[ClientSession, types.InitializeResult], Awaitable[Result]],
) -> Result:
    """Start the server as `.mcp.json` does, hold one session with it, and shut it down."""

    async def main() -> Result:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "pob_ai.agent"],
            cwd=str(repo_root),
            env={**os.environ, "POB_AI_OUT": str(out_dir)},
        )
        async with stdio_client(parameters) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                return await conversation(session, await session.initialize())

    return asyncio.run(main())


def answer(result: types.CallToolResult) -> Any:
    """What a tool answered: the parsed JSON, or the error text."""
    (content,) = result.content
    assert isinstance(content, types.TextContent)
    return content.text if result.isError else json.loads(content.text)


def test_server_introduces_itself_with_instructions_tools_and_a_prompt(
    repo_root: Path, tmp_path: Path
) -> None:
    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        assert initialized.serverInfo.name == "pob-ai"
        assert initialized.instructions == INSTRUCTIONS

        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert len(tools) >= 20
        assert len(INSTRUCTIONS) < 4096
        assert all(len(tool.description or "") < 4096 for tool in tools.values())
        for tool in tools.values():
            assert len(tool.model_dump_json(by_alias=True, exclude_none=True)) < 4096, (
                tool.name
            )
        matrix = Draft202012Validator(tools["run_ascendancy_matrix"].inputSchema)
        item = {"craft": {"base": "Iron Ring", "prefixes": [{"mod": "IncreasedLife"}]}}
        assert matrix.is_valid(
            {
                "endgame": True,
                "core_items": {"Ring 1": item},
                "variants": [{"name": "Ring", "items": {"Ring 2": item}}],
            }
        )
        assert not matrix.is_valid({"endgame": "true"})
        assert not matrix.is_valid(
            {"core_items": {"Ring 1": {"raw": "a", "unique": "b"}}}
        )
        assert not matrix.is_valid(
            {
                "variants": [
                    {"name": "Ring", "items": {"Ring 1": {"craft": {"base": ""}}}}
                ]
            }
        )
        for name in ("search_build", "improve_build"):
            assert tools[name].inputSchema["properties"]["endgame"]["type"] == "boolean"
        assert tools["start_build"].inputSchema["required"] == [
            "class_name",
            "ascendancy",
            "level",
            "main_skill",
        ]
        read_only = {
            name
            for name, tool in tools.items()
            if tool.annotations and tool.annotations.readOnlyHint
        }
        assert {
            "find_gems",
            "find_interactions",
            "build_report",
            "search_status",
            "compare",
        } <= read_only
        assert (
            not {"start_build", "equip_item", "search_build", "export_build"}
            & read_only
        )

        (prompt,) = (await session.list_prompts()).prompts
        assert prompt.name == "design_build"
        asked = await session.get_prompt(
            "design_build", {"request": "a tanky Arc witch"}
        )
        (message,) = asked.messages
        assert isinstance(message.content, types.TextContent)
        assert "a tanky Arc witch" in message.content.text

    converse(repo_root, tmp_path, conversation)


def test_companion_job_publishes_both_desktop_codes(
    repo_root: Path, tmp_path: Path
) -> None:
    async def conversation(session: ClientSession, _: types.InitializeResult) -> None:
        started = answer(
            await session.call_tool(
                "optimize_companion", {"build": "duo", "max_trials": 1}
            )
        )
        assert started == {"state": "running", "build": "duo"}
        status = answer(
            await session.call_tool(
                "search_status", {"build": "duo", "wait_seconds": 50}
            )
        )
        assert status["state"] == "finished", status
        pair = status["companion"]
        assert pair["permanentLessDamage"] is None and pair["sustainable"]
        for actor in ("leader", "mercenary"):
            assert (
                Path(pair[actor + "File"]).read_text("ascii") == pair[actor + "_code"]
            )
        assert (
            json.loads(Path(pair["reportFile"]).read_text("utf-8"))["score"]
            == pair["score"]
        )

    converse(repo_root, tmp_path, conversation)


def test_alternate_variants_and_flask_upkeep_over_stdio(
    repo_root: Path, tmp_path: Path
) -> None:
    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        tools = {
            tool.name: Draft202012Validator(tool.inputSchema)
            for tool in (await session.list_tools()).tools
        }
        for source in ("unique", "raw"):
            item = {
                source: "The Covetous Dark",
                "alt_variants": ["Incarnation of Dread: Random Shrine"],
            }
            idea = {"name": "Claw", "items": {"Weapon 1": item}}
            assert tools["try_idea"].is_valid({"idea": idea})
            assert tools["run_portfolio"].is_valid(
                {"archetypes": [{"name": "Baseline"}, idea]}
            )
            invalid = {
                "name": "Claw",
                "items": {"Weapon 1": {**item, "alt_variants": [1]}},
            }
            assert not tools["try_idea"].is_valid({"idea": invalid})
            assert not tools["run_portfolio"].is_valid(
                {"archetypes": [{"name": "Baseline"}, invalid]}
            )

        title = "The Covetous Dark"
        (unique,) = answer(await session.call_tool("find_uniques", {"query": title}))[
            "uniques"
        ]
        primary, secondary = (
            "Shaper: +1 Projectile",
            "Incarnation of Dread: Random Shrine",
        )
        assert unique["altVariantSlots"] == 1 and {primary, secondary} <= set(
            unique["variants"]
        )
        answer(
            await session.call_tool(
                "start_build", {**ARC, "level": 90, "main_skill": {"gems": ["Spark"]}}
            )
        )
        claw = {
            "slot": "Weapon 1",
            "unique": title,
            "variant": primary,
            "alt_variants": [secondary],
        }
        predicted = answer(
            await session.call_tool(
                "compare", {"changes": [{"item": claw}], "stats": ["ProjectileCount"]}
            )
        )
        equipped = answer(await session.call_tool("equip_item", claw))
        assert (equipped["variant"], equipped["altVariants"]) == (primary, [secondary])
        assert any("Gain a random Shrine Buff" in mod for mod in equipped["mods"])
        actual = answer(
            await session.call_tool("get_stats", {"names": ["ProjectileCount"]})
        )["stats"]
        assert actual == predicted["changes"][0]["stats"]
        assert (
            actual["ProjectileCount"]
            == predicted["asItIs"]["stats"]["ProjectileCount"] + 1
        )

        answer(
            await session.call_tool(
                "equip_item", {"slot": "Belt", "unique": "The Tides of Time"}
            )
        )
        flask = answer(
            await session.call_tool(
                "equip_item",
                {
                    "slot": "Flask 1",
                    "unique": "Coruscating Elixir",
                    "flask_in_use": True,
                },
            )
        )
        names = ["Flask1MinUptime", "Flask1AvgUptime"]
        stats = answer(await session.call_tool("get_stats", {"names": names}))["stats"]
        slots = answer(await session.call_tool("list_slots", {}))["equipment"]
        equipped_slot = next(row for row in slots if row["slot"] == "Flask 1")
        assert 0 < stats[names[0]] <= stats[names[1]] <= 100
        for row in (flask, equipped_slot):
            assert (row["minUptime"], row["avgUptime"]) == (
                stats[names[0]],
                stats[names[1]],
            )
            assert row["flaskSustained"] == (stats[names[0]] == 100)
        removed = answer(
            await session.call_tool(
                "compare",
                {
                    "changes": [{"item": {"slot": "Flask 1", "remove": True}}],
                    "stats": names,
                },
            )
        )
        assert removed["changes"][0]["stats"] == dict.fromkeys(names, 0)
        assert removed["asItIs"]["stats"] == stats

        refused = await session.call_tool(
            "equip_item",
            {"slot": "Flask 1", "unique": "Headhunter", "flask_in_use": False},
        )
        assert refused.isError and "invalid_slot" in answer(refused)
        slots = answer(await session.call_tool("list_slots", {}))["equipment"]
        assert next(row for row in slots if row["slot"] == "Flask 1") == equipped_slot

    converse(repo_root, tmp_path, conversation)


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="PoE2 checkout required",
)
def test_poe2_jewel_equip_reports_native_effects_over_stdio(
    repo_root: Path, tmp_path: Path
) -> None:
    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        async def call(name: str, arguments: dict[str, Any]) -> Any:
            result = await session.call_tool(name, arguments)
            assert not result.isError, answer(result)
            return answer(result)

        await call(
            "start_build",
            {
                "game": "poe2",
                "class_name": "Sorceress",
                "ascendancy": "Stormweaver",
                "level": 90,
                "main_skill": {"gems": ["Spark"]},
            },
        )
        sockets = await call("find_passives", {"game": "poe2", "types": ["Socket"]})
        node = next(row for row in sockets["passives"] if row["name"] == "Jewel Socket")
        slot = f"Jewel {node['id']}"
        await call("allocate_passive", {"passive": node["id"]})
        mega = await call(
            "equip_item",
            {
                "slot": slot,
                "unique": "Megalomaniac",
                "variant": "Ruin",
                "alt_variants": ["Abasement", "Adaptable Assault"],
            },
        )
        granted = {row["name"] for row in mega["grantedPassives"]}
        assert granted == {"Ruin", "Abasement", "Adaptable Assault"}
        assert set(mega["mods"]) == {f"Allocates {name}" for name in granted}
        assert "jewelRadius" not in mega

        voices = await call(
            "equip_item",
            {"slot": slot, "unique": "Voices", "variant": "2 Sinister Sockets"},
        )
        allocated = {row["id"] for row in voices["grantedPassives"]}
        assert len(allocated) == 2
        assert allocated <= set(voices["allocated"])
        removed = await call("unequip_item", {"slot": slot})
        assert allocated <= set(removed["deallocated"])

        radius_item = await call(
            "equip_item",
            {"slot": slot, "unique": "From Nothing", "variant": "Blood Magic"},
        )
        radius = radius_item["jewelRadius"]
        assert radius["nodeId"] != node["id"] and radius["active"]
        assert 0 <= radius["inner"] < radius["outer"] and radius["allocatableCount"] > 0
        assert "grantedPassives" not in radius_item

        emerald = await call(
            "equip_item",
            {"slot": slot, "unique": "Grand Spectrum", "unique_base": "Emerald"},
        )
        assert emerald["item"] == "Grand Spectrum, Emerald"
        assert any("increased Spirit" in mod for mod in emerald["mods"])

        groups = {"1": 3, "2": 6}
        armour = await call(
            "equip_item",
            {
                "slot": "Body Armour",
                "unique": "Atziri's Splendour",
                "variant_groups": groups,
            },
        )
        assert armour["variantGroups"] == groups
        assert any(mod.endswith("also Boots") for mod in armour["mods"])

    converse(repo_root, tmp_path, conversation)


def test_discovery_can_start_without_a_character_over_stdio(
    repo_root: Path, tmp_path: Path
) -> None:
    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        overview = answer(await session.call_tool("find_interactions", {}))
        assert isinstance(overview, dict) and overview["mode"] == "overview"
        korean = answer(
            await session.call_tool(
                "find_interactions", {"query": "방어도", "limit": 2}
            )
        )
        english = answer(
            await session.call_tool(
                "find_interactions", {"query": "armour", "limit": 2}
            )
        )
        assert (
            korean["evidence"] == english["evidence"] and len(korean["evidence"]) == 2
        )
        assert (await session.call_tool("build_report", {})).isError
        # Take a discovered delivery method through the real build entry point.
        spell = answer(
            await session.call_tool(
                "find_interactions", {"query": "Arc", "kind": "skill", "limit": 1}
            )
        )["evidence"][0]
        totem = answer(
            await session.call_tool(
                "find_interactions",
                {"query": "Spell Totem", "kind": "support", "limit": 1},
            )
        )["evidence"][0]
        assert {"Spell", "Totemable"} <= set(spell["skillTypes"])
        started = answer(
            await session.call_tool(
                "start_build",
                {**ARC, "main_skill": {"gems": [spell["name"], totem["name"]]}},
            )
        )
        assert started["mainSkill"] == "Arc" and started["stats"]["CombinedDPS"] > 0

    converse(repo_root, tmp_path, conversation)


def test_synthesized_archetype_and_goal_replay_over_stdio(
    engine: Engine, repo_root: Path, tmp_path: Path
) -> None:
    spell_synergy_seed(engine)
    code = engine.export_code()

    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        loaded = await session.call_tool("load_build", {"code": code})
        assert not loaded.isError
        survey = answer(
            await session.call_tool(
                "synthesize_synergies",
                {
                    "query": "low life",
                    "max_probes": 16,
                    "goal": {
                        "maximize": {"CombinedDPS": 1, "TotalEHP": 0.5},
                        "without": [r.label for r in balanced_goal().requirements],
                    },
                },
            )
        )
        assert isinstance(survey, dict), survey
        bundle = next(b for b in survey["bundles"] if b["sustainedFlasks"])
        assert (
            bundle["synergyExcess"] > 0
            and bundle["pieceGains"]["Coruscating Elixir"] == 0
        )
        started = answer(
            await session.call_tool(
                "run_portfolio",
                {
                    "archetypes": [{"name": "Seed"}, bundle["archetype"]],
                    "goal": bundle["goal"],
                    "parts": ["supports"],
                    "links": 1,
                    "rounds": 1,
                },
            )
        )
        assert isinstance(started, dict) and started["state"] == "running", started
        status = answer(await session.call_tool("search_status", {"wait_seconds": 50}))
        assert status["state"] == "finished", status
        assert status["portfolio"]["winner"] == bundle["archetype"]["name"]

    converse(repo_root, tmp_path, conversation)


def test_compare_previews_linked_reservation_without_changing_existing_groups(
    repo_root: Path, tmp_path: Path
) -> None:
    async def conversation(session: ClientSession, _: types.InitializeResult) -> None:
        answer(await session.call_tool("start_build", ARC))
        names = ["LifeUnreserved", "ManaUnreserved"]
        proposed = {
            "gems": [
                {"name": "Herald of Thunder", "level": 1},
                {"name": "Arrogance", "level": 1},
            ]
        }
        comparison = answer(
            await session.call_tool(
                "compare", {"changes": [{"add_group": proposed}], "stats": names}
            )
        )
        before, after = comparison["asItIs"]["stats"], comparison["changes"][0]["stats"]
        assert (
            after["LifeUnreserved"] < before["LifeUnreserved"]
            and after["ManaUnreserved"] == before["ManaUnreserved"]
        )
        assert (
            answer(await session.call_tool("get_stats", {"names": names}))["stats"]
            == before
        )

    converse(repo_root, tmp_path, conversation)


def test_import_locks_diagnosis_and_failed_replacement_over_stdio(
    repo_root: Path, tmp_path: Path, witch: Engine
) -> None:
    witch.set_config({"usePowerCharges": True})
    witch.set_skills(
        [{"slot": "Body Armour", "gems": [{"name": "Arc"}, {"name": "Spell Totem"}]}]
    )
    xml = witch.save_xml()
    changed_config = witch.get_config()["changed"]

    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        assert (
            tools["diagnose_build"].annotations
            and tools["diagnose_build"].annotations.readOnlyHint
        )
        code = real_characters.code(real_characters.RIGHTEOUS_FIRE)
        loaded = answer(await session.call_tool("load_build", {"code": code}))
        assert loaded["mainSkill"] == "Righteous Fire"
        assert "Boots" in loaded["pinnedSlots"] and 39713 in loaded["pinnedPassives"]
        failed = await session.call_tool("load_build", {"xml": "<incomplete"})
        assert failed.isError
        report = answer(await session.call_tool("diagnose_build", {"limit": 3}))
        assert report["summary"]["mainSkill"]["name"] == loaded["mainSkill"]
        assert len(report["sensitivity"]["offence"]) <= 3
        assert len(report["branch_audit"]["weakest"]) <= 3
        assert (
            await session.call_tool("load_build", {"code": code, "xml": "<foo/>"})
        ).isError
        assert (
            await session.call_tool(
                "load_build", {"build": "bad", "code": "not-a-build"}
            )
        ).isError
        builds = answer(await session.call_tool("list_builds", {}))
        assert [entry["build"] for entry in builds["builds"]] == ["main"]
        totem = answer(await session.call_tool("load_build", {"xml": xml}))
        assert totem["mainSkill"] == "Arc" and totem["keptGems"] == ["Spell Totem"]
        assert "Boots" not in totem["pinnedSlots"]
        assert (await session.call_tool("load_build", {"code": "broken"})).isError
        saved = answer(await session.call_tool("build_report", {}))
        assert saved["config"] == changed_config
        search = answer(
            await session.call_tool(
                "search_build", {"parts": ["supports"], "links": 2, "rounds": 1}
            )
        )
        assert search["leftAlone"]["keptGems"] == ["Spell Totem"]
        finished = answer(
            await session.call_tool("search_status", {"wait_seconds": 30})
        )
        assert finished["state"] == "finished"
        assert any(
            gem.startswith("Spell Totem ")
            for gem in finished["report"]["skills"]["main"]["gems"]
        )
        free = answer(
            await session.call_tool("load_build", {"xml": xml, "lock_core": False})
        )
        assert free["pinnedSlots"] == free["pinnedPassives"] == free["keptGems"] == []

    converse(repo_root, tmp_path, conversation)


def test_build_is_set_up_inspected_and_exported_over_the_protocol(
    repo_root: Path, tmp_path: Path
) -> None:
    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        classes = answer(await session.call_tool("list_classes", {}))
        assert classes["treeVersion"].startswith("3_")

        # Mistakes come back as error results a model can read, not as broken connections.
        unknown_build = await session.call_tool("build_report", {})
        assert unknown_build.isError and "start_build" in answer(unknown_build)
        bad_arguments = await session.call_tool("find_gems", {"limit": 500})
        assert bad_arguments.isError and "500" in answer(bad_arguments)

        overview = answer(await session.call_tool("start_build", ARC))
        assert overview["mainSkill"] == "Arc" and overview["stats"]["CombinedDPS"] > 0
        belt = answer(
            await session.call_tool(
                "equip_item", {"slot": "Belt", "unique": "Headhunter"}
            )
        )
        assert belt["pinned"] is True

        report = answer(await session.call_tool("build_report", {}))
        assert report["items"][0]["name"] == "Headhunter, Leather Belt"
        assert report["offence"]["CombinedDPS"] == overview["stats"]["CombinedDPS"]

        exported = answer(
            await session.call_tool("export_build", {"file_name": "over-mcp"})
        )
        assert Path(exported["codeFile"]) == tmp_path / "over-mcp.txt"
        assert (tmp_path / "over-mcp.txt").stat().st_size == exported["codeLength"]

    converse(repo_root, tmp_path, conversation)
