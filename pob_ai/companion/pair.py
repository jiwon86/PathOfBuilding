"""두 PoB의 파티 버프가 서로 일치할 때까지 계산하고 그 상태를 측정한다."""

from __future__ import annotations

import math
from typing import Any

from pob_ai.engine import Engine
from pob_ai.search import balanced_goal
from pob_ai.validate import HONEST_COMBAT_CONFIG, nothing_assumed, temporary_flask_slots

from .rules import CompanionError, IneligiblePair, MercenaryRules

HITS = tuple(
    f"{kind}MaximumHitTaken"
    for kind in ("Physical", "Fire", "Cold", "Lightning", "Chaos")
)
_GOAL = balanced_goal()
_COSTS = {
    r.minimum: r
    for r in _GOAL.requirements
    if isinstance(r.minimum, str) and r.minimum.endswith("PerSecondCost")
}
MEASURE = (
    "CombinedDPS",
    "Minion.CombinedDPS",
    "Life",
    "LifeUnreserved",
    "LifeCost",
    "EnergyShield",
    "ESCost",
    "ManaUnreserved",
    "TotalEHP",
    *HITS,
    "AverageHit",
    "ManaRegenRecovery",
    "ManaCost",
    "ManaPerSecondCost",
    "LifeRegenRecovery",
    "LifePerSecondCost",
    "EnergyShieldRegenRecovery",
    "ESPerSecondCost",
    "RadianceSentinelAllyDamageMitigation",
    "TotalRadianceSentinelLife",
    "LifeRecoup",
    "NetLifeRegen",
    "NetEnergyShieldRegen",
    "NetManaRegen",
    "LifeLeechGainRate",
    "ManaLeechGainRate",
    "EnergyShieldLeechGainRate",
)


def _upkeep(stats: dict[str, Any]) -> tuple[dict[str, float], bool]:
    margins = {
        cost.removesuffix("PerSecondCost"): r.margin(stats)
        for cost, r in _COSTS.items()
    }
    return margins, (
        all(v >= 0 for v in margins.values())
        and stats.get("ManaUnreserved", 0) >= stats.get("ManaCost", 0)
        and stats.get("LifeUnreserved", 0) > stats.get("LifeCost", 0)
        and stats.get("EnergyShield", 0) >= stats.get("ESCost", 0)
    )


def honest_boss(engine: Engine) -> None:
    engine.set_party({})
    config = nothing_assumed(engine.get_config()["changed"])
    engine.set_config(
        {**config["config"], **HONEST_COMBAT_CONFIG, "enemyIsBoss": "Pinnacle"},
        custom_mods="",
    )
    for slot in temporary_flask_slots(engine.item_slots()):
        engine.set_flask_active(slot, False)


def _conditioned_exports(payload: dict[str, str], taunts: bool) -> dict[str, str]:
    if not taunts:
        return payload
    buffs = dict(payload)
    # 피격 후 보스 시나리오에서 도발한 주체 이외의 대상에게 주는 피해가 10% 감폭된다.
    buffs["EnemyConditions"] = "\n".join(
        filter(None, (buffs.get("EnemyConditions"), "Condition:Taunted"))
    )
    buffs["EnemyMods"] = "\n".join(
        filter(
            None,
            (
                buffs.get("EnemyMods"),
                "Damage\n-10|Luminary Mercenary Taunt|Damage|MORE|-|-|",
            ),
        )
    )
    return buffs


def measure_pair(
    leader: Engine,
    mercenary: Engine,
    *,
    permanent_less_damage: int | None = None,
) -> dict[str, Any]:
    """준비된 두 캐릭터의 파티를 갱신한다. 유효하지 않은 장비나 순환은 명시적으로 거부한다."""
    if leader is mercenary:
        raise CompanionError("leader and mercenary need two separate builds")
    if permanent_less_damage is not None and not 0 <= permanent_less_damage < 100:
        raise CompanionError(
            "permanent hire damage reduction must be 0 through 99 percent"
        )
    rules = MercenaryRules.from_nodes(
        leader.nodes(allocated=True, ascendancy="Luminary")
    )
    uniques = rules.unique_equipment(mercenary.item_slots())
    saved = [
        (engine, engine.save_xml(), engine.summary()["name"])
        for engine in (leader, mercenary)
    ]
    try:
        return _measure(leader, mercenary, rules, uniques, permanent_less_damage)
    except Exception:
        for engine, xml, name in saved:
            engine.load_xml(xml, name)
        raise


def _measure(
    leader: Engine,
    mercenary: Engine,
    rules: MercenaryRules,
    uniques: dict[str, str],
    permanent_less_damage: int | None,
) -> dict[str, Any]:
    previous = None
    for actor in (leader, mercenary):
        actor.set_party({})
    for _ in range(8):
        before = leader.evaluate(MEASURE)["stats"]
        merc_calc = mercenary.evaluate(MEASURE)
        other = merc_calc["stats"]
        donor = leader.party_export()
        if len(donor["linkEffects"]) != 1:
            raise IneligiblePair("enable exactly one link skill on the leader")
        link = next(iter(donor["linkEffects"]))
        if leader.evaluate([])["mainSkill"]["name"] != link:
            raise IneligiblePair(
                "select the leader's link as its main skill to measure its running cost"
            )
        transfer = rules.hit_transfer if other["Life"] > before["Life"] else 0
        recoup = rules.recoup if other["Life"] < before["Life"] else 0
        taunts = (
            rules.taunt_on_hit
            and not merc_calc["mainSkill"]["minion"]
            and other.get("AverageHit", 0) > 0
        )
        received = _conditioned_exports(mercenary.party_export()["buffs"], taunts)
        life = int(other["Life"]) if transfer else 0
        mods = rules.modifiers(len(uniques), permanent_less_damage, recoup)
        # 직전의 양방향 텍스트와 생명력 조건이 실제로 적용된 상태인지 확인한다.
        state = (received, donor["buffs"], mods, transfer, life)
        if previous == state:
            break
        leader.set_party(received, guard_life=life, guard_rate=transfer)
        mercenary.set_party(donor["buffs"], modifiers=mods)
        previous = state
    else:
        raise CompanionError("the two native party exports did not converge")
    costs = {
        kind: float(before.get(kind + "PerSecondCost", 0))
        for kind in ("Mana", "Life", "ES")
    }
    margins, link_ok = _upkeep(before)
    merc_margins, merc_ok = _upkeep(other)

    # 양쪽의 유효 생명력과 가장 약한 단일 피격 한계도 함께 반영한다.
    def positive(s: dict[str, Any], key: str) -> float:
        v = s.get(key)
        if not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise IneligiblePair(f"native calculation has no positive finite {key}")
        return float(v)

    dps = positive(
        other,
        "Minion.CombinedDPS" if merc_calc["mainSkill"]["minion"] else "CombinedDPS",
    )
    score = math.log(dps)
    for actor, weight in ((before, 0.35), (other, 0.2)):
        score += weight * math.log(positive(actor, "TotalEHP"))
        finite_hits = [k for k in HITS if actor.get(k) != math.inf]
        if not finite_hits:
            raise CompanionError("the native build has no finite maximum hit to rank")
        score += weight * math.log(min(positive(actor, k) for k in finite_hits))

    # JSON으로도 저항 면역의 무한 최대 피격량을 손실 없이 전달한다.
    def numeric_report(stats: dict[str, Any]) -> dict[str, Any]:
        return {k: ("inf" if v == math.inf else v) for k, v in stats.items()}

    return dict(
        leader=numeric_report(before),
        mercenary=numeric_report(other),
        mercenaryDPS=dps,
        mercenaryMainSkill=merc_calc["mainSkill"],
        score=score,
        link=link,
        linkEffect=donor["linkEffects"][link],
        lightRadius=donor["lightRadius"],
        lightRadiusRate=donor["lightRadiusRate"],
        linkCosts=costs,
        recoveryAfterLink=margins,
        linkSustainable=link_ok,
        mercenaryRecoveryAfterSkill=merc_margins,
        mercenarySustainable=merc_ok,
        sustainable=link_ok and merc_ok,
        permanentLessDamage=permanent_less_damage,
        linkDeathSafe=rules.link_death_safe,
        infiniteAttachment=rules.infinite_attachment,
        hitTransfer=transfer,
        transferPool=life,
        recoup=recoup,
        tauntsOnHit=rules.taunt_on_hit,
        enemyTaunted=taunts,
        auraEffect=rules.aura_effect,
        uniqueSlots=sorted(rules.unique_slots),
        uniques=uniques,
        moreDamageFromUniques=rules.damage_per_unique * len(uniques),
        modifiers=mods,
        notes=[
            *(
                []
                if permanent_less_damage is not None
                else [
                    "Permanent hire has an unspecified damage penalty in the tree. DPS is before that penalty."
                ]
            ),
            *(
                []
                if rules.link_death_safe
                else ["The leader can die if the linked mercenary dies."]
            ),
            *(
                [
                    "Loyal Bodyguard uses PoB's finite allied-life calculation labelled Sentinel of Radiance."
                ]
                if transfer
                else []
            ),
        ],
    )
