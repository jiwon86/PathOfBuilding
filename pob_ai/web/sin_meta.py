"""Read-only suggestions for active gems in PoE 2 granted meta skills."""

from __future__ import annotations

from typing import Any

from pob_ai.engine import Engine, case_refusal

from .sin_intents import examples

_GROUP_LIMIT = 3
_CARD_LIMIT = 3


def _has_space(engine: Engine, skills: dict[str, Any], group: dict[str, Any]) -> bool:
    gems = group["gems"]
    if len(gems) >= 1 + engine.profile.max_supports:
        return False
    # PoB counts a granted group against Skill Slots from its first enabled
    # socketed active gem. Support gems alone do not consume a skill slot.
    return skills["usedSkillSlots"] < skills["skillSlots"] or any(
        gem["isGem"] and gem["enabled"] and not gem["support"] for gem in gems[1:]
    )


def _targets(engine: Engine, group: dict[str, Any]) -> list[dict[str, Any]]:
    options = engine.compatible_supports(group["index"])
    gems = group["gems"]
    if (
        not options["acceptsActiveGems"]
        or gems[0]["name"] not in options["metaSupports"]
    ):
        return []
    occupied = {gem["name"] for gem in gems}
    # Prefer direct targets with a lower engraving tier. The engine separately
    # checks the character level and the granted root's rules on each append.
    candidates = sorted(
        (
            row
            for row in options["compatibleActives"]
            if row["compatible"] and row["name"] not in occupied
        ),
        key=lambda row: ("meta" in row["tags"], row["tier"], row["name"]),
    )
    return [
        {
            "group": group["index"],
            "index": len(gems) + 1,
            "name": row["name"],
            "support": False,
        }
        for row in candidates[:_CARD_LIMIT]
    ]


def _cards(
    engine: Engine, groups: list[dict[str, Any]], ko: bool
) -> list[dict[str, Any]]:
    # Offer one alternative per group before filling any remaining cards.
    choices = sorted(
        (
            (rank, group, edit)
            for group in groups[:_GROUP_LIMIT]
            for rank, edit in enumerate(_targets(engine, group))
        ),
        key=lambda choice: choice[0],
    )
    if not choices:
        return []
    previews = engine.what_if(
        [{"gem": edit} for _, _, edit in choices], stats=[], per_case_status=True
    )
    cards = []
    for (_, group, edit), result in zip(choices, previews["results"], strict=True):
        if case_refusal(result, expected={"invalid_argument"}) is not None:
            continue
        root = group["gems"][0]["name"]
        action = "호환 액티브 젬 추가" if ko else "Add compatible active gem"
        check = "PoB 2 젬 연결 미리보기" if ko else "PoB 2 socket preview"
        cards.append(
            {
                "kind": "support",
                "title": edit["name"],
                "subtitle": f"{root} · {action}",
                "canApply": True,
                "applyPayload": {"type": "patch_gem", **edit},
                "evidence": {
                    "sources": [f"{check} · {root} · {group['source']}"],
                    "limitations": [
                        "발동 빈도와 능력치, 자원 요구 사항은 직접 확인하세요."
                        if ko
                        else "Check trigger frequency, attributes and resource costs separately."
                    ],
                },
            }
        )
    return cards[:_CARD_LIMIT]


def meta_response(engine: Engine, lang: str, goal: str) -> dict[str, Any]:
    ko = lang == "ko"
    skills = engine.get_skills(include_tooltips=True)
    granted = [
        group
        for group in skills["groups"]
        if group.get("source")
        and group["enabled"]
        and not group.get("noSupports")
        and (gems := group["gems"])
        and gems[0]["enabled"]
        and "Meta" in gems[0].get("tooltip", {}).get("tagString", "").split(", ")
    ]
    available = [group for group in granted if _has_space(engine, skills, group)]
    cards = _cards(engine, available, ko)
    if cards:
        reply = (
            "부여 메타 스킬의 빈 홈에 호환되는 액티브 젬입니다. 같은 홈의 후보 중 하나만 선택하세요."
            if ko
            else "These active gems are compatible with your granted meta skills. Choose one option per open socket."
        )
    elif not granted:
        reply = (
            "활성화된 부여 메타 스킬 중 젬을 연결할 수 있는 스킬이 없습니다."
            if ko
            else "No enabled granted meta skill with link sockets was found."
        )
    elif not available:
        reply = (
            "부여 메타 스킬에 젬을 추가할 빈 홈이나 스킬 슬롯이 부족합니다."
            if ko
            else "There is no free socket or skill slot for another active gem."
        )
    else:
        reply = (
            "확인한 후보 중 현재 레벨과 연결 조건에 맞는 액티브 젬이 없습니다."
            if ko
            else "None of the candidates checked fit your current level and socket requirements."
        )
    return {
        "intent": "meta",
        "goal": goal,
        "mood": "recommend" if cards else "idle",
        "reply": reply,
        "recommendations": cards,
        "followups": examples(lang, "coverage", "supports", "diagnose"),
    }
