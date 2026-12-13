"""PoE 2 라운드트립 무결성(Track 1) 및 에이전트 조작성 확장(Track 2) 통합 회귀 테스트."""

from __future__ import annotations

from typing import Iterator

import pytest

from pob_ai.agent import Toolbox, ToolError, create_toolbox
from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.ladder import Corpus
from pob_ai.validate import describe, judge, passes

pytestmark = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="PoB2 체크아웃이 필요합니다.",
)


@pytest.fixture(scope="module")
def poe2_box(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Toolbox]:
    """PoE 2 테스트 전용 Toolbox."""
    out_dir = tmp_path_factory.mktemp("poe2_exported")
    corpus = Corpus(tmp_path_factory.mktemp("poe2_corpus"))
    with create_toolbox(out_dir=out_dir, corpus=corpus) as box:
        yield box


def _start_deadeye(box: Toolbox, build_name: str = "main") -> None:
    box.call(
        "start_build",
        {
            "build": build_name,
            "game": "poe2",
            "class_name": "Ranger",
            "ascendancy": "Deadeye",
            "level": 90,
            "main_skill": {
                "gems": [
                    {"name": "Lightning Arrow", "level": 18},
                    "Elemental Armament I",
                ]
            },
            "other_skills": [
                {"gems": [{"name": "Lightning Rod", "level": 18}]},
                {"gems": [{"name": "Herald of Thunder", "level": 18}]},
                {"gems": [{"name": "Barrage", "level": 18}]},
                {"gems": [{"name": "Orb of Storms", "level": 18}]},
                {"gems": [{"name": "Voltaic Mark", "level": 18}]},
                {"gems": [{"name": "Wind Dancer", "level": 18}]},
            ],
        },
    )
    box.call(
        "equip_item",
        {
            "build": build_name,
            "slot": "Weapon 1",
            "raw": "Rarity: NORMAL\nDualstring Bow",
        },
    )
    box.call(
        "equip_item",
        {
            "build": build_name,
            "slot": "Weapon 1 Swap",
            "raw": "Rarity: NORMAL\nDualstring Bow",
        },
    )


def test_poe2_export_reload_roundtrip_preserves_gem_group_count_and_detects_real_overflow(
    poe2_box: Toolbox,
) -> None:
    """부여 스킬 포함 10개 이상 그룹이라도 일반 그룹이 9개 이하이면 재임포트 후 오경고가 없어야 한다."""
    _start_deadeye(poe2_box, "rt_ok")
    # 패시브 부여 메타 스킬(Called Shots) + 무기 기본 공격 2개 포함 총 10개 그룹, 일반 그룹은 7개.
    poe2_box.call("allocate_passive", {"build": "rt_ok", "passive": 59913})

    exported = poe2_box.call(
        "export_build",
        {
            "build": "rt_ok",
            "file_name": "poe2_roundtrip_ok",
            "include_code": True,
            "verify_roundtrip": True,
        },
    )
    rt = exported["roundtripVerification"]
    assert rt["ok"] is True, rt
    assert rt["groupCount"]["original"] >= 10
    assert rt["groupCount"]["matches"] is True
    assert rt["usedSkillSlots"]["original"] == 7
    assert rt["usedSkillSlots"]["reloaded"] == 7
    assert rt["usedSkillSlots"]["matches"] is True
    assert rt["newBlockingWarnings"] == []
    assert rt["newFindings"] == []
    assert rt["statsDiff"] == {}
    assert "AverageDamage" in rt["checkedStats"]
    assert "FullDPS" in rt["checkedStats"]

    # 실제 일반 젬 그룹이 10개(상한 9 초과)인 경우 진짜 경고는 유지되어야 한다.
    with Engine(game="poe2") as eng:
        eng.import_code(exported["code"], "rt_overflow")
        for extra_skill in ("Freezing Salvo", "Rain of Arrows", "Escape Shot"):
            eng.add_skill_groups([{"gems": [{"name": extra_skill, "level": 18}]}])
        before_skills = eng.get_skills()
        assert before_skills["usedSkillSlots"] == 10
        before_warnings = eng.evaluate(["CombinedDPS"])["warnings"]
        assert any("too many gem groups allocated" in w for w in before_warnings)

        overflow_code = eng.export_code()
        eng.import_code(overflow_code, "rt_overflow_reloaded")
        reloaded_skills = eng.get_skills()
        assert reloaded_skills["usedSkillSlots"] == 10
        reloaded_profile = describe(eng)
        reloaded_findings = judge(reloaded_profile)
        assert not passes(reloaded_findings)
        assert any(
            "too many gem groups allocated" in f.message for f in reloaded_findings
        )
    poe2_box.call("discard_build", {"build": "rt_ok"})


def test_poe2_granted_meta_skill_sockets_compatible_active_and_rejects_invalid(
    poe2_box: Toolbox,
) -> None:
    """PoE 2 부여 메타 스킬(Tree:59913 Called Shots)은 호환 액티브(Sniper's Mark) 소켓·편집·제거를 허용한다."""
    _start_deadeye(poe2_box, "meta_test")
    poe2_box.call("allocate_passive", {"build": "meta_test", "passive": 59913})

    # 메타 스킬 그룹 번호 및 비메타 부여 스킬(Default Attack) 그룹 번호를 코드 재임포트로도 교차 검증.
    exported = poe2_box.call(
        "export_build",
        {"build": "meta_test", "file_name": "meta_probe", "include_code": True},
    )
    with Engine(game="poe2") as eng:
        eng.import_code(exported["code"], "meta_probe")
        groups = eng.get_skills()["groups"]
        called_shots = next(g for g in groups if g.get("source") == "Tree:59913")
        default_attack = next(
            g for g in groups if g.get("source") and g.get("source") != "Tree:59913"
        )
        compat = eng.compatible_supports(called_shots["index"])
        assert compat["acceptsActiveGems"] is True
        assert "Called Shots" in compat.get("metaSupports", [])
        compatible_active_names = {
            row["name"]
            for row in compat.get("compatibleActives", [])
            if row.get("compatible")
        }
        assert "Sniper's Mark" in compatible_active_names
        assert "Lightning Arrow" not in compatible_active_names

        non_meta_compat = eng.compatible_supports(default_attack["index"])
        assert non_meta_compat.get("acceptsActiveGems") is False

    meta_group_index = called_shots["index"]
    non_meta_group_index = default_attack["index"]

    # 1) 호환 액티브 젬(Sniper's Mark) 소켓 연결
    inserted = poe2_box.call(
        "patch_skill_gem",
        {
            "build": "meta_test",
            "group": meta_group_index,
            "index": 2,
            "name": "Sniper's Mark",
            "level": 12,
            "quality": 20,
            "support": False,
        },
    )
    assert inserted["group"]["gems"][1]["name"] == "Sniper's Mark"
    assert inserted["group"]["gems"][1]["support"] is False
    assert inserted["group"]["gems"][1]["level"] == 12
    assert inserted["group"]["gems"][1]["quality"] == 20

    # 2) 제자리 수정(name 생략 -> enabled 토글)
    toggled = poe2_box.call(
        "patch_skill_gem",
        {
            "build": "meta_test",
            "group": meta_group_index,
            "index": 2,
            "enabled": False,
        },
    )
    assert toggled["group"]["gems"][1]["name"] == "Sniper's Mark"
    assert toggled["group"]["gems"][1]["enabled"] is False

    # 3) 라운드트립 후에도 Called Shots 내부 Sniper's Mark 유지 확인
    rt_meta = poe2_box.call(
        "export_build",
        {"build": "meta_test", "file_name": "meta_rt", "verify_roundtrip": True},
    )
    assert rt_meta["roundtripVerification"]["ok"] is True

    # 4) 비호환 액티브(Lightning Arrow)는 메타 스킬에서 거부
    with pytest.raises(ToolError, match="invalid_argument"):
        poe2_box.call(
            "patch_skill_gem",
            {
                "build": "meta_test",
                "group": meta_group_index,
                "index": 3,
                "name": "Lightning Arrow",
                "level": 12,
                "support": False,
            },
        )

    # 5) 비메타 부여 스킬은 여전히 액티브 젬을 거부
    with pytest.raises(ToolError, match="invalid_argument"):
        poe2_box.call(
            "patch_skill_gem",
            {
                "build": "meta_test",
                "group": non_meta_group_index,
                "index": 2,
                "name": "Sniper's Mark",
                "level": 12,
                "support": False,
            },
        )

    # 6) 메타 대상 스킬 제거(name=None)
    removed = poe2_box.call(
        "patch_skill_gem",
        {
            "build": "meta_test",
            "group": meta_group_index,
            "index": 2,
            "name": None,
        },
    )
    assert len(removed["group"]["gems"]) == 1

    # 7) 수정 필드 없이 호출 시 ToolError
    with pytest.raises(ToolError, match="patch_skill_gem"):
        poe2_box.call(
            "patch_skill_gem",
            {"build": "meta_test", "group": meta_group_index, "index": 1},
        )
    poe2_box.call("discard_build", {"build": "meta_test"})


def test_poe2_equip_item_supports_craft_rune_sockets_without_and_unique_roll(
    poe2_box: Toolbox,
) -> None:
    """equip_item이 craft·rune_sockets·without·unique_roll을 모두 처리하고 검증한다."""
    _start_deadeye(poe2_box, "gear_test")

    # 1) 구조화 희귀 장비 크래프팅 + PoE 2 룬 소켓 개수 + 룬 장착
    crafted = poe2_box.call(
        "equip_item",
        {
            "build": "gear_test",
            "slot": "Body Armour",
            "craft": {
                "base": "Abyssal Cuirass",
                "name": "Test Plate",
                "prefixes": [{"mod": "IncreasedLife1", "range": 1.0}],
                "suffixes": [{"mod": "ReducedLocalAttributeRequirements1"}],
            },
            "rune_sockets": 2,
            "runes": ["Adept Rune", "None"],
        },
    )
    assert "Abyssal Cuirass" in crafted["item"]
    assert crafted["runeSockets"] == 2
    assert crafted["maxRuneSockets"] >= 2
    assert crafted["runes"] == ["Adept Rune", "None"]
    assert crafted["runeModifiers"]
    assert crafted["after"]["Life"] > crafted["before"]["Life"]

    # 2) unique_roll 0.0 vs 1.0 및 without(명시 옵션 제외) 확인
    ring_low = poe2_box.call(
        "equip_item",
        {
            "build": "gear_test",
            "slot": "Ring 1",
            "unique": "Berek's Pass",
            "unique_roll": 0.0,
        },
    )
    ring_high = poe2_box.call(
        "equip_item",
        {
            "build": "gear_test",
            "slot": "Ring 1",
            "unique": "Berek's Pass",
            "unique_roll": 1.0,
        },
    )
    assert ring_low["item"] == ring_high["item"]
    ring_trimmed = poe2_box.call(
        "equip_item",
        {
            "build": "gear_test",
            "slot": "Ring 1",
            "unique": "Berek's Pass",
            "without": [1],
        },
    )
    assert len(ring_trimmed["mods"]) == len(ring_high["mods"]) - 1

    # 3) 소스(unique/raw/craft) 0개 또는 2개 이상 지정 시 거부
    for bad in (
        {"build": "gear_test", "slot": "Ring 1"},
        {
            "build": "gear_test",
            "slot": "Ring 1",
            "unique": "Berek's Pass",
            "craft": {"base": "Abyssal Cuirass"},
        },
    ):
        with pytest.raises(ToolError, match="exactly one"):
            poe2_box.call("equip_item", bad)
    poe2_box.call("discard_build", {"build": "gear_test"})


def test_poe2_weapon_sets_and_preset_management_and_single_call_compare(
    poe2_box: Toolbox,
) -> None:
    """스킬 무기 세트 지정과 프리셋 생성·전환·일괄 비교(비파괴)·삭제가 동작한다."""
    _start_deadeye(poe2_box, "preset_test")

    # 1) 스킬 그룹 무기 세트 지정
    ws_updated = poe2_box.call(
        "set_skill_weapon_sets",
        {"build": "preset_test", "group": 1, "weapon_sets": [1]},
    )
    assert ws_updated["weaponSets"]["configured"] == [1]

    # 2) 초기 프리셋에 기본 반지를 장착해 동일 이름 롤 차이 비교 기준을 마련한다.
    poe2_box.call(
        "equip_item",
        {
            "build": "preset_test",
            "slot": "Ring 1",
            "unique": "Berek's Pass",
            "unique_roll": 0.0,
        },
    )
    initial_presets = poe2_box.call("list_presets", {"build": "preset_test"})
    base_name = initial_presets["activeLoadout"]
    assert base_name is not None

    dup = poe2_box.call(
        "manage_presets",
        {
            "build": "preset_test",
            "scope": "loadout",
            "action": "duplicate",
            "name": "Bossing Variant",
            "activate": True,
        },
    )
    assert dup["presets"]["activeLoadout"] == "Bossing Variant"

    # 복제된 프리셋에 젬 레벨·동일 이름 장비 롤·신규 장비·패시브·설정/커스텀 모드 변화를 준다.
    poe2_box.call(
        "patch_skill_gem",
        {"build": "preset_test", "group": 1, "index": 1, "level": 19},
    )
    poe2_box.call(
        "equip_item",
        {
            "build": "preset_test",
            "slot": "Ring 1",
            "unique": "Berek's Pass",
            "unique_roll": 1.0,
        },
    )
    poe2_box.call(
        "equip_item",
        {
            "build": "preset_test",
            "slot": "Body Armour",
            "craft": {
                "base": "Abyssal Cuirass",
                "prefixes": [{"mod": "IncreasedLife1", "range": 1.0}],
            },
        },
    )
    poe2_box.call("allocate_passive", {"build": "preset_test", "passive": 59913})
    poe2_box.call(
        "set_config",
        {
            "build": "preset_test",
            "values": {"conditionEnemyShocked": True},
            "custom_mods": "+50 to maximum Life",
        },
    )

    # 3) compare_presets: 단일 호출로 모든 로드아웃 비교 + 원본 엔진 revision/활성 상태 무변경 보장
    compared = poe2_box.call(
        "compare_presets",
        {"build": "preset_test", "baseline": base_name},
    )
    assert compared["baseline"] == base_name
    assert compared["activeLoadout"] == "Bossing Variant"
    rows = {row["name"]: row for row in compared["loadouts"]}
    assert set(rows) == {base_name, "Bossing Variant"}
    variant_row = rows["Bossing Variant"]
    assert variant_row["deltaFromBaseline"]["Life"]["delta"] > 0
    assert variant_row["deltaFromBaseline"]["CombinedDPS"]["delta"] > 0
    diff = variant_row["diffFromBaseline"]
    assert "Body Armour" in diff["items"]
    assert "Ring 1" in diff["items"] and diff["items"]["Ring 1"]["item"].startswith("Berek's Pass")
    assert diff["items"]["Ring 1"].get("addedRawLines")
    assert "skills" in diff and any(
        entry["loadout"]["gems"][0]["level"] == 19
        and entry["baseline"]["gems"][0]["level"] == 18
        for entry in diff["skills"].values()
    )
    assert diff["passives"]["addedCount"] > 0
    assert "conditionEnemyShocked" in diff["config"]
    assert diff["config"]["customMods"]["loadout"] == "+50 to maximum Life"

    # 읽기 전용 보장: 비교 후에도 활성 프리셋과 설정이 그대로 유지되어야 함.
    after_compare = poe2_box.call("list_presets", {"build": "preset_test"})
    assert after_compare["activeLoadout"] == "Bossing Variant"

    # 4) select_preset으로 기존 프리셋 복귀 및 삭제
    switched = poe2_box.call(
        "select_preset", {"build": "preset_test", "loadout": base_name}
    )
    assert switched["presets"]["activeLoadout"] == base_name
    assert switched["after"]["Life"] < switched["before"]["Life"]

    deleted = poe2_box.call(
        "manage_presets",
        {
            "build": "preset_test",
            "scope": "loadout",
            "action": "delete",
            "target_loadout": "Bossing Variant",
        },
    )
    assert all(
        entry["name"] != "Bossing Variant"
        for entry in deleted["presets"]["loadouts"]
    )
    poe2_box.call("discard_build", {"build": "preset_test"})


def test_compare_presets_leaves_source_engine_revision_unchanged(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """compare_presets는 독립 임시 엔진에서만 전환하므로 원본 엔진 revision을 전혀 증가시키지 않는다."""
    created: list[Engine] = []

    def factory(game: str) -> Engine:
        eng = Engine(game="poe2" if game == "poe2" else "poe1")
        created.append(eng)
        return eng

    out_dir = tmp_path_factory.mktemp("rev_out")
    corpus = Corpus(tmp_path_factory.mktemp("rev_corpus"))
    with create_toolbox(
        out_dir=out_dir, corpus=corpus, engine_factory_for_game=factory
    ) as box:
        _start_deadeye(box, "rev_check")
        source_engine = created[0]
        box.call(
            "manage_presets",
            {
                "build": "rev_check",
                "scope": "loadout",
                "action": "duplicate",
                "name": "Gem 19",
                "activate": True,
            },
        )
        box.call(
            "patch_skill_gem",
            {"build": "rev_check", "group": 1, "index": 1, "level": 19},
        )
        rev_before = source_engine.revision
        compared = box.call("compare_presets", {"build": "rev_check"})
        assert source_engine.revision == rev_before
        assert len(compared["loadouts"]) == 2
        other = next(row for row in compared["loadouts"] if not row["isBaseline"])
        assert other["diffFromBaseline"]["skills"]
