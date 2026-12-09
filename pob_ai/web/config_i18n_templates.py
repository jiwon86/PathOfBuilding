"""Korean templates for recurring, complete PoB Configuration phrases."""

from __future__ import annotations

import re
from collections.abc import Callable

from pob_ai.games import GameId

NounLookup = Callable[[str], str | None]

# Native option subjects whose configuration meaning is more precise than a
# skill or passive node of the same name.
_TERMS = {
    "accuracy": "정확도",
    "adrenaline": "아드레날린",
    "ailment": "상태 이상",
    "alchemist's genius": "연금술사의 천재성",
    "arcane surge": "비전 쇄도",
    "armour": "방어도",
    "blind": "실명",
    "blitz charges": "공세 충전",
    "blood charges": "피 충전",
    "brands": "낙인",
    "burning ground": "용암 지대",
    "caustic ground": "부식성 지대",
    "challenger charges": "도전자 충전",
    "chaos resistance": "카오스 저항",
    "chill": "냉각",
    "chilled ground": "냉각 지대",
    "cold": "냉기",
    "cold damage": "냉기 피해",
    "cold resistance": "냉기 저항",
    "consecrated ground": "신성화 지대",
    "corrosion": "부식",
    "corrupted blood": "타락한 피",
    "daze": "혼미",
    "elemental ailments": "원소 상태 이상",
    "elusive": "도피",
    "endurance charge": "인내 충전",
    "endurance charges": "인내 충전",
    "endur. charges": "인내 충전",
    "energy shield": "에너지 보호막",
    "evasion": "회피",
    "fire": "화염",
    "fire damage": "화염 피해",
    "fire resistance": "화염 저항",
    "fortification": "방어 상승",
    "freeze": "동결",
    "frenzy charge": "격분 충전",
    "frenzy charges": "격분 충전",
    "fungal ground": "곰팡이 지대",
    "gale force": "강풍의 힘",
    "ghost shrouds": "유령 연막",
    "ignite": "점화",
    "impales": "꿰뚫기",
    "inspiration charges": "영감 충전",
    "intensity": "격화",
    "life": "생명력",
    "lifetap": "생명력 전환",
    "lightning": "번개",
    "lightning damage": "번개 피해",
    "lightning resistance": "번개 저항",
    "mana": "마나",
    "mana burn": "마나 연소",
    "movement speed": "이동 속도",
    "onslaught": "맹공",
    "phasing": "차원 능력",
    "physical damage": "물리 피해",
    "physical damage reduction": "물리 피해 감소",
    "poison": "중독",
    "power charge": "권능 충전",
    "power charges": "권능 충전",
    "profane ground": "부정 지대",
    "rage": "격노",
    "rampage kills": "광란 중 처치",
    "shock": "감전",
    "shocked ground": "감전 지대",
    "scorch": "그을림",
    "siphoning charges": "흡수 충전",
    "soul eater": "영혼 포식자",
    "tailwind": "순풍",
    "unholy might": "불경한 힘",
    "virulence": "병독성",
    "withered": "위축",
}
_GAME_TERMS = {
    "poe1": {"infusion": "주입"},
    "poe2": {"infusion": "원소 주입", "presence": "접근"},
}
_COUNT_TERMS = {
    "active brands": "활성화된 낙인",
    "bleeds": "출혈",
    "brands attached to enemy": "적에게 부착된 낙인",
    "brands attached to the enemy": "적에게 부착된 낙인",
    "broken armour": "파괴된 방어도",
    "corpses consumed recently": "최근 소모한 시체",
    "enemies killed by minions recently": "최근 소환수가 처치한 적",
    "enemies killed by totems recently": "최근 토템이 처치한 적",
    "enemies killed recently": "최근 처치한 적",
    "hits suppressed recently": "최근 억제한 적중",
    "ignites": "점화",
    "ignites applied recently": "최근 유발한 점화",
    "linked targets": "연결된 대상",
    "mines detonated recently": "최근 폭발시킨 지뢰",
    "mines per throw": "한 번에 투척하는 지뢰",
    "nearby allies": "주변 동료",
    "nearby corpses": "주변 시체",
    "nearby enemies": "주변 적",
    "nearby non-golem minions": "주변의 골렘 이외 소환수",
    "nearby rare or unique enemies": "주변 희귀 또는 고유 적",
    "non-shocked enemies shocked recently": "최근 감전이 없던 상태에서 감전시킨 적",
    "permanent minions": "영구적인 소환수",
    "poisons": "중독",
    "poisons applied recently": "최근 유발한 중독",
    "recently applied ailments": "최근 유발한 상태 이상",
    "shocked enemies killed recently": "최근 처치한 감전된 적",
    "skills used recently": "최근 사용한 스킬",
    "summoned minions": "소환한 소환수",
    "summoned totems": "소환한 토템",
    "times skill has chained": "스킬이 연쇄한 횟수",
    "times skill has forked": "스킬이 갈라진 횟수",
    "times skill has pierced": "스킬이 관통한 횟수",
    "times your attacks have crit recently": "최근 공격이 치명타로 적중한 횟수",
    "times you have been hit recently": "최근 피격된 횟수",
    "traps per throw": "한 번에 투척하는 덫",
    "traps triggered recently": "최근 발동한 덫",
    "warcries used recently": "최근 사용한 함성",
}
_COUNT_AMOUNTS = {
    "life spent recently": "최근 소모한 생명력",
    "mana spent recently": "최근 소모한 마나",
}
_MAX_OR_AVG = {
    "maximum": "최대치가 아닐 때",
    "average": "평균값이 아닐 때",
}
_CONDITIONS = {
    "bleeding": "출혈",
    "blinded": "실명",
    "brittle": "허약",
    "burning": "화상",
    "chilled": "냉각",
    "cursed": "저주",
    "dazed": "혼미",
    "electrocuted": "전기 처형",
    "elusive": "도피",
    "fortified": "방어 상승",
    "frozen": "동결",
    "heavy stunned": "강력 기절",
    "hindered": "이동 방해",
    "ignited": "점화",
    "immobilised": "이동 불가",
    "intimidated": "위협",
    "on full life": "최대 생명력",
    "on low life": "낮은 생명력",
    "pinned": "고정",
    "poisoned": "중독",
    "sapped": "활력 감소",
    "scorched": "그을림",
    "shocked": "감전",
    "stunned": "기절",
    "surrounded": "포위",
    "taunted": "도발",
    "unnerved": "낙담",
}
_RECENT_SKILL_TYPES = {
    "brand skill": "낙인 스킬",
    "cold skill": "냉기 스킬",
    "fire skill": "화염 스킬",
    "minion skill": "소환수 스킬",
    "movement skill": "이동 스킬",
    "retaliation skill": "반격 스킬",
    "skill": "스킬",
    "travel skill": "이동 스킬",
    "vaal skill": "바알 스킬",
    "warcry": "함성",
}
_RECENT = {
    "attacked": "공격",
    "been crit": "피격 시 치명타",
    "been hit": "피격",
    "been hit by an attack": "공격에 피격",
    "blocked": "막기",
    "blocked a spell": "주문 막기",
    "blocked an attack": "공격 막기",
    "cast a spell": "주문 시전",
    "chilled an enemy": "적 냉각 유발",
    "crit": "치명타 적중",
    "cursed an enemy": "적 저주",
    "detonated a mine": "지뢰 폭발",
    "dodge rolled": "회피 구르기 사용",
    "frozen an enemy": "적 동결 유발",
    "hit": "적중",
    "hit with a spell": "주문 적중",
    "ignited an enemy": "적 점화 유발",
    "killed": "처치",
    "linked": "연결",
    "poisoned an enemy": "적 중독 유발",
    "shocked an enemy": "적 감전 유발",
    "stunned an enemy": "적 기절 유발",
    "thrown a trap or mine": "덫 또는 지뢰 투척",
    "triggered a trap": "덫 발동",
    "triggered a skill": "스킬 발동",
}
_RECENT_ELEMENTS = {
    "cold": "냉기",
    "fire": "화염",
    "light.": "번개",
    "lightning": "번개",
}
# Native headings also include item-granted skills and PoE1 skills retained
# in the PoE2 configuration catalogue, outside the current gem dictionaries.
_HEADING_KO = {
    "aspect of lunaris": "루나리스의 위상",
    "aspect of solaris": "솔라리스의 위상",
    "aspect of the avian": "새의 위상",
    "aspect of the cat": "고양이의 위상",
    "aspect of the crab": "게의 위상",
    "aspect of the spider": "거미의 위상",
    "balance of terror curse disable": "공포의 균형 저주 적용 제외",
    "banner skills": "깃발 스킬",
    "barkskin": "껍질피부",
    "blood sacrament": "피 성체",
    "brand skills": "낙인 스킬",
    "brands": "낙인 스킬",
    "carrion golem": "부패 골렘",
    "consecrated path of endurance": "인내의 축성의 진격",
    "cruelty": "잔혹",
    "curse skills": "저주 스킬",
    "divine sentinel auras": "신성한 파수꾼 오라",
    "doom blast": "멸망 폭발",
    "embrace madness": "광기의 수용",
    "fresh meat": "신선한 고기 보조",
    "frost shield": "서리 방패",
    "goreblossom": "선혈화",
    "greater harbinger of time": "상위 시간의 선구자",
    "harbinger of time": "시간의 선구자",
    "herald of agony": "고통의 전령",
    "herald of the hive": "벌레집의 전령",
    "hex": "사술",
    "infusion": "주입",
    "intensify": "격화 보조",
    "knockback": "밀어내기",
    "link skills": "연결 스킬",
    "map prefix modifiers": "지도 접두어 속성",
    "map suffix modifiers": "지도 접미어 속성",
    "misty reflection": "연무의 투영",
    "multi-part area skills": "여러 범위로 구성된 스킬",
    "physical aegis": "물리 비호",
    "player is cursed by": "플레이어에게 적용된 저주",
    "predator": "포식자 보조",
    "rage vortex": "격노 소용돌이",
    "raise spectre": "망령 소환",
    "raise spiders": "거미 소환",
    "shrapnel ballista": "파편 쇠뇌",
    "siphoning trap": "착취 덫",
    "spectral tiger": "영체 호랑이",
    "spectral wolf": "영체 늑대",
    "stance skills": "태세 스킬",
    "steel skills": "강철 스킬",
    "storm rain of the conduit": "도관의 폭풍우",
    "summon elemental relic": "원소의 유물 소환",
    "summon reaper": "수확자 소환",
    "thirst for blood": "피의 갈증",
    "trauma": "외상",
    "unbound avatar": "족쇄 풀린 화신",
    "unhinge": "흐트러뜨리기",
    "unique map modifiers": "고유 지도 속성",
    "warcry skills": "함성 스킬",
    "whirlwind buffs": "와류 버프",
    "whirlwind stages": "와류 단계",
    "witchhunter's pyre": "마녀 사냥꾼의 장작",
}
_TOOLTIP_RECENT = {
    "been hit": "피격",
    "blocked": "막기",
    "crit": "치명타 적중",
    "hit": "적중",
    "killed": "처치",
    "suppressed": "주문 피해 억제",
    "used a skill": "스킬 사용",
}
_TOOLTIP_ACTORS = {
    "you": "플레이어",
    "your minions": "소환수",
    "your skills": "스킬",
    "your totems": "토템",
    "you totems": "토템",
}


def _noun(game: GameId, text: str, lookup: NounLookup) -> str | None:
    return _GAME_TERMS[game].get(text) or _TERMS.get(text) or lookup(text)


def _ending(qualifier: str | None) -> str:
    return f" ({_MAX_OR_AVG[qualifier]})" if qualifier else ""


def _count(game: GameId, text: str, lookup: NounLookup) -> str | None:
    if not (
        match := re.fullmatch(
            r"(?:# of (.+?)|(.+? stacks?))(?: \(if not (maximum|average)\))?",
            text,
        )
    ):
        return None
    subject = match[1] or match[2]
    suffix = _ending(match[3])
    if amount := _COUNT_AMOUNTS.get(subject):
        return f"{amount}량{suffix}"
    if count := _COUNT_TERMS.get(subject):
        return count + ("" if count.endswith("횟수") else " 수") + suffix

    place = ""
    if subject.endswith((" on enemy", " on the enemy")):
        subject = subject.removesuffix(" on enemy").removesuffix(" on the enemy")
        place = "적에게 적용된 "
    elif subject.endswith(" on you"):
        subject = subject.removesuffix(" on you")
        place = "플레이어에게 적용된 "
    if stack := re.fullmatch(r"(.+) stacks?", subject):
        if term := _noun(game, stack[1], lookup):
            return f"{place}{term} 중첩 수{suffix}"
    if term := _noun(game, subject, lookup):
        return f"{place}{term} 수{suffix}"
    return None


def _condition(game: GameId, text: str, lookup: NounLookup) -> str | None:
    if match := re.fullmatch(r"(are you|is (?:the )?enemy) (.+)", text):
        subject = "플레이어" if match[1] == "are you" else "적"
        state = match[2]
        if state == "moving":
            return f"{subject} 이동 중"
        if condition := _CONDITIONS.get(state):
            return f"{subject} {condition} 상태"
        if state.startswith("on ") and state.endswith(" ground"):
            if ground := _noun(game, state.removeprefix("on "), lookup):
                subject_with_particle = (
                    "플레이어가" if subject == "플레이어" else "적이"
                )
                return f"{subject_with_particle} {ground} 위에 있음"
        if exposure := re.fullmatch(r"exposed to (fire|cold|lightning)", state):
            return f"{subject} {_TERMS[exposure[1]]} 노출 상태"
    if match := re.fullmatch(r"minion on (.+ ground)", text):
        if ground := _noun(game, match[1], lookup):
            return f"소환수가 {ground} 위에 있음"
    if match := re.fullmatch(
        r"(are you|minion is) leeching(?: (life|mana|energy shield))?", text
    ):
        subject = "플레이어" if match[1] == "are you" else "소환수"
        resource = f"{_TERMS[match[2]]} " if match[2] else ""
        return f"{subject} {resource}흡수 중"
    if match := re.fullmatch(r"do (you|your minions) (have|use) (.+)", text):
        if term := _noun(game, match[3], lookup):
            subject = "" if match[1] == "you" else "소환수 "
            action = "활성" if match[2] == "have" else "사용"
            return f"{subject}{term} {action}"
    if match := re.fullmatch(r"is (.+) active", text):
        if term := _noun(game, match[1], lookup):
            return f"{term} 활성"
    if match := re.fullmatch(r"are you channelling (.+)", text):
        if skill := lookup(match[1]):
            return f"{skill} 집중 유지 중"
    if match := re.fullmatch(r"have (.+ shrine|blood shrine of .+)", text):
        if shrine := lookup(match[1]):
            return f"{shrine} 효과 적용"
    return None


def _recent(text: str, lookup: NounLookup) -> str | None:
    if match := re.fullmatch(r"have you (.+) recently", text):
        if action := _RECENT.get(match[1]):
            return f"최근 {action} 여부"
        if use := re.fullmatch(r"(used|cast) (?:an? )?(.+)", match[1]):
            if skill := _RECENT_SKILL_TYPES.get(use[2]) or lookup(use[2]):
                action = "사용" if use[1] == "used" else "시전"
                return f"최근 {skill} {action} 여부"
        if hit := re.fullmatch(r"been hit by (fire|cold|light\.|lightning)", match[1]):
            return f"최근 {_RECENT_ELEMENTS[hit[1]]} 피해에 피격 여부"
    if match := re.fullmatch(
        r"(?:have you )?gained an? (power|frenzy|endurance) charge recently", text
    ):
        return f"최근 {_TERMS[f'{match[1]} charge']} 획득 여부"
    if match := re.fullmatch(r"summoned golem in (?:the )?past ([0-9]+) seconds", text):
        return f"최근 {match[1]}초 안에 골렘 소환 여부"
    return None


def label_template(game: GameId, text: str, lookup: NounLookup) -> str | None:
    """Match an entire native label and resolve its complete subject."""
    if count := _count(game, text, lookup):
        return count
    if condition := _condition(game, text, lookup):
        return condition
    if recent := _recent(text, lookup):
        return recent
    if match := re.fullmatch(
        r"effect of (.+?)(?: \(if not (maximum|average)\))?", text
    ):
        subject = {"scorched": "그을림", "brittle": "허약", "sap": "활력 감소"}.get(
            match[1]
        ) or _noun(game, match[1], lookup)
        if subject:
            return f"{subject} 효과{_ending(match[2])}"
    if match := re.fullmatch(
        r"(enemy|player|minion) (armour|evasion|accuracy|life|energy shield|"
        r"fire resistance|cold resistance|lightning resistance|chaos resistance|"
        r"physical damage reduction|movement speed)",
        text,
    ):
        subject = {"enemy": "적", "player": "플레이어", "minion": "소환수"}[match[1]]
        return f"{subject} {_TERMS[match[2]]}"
    return None


def subsection_template(text: str, lookup: NounLookup) -> str | None:
    if fixed := _HEADING_KO.get(text):
        return fixed
    if match := re.fullmatch(r"(.+?) (skills|auras)", text):
        if term := lookup(match[1]):
            role = "스킬" if match[2] == "skills" else "오라"
            return f"{term} {role}"
    return None


def tooltip_template(game: GameId, text: str, lookup: NounLookup) -> str | None:
    if match := re.fullmatch(
        r"this also implies that (you are|the enemy is) (.+)", text
    ):
        subject = "플레이어의" if match[1] == "you are" else "적의"
        if state := _CONDITIONS.get(match[2]) or {"channelling": "집중 유지"}.get(
            match[2]
        ):
            return f"{subject} {state} 상태도 함께 적용합니다."
    if match := re.fullmatch(r"this also implies that (.+?) have (.+) recently", text):
        actor = _TOOLTIP_ACTORS.get(match[1])
        action = _TOOLTIP_RECENT.get(match[2])
        if actor and action:
            return f"{actor}의 최근 {action} 조건도 함께 적용합니다."
    if match := re.fullmatch(r"this will enable the (.+?) buff(?: itself)?", text):
        if term := _noun(game, match[1], lookup):
            return f"{term} 버프를 활성화합니다."
    if match := re.fullmatch(r"this option is specific to (.+)", text):
        if item := lookup(match[1]):
            return f"{item} 전용 설정입니다."
    if match := re.fullmatch(r"sets the level of (.+) to apply to the player", text):
        if term := lookup(match[1]):
            return f"플레이어에게 적용할 {term} 레벨을 설정합니다."
    if match := re.fullmatch(
        r"amount of (?:stacks of (.+?)|(.+?) stacks) applied to the enemy", text
    ):
        if term := _noun(game, match[1] or match[2], lookup):
            return f"적에게 적용된 {term}의 중첩 수입니다."
    if match := re.fullmatch(
        r"this applies (-[0-9]+%) (fire|cold|lightning) resistance to the enemy",
        text,
    ):
        return f"적의 {_TERMS[match[2]]} 저항에 {match[1]}를 적용합니다."
    if match := re.fullmatch(
        r"withered applies ([0-9]+%) increased chaos damage taken to the (enemy|self), "
        r"up to ([0-9]+) stacks",
        text,
    ):
        target = "적이" if match[2] == "enemy" else "플레이어가"
        return f"위축 중첩당 {target} 받는 카오스 피해가 {match[1]} 증가합니다. 최대 {match[3]}중첩입니다."
    return None


def choice_template(text: str) -> str | None:
    if match := re.fullmatch(r"act ([1-9][0-9]*) \(([+-]?[0-9]+%)\)", text):
        return f"{match[1]}장 ({match[2]})"
    if match := re.fullmatch(r"([0-9]+%) delirious", text):
        return f"환영 효과 {match[1]}"
    return None
