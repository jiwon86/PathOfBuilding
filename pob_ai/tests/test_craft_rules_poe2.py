"""PoE 2 제작 규칙 팩: 커밋된 팩을 PoB 2 제작 데이터·엔진과 클라이언트 규칙에 맞춰 본다."""

from __future__ import annotations

from collections import defaultdict
from functools import cache
import gzip
import json
from pathlib import Path
import re
from typing import Any

import pytest

from pob_ai.engine import Engine
from pob_ai.scripts import extract_craft_rules_poe2 as pack_rules
from pob_ai.scripts.ggpk_runtime import discover_client_archive

_POB2_DATA = pack_rules.POB2_SRC / "Data"
_HAS_POB2 = (_POB2_DATA / "ModItem.lua").is_file()
needs_pob2 = pytest.mark.skipif(not _HAS_POB2, reason="PoB 2 체크아웃이 없습니다")

# PoB 2 데이터 표 ↔ 팩의 접사 domain.
_POB2_MOD_TABLES = {
    "item": "ModItem",
    "flask": "ModFlask",
    "charm": "ModCharm",
    "jewel": "ModJewel",
    "desecrated": "ModVeiled",
}
_CONTRACT_KINDS = {
    "transmute",
    "augment",
    "regal",
    "exalt",
    "chaos",
    "alchemy",
    "annul",
    "divine",
    "fracture",
    "artificer",
    "hinekora",
    "blessed",
    "desecrate",
}
_CONTRACT_OMEN_EFFECTS = {
    "remove_lowest_level",
    "sinistral_erasure",
    "dextral_erasure",
    "sinistral_exalt",
    "dextral_exalt",
    "greater_exalt",
    "sinistral_annul",
    "dextral_annul",
    "greater_annul",
    "sinistral_coronation",
    "dextral_coronation",
    "sinistral_alchemy",
    "dextral_alchemy",
    "remove_desecrated",
    "blessed_implicit",
    "sinistral_crystallisation",
    "dextral_crystallisation",
    "sinistral_necromancy",
    "dextral_necromancy",
    "abyssal_echoes",
    "sovereign_ulaman",
    "liege_amanamu",
    "blackblooded_kurgal",
    "putrefaction",
}

# 팩이 PoB 2 Export와 일부러 다르게 쓰는 문장. 모두 게임 쪽이 맞다.
# - Spirit Reservation Efficiency: PoB 2는 젬 품질 전용(gem_quality) 설명을 장비에 쓴다.
# - Ulaman 방패 접사: PoB 2는 "{0:+%}" 형식을 풀지 못하고 그대로 남긴다.
# - Kurgal 함성 접사: 1과 2가 다른 문장이다. PoB 2는 최솟값 문장만 쓴다(팩은 fixedTexts).
# - Ulaman 준비 태세 이동 속도 페널티 감소: PoE 2 1.0.0.5.2에서 음수 값(reduced)으로 수정됐으나
#   현재 PoB 2 체크아웃은 패치 전 문장(increased)을 담고 있다.
_KNOWN_MOD_TEXT_DIFFERENCES = {
    "AbyssModHelmAmanamuSuffixSpiritReservationEfficiency",
    "AbyssModBodyArmourAmanamuSuffixSpiritReservationEfficiency",
    "AbyssModGenWeaponAmanamuSuffixSpiritReservationEfficiency",
    "AbyssModShieldUlamanSuffixLightningTakenAsPhysAndGlancingWhileActiveBlocking",
    "AbyssModTalismanKurgalPrefixWarcriesEmpowerXAdditionalAttacks",
    "AbyssMod1HSwordUlamanSuffixReadyStanceMovementPenaltyReduction",
    "AbyssMod2HSwordUlamanSuffixReadyStanceMovementPenaltyReduction",
}
# 허리띠 호신부 슬롯: 1이면 단수, 그 밖은 복수 문장이다. PoB 2는 최솟값 문장(단수)을 쓴다.
_KNOWN_IMPLICIT_TEXT = {"Has (1-3) Charm Slots": "Has (1-3) Charm Slot"}
# PoB 2 Essence.lua 키(EssenceTargetItemCategories) ↔ 팩의 아이템 종류.
_POB2_ESSENCE_CLASSES = {
    "TowerShield": "Shield",
    "Buckler": "Shield",
    "Targe": "Shield",
    "CrestShield": "Shield",
    "Warstaff": "Quarterstaff",
    "TrapTool": "Trap Tool",
}


@cache
def _pack() -> dict[str, Any]:
    return json.loads(gzip.decompress(pack_rules.DEFAULT_OUT.read_bytes()))


def _render(line: dict[str, Any]) -> str:
    """PoB 2 Export 문장처럼 굴림 자리를 "(최소-최대)"로 채운다."""

    def number(value: float) -> str:
        return str(int(value)) if float(value).is_integer() else str(value)

    def fill(match: re.Match[str]) -> str:
        low, high = line["ranges"][int(match[1])]
        return number(low) if low == high else f"({number(low)}-{number(high)})"

    return re.sub(r"\{(\d+)\}", fill, line["en"])


def _rendered(lines: list[dict[str, Any]]) -> list[str]:
    return [part for line in lines for part in _render(line).split("\n")]


def _lua_strings(text: str) -> list[str]:
    return [s.replace("\\n", "\n") for s in re.findall(r'"((?:[^"\\]|\\.)*)"', text)]


@cache
def _pob2_mods() -> dict[str, dict[str, dict[str, Any]]]:
    """PoB 2 Data/Mod*.lua: 접사 Id → 문장, weightKey/weightVal."""
    row = re.compile(
        r'^\t\["([^"]+)"\] = \{ (?:type = "[^"]*", )?affix = "[^"]*", (.*?), statOrder = '
        r"(.*?)$",
        re.M,
    )
    found: dict[str, dict[str, dict[str, Any]]] = {}
    for domain, table in _POB2_MOD_TABLES.items():
        text = (_POB2_DATA / f"{table}.lua").read_text(encoding="utf-8")
        mods: dict[str, dict[str, Any]] = {}
        for match in row.finditer(text):
            weights = re.search(
                r"weightKey = \{ (.*?)\}, weightVal = \{ (.*?)\}", match[3]
            )
            keys = _lua_strings(weights[1]) if weights else []
            values = (
                [int(v) for v in re.findall(r"-?\d+", weights[2])] if weights else []
            )
            lines = [p for s in _lua_strings(match[2]) for p in s.split("\n")]
            mods[match[1]] = {
                "lines": lines,
                "weights": [list(p) for p in zip(keys, values)],
            }
        found[domain] = mods
    return found


@cache
def _pob2_base_implicits() -> dict[str, tuple[list[str], bool]]:
    """PoB 2 Data/Bases: 베이스 Id → (내재 문장, 스킬 variant가 있는지)."""
    entry = re.compile(r'^itemBases\["([^"]+)"\] = \{\n(.*?)^\}', re.M | re.S)
    found = {}
    for path in (_POB2_DATA / "Bases").glob("*.lua"):
        for match in entry.finditer(path.read_text(encoding="utf-8")):
            implicit = re.search(r'^\timplicit = "((?:[^"\\]|\\.)*)"', match[2], re.M)
            lines = implicit[1].replace("\\n", "\n").split("\n") if implicit else []
            found[match[1]] = (
                [re.sub(r"^\{variant:\d+\}", "", line) for line in lines],
                bool(re.search(r"^\tvariantList = ", match[2], re.M)),
            )
    return found


def _pool(base: dict[str, Any]) -> set[str]:
    """베이스의 자연 생성 후보(정화 접사·에센스 전용 제외). PoB 2 craft.affixes와 같은 범위다."""
    return {
        mod.get("clientId", mod["id"])
        for mod in _pack()["mods"]
        if mod["domain"] == base["domain"]
        and not mod["essenceOnly"]
        and pack_rules.spawn_weight(mod["spawnWeights"], base["tags"])
    }


# ---------------------------------------------------------------- 계약


def test_committed_pack_meets_the_contract() -> None:
    rules = _pack()
    pack_rules.validate(rules)
    assert (rules["schemaVersion"], rules["game"], rules["weightModel"]) == (
        1,
        "poe2",
        "binary_equal",
    )
    for section in ("bases", "mods", "currencies", "omens", "essences", "socketables"):
        assert rules[section], section
    assert {m["domain"] for m in rules["mods"]} == set(_POB2_MOD_TABLES)
    # 플라스크·호신부 둘 다에 붙는 클라이언트 행은 두 벌이며 호신부 쪽만 charm: 접두다.
    shared = defaultdict(set)
    for mod in rules["mods"]:
        if "clientId" in mod:
            shared[mod["clientId"]].add((mod["domain"], mod["id"]))
    assert shared
    for client_id, copies in shared.items():
        assert copies == {("flask", client_id), ("charm", f"charm:{client_id}")}


def test_tiers_count_down_from_the_highest_level_in_each_group() -> None:
    groups = defaultdict(list)
    for mod in _pack()["mods"]:
        if mod["essenceOnly"]:
            assert mod["tier"] is None
            continue
        key = mod["domain"], mod["affixType"], mod["group"], mod.get("warpingTag")
        groups[key].append(mod)
    strength = sorted(
        groups[("item", "Suffix", "Strength", None)], key=lambda m: m["level"]
    )
    assert [m["tier"] for m in strength] == list(range(len(strength), 0, -1))
    for group, tag, levels in (
        ("CriticalStrikeChance", "marksman", [45, 65, 75]),
        ("WitheredEffect", "decay", [45, 75]),
    ):
        assert groups["item", "Suffix", group, None]
        assert (
            sorted(m["level"] for m in groups["item", "Suffix", group, tag]) == levels
        )
    for mods in groups.values():
        levels = sorted({m["level"] for m in mods}, reverse=True)
        for mod in mods:
            assert mod["tier"] == levels.index(mod["level"]) + 1
            assert mod["totalTiers"] == len(levels)


# ---------------------------------------------------------------- PoB 2와 같은 후보


def test_spawn_weight_takes_the_first_tag_the_item_has() -> None:
    weights = [["ring", 0], ["genesis_tree_minion", 1], ["default", 0]]
    assert (
        pack_rules.spawn_weight(weights, {"ring", "genesis_tree_minion", "default"})
        == 0
    )
    assert (
        pack_rules.spawn_weight(weights, {"belt", "genesis_tree_minion", "default"})
        == 1
    )
    assert pack_rules.spawn_weight(weights, {"belt", "default"}) == 0


def test_warping_runes_unlock_only_weighted_modifiers_on_their_slots() -> None:
    rules = _pack()
    runes = {row["id"]: row for row in rules["socketables"]}
    for rune_id, slots, tag, count in (
        ("katlas-gloom", {"gloves"}, "decay", 23),
        ("kolrs-hunt", {"gloves"}, "marksman", 28),
        ("uhtreds-sidereus", {"boots"}, "chronomancy", 17),
        ("voranas-carnage", {"helmet"}, "berserking", 30),
        ("medveds-tending", {"body armour"}, "soul", 21),
        ("thruds-might", {"weapon", "caster"}, "destruction", 7),
    ):
        rune = runes[rune_id]
        assert rune["isSocketBound"]
        assert {
            slot: effects.get("addsTags")
            for slot, effects in rune["statsBySlot"].items()
        } == {slot: [tag] for slot in slots}
        assert all(tag not in b["tags"] for b in rules["bases"])
        mods = [
            m
            for m in rules["mods"]
            if [tag, 1] in m["spawnWeights"] and not m["essenceOnly"]
        ]
        assert len(mods) == count, rune_id
        assert all(m["domain"] == "item" for m in mods)
        assert {m.get("warpingTag") for m in mods} == {tag}
        if tag == "decay":
            assert sorted(m["level"] for m in mods) == [45] * 12 + [75] * 11
            assert sum(m["affixType"] == "Prefix" for m in mods) == 10

    # 첫 일치가 0인 경우 뒤의 영향력 태그로 되살릴 수 없다.
    mods_by_id = {m["id"]: m for m in rules["mods"]}
    mana = mods_by_id["DestructionInfluenceManaModifierEffect"]["spawnWeights"]
    assert pack_rules.spawn_weight(mana, {"crossbow", "destruction"}) == 0
    assert pack_rules.spawn_weight(mana, {"bow", "destruction"}) == 1
    armour = mods_by_id["SoulInfluenceSpiritDefencesHybridArmour"]["spawnWeights"]
    assert pack_rules.spawn_weight(armour, {"dex_armour", "soul"}) == 0
    assert pack_rules.spawn_weight(armour, {"str_armour", "soul"}) == 1


def test_serles_triumph_increases_both_suffix_and_total_limits() -> None:
    rune = next(r for r in _pack()["socketables"] if r["id"] == "serles-triumph")
    assert rune["isSocketBound"] and rune["limit"]["count"] == 1
    assert rune["statsBySlot"].keys() == {"armour", "weapon", "caster"}
    for effects in rune["statsBySlot"].values():
        assert effects["maxSuffixesDelta"] == effects["maxModsDelta"] == 1
        assert "addsTags" not in effects


def test_genesis_tags_are_added_to_rings_and_belts_only() -> None:
    assert pack_rules.runtime_base_tags(["default", "ring"]) == (
        ["default", "genesis_tree_caster", "genesis_tree_minion", "ring"],
        ["genesis_tree_caster", "genesis_tree_minion"],
    )
    worn = [
        "body_armour",
        "default",
        "genesis_tree_caster",
        "genesis_tree_minion",
        "ring",
    ]
    assert pack_rules.runtime_base_tags(worn) == (worn, [])
    assert pack_rules.runtime_base_tags(["amulet", "default"]) == (
        ["amulet", "default"],
        [],
    )


@needs_pob2
def test_spawn_weights_keep_pob2_order() -> None:
    pob2 = _pob2_mods()
    compared = 0
    for mod in _pack()["mods"]:
        if mod["essenceOnly"]:
            continue
        theirs = pob2[mod["domain"]].get(mod.get("clientId", mod["id"]))
        if theirs is None:
            continue
        weights = theirs["weights"]
        if mod["domain"] == "jewel":
            # PoB 2 Export/Scripts/mods.lua는 주얼 접사의 default 태그를 jewel로 바꿔 적는다.
            weights = [["default" if t == "jewel" else t, w] for t, w in weights]
        assert mod["spawnWeights"] == weights, mod["id"]
        compared += 1
    assert compared > 1900


@needs_pob2
def test_candidate_pools_and_affix_limits_match_pob2_crafting(
    poe2_engine: Engine,
) -> None:
    # 같은 domain·태그·한도의 베이스는 후보도 같다. 한 무리에서 하나씩 엔진에 묻는다.
    groups: dict[tuple, dict[str, Any]] = {}
    for base in _pack()["bases"]:
        key = (
            base["domain"],
            tuple(base["tags"]),
            json.dumps(base["maxPrefixes"], sort_keys=True),
            json.dumps(base["maxSuffixes"], sort_keys=True),
        )
        groups.setdefault(key, base)
    assert len(groups) > 50
    for base in groups.values():
        rarity = "RARE" if "RARE" in base["allowedRarities"] else "MAGIC"
        crafted = poe2_engine.call(
            "craft.affixes", craft={"base": base["pobName"], "rarity": rarity}
        )
        assert {a["id"] for a in crafted["affixes"]} == _pool(base), base["pobName"]
        assert crafted["prefixes"]["limit"] == base["maxPrefixes"][rarity], base[
            "pobName"
        ]
        assert crafted["suffixes"]["limit"] == base["maxSuffixes"][rarity], base[
            "pobName"
        ]


# ---------------------------------------------------------------- 문장


@needs_pob2
def test_mod_lines_render_to_pob2_text() -> None:
    pob2 = _pob2_mods()
    compared = 0
    for mod in _pack()["mods"]:
        theirs = pob2[mod["domain"]].get(mod.get("clientId", mod["id"]))
        if theirs is None:
            continue
        compared += 1
        ours = _rendered(mod["lines"])
        if mod["id"] == "BerserkInfluenceRageLossDelay1":
            # PoB는 최솟값의 단수형만 출력한다. 클라이언트는 1000~2000ms를 초로 표시한다.
            (line,) = mod["lines"]
            (single,) = line["fixedTexts"]
            assert single["values"] == [1] and [single["en"]] == theirs["lines"]
            assert ours == ["Inherent Rage loss starts (1-2) seconds later"]
            continue
        if mod["id"] in _KNOWN_MOD_TEXT_DIFFERENCES:
            assert ours != theirs["lines"], f"{mod['id']}: 이제 같다면 예외에서 빼세요"
            continue
        assert ours == theirs["lines"], mod["id"]
    assert compared > 2000
    warcry = next(
        m
        for m in _pack()["mods"]
        if m["id"] == "AbyssModTalismanKurgalPrefixWarcriesEmpowerXAdditionalAttacks"
    )
    (line,) = warcry["lines"]
    assert line["en"] == "Warcries Empower {0} additional Attacks"
    assert line["fixedTexts"][0]["values"] == [1]
    assert line["fixedTexts"][0]["en"] == "Warcries Empower an additional Attack"


@needs_pob2
def test_base_implicits_and_granted_skills_match_pob2() -> None:
    pob2 = _pob2_base_implicits()
    for base in _pack()["bases"]:
        texts, has_variants = pob2[base["id"]]
        implicit_lines = [line for i in base["implicits"] for line in i["lines"]]
        mods = [_KNOWN_IMPLICIT_TEXT.get(t, t) for t in _rendered(implicit_lines)]
        granted = [t for t in texts if t.startswith("Grants Skill")]
        assert mods == [t for t in texts if t not in granted], base["id"]
        skills = [s["pobLine"] for s in base["grantedSkills"]]
        assert skills == granted, base["id"]
        assert base["grantedSkillChoice"] == has_variants, base["id"]


def test_granted_skill_text_follows_client_strings() -> None:
    # 1.0 클라이언트 ClientStrings(ItemDisplayGrantedSkill*)를 그대로 옮겼다.
    level = "<underline>{{Level {1} {0}}}"
    assert (
        pack_rules._granted_skill_text(
            "Grants Skill: " + level, "Herald of Ash", "{level}"
        )
        == "Grants Skill: Level {level} Herald of Ash"
    )
    assert (
        pack_rules._granted_skill_text(
            "스킬 부여: <underline>{{{1}레벨 {0}}}", "재의 전령", "{level}"
        )
        == "스킬 부여: {level}레벨 재의 전령"
    )
    assert (
        pack_rules._granted_skill_text("Grants Skill: <underline>{{{0}}}", "Parry", "")
        == "Grants Skill: Parry"
    )
    with pytest.raises(pack_rules.CraftRulesError):
        pack_rules._granted_skill_text("Grants Skill: <underline>{{{0}", "Parry", "")


def test_transform_rounds_like_pob_stat_describer() -> None:
    # per_minute_to_per_second는 내림, 나머지는 반올림(0.5 올림)이다(PoB StatDescriber).
    assert pack_rules.Transform(divide=60, decimals=1, floor=True).apply(33) == 0.5
    assert pack_rules.Transform(divide=60, decimals=1).apply(33) == 0.6
    assert (
        pack_rules.Transform(negate=True, divide=1000, decimals=3).apply(-1250) == 1.25
    )
    assert pack_rules.Transform(divide=2).apply(5) == 3


def test_rolls_reproduce_the_displayed_ranges() -> None:
    checked = 0
    for mod in _pack()["mods"]:
        for line in mod["lines"]:
            for roll, (low, high), decimals in zip(
                line["rolls"], line["ranges"], line["decimals"], strict=True
            ):
                stat = mod["stats"][roll["stat"]]
                transform = pack_rules.Transform(
                    bool(roll.get("negate")),
                    roll.get("divide", 1),
                    roll.get("decimals", 0),
                    bool(roll.get("floor")),
                )
                shown = sorted(transform.apply(v) for v in (stat["min"], stat["max"]))
                assert shown == [low, high], mod["id"]
                assert decimals == transform.decimals
                checked += 1
    assert checked > 2000


def _texts(rules: dict[str, Any]) -> list[tuple[str, str]]:
    out = []

    def lines(owner: str, items: list[dict[str, Any]]) -> None:
        for line in items:
            for code in ("en", "ko", "ja"):
                out.append((owner, line[code]))
            for fixed in line.get("fixedTexts", []):
                out.extend((owner, fixed[code]) for code in ("en", "ko", "ja"))

    for mod in rules["mods"]:
        lines(mod["id"], mod["lines"])
    for base in rules["bases"]:
        for implicit in base["implicits"]:
            lines(base["id"], implicit["lines"])
        for skill in base["grantedSkills"]:
            out.extend((base["id"], skill[code]) for code in ("en", "ko", "ja"))
    for essence in rules["essences"]:
        if essence["display"]:
            lines(essence["id"], essence["display"]["lines"])
    for core in rules["socketables"]:
        for stats in core["statsBySlot"].values():
            for bundle in (stats, stats.get("bonded", {})):
                for code in ("en", "ko", "ja"):
                    out.extend((core["id"], text) for text in bundle.get(code, []))
    for row in [*rules["currencies"], *rules["omens"]]:
        out.extend((row["id"], row[key]) for key in ("descEn", "descKo", "descJa"))
    return out


def test_no_description_markup_is_left_in_any_text() -> None:
    texts = _texts(_pack())
    assert len(texts) > 10000
    for owner, text in texts:
        assert text, owner
        assert not re.search(r"[\[\]<>]", text), (owner, text)
        rest = re.sub(r"\{(?:\d+|passive|level)\}", "", text)
        assert not re.search(r"[{}]", rest), (owner, text)


# ---------------------------------------------------------------- 화폐·징조·에센스·룬


def test_currencies_follow_the_client_tiers() -> None:
    currencies = {c["id"]: c for c in _pack()["currencies"]}
    assert {c["kind"] for c in currencies.values()} == _CONTRACT_KINDS
    for kind, greater, perfect in (
        ("chaos", 35, 50),
        ("exalt", 35, 50),
        ("regal", 35, 50),
        ("transmute", 44, 70),
        ("augment", 44, 70),
    ):
        assert currencies[kind]["minModLevel"] == 0
        assert currencies[f"greater-{kind}"]["minModLevel"] == greater
        assert currencies[f"perfect-{kind}"]["minModLevel"] == perfect
        assert currencies[f"perfect-{kind}"]["tier"] == "perfect"
    assert all(
        c["kind"] == c["id"]
        for c in currencies.values()
        if c["tier"] == "normal" and c["kind"] != "desecrate"
    )

    # 심연 훼손 뼈 11종(경로석 전용 Preserved Vertebrae 제외)의 등급·제한·태그·적용 품목 검증.
    bones = {c["id"]: c for c in currencies.values() if c["kind"] == "desecrate"}
    expected_bones = {
        "gnawed-jawbone": ("lesser", 64, 0, []),
        "preserved-jawbone": ("normal", 0, 0, []),
        "ancient-jawbone": ("perfect", 0, 40, []),
        "gnawed-rib": ("lesser", 64, 0, []),
        "preserved-rib": ("normal", 0, 0, []),
        "ancient-rib": ("perfect", 0, 40, []),
        "gnawed-collarbone": ("lesser", 64, 0, []),
        "preserved-collarbone": ("normal", 0, 0, []),
        "ancient-collarbone": ("perfect", 0, 40, []),
        "preserved-cranium": ("normal", 0, 0, []),
        "altered-collarbone": ("special", 0, 0, ["breach_desecration"]),
    }
    assert set(bones) == set(expected_bones)
    assert "preserved-vertebrae" not in currencies
    for bone_id, (tier, max_ilvl, min_mod, extra_tags) in expected_bones.items():
        bone = bones[bone_id]
        assert bone["tier"] == tier, bone_id
        assert bone["maxItemLevel"] == max_ilvl, bone_id
        assert bone["minModLevel"] == min_mod, bone_id
        assert bone["extraTags"] == extra_tags, bone_id
        assert bone["usableItemClasses"], bone_id
    for jawbone_id in ("gnawed-jawbone", "preserved-jawbone", "ancient-jawbone"):
        classes = set(bones[jawbone_id]["usableItemClasses"])
        assert {"Bow", "Quiver", "Quarterstaff", "Wand"} <= classes
        assert not ({"Body Armour", "Ring", "Jewel"} & classes)
    for rib_id in ("gnawed-rib", "preserved-rib", "ancient-rib"):
        assert bones[rib_id]["usableItemClasses"] == [
            "Body Armour",
            "Boots",
            "Focus",
            "Gloves",
            "Helmet",
            "Shield",
        ]
    for collarbone_id in (
        "gnawed-collarbone",
        "preserved-collarbone",
        "ancient-collarbone",
        "altered-collarbone",
    ):
        assert bones[collarbone_id]["usableItemClasses"] == ["Amulet", "Belt", "Ring"]
    assert bones["preserved-cranium"]["usableItemClasses"] == ["Jewel"]


def test_every_contract_omen_is_there_once() -> None:
    rules = _pack()
    omens = rules["omens"]
    assert sorted(o["effect"] for o in omens) == sorted(_CONTRACT_OMEN_EFFECTS)
    targets = {c["id"] for c in rules["currencies"]} | {
        e["id"] for e in rules["essences"]
    }
    for omen in omens:
        assert omen["appliesTo"] and set(omen["appliesTo"]) <= targets, omen["id"]
    whittling = next(o for o in omens if o["id"] == "omen-of-whittling")
    assert whittling["appliesTo"] == ["chaos", "greater-chaos", "perfect-chaos"]
    replacing = {e["id"] for e in rules["essences"] if e["kind"] == "rare_replace_one"}
    crystal = [o for o in omens if o["effect"].endswith("_crystallisation")]
    assert all(set(o["appliesTo"]) == replacing for o in crystal)

    # 심연 훼손 징조 7종의 적용 대상 검증(전체 11뼈 4종, 무기·장신구 7뼈 3종).
    by_effect = {o["effect"]: o for o in omens}
    all_bones = [c["id"] for c in rules["currencies"] if c["kind"] == "desecrate"]
    weapon_jewellery_bones = [
        c["id"]
        for c in rules["currencies"]
        if c["kind"] == "desecrate"
        and ({"Ring", "Bow"} & set(c.get("usableItemClasses", ())))
    ]
    assert len(all_bones) == 11
    assert len(weapon_jewellery_bones) == 7
    for effect in (
        "sinistral_necromancy",
        "dextral_necromancy",
        "abyssal_echoes",
        "putrefaction",
    ):
        assert by_effect[effect]["appliesTo"] == all_bones, effect
    for effect in ("sovereign_ulaman", "liege_amanamu", "blackblooded_kurgal"):
        assert by_effect[effect]["appliesTo"] == weapon_jewellery_bones, effect


def test_breach_desecration_mods_are_included_in_desecrated_domain() -> None:
    rules = _pack()
    breach_mods = [
        mod
        for mod in rules["mods"]
        if any(
            tag == "breach_desecration" and weight > 0
            for tag, weight in mod["spawnWeights"]
        )
    ]
    assert len(breach_mods) == 36
    jewellery = [
        base
        for base in rules["bases"]
        if base["itemClass"] in ("Amulet", "Ring", "Belt")
    ]
    assert jewellery
    for mod in breach_mods:
        assert mod["domain"] == "desecrated", mod["id"]
        assert not mod["essenceOnly"], mod["id"]
        assert mod["lines"], mod["id"]
        # 일반 태그만으로는 붙지 않고 breach_desecration 태그가 있을 때만 장신구에서 자격이 생긴다.
        assert not any(
            pack_rules.spawn_weight(mod["spawnWeights"], base["tags"])
            for base in jewellery
        ), mod["id"]
        assert any(
            pack_rules.spawn_weight(
                mod["spawnWeights"], [*base["tags"], "breach_desecration"]
            )
            for base in jewellery
        ), mod["id"]


def test_resolve_archive_accepts_cdn_url_and_rejects_mixed_flags() -> None:
    url = "https://patch-poe2.poecdn.com/1.0.0.5.2/"
    assert pack_rules._resolve_archive(None, url) == url
    assert pack_rules._resolve_archive(url, None) == url
    with pytest.raises(pack_rules.ggpk_runtime.GgpkRuntimeError):
        pack_rules._resolve_archive(url, url)


@needs_pob2
def test_essences_match_pob2_and_the_client_outcomes() -> None:
    text = (_POB2_DATA / "Essence.lua").read_text(encoding="utf-8")
    pob2 = {}
    for match in re.finditer(
        r'^\t\["([^"]+)"\] = \{ name = .*?mods = \{ (.*?)\}, \},$', text, re.M
    ):
        mods = {}
        for key, mod in re.findall(r'\["([^"]+)"\] = "([^"]+)"', match[2]):
            mods[_POB2_ESSENCE_CLASSES.get(key, key)] = mod
        pob2[match[1]] = mods
    essences = {e["baseId"]: e for e in _pack()["essences"]}
    mods = {m["id"]: m for m in _pack()["mods"]}
    for base_id, theirs in pob2.items():
        essence = essences[base_id]
        display = essence["display"]["id"] if essence["display"] else None
        for family, mod_id in theirs.items():
            if mod_id == display:
                # 결과가 여럿인 규칙: PoB 2는 게임이 보여 주는 표시 접사를 적는다.
                assert essence["outcomesByClass"][family], (base_id, family)
            else:
                assert essence["guaranteedModsByClass"].get(family) == mod_id, (
                    base_id,
                    family,
                )
        for mod_id in essence["guaranteedModsByClass"].values():
            assert mod_id in mods
    # PoB 2가 다루지 않는 합금과 Abyss의 50:50 접두·접미.
    alloys = [e for e in essences.values() if e["tier"] == "alloy"]
    assert len(alloys) == len(essences) - len(pob2)
    assert all(e["kind"] == "rare_replace_one" for e in alloys)
    abyss = next(e for e in essences.values() if e["id"] == "essence-of-the-abyss")
    for outcomes in abyss["outcomesByClass"].values():
        assert outcomes == [
            {"mod": "EssenceAbyssPrefix", "weight": 50},
            {"mod": "EssenceAbyssSuffix", "weight": 50},
        ]


@needs_pob2
def test_socketables_match_pob2_runes() -> None:
    text = (_POB2_DATA / "ModRunes.lua").read_text(encoding="utf-8")
    pob2 = {}
    for core in re.finditer(
        r'^\t\["((?:[^"\\]|\\.)+)"\] = \{\n(.*?)^\t\},?$', text, re.M | re.S
    ):
        slots = {}
        for slot in re.finditer(
            r'^\t\t\["([^"]+)"\] = \{\n(.*?)^\t\t\},?$', core[2], re.M | re.S
        ):
            bonded = re.search(
                r"^\t\t\t\tbonded = \{\n(.*?)^\t\t\t\t\},", slot[2], re.M | re.S
            )
            slots[slot[1]] = {
                "en": re.findall(r'^\t\t\t\t"((?:[^"\\]|\\.)*)",$', slot[2], re.M),
                "bonded": re.findall(
                    r'^\t\t\t\t\t"((?:[^"\\]|\\.)*)",$', bonded[1], re.M
                )
                if bonded
                else [],
            }
        pob2[core[1]] = slots
    for core in _pack()["socketables"]:
        theirs = pob2[pack_rules.pob_display_name(core["name"])]
        ours = {
            slot: {
                "en": [p for t in stats["en"] for p in t.split("\n")],
                "bonded": [
                    p
                    for t in stats.get("bonded", {}).get("en", [])
                    for p in t.split("\n")
                ],
            }
            for slot, stats in core["statsBySlot"].items()
        }
        # PoB 2는 여러 줄 설명의 둘째 줄 앞 공백을 남기고, 젬 품질 설명을 장비에 쓴다.
        for stats in theirs.values():
            for key in ("en", "bonded"):
                stats[key] = [
                    t.strip().replace(
                        "Spirit Reservation Efficiency",
                        "Spirit Reservation Efficiency of Skills",
                    )
                    if t.endswith("Spirit Reservation Efficiency")
                    else t.strip()
                    for t in stats[key]
                ]
        assert ours == theirs, core["name"]


def test_icons_are_the_client_webp_files_the_pack_names() -> None:
    rules = _pack()
    rows = [*rules["currencies"], *rules["omens"], *rules["essences"]]
    names = {Path(row["iconUrl"]).name for row in rows}
    assert {row["iconUrl"] for row in rows} == {
        pack_rules.ICON_URL.format(row["id"]) for row in rows
    }
    on_disk = {p.name for p in pack_rules.DEFAULT_ICONS.glob("*")}
    assert on_disk == names
    for name in names:
        data = (pack_rules.DEFAULT_ICONS / name).read_bytes()
        assert data[:4] == b"RIFF" and data[8:12] == b"WEBP", name


# ---------------------------------------------------------------- 재현


@pytest.mark.skipif(
    discover_client_archive("poe2") is None
    or not pack_rules.DEFAULT_DB_INDEX.is_file()
    or not _HAS_POB2,
    reason="PoE 2 클라이언트, DB 색인 또는 PoB 2 체크아웃이 없습니다",
)
def test_installed_client_reproduces_the_committed_pack() -> None:
    client = pack_rules.ClientRuntime(discover_client_archive("poe2"))
    rules, _ = pack_rules.build_rules(client)
    assert rules == _pack()
