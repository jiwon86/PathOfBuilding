"""Turn a prompt into bounded, read-only advice for the current PoB build."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import math
import re
from typing import Any

from pob_ai.diagnose import combat_configuration_hints, probe_sensitivity
from pob_ai.engine import Engine
from pob_ai.validate import CAUTION, ERROR, Finding, describe, judge

from .pobbin import WebInputError
from .sin_anoints import anoint_recommendations
from .sin_character import character_response
from .sin_character_catalog import CharacterLexicon
from .sin_mechanics import mechanic_response
from .sin_metrics import advisor_damage_stat
from .sin_supports import support_recommendations
from .sin_tree import node_recommendations

_MAX_PROMPT = 1000
_GOALS = ("auto", "dps", "ehp", "balanced", "sustain")
_HANGUL = re.compile(r"[ㄱ-ㅎㅏ-ㅣ가-힣]")

_INTENTS = {
    "diagnose": r"진단|약점|문제|오류|경고|병목|왜\s*죽|분석|\b(?:diagnos\w*|audit|warnings?|errors?|weak\w*|fix|dying|die|one[\s-]?shot\w*|squishy)\b",
    "anoint": r"성유|인챈트|목걸이|어노인트|인스틸|\b(?:anoint\w*|amulets?|instil\w*)\b",
    "supports": r"보조|서포트|링크|(?<![가-힣])젬(?!링)|\b(?:supports?|gems?|links?)\b",
    "nodes": r"노드|패시브|트리|포인트|찍|\b(?:nodes?|passives?|tree|points?)\b",
}
_BUILD_OVERVIEW = re.compile(
    r"전체\s*(?:빌드|요약|평가)|요약해|빌드.{0,16}(?:어때|봐\s*줘|평가|요약|검토|추천)"
    r"|전체적(?:으로)?.{0,12}(?:어때|어떠|평가|검토|추천)|^추천\s*해\s*줘[.!?]?$"
    r"|(?:뭘|무엇을|어떻게|어디부터)\s*(?:먼저\s*)?(?:올|챙|개선|강화|바꾸)"
    r"|(?:딜|화력|생존|방어|저항|마나|\behp\b).{0,12}"
    r"(?:올리고\s*싶|챙기고\s*싶|높이고\s*싶|올려|챙겨|높여|어떻게)"
    r"|\b(?:overview|summary|evaluate my build|review my build|how is my build|is my build (?:good|ok|okay|viable)|rate my build)\b"
    r"|\b(?:more (?:damage|dps)|get more (?:damage|dps)|what should i (?:improve|upgrade|change|do)|help\s*(?:me\s*)?(?:with\s*)?(?:my\s*)?build)\b"
    r"|\b(?:improve|upgrade|raise|boost|increase)\b.{0,32}"
    r"\b(?:build|damage|dps|defen\w*|ehp|surviv\w*|sustain|first)\b",
    re.I,
)
_UNSUPPORTED_LEVEL = re.compile(
    r"(?:젬|스킬|아이템|장비)\s*레벨|\b(?:gem|skill|item)\s+level\b", re.I
)
_OBJECTIVES = {
    "dps": r"딜|화력|공격|치명|피해|\b(?:dps|damage|crit\w*|offen\w*)\b",
    "ehp": r"생존|체력|방어|저항|(?:안|왜)\s*죽|탱|\b(?:ehp|life|es|defen\w*|resist\w*|surviv\w*|dying|die|one[\s-]?shot\w*|squishy|tank\w*)\b",
    "sustain": r"마나|정신력|유지|회복|흡수|재생|\b(?:mana|spirit|sustain\w*|regen\w*|leech\w*)\b",
}

_RECOMMENDERS = {
    "nodes": node_recommendations,
    "supports": support_recommendations,
    "anoint": anoint_recommendations,
}
_QUESTIONS = {
    "character": ("전직 목록 보여줘", "Which ascendancies can I choose?"),
    "nodes": ("어떤 패시브를 찍을까?", "Which passive nodes should I take?"),
    "supports": ("주력 스킬에 맞는 보조 젬은?", "Which supports fit my main skill?"),
    "anoint": ("목걸이에 어떤 성유를 쓸까?", "Which amulet anoint should I use?"),
    "diagnose": ("이 빌드의 약점을 진단해 줘", "Diagnose my build's weaknesses"),
    "overview": ("지금 무엇을 먼저 올릴까?", "What should I improve first?"),
}
_FINDINGS = {
    "skill": ("주력 스킬", "Main skill", "skills"),
    "points": ("패시브 포인트 초과", "Passive point budget exceeded", "tree"),
    "spirit": ("정신력 예약 초과", "Spirit overreserved", "skills"),
    "lineage-limit": ("계보 보조 젬 한도", "Lineage support limit", "skills"),
    "granted-skill": ("부여 스킬 장착", "Granted skill socketing", "skills"),
    "gem-level": ("젬 레벨 요구 사항", "Gem level requirement", "skills"),
    "attributes": ("능력치 요구 사항", "Attribute requirement", "items"),
    "upkeep": ("스킬 자원 유지", "Skill resource sustain", "calcs"),
    "conditional-mana-use": (
        "포위 중 마나 부족과 스킬 사용",
        "Mana use while Surrounded",
        "skills",
    ),
    "degeneration": ("지속 피해와 회복", "Degeneration and recovery", "calcs"),
    "resistances": ("원소 저항 부족", "Low elemental resistance", "items"),
    "resistances-without-flasks": (
        "플라스크가 꺼진 상태의 저항",
        "Resistances without flasks",
        "items",
    ),
    "chaos-flask-uptime": (
        "카오스 보호 플라스크 유지율",
        "Chaos protection flask uptime",
        "items",
    ),
    "first-hit": ("피격 이후 방어", "Defence after the first hit", "calcs"),
    "limits-off": ("한도를 해제한 설정", "Disabled build limits", "config"),
    "custom-mods": ("수동 추가 옵션", "Custom modifiers", "config"),
    "support-family": ("보조 젬 계열 중복", "Duplicate support family", "skills"),
    "charms": ("부적 활성화 한도", "Active charm limit", "items"),
    "empty-slots": ("빈 장비 슬롯", "Empty equipment slots", "items"),
}
_FALLBACK_FINDING = ("PoB 검증 결과", "PoB validation finding", "calcs")
_CONFIGURATION_COPY = {
    "tailwind": (
        "순풍 중첩",
        "Tailwind stacks",
        "순풍 1중첩을 가정한 비교입니다. 실제 유지할 수 있는 중첩 수를 확인하세요.",
    ),
    "eldritch_empowerment": (
        "에너지 보호막 희생",
        "Eldritch Empowerment sacrifice",
        "주문 시전에 필요한 에너지 보호막을 희생할 수 있는 경우의 비교입니다.",
    ),
    "spirit_infusion": (
        "영혼 주입 중첩",
        "Spirit Infusion stacks",
        "영혼 주입 1중첩을 가정한 비교입니다. 집중 유지 주문으로 유지할 수 있는 중첩 수를 확인하세요.",
    ),
    "soul_eater": (
        "영혼 포식자 중첩",
        "Soul Eater stacks",
        "영혼 1개를 포식한 상태의 비교입니다. 이 전투에서 얻을 수 있는 중첩 수를 확인하세요.",
    ),
    "elusive": (
        "도피 효과",
        "Elusive effect",
        "도피 버프가 활성화된 동안의 PoB 평균 효과와 비교합니다.",
    ),
}
_SURROUNDED_METRIC_COPY = {
    "AilmentThreshold": ("상태 이상 한계치", "Ailment threshold", "flat"),
    "StunThreshold": ("기절 한계치", "Stun threshold", "flat"),
    "DeflectionRating": ("튕겨내기 평점", "Deflection rating", "flat"),
    "DeflectChance": ("튕겨내기 확률", "Deflect chance", "points"),
    "BlockChance": ("공격 막기 확률", "Attack block chance", "points"),
    "SpellBlockChance": ("주문 막기 확률", "Spell block chance", "points"),
    "EffectiveMovementSpeedMod": ("이동 속도", "Movement speed", "relative"),
    "HitChance": ("명중 확률", "Chance to hit", "points"),
    "Accuracy": ("명중", "Accuracy rating", "flat"),
    "MainHand.Accuracy": ("주 무기 명중", "Main hand accuracy rating", "flat"),
    "OffHand.Accuracy": ("보조 무기 명중", "Off hand accuracy rating", "flat"),
    "LifeRegenRecovery": ("생명력 재생", "Life regeneration", "rate"),
}
_CONFIGURATION_CONDITIONS = {
    "conditionHitRecently": ("최근 명중", "Hit recently"),
    "conditionCritRecently": ("최근 치명타", "Crit recently"),
    "conditionKilledRecently": ("최근 적 처치", "Killed recently"),
    "conditionShockedEnemyRecently": ("최근 적 감전 유발", "Shocked an enemy recently"),
    "conditionBeenHitRecently": ("최근 피격", "Hit by an enemy recently"),
    "conditionChilledEnemyRecently": ("최근 적 냉각 유발", "Chilled an enemy recently"),
    "conditionUsedSkillRecently": ("최근 스킬 사용", "Used a skill recently"),
    "conditionCastSpellRecently": ("최근 주문 시전", "Cast a spell recently"),
    "conditionUsedMovementSkillRecently": (
        "최근 이동 스킬 사용",
        "Used a movement skill recently",
    ),
    "infusedChannellingInfusion": ("집중 유지 중 주입", "Infused Channelling buff"),
    "conditionInfusionConsumedRecently": (
        "최근 원소 주입 소모",
        "Consumed Infusion recently",
    ),
}


def read_question(body: Any) -> tuple[str, str, str]:
    """Validate the JSON input and resolve its output language."""
    if not isinstance(body, dict):
        raise WebInputError("질문 요청은 JSON 객체여야 합니다")
    prompt = body.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > _MAX_PROMPT:
        raise WebInputError("prompt는 1자 이상 1000자 이하의 문자열이어야 합니다")
    lang = body.get("lang", "ko" if _HANGUL.search(prompt) else "en")
    if lang not in ("ko", "en"):
        raise WebInputError("lang은 ko 또는 en이어야 합니다")
    focus = body.get("focus", "auto")
    if focus not in _GOALS:
        raise WebInputError(
            "focus는 auto, dps, ehp, balanced, sustain 중 하나여야 합니다"
        )
    return prompt.strip(), lang, focus


def _goal(prompt: str, focus: str) -> str:
    if focus != "auto":
        return focus
    goals = [
        key for key, pattern in _OBJECTIVES.items() if re.search(pattern, prompt, re.I)
    ]
    return goals[0] if len(goals) == 1 else "balanced"


def _advice_intent(prompt: str) -> str:
    return next(
        (key for key, pattern in _INTENTS.items() if re.search(pattern, prompt, re.I)),
        "overview" if _BUILD_OVERVIEW.search(prompt) else "help",
    )


def _help(goal: str, korean: bool) -> dict[str, Any]:
    language_index = 0 if korean else 1
    return {
        "intent": "help",
        "goal": goal,
        "mood": "idle",
        "reply": (
            "이 요청은 아직 처리할 수 없습니다. 직업·전직·레벨 변경, 패시브나 "
            "보조 젬 추천, 목걸이 성유, 빌드 진단을 도와드릴 수 있어요. ‘감전이 뭐야?’처럼 메커니즘을 물어봐도 됩니다."
            if korean
            else "I couldn't match that request to a build action. Ask about changing your class, "
            "ascendancy, or level, or about passives, support gems, anoints, and build diagnosis. "
            "You can also ask how a mechanic works, such as ‘What is Shock?’"
        ),
        "recommendations": [],
        "followups": [
            _QUESTIONS[key][language_index]
            for key in ("character", "supports", "diagnose")
        ],
    }


def _insight(
    title: str,
    detail: str,
    severity: str,
    tab: str,
    *,
    damage_pct: float | None = None,
    ehp_pct: float | None = None,
) -> dict[str, Any]:
    return {
        "kind": "insight",
        "title": title,
        "subtitle": detail,
        "severity": severity,
        "dpsDeltaPct": damage_pct,
        "ehpDeltaPct": ehp_pct,
        "canApply": False,
        "applyPayload": {"type": "open_tab", "tab": tab},
    }


def _finding_card(
    finding: Finding, korean: bool, profile: dict[str, Any]
) -> dict[str, Any]:
    ko, en, tab = _FINDINGS.get(finding.rule, _FALLBACK_FINDING)
    detail = finding.message
    if korean and finding.rule == "conditional-mana-use":
        stats = profile["stats"]
        detail = (
            f"{profile['mainSkill']['name']}의 1회 마나 비용은 {stats['ManaCost']:g}이고 "
            f"미예약 마나는 {stats['ManaUnreserved']:g}입니다. "
            "포위 중에는 Defy II 효과로 마나가 부족해도 이 스킬을 사용할 수 있습니다. "
            "PoB는 이 효과를 계산하지 않으므로 초당 소모와 회복 수치는 별도로 확인하세요."
        )
    return _insight(ko if korean else en, detail, finding.weight, tab)


def _surrounded_change(before: float, after: float, unit: str, korean: bool) -> str:
    delta = after - before
    if unit == "relative":
        return f"{delta / before:+.1%}" if before else f"{before:g}× → {after:g}×"
    if unit == "rate":
        return f"{delta:+.1f}/초" if korean else f"{delta:+.1f}/s"
    value = f"{delta:+.1f}".rstrip("0").rstrip(".")
    if unit == "points":
        return f"{value}%p" if korean else f"{value} pp"
    return value


def _surrounded_detail(hint: dict[str, Any], korean: bool) -> str:
    context = hint["surrounded"]
    count = context["minimum_enemies"]
    radius = context.get("radius_metres")
    distance = context["enemy_distance_metres"]
    if radius is None:
        detail = (
            "실제로 포위된 전투에서 ‘포위 상태’ 설정을 적용했을 때의 PoB 비교입니다."
            if korean
            else "This PoB comparison applies the Surrounded setting for an encounter where you are surrounded."
        )
    else:
        detail = (
            f"{radius:g}m 이내에 적이 {count:g}명 이상 있을 때의 PoB 비교입니다. 설정된 대상 거리는 {distance:g}m입니다."
            if korean
            else f"This PoB comparison assumes {count:g} or more enemies within {radius:g} m. The configured target distance is {distance:g} m."
        )
        if count == 1 and distance > radius:
            detail += (
                " 대상이 이 반경 안에 들어오는 거리로 설정하면 PoB가 포위 상태를 자동으로 적용합니다."
                if korean
                else " PoB automatically applies Surrounded if the configured target distance is within this radius."
            )
    utility_changes = hint["utility_changes"]
    changes = []
    for key, (ko, en, unit) in _SURROUNDED_METRIC_COPY.items():
        if change := utility_changes.get(key):
            value = _surrounded_change(change["before"], change["after"], unit, korean)
            changes.append(f"{ko if korean else en} {value}")
    if changes:
        detail += " " + " · ".join(changes) + "."
    sources = context["sources"]
    if sources:
        names = ", ".join(
            "수동 추가 옵션" if korean and name == "Custom modifiers" else name
            for name in sources[:4]
        )
        if len(sources) > 4:
            extra = len(sources) - 4
            names += f" 외 {extra}개" if korean else f" and {extra} more"
        detail += (
            f" 포위 조건을 참조하는 효과는 {names}입니다."
            if korean
            else f" Effects that check Surrounded include {names}."
        )
    return detail


def _configuration_cards(engine: Engine, korean: bool) -> list[dict[str, Any]]:
    cards = []
    for hint in combat_configuration_hints(engine):
        kind = hint["kind"]
        detail = hint["condition"]
        if kind == "shock_stacks":
            title = "감전 중첩 전투 설정" if korean else "Shock stack configuration"
            stacks = hint["current_stacks"]
            detail = (
                f"현재 PoB 계산은 감전 {stacks:g}중첩 기준입니다. 실제로 감전 두 중첩을 유지할 수 있다면 "
                "전투 설정에서 적 감전과 중첩 수 2를 확인하세요."
                if korean
                else f"The current calculation applies {stacks:g} shock stacks. If you can maintain two on the target, "
                "check Enemy is Shocked and set the shock stack count to two in Combat Settings."
            )
        elif kind == "chill_stacks":
            title = "냉각 중첩 전투 설정" if korean else "Chill stack configuration"
            current, compared = hint["current_chill"], hint["compared_chill"]
            detail = (
                f"현재 냉각 효과는 {current:g}%입니다. 실제로 두 중첩을 유지한다면 냉각 효과 {compared:g}%로 계산됩니다."
                if korean
                else f"Current chill is {current:g}%. Maintaining two chills would be modelled as {compared:g}%."
            )
        elif kind == "fortification":
            title = (
                "방어 상승 중첩 전투 설정"
                if korean
                else "Fortification stack configuration"
            )
            current, compared = hint["current_stacks"], hint["compared_stacks"]
            detail = (
                f"현재 PoB는 {current:g}중첩을 적용합니다. 비교 수치는 실제로 유지하는 중첩이 {compared:g}개인 경우입니다."
                if korean
                else f"PoB applies {current:g} stacks in the current calculation. The comparison uses {compared:g}."
            )
        elif kind == "surrounded":
            title = "포위 상태 전투 설정" if korean else "Surrounded combat setting"
            detail = _surrounded_detail(hint, korean)
        elif kind == "conditional_effect":
            option = next(iter(hint["test_config"]))
            label = hint["label"]
            title = _CONFIGURATION_CONDITIONS.get(option, (label, label))[
                0 if korean else 1
            ]
            if korean:
                detail = (
                    f"전투 설정의 ‘{title}’ 조건이 실제로 성립하는 경우의 비교입니다."
                )
        else:
            ko, en, explanation = _CONFIGURATION_COPY[kind]
            title = ko if korean else en
            if korean:
                detail = explanation
        damage, ehp = hint["damage_gain"], hint["ehp_gain"]
        cards.append(
            _insight(
                title,
                detail,
                "info",
                "config",
                damage_pct=None if damage is None else 100 * damage,
                ehp_pct=None if ehp is None else 100 * ehp,
            )
        )
    return cards


def _sensitivity_card(engine: Engine, goal: str, korean: bool) -> list[dict[str, Any]]:
    probe = probe_sensitivity(engine)
    field = {"ehp": "ehp_gain", "sustain": "mana_margin_delta"}.get(goal, "damage_gain")
    best = max(
        (row for row in probe["probes"] if row[field] is not None and row[field] > 0),
        key=lambda row: row[field],
        default=None,
    )
    if best is None:
        return []
    detail = best["line"]
    if goal == "sustain":
        margin = best["mana_margin_delta"]
        detail += (
            f" · 마나 수지 {margin:+.1f}/초"
            if korean
            else f" · mana margin {margin:+.1f}/s"
        )
    return [
        _insight(
            "가상 옵션 실측" if korean else "Marginal stat test",
            detail,
            "info",
            "calcs",
            damage_pct=None
            if best["damage_gain"] is None
            else 100 * best["damage_gain"],
            ehp_pct=None if best["ehp_gain"] is None else 100 * best["ehp_gain"],
        )
    ]


def _stat_text(value: Any, korean: bool) -> str:
    if isinstance(value, (int, float)) and math.isfinite(value):
        return f"{value:,.0f}" if value >= 100 else f"{value:,.1f}"
    return "측정 불가" if korean else "unavailable"


def _reply(
    summary: dict[str, Any],
    recommendations: list[dict[str, Any]],
    *,
    intent: str,
    goal: str,
    korean: bool,
) -> str:
    label = summary["damageLabel"]
    damage, ehp = (_stat_text(summary[key], korean) for key in ("damage", "ehp"))
    text = (
        f"현재 설정에서 {label}은 {damage}, EHP(유효체력)는 {ehp}입니다."
        if korean
        else f"With your current settings, {label} is {damage} and effective hit pool is {ehp}."
    )
    errors, cautions = summary["errorCount"], summary["cautionCount"]
    if intent in ("diagnose", "overview"):
        text += (
            f" 검증에서 오류 {errors}개와 주의 사항 {cautions}개를 찾았습니다."
            if korean
            else f" Validation found {errors} errors and {cautions} cautions."
        )
    change = max(
        (row for row in recommendations if row["canApply"]),
        key=lambda row: row["_gain"],
        default=None,
    )
    if change is not None:
        title = change["title"]
        delta = change.get("ehpDeltaPct" if goal == "ehp" else "dpsDeltaPct")
        axis = "EHP" if goal == "ehp" else "DPS"
        measured = (
            "" if delta is None or goal == "sustain" else f" ({axis} {delta:+.1f}%)"
        )
        text += (
            f" 측정한 후보 중 {title}{measured}부터 살펴보세요."
            if korean
            else f" Of the changes tested, start with {title}{measured}."
        )
    elif intent != "diagnose":
        text += (
            " 이번에 측정한 후보에서 적용할 개선안을 찾지 못했습니다."
            if korean
            else " The candidates tested yielded no applicable improvement."
        )
    return text


def advise(
    engine: Engine,
    prompt: str,
    lang: str,
    focus: str,
    *,
    character_lexicon: Callable[[], CharacterLexicon] | None = None,
    load_keywords: Callable[[], Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read the current configuration and measure only the changes relevant to the question."""
    goal = _goal(prompt, focus)
    korean = lang == "ko"
    equipment_level = bool(_UNSUPPORTED_LEVEL.search(prompt))
    character = None
    if not equipment_level:
        character = character_response(
            engine,
            prompt,
            lang,
            goal,
            character_lexicon
            or (lambda: CharacterLexicon({engine.game: engine.classes()})),
        )
        if character and any(
            card.get("autoApply") for card in character["recommendations"]
        ):
            return character
    intent = _advice_intent(prompt)
    mechanics = mechanic_response(
        engine, prompt, lang, goal, "character" if character else intent, load_keywords
    )
    if mechanics is not None:
        return mechanics
    if equipment_level:
        return _help(goal, korean)
    if character is not None:
        return character
    if intent == "help":
        return _help(goal, korean)
    profile = describe(engine)
    findings = [
        finding for finding in judge(profile) if finding.weight in (ERROR, CAUTION)
    ]
    stats = profile["stats"]
    metric = advisor_damage_stat(stats)
    summary = {
        "damageLabel": {
            "FullDPS": "전체 DPS" if korean else "Full DPS",
            "CombinedDPS": "주력 스킬 DPS" if korean else "Main skill DPS",
            "Minion.CombinedDPS": "소환수 DPS" if korean else "Minion DPS",
        }[metric],
        "damage": stats.get(metric, 0),
        "ehp": stats.get("TotalEHP"),
        "errorCount": sum(finding.weight == ERROR for finding in findings),
        "cautionCount": sum(finding.weight == CAUTION for finding in findings),
    }

    recommendations: list[dict[str, Any]] = []
    if intent == "diagnose":
        recommendations.extend(
            _finding_card(finding, korean, profile) for finding in findings[:5]
        )
        recommendations.extend(_configuration_cards(engine, korean))
        recommendations.extend(_sensitivity_card(engine, goal, korean))
    elif intent == "overview":
        recommendations.extend(
            _finding_card(finding, korean, profile) for finding in findings[:2]
        )
        recommendations.extend(node_recommendations(engine, goal, lang, limit=2))
        recommendations.extend(support_recommendations(engine, goal, lang, limit=2))
    else:
        recommendations.extend(_RECOMMENDERS[intent](engine, goal, lang, limit=3))

    if intent in ("diagnose", "overview") and summary["errorCount"]:
        mood = "warning"
    else:
        mood = (
            "recommend" if any(row["canApply"] for row in recommendations) else "idle"
        )
    reply = _reply(summary, recommendations, intent=intent, goal=goal, korean=korean)
    points = profile["points"]
    if (
        intent in ("nodes", "overview")
        and points["used"] >= points["available"]
        and not any(row["kind"] == "node" for row in recommendations)
    ):
        reply += (
            " 일반 패시브 포인트가 남아 있지 않습니다."
            if korean
            else " There are no unspent normal passive points."
        )
    if intent == "anoint" and "Amulet" in profile["emptySlots"]:
        reply += (
            " 목걸이 슬롯이 비어 있습니다." if korean else " Your amulet slot is empty."
        )
    for recommendation in recommendations:
        recommendation.pop("_gain", None)
    language_index = 0 if korean else 1
    return {
        "intent": intent,
        "goal": goal,
        "mood": mood,
        "reply": reply,
        "summary": summary,
        "recommendations": recommendations,
        "followups": [
            pair[language_index] for key, pair in _QUESTIONS.items() if key != intent
        ][:3],
    }
