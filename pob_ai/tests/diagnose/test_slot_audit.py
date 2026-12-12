"""슬롯 감사는 같은 베이스 대체품을 한 배치(per_case_status)로 잰다.

실제 캐릭터에서 PoB가 비교를 거절한 슬롯은 엔진의 사유와 함께 남고, 나머지 슬롯은 그 슬롯 하나만
바꾼 what-if와 같은 값을 받는다. 배치 안의 다른 대체품이 섞이지 않는다.
"""

from __future__ import annotations

from pob_ai.diagnose import audit_build
from pob_ai.engine import Engine
from pob_ai.validate import share_lost

from .. import real_characters as ladder

# SPECTRES 캐릭터는 Mageblood로 다섯 마법 유틸리티 플라스크를 늘 쓴다.
MAGEBLOOD_FLASKS = ("Flask 1", "Flask 2", "Flask 3", "Flask 4", "Flask 5")


def test_batched_slot_audit_matches_single_slot_what_ifs(engine: Engine) -> None:
    engine.import_code(ladder.code(ladder.SPECTRES))
    slots = {slot["name"]: slot for slot in engine.item_slots()}
    rows = {row["slot"]: row for row in audit_build(engine)["slot_audit"]}

    # 사유는 엔진의 문장 그대로이고, 배치 안의 케이스 순번("case N: ")이 붙지 않는다.
    for flask in MAGEBLOOD_FLASKS:
        assert rows[flask]["status"] == "unsupported"
        assert rows[flask]["reason"].startswith(
            "the build applies magic utility flasks by an item it wears (Mageblood)"
        )
    measured = [
        row for row in rows.values() if row["status"] in {"measured", "partial"}
    ]
    assert len(measured) >= 5
    for row in measured:
        base = slots[row["slot"]]["item"]["craftBase"]
        single = engine.what_if(
            [{"item": {"slot": row["slot"], "craft": {"base": base}}}],
            stats=["TotalEHP"],
        )
        assert row["ehp_loss"] == share_lost(
            single["base"]["stats"], single["results"][0]["stats"], "TotalEHP"
        )
