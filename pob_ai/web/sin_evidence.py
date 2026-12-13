"""Read-only Sin cards for skill calculations and main-skill timing."""

from __future__ import annotations

from typing import Any

from pob_ai.engine import Engine
from pob_ai.validate import CADENCE_STATS, skill_cadence, skill_coverage

from .sin_intents import examples


def _has_main(skills: dict[str, Any], main: dict[str, Any]) -> bool:
    # An empty group still has a PoB calculation for Punch or Default Attack.
    if main["disabled"] or not main.get("name"):
        return False
    return any(
        group["index"] == skills["mainSocketGroup"]
        and group["enabled"]
        and any(gem["enabled"] and not gem["support"] for gem in group["gems"])
        for group in skills["groups"]
    )


def _missing_main(intent: str, lang: str, goal: str) -> dict[str, Any]:
    return {
        "intent": intent,
        "goal": goal,
        "mood": "warning",
        "reply": (
            "사용 가능한 주력 스킬이 없습니다. 스킬 탭에서 현재 장비로 쓸 수 있는 스킬을 켜고 주력으로 선택해 주세요."
            if lang == "ko"
            else "No main skill is active. In Skills, enable a skill you can use with your gear and select it as your main skill."
        ),
        "recommendations": [],
        "followups": examples(lang, "diagnose", "character", "mechanic"),
    }


def _coverage_card(row: dict[str, Any], korean: bool) -> dict[str, Any]:
    if row["main"]:
        label = "주력 스킬" if korean else "Main skill"
    else:
        label = "연관 스킬" if korean else "Related skill"
    evidence = {
        "sources": [
            "장착 젬과 장비, PoB 전투 설정"
            if korean
            else "Equipped gems, items and PoB combat settings"
        ]
    }
    if row["assumedByConfig"]:
        evidence["assumptions"] = [
            "설정한 조건을 실제 전투에서도 유지할 수 있는지 확인하세요."
            if korean
            else "Check whether you can maintain the configured conditions in combat."
        ]
    if row["unmodelled"]:
        evidence["limitations"] = [
            "미반영 효과가 수치를 얼마나 바꾸는지는 알 수 없습니다."
            if korean
            else "The size of each omitted effect is unknown."
        ]
    group = row["group"]
    return {
        "kind": "coverage",
        "title": row["skill"],
        "subtitle": f"{label} · 그룹 {group}" if korean else f"{label} · Group {group}",
        "canApply": False,
        "evidence": evidence,
        "coverageData": row,
    }


def coverage_response(engine: Engine, lang: str, goal: str) -> dict[str, Any]:
    """Keep PoB's measured main skill separate from related skills and gaps."""
    skills = engine.get_skills(include_tooltips=True, include_support_state=True)
    evaluation = engine.evaluate("all")
    main = evaluation["mainSkill"]
    if not _has_main(skills, main):
        return _missing_main("coverage", lang, goal)
    rows = skill_coverage(
        skills=skills,
        main_skill=main,
        stats=evaluation["stats"],
        config=engine.get_config()["changed"],
        unsupported=engine.diagnostics()["unsupported"],
        game=engine.game,
    )
    rows.sort(key=lambda row: not row["main"])
    korean = lang == "ko"
    return {
        "intent": "coverage",
        "goal": goal,
        "mood": "idle",
        "reply": (
            f"PoB가 계산한 {main['name']} 수치와 전투 설정, 미반영 효과를 구분했습니다. 연계 스킬까지 합친 실전 DPS는 계산하지 않았습니다."
            if korean
            else f"Here are PoB’s numbers for {main['name']}, the configured assumptions and any omitted effects. These figures do not measure full combo DPS."
        ),
        "recommendations": [_coverage_card(row, korean) for row in rows],
        "followups": examples(lang, "cadence", "config", "diagnose"),
    }


def _timing_text(data: dict[str, Any], korean: bool) -> str:
    requested = data["requestedIntervalSec"]
    interval = data["effectiveIntervalSec"]
    if requested is None:
        return (
            "사용 간격을 지정하지 않아 PoB의 연속 사용 기준을 적용했습니다."
            if korean
            else "No interval was specified, so this uses PoB’s continuous-use estimates."
        )
    if interval > requested:
        return (
            f"재사용 대기시간 때문에 요청한 {requested:g}초보다 긴 {interval:g}초 간격으로 계산했습니다."
            if korean
            else f"The cooldown extends the requested {requested:g} s interval to {interval:g} s."
        )
    return (
        f"주력 스킬을 {interval:g}초마다 한 번 사용한다고 가정했습니다."
        if korean
        else f"This assumes one use of your main skill every {interval:g} s."
    )


def cadence_response(
    engine: Engine, lang: str, goal: str, interval_sec: float | None
) -> dict[str, Any]:
    """Project one main-skill scenario without changing the build or its DPS."""
    evaluation = engine.evaluate(CADENCE_STATS)
    main = evaluation["mainSkill"]
    if not _has_main(engine.get_skills(), main):
        return _missing_main("cadence", lang, goal)
    data = skill_cadence(evaluation["stats"], interval_sec)
    korean = lang == "ko"
    shortfall = any(pool["canPayOnce"] is False for pool in data["resources"].values())
    reply = _timing_text(data, korean)
    if shortfall:
        reply += (
            " 현재 가용 자원이 1회 사용 비용보다 적습니다."
            if korean
            else " Available resources fall short of the upfront cost."
        )
    elif not data["resources"]:
        reply += (
            " PoB에 1회 또는 초당 자원 소모량이 표시되지 않습니다."
            if korean
            else " PoB reports no per-use or per-second resource cost."
        )
    limitations = [
        "다른 스킬과 연계 준비 비용은 제외했습니다."
        if korean
        else "Costs exclude other skills and combo setup."
    ]
    evidence = {
        "sources": ["PoB 주력 스킬 계산" if korean else "PoB main skill calculation"],
        "limitations": limitations,
    }
    if "singleDot" in data or "maxUptime" in data.get("ignite", {}):
        evidence["assumptions"] = [
            "매 주기마다 효과가 한 번 적용된다고 가정한 최대 유지율입니다."
            if korean
            else "Uptime is an upper limit assuming one successful application per interval."
        ]
        limitations.append(
            "주기별 DPS는 해당 효과에만 적용되며 PoB 총 DPS는 그대로입니다."
            if korean
            else "Interval DPS covers only the listed effect. PoB totals stay unchanged."
        )
    if "unmodelled" in data.get("ignite", {}):
        limitations.append(
            "점화 한도가 1개로 확인될 때만 점화 유지율을 계산할 수 있습니다."
            if korean
            else "Ignite uptime requires a known limit of one ignite."
        )
    card = {
        "kind": "cadence",
        "title": main["name"],
        "subtitle": "주력 스킬 사용 주기와 비용"
        if korean
        else "Main skill timing and costs",
        "canApply": False,
        "evidence": evidence,
        "cadenceData": data,
    }
    return {
        "intent": "cadence",
        "goal": goal,
        "mood": "warning" if shortfall else "idle",
        "reply": reply,
        "recommendations": [card],
        "followups": examples(
            lang,
            "coverage" if engine.game == "poe2" else "config",
            "diagnose",
            "supports",
        ),
    }
