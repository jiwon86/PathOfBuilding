"""Combat assumptions and flask state shared by the phases of a whole-build search."""

from collections.abc import Callable, Collection, Iterator
from contextlib import ExitStack, contextmanager

from pob_ai.engine import Engine
from pob_ai.validate import honest_combat_config, temporary_flask_slots

from .goal import Goal, Stats
from .skills import sustained_full_dps


@contextmanager
def combat_configuration(
    engine: Engine, honest: bool, *, boss: bool = False
) -> Iterator[None]:
    if not honest:
        yield
        return
    config = engine.get_config()
    # changed는 명시적으로 끈 체크박스도 생략하므로 실제 저장값을 함께 확인한다.
    additions: dict[str, bool | str] = {
        k: v
        for k, v in honest_combat_config(engine.game).items()
        if (k not in config["changed"] and k not in config["values"])
        or (boss and config["values"].get(k) != v)
    }
    if boss and config["values"].get("enemyIsBoss") == "None":
        additions["enemyIsBoss"] = "Pinnacle"
    try:
        if additions:
            engine.set_config(additions)
        yield
    finally:
        if additions:
            engine.set_config({k: config["values"].get(k) for k in additions})


@contextmanager
def without_temporary_flasks(
    engine: Engine, pinned: Collection[str], enabled: bool
) -> Iterator[None]:
    with ExitStack() as restore:
        if enabled:
            for slot in temporary_flask_slots(engine.item_slots(), pinned):
                engine.set_flask_active(slot, False)
                restore.callback(engine.set_flask_active, slot, True)
        yield


def flasks_off_stats(
    engine: Engine, goal: Goal, active: Stats, pinned: Collection[str] = ()
) -> Stats:
    slots = temporary_flask_slots(engine.item_slots(), pinned)
    if not slots:
        return active
    return engine.what_if(
        [{"flasks": dict.fromkeys(slots, False)}],
        stats=goal.stats,
        full_dps="FullDPS" in goal.stats,
    )["results"][0]["stats"]


def flask_scorer(goal: Goal, off: Stats) -> Callable[[Stats], float]:
    # 빈 슬롯, 플라스크 지속시간, 충전 획득은 교체할 때마다 달라진다.
    uptime = set(goal.stats).intersection(
        f"Flask{i}{kind}Uptime" for i in range(1, 6) for kind in ("Min", "Avg")
    )
    fixed = goal.requirement_penalty(off)

    def score(active: Stats) -> float:
        penalty = fixed
        if uptime:
            penalty = goal.requirement_penalty(
                {**off, **{k: active[k] for k in uptime}}
            )
        return goal.objective(active) * min(penalty, goal.requirement_penalty(active))

    return score


def combat_fitness(
    engine: Engine,
    goal: Goal,
    pinned: Collection[str],
    *,
    honest: bool = True,
    secondary_damage: bool = False,
) -> float:
    """현재 전투 설정에서 채점하고, 상시 회복과 토템 갱신에 필요한 조건을 반영한다."""
    active = engine.evaluate(goal.stats)["stats"]
    total = (
        sustained_full_dps(engine)
        if secondary_damage and "FullDPS" in goal.maximize
        else None
    )
    if total is not None:
        active["FullDPS"] = total
    if not honest or not goal.requirements:
        return goal.fitness(active)
    if total is not None and temporary_flask_slots(engine.item_slots(), pinned):
        with without_temporary_flasks(engine, pinned, True):
            off = engine.evaluate(goal.stats)["stats"]
            measured = sustained_full_dps(engine)
            if measured is not None:
                off["FullDPS"] = measured
    else:
        off = flasks_off_stats(engine, goal, active, pinned)
    return flask_scorer(goal, off)(active)
