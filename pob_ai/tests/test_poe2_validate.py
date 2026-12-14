"""PoE2 검증기(validate.describe / judge / honest_combat_config) 통합 테스트."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, blocking_warnings, default_poe2_repo_root
from pob_ai.validate import profile
from pob_ai.validate import (
    CAUTION,
    ERROR,
    describe,
    honest_combat_config,
    judge,
    temporary_flask_slots,
)

POB2_ROOT = default_poe2_repo_root()
HAS_POB2 = (POB2_ROOT / "src" / "HeadlessWrapper.lua").is_file()


def test_honest_combat_config_per_game() -> None:
    """PoE1과 PoE2 정직 전투 설정 헬퍼가 독립된 dict를 반환한다."""
    cfg1 = honest_combat_config("poe1")
    cfg2 = honest_combat_config("poe2")
    assert cfg1["DisableEHPGainOnBlock"] is True
    assert cfg2["DisableEHPGainOnBlock"] is True
    assert cfg2["conditionBeenHitRecently"] is True


@pytest.mark.skipif(not HAS_POB2, reason="PoB2 checkout required")
def test_defy_mana_exception_is_separate_from_nominal_upkeep(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Ranger", "Deadeye")
    engine.set_level(90)
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nDualstring Bow")
    engine.set_skills(
        [
            {
                "gems": [
                    {"name": "Lightning Arrow", "level": 20},
                    {"name": "Defy II"},
                ]
            },
            {"gems": [{"name": "Freezing Salvo", "level": 20}]},
        ]
    )
    engine.set_config(
        {"conditionSurrounded": True}, custom_mods="98% reduced maximum Mana"
    )
    original = engine.save_xml()
    profile = describe(engine)
    findings = judge(profile)
    assert engine.save_xml() == original

    native_warning = (
        "You do not have enough Mana to use: Lightning Arrow, Freezing Salvo"
    )
    assert native_warning in profile["warnings"]
    assert profile["stats"]["ManaCost"] > profile["stats"]["ManaUnreserved"]
    (conditional,) = [f for f in findings if f.rule == "conditional-mana-use"]
    assert conditional.weight == CAUTION
    assert "Defy II" in conditional.message
    assert (
        "Lightning Arrow" in conditional.message and "Surrounded" in conditional.message
    )
    assert not any(f.weight == ERROR and native_warning in f.message for f in findings)
    assert any(
        f.rule == "pob-warning" and "enough Mana to use: Freezing Salvo" in f.message
        for f in findings
    )
    assert any("dexterity" in f.message.lower() and f.weight == ERROR for f in findings)
    (upkeep,) = [f for f in findings if f.rule == "upkeep" and "mana" in f.message]
    assert "per second" in upkeep.message and "PoB" in upkeep.message

    engine.set_config({"conditionSurrounded": False})
    off = describe(engine)
    assert profile["stats"]["CombinedDPS"] > off["stats"]["CombinedDPS"]
    assert any(f.weight == ERROR and native_warning in f.message for f in judge(off))
    assert not any(f.rule == "conditional-mana-use" for f in judge(off))

    engine.set_config({"conditionSurrounded": True}, custom_mods="")
    affordable = judge(describe(engine))
    assert not any(f.rule == "conditional-mana-use" for f in affordable)
    assert any(
        f.rule == "upkeep" and "mana" in f.message and "per second" in f.message
        for f in affordable
    )


@pytest.mark.skipif(not HAS_POB2, reason="PoB2 checkout required")
def test_defy_mana_exception_requires_applied_defy_ii(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Ranger", "Deadeye")
    engine.set_level(90)
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nDualstring Bow")
    engine.set_config(
        {"conditionSurrounded": True}, custom_mods="98% reduced maximum Mana"
    )
    for active, gem, enabled in (
        ("Lightning Arrow", "Defy I", True),
        ("Lightning Arrow", "Defy II", False),
        ("Spark", "Defy II", True),
    ):
        engine.set_skills(
            [
                {
                    "gems": [
                        {"name": active, "level": 20},
                        {"name": gem, "enabled": enabled},
                    ]
                }
            ]
        )
        findings = judge(describe(engine))
        assert not any(f.rule == "conditional-mana-use" for f in findings)
        assert any(
            f.weight == ERROR and f"enough Mana to use: {active}" in f.message
            for f in findings
        )


@pytest.mark.skipif(not HAS_POB2, reason="PathOfBuilding-PoE2 체크아웃이 없습니다")
def test_poe2_validate_rules_end_to_end(poe2_engine: Engine) -> None:
    """PoE2 스피릿 점유·Lineage 상한·gemFamily 충돌·양손무기 빈 슬롯·참 규칙을 실측 검증한다."""
    e = poe2_engine
    e.new_build("PoE2 Validate Test")
    e.set_level(90)
    e.set_class("Sorceress", "Stormweaver")
    e.set_config(honest_combat_config("poe2"))

    # 1. skills.get이 PoE2 native maxLineageCount / skillSlots 노출 확인
    e.set_skills([{"gems": [{"name": "Spark", "level": 20, "quality": 20}]}])
    sk = e.get_skills()
    assert sk.get("maxLineageCount", 0) >= 1
    assert sk.get("skillSlots", 0) >= 1

    # 2. 같은 gemFamily 보조 젬 2개 장착 -> support-family CAUTION
    all_gems = e.gems(types=True)
    by_family: dict[str, list[str]] = {}
    for g in all_gems:
        if g.get("support") and g.get("gemFamily"):
            for fam in g["gemFamily"]:
                by_family.setdefault(fam, []).append(g["name"])
    dup_pair = next(names[:2] for names in by_family.values() if len(names) >= 2)
    lineage_gem = next(
        g["name"] for g in all_gems if g.get("support") and g.get("isLineage")
    )

    # 같은 스킬 그룹에 동일 계통 2개 + 두 스킬 그룹에 동일 Lineage 2회 장착
    e.set_skills(
        [
            {
                "gems": [
                    {"name": "Spark", "level": 20, "quality": 20},
                    {"name": dup_pair[0], "level": 1, "quality": 0},
                    {"name": dup_pair[1], "level": 1, "quality": 0},
                    {"name": lineage_gem, "level": 1, "quality": 0},
                ]
            },
            {
                "gems": [
                    {"name": "Arc", "level": 20, "quality": 20},
                    {"name": lineage_gem, "level": 1, "quality": 0},
                ]
            },
        ]
    )

    # 양손 무기(Crossbow 또는 Staff) 착용 시 Weapon 2가 빈 슬롯으로 오탐되지 않는지 확인
    w1_bases = e.item_bases("Weapon 1")
    two_hand = next(
        b["name"] for b in w1_bases if b["type"] in ("Staff", "Warstaff", "Crossbow")
    )
    e.equip("Weapon 1", craft={"base": two_hand, "itemLevel": 80})

    charm_base = e.item_bases("Charm 1")[0]["name"]
    e.equip("Charm 1", craft={"base": charm_base, "itemLevel": 80})

    prof = describe(e)
    assert prof["game"] == "poe2"
    assert "Weapon 2" not in prof["emptySlots"]
    # PoE2 Incursion Transcendent Limb 보조 슬롯(Arm 1/2, Leg 1/2)은 일반 누락 슬롯으로 오탐되면 안 됨
    assert not ({"Arm 1", "Arm 2", "Leg 1", "Leg 2"} & set(prof["emptySlots"]))
    assert prof.get("charms") and prof["charms"][0]["slot"] == "Charm 1"
    assert prof.get("supportFamilyConflicts"), (
        "동일 그룹 gemFamily 충돌이 기록되어야 합니다"
    )
    assert (prof.get("lineageLimits") or {}).get("exceeded"), (
        "Lineage 상한 초과가 기록되어야 합니다"
    )

    findings = judge(prof)
    rules_weights = {(f.rule, f.weight) for f in findings}
    assert ("support-family", CAUTION) in rules_weights
    assert ("lineage-limit", ERROR) in rules_weights
    # PoB 원본 lineage 경고는 lineage-limit와 중복 제거되어야 함
    assert not any(
        f.rule == "pob-warning" and "lineage support gems" in f.message
        for f in findings
    )

    # 3. 불법 수동 장착 부여 스킬(fromItem/fromTree) 및 캐릭터 레벨 초과 젬 레벨 진단 검증
    granted_only = next(
        g["name"]
        for g in all_gems
        if not g.get("support") and (g.get("fromItem") or g.get("fromTree"))
    )
    e.set_level(35)
    e.set_skills(
        [
            {"gems": [{"name": "Spark", "level": 20, "quality": 0}]},
            {"gems": [{"name": granted_only, "level": 1, "quality": 0}]},
        ]
    )
    prof_audit = describe(e)
    f_audit = judge(prof_audit)
    audit_rules = {(f.rule, f.weight) for f in f_audit}
    assert ("granted-skill", ERROR) in audit_rules
    assert ("gem-level", ERROR) in audit_rules

    # 4. 스피릿 점유 초과 테스트 (정신력 점유 버프 여러 개 활성화 -> spirit ERROR)
    e.set_level(90)
    spirit_gems = [
        g["name"]
        for g in e.gems(types=True, requirements=True)
        if not g.get("support")
        and any(
            (r.get("spiritReservationFlat") or 0) >= 30
            for r in g.get("requirements", ())
        )
    ]
    if len(spirit_gems) >= 4:
        e.set_skills(
            [{"gems": [{"name": "Spark", "level": 20, "quality": 20}]}]
            + [
                {"gems": [{"name": name, "level": 1, "quality": 0}]}
                for name in spirit_gems[:5]
            ]
        )
        prof_sp = describe(e)
        if prof_sp["stats"].get("SpiritUnreserved", 0) < 0:
            f_sp = judge(prof_sp)
            assert any(f.rule == "spirit" and f.weight == ERROR for f in f_sp)
            assert not any(
                f.rule == "pob-warning" and "unreserved Spirit is negative" in f.message
                for f in f_sp
            )


@pytest.mark.skipif(not HAS_POB2, reason="PoB2 checkout required")
def test_gem_audit_reads_the_catalogue_once_per_pob_release(
    poe2_engine: Engine,
) -> None:
    """The web editor describes every state it builds; the 970-gem catalogue is read once."""
    poe2_engine.new_build("Gem audit catalogue")
    first = profile._poe2_gem_facts(poe2_engine)
    assert profile._poe2_gem_facts(poe2_engine) is first
    granted = [name for (name, _), facts in first.items() if facts.granted_by]
    assert granted, "PoE2 lists skills only equipment or passives grant"
    spark = first[("Spark", False)]
    assert spark.character_levels[20] > 35
    with pytest.raises(TypeError):
        first[("Spark", False)] = spark  # type: ignore[index]
    with pytest.raises(TypeError):
        spark.character_levels[20] = 1  # type: ignore[index]


@pytest.mark.skipif(not HAS_POB2, reason="PoB2 checkout required")
def test_a_gem_an_item_also_grants_is_no_granted_skill(poe2_engine: Engine) -> None:
    """PoE2 1.0 lists Spark as a gem and as an item's skill; a socketed Spark is legal."""
    e = poe2_engine
    e.new_build("Spark is a gem")
    e.set_level(90)
    e.set_class("Sorceress", "Stormweaver")
    listed = [
        g
        for g in e.gems(types=True)
        if (g["name"], bool(g.get("support"))) == ("Spark", False)
    ]
    assert {bool(g.get("fromItem")) for g in listed} == {False, True}
    assert profile._poe2_gem_facts(e)[("Spark", False)].granted_by is None

    e.set_skills([{"gems": [{"name": "Spark", "level": 20, "quality": 0}]}])
    prof = describe(e)
    assert not prof.get("manualGrantedSkills")
    assert not any(f.rule == "granted-skill" for f in judge(prof))


# 참 한 칸이 있는 벨트와, 화염 저항을 상한 아래(50%)까지만 채우는 반지 두 개.
_CHARM_BELT = """Rarity: RARE
Probe Clasp
Heavy Belt
Item Level: 80
Implicits: 2
25% increased Stun Threshold
Has 1 Charm Slot
+60 to maximum Life
"""
_FIRE_RINGS = (
    """Rarity: RARE
Probe Loop
Ruby Ring
Item Level: 80
Implicits: 1
+30% to Fire Resistance
+40% to Fire Resistance
""",
    """Rarity: RARE
Probe Band
Ruby Ring
Item Level: 80
Implicits: 1
+30% to Fire Resistance
+50 to Intelligence
""",
)


@pytest.mark.skipif(not HAS_POB2, reason="PoB2 checkout required")
def test_a_resistance_only_a_ticked_charm_caps_is_a_caution(
    poe2_engine: Engine,
) -> None:
    """참은 조건을 만족한 몇 초 동안만 효과가 있다. 켜 둔 Ruby Charm이 채운 화염 저항 상한은 플라스크처럼
    상자를 끈 수치로 다시 본다."""
    e = poe2_engine
    e.new_build("Charm capped resistance")
    e.set_level(90)
    e.set_class("Sorceress", "Stormweaver")
    e.set_skills([{"gems": [{"name": "Spark", "level": 20, "quality": 0}]}])
    e.equip("Belt", raw=_CHARM_BELT)
    # PoB2 데이터에서 버프 문구가 빈 Cleansing Charm은 빈 줄을 계산되지 않는 줄로 보고하지 않는다.
    cleansing = e.equip("Charm 1", raw="Rarity: NORMAL\nCleansing Charm\n")
    assert cleansing["item"]["unsupportedLines"] == []
    for slot, raw in zip(("Ring 1", "Ring 2"), _FIRE_RINGS):
        e.equip(slot, raw=raw)
    e.equip("Charm 1", raw="Rarity: NORMAL\nRuby Charm\n", flask_active=True)
    assert temporary_flask_slots(e.item_slots()) == ["Charm 1"]
    # 사용자가 고정한 참은 그대로 둔다.
    assert temporary_flask_slots(e.item_slots(), {"Charm 1"}) == []

    prof = describe(e)
    unticked = prof["circumstances"]["flasksNotInUse"]
    assert prof["stats"]["FireResist"] >= 75 > unticked["FireResist"]
    findings = [f for f in judge(prof) if f.rule == "resistances-without-flasks"]
    assert [(f.weight, f.message.rsplit(": ", 1)[1]) for f in findings] == [
        (CAUTION, f"fire {unticked['FireResist']:.0f}%")
    ]


@pytest.mark.skipif(not HAS_POB2, reason="PoB2 checkout required")
def test_weapon_set_passives_past_their_points_are_an_error(
    poe2_engine: Engine,
) -> None:
    """무기 세트 포인트보다 많이 할당한 무기 세트 패시브는 오류다. 반면 한쪽 세트에 포인트가 남았다는
    PoB2 안내는 결함이 아니므로 차단 경고로 세지 않는다."""
    e = poe2_engine
    e.new_build("Weapon set points")
    e.set_level(90)
    e.set_class("Sorceress", "Stormweaver")
    e.set_skills([{"gems": [{"name": "Spark", "level": 20, "quality": 0}]}])
    reachable = [
        n
        for n in e.nodes(paths=True, max_path_dist=40)
        if not n["allocated"]
        and n.get("path")
        and n["type"] in ("Normal", "Notable")
        and not n.get("ascendancy")
    ]
    near = min((n for n in reachable if len(n["path"]) == 3), key=lambda n: n["id"])
    e.allocate(near["id"], weapon_set=1)
    prof = describe(e)
    # 무기 세트 포인트 수는 검증 프로필이 아니라 엔진 요약에 있다.
    used = e.summary()["points"]["weaponSet1Used"]
    spare = f"You have {used} Weapon set 2 passives available"
    assert spare in prof["warnings"]
    assert spare not in blocking_warnings(prof["warnings"])
    assert not [f for f in judge(prof) if "Weapon set" in f.message]

    far = min(
        (n for n in reachable if 26 <= len(n["path"]) <= 32), key=lambda n: n["id"]
    )
    e.allocate(far["id"], weapon_set=1)
    prof = describe(e)
    points = e.summary()["points"]
    over = points["weaponSet1Used"] - points["weaponSetAvailable"]
    assert over > 0
    (finding,) = [f for f in judge(prof) if "weapon set 1 passives" in f.message]
    assert finding.weight == ERROR
    assert finding.message == (
        f"Path of Building warns: You have allocated {over} too many weapon set 1 passives"
    )


@pytest.mark.skipif(not HAS_POB2, reason="PoB2 checkout required")
def test_poe2_engravable_tier_gems_are_not_hidden_by_from_item(
    poe2_engine: Engine,
) -> None:
    """PoE 2에서 Tier > 0인 정식 각인 스킬 젬(예: Living Bomb)은 fromItem으로 숨겨지지 않고 장착 가능해야 한다."""
    e = poe2_engine
    e.new_build("Living Bomb engravable check")
    e.set_level(90)
    e.set_class("Sorceress", "Stormweaver")

    all_gems = e.gems(types=True)
    tier_actives = [
        g for g in all_gems if not g.get("support") and (g.get("tier") or 0) > 0
    ]
    assert tier_actives
    hidden = [g["name"] for g in tier_actives if g.get("fromItem") or g.get("fromTree")]
    assert hidden == []

    living_bomb = next((g for g in tier_actives if g["name"] == "Living Bomb"), None)
    assert living_bomb is not None
    assert living_bomb["tier"] == 3

    for spec in ({"name": "Living Bomb"}, {"name": "Living Bomb", "level": 20}):
        e.set_skills([{"gems": [spec]}])
        prof = describe(e)
        assert not prof.get("manualGrantedSkills")
        assert not any(f.rule == "granted-skill" for f in judge(prof))
