// PoE 2 1.0 중앙 어센던시 링 퀘스트 보상 메달 배치·상태 해석·히트테스트 단위 테스트
import assert from "node:assert/strict";
import test from "node:test";
import {
  MEDALLION_RING_RADIUS,
  MEDALLION_WORLD_SIZE,
  POE2_QUEST_MEDALLIONS,
  QUEST_MEDALLION_SPRITES,
  computeQuestMedallionPlacements,
  hitTestQuestMedallion,
  resolveQuestMedallionState,
} from "../src/components/poe2QuestMedallions.ts";

test("PoE 2 1.0 퀘스트 보상 메달 19종은 6개 호에 중복 없이 유효한 스프라이트로 정의된다", () => {
  assert.equal(POE2_QUEST_MEDALLIONS.length, 19);

  const ids = new Set();
  const vars = new Set();
  const arcCounts = [0, 0, 0, 0, 0, 0];

  for (const m of POE2_QUEST_MEDALLIONS) {
    assert.ok(!ids.has(m.id), `중복 메달 id: ${m.id}`);
    assert.ok(!vars.has(m.configVar), `중복 configVar: ${m.configVar}`);
    ids.add(m.id);
    vars.add(m.configVar);
    arcCounts[m.arcIndex] += 1;

    assert.ok(QUEST_MEDALLION_SPRITES[m.activeIconKey], `활성 스프라이트 누락: ${m.activeIconKey}`);
    assert.ok(QUEST_MEDALLION_SPRITES[m.inactiveIconKey], `비활성 스프라이트 누락: ${m.inactiveIconKey}`);

    if (m.kind === "list") {
      assert.ok(Array.isArray(m.choices) && m.choices.length >= 2, `선택지 누락: ${m.id}`);
      for (const ch of m.choices) {
        assert.ok(QUEST_MEDALLION_SPRITES[ch.iconKey], `선택지 스프라이트 누락: ${ch.iconKey}`);
      }
    }
  }

  // 1장(3) + 2장(2) + 3장(3) + 4장(6) + 5장(2) + 엔드게임 원정 은혜(3)
  assert.deepEqual(arcCounts, [3, 2, 3, 6, 2, 3]);
});

test("중앙 링 메달 배치는 인접 메달 및 6개 직업 시작 분기 노드와 겹치지 않는다", () => {
  const placements = computeQuestMedallionPlacements(0, 0);
  assert.equal(placements.length, 19);

  // 모든 메달은 정확한 링 반경 위에 놓이고 서로 프레임 직경 이상 떨어진다.
  for (let i = 0; i < placements.length; i++) {
    const a = placements[i];
    const dist = Math.hypot(a.wx, a.wy);
    assert.ok(Math.abs(dist - MEDALLION_RING_RADIUS) < 0.01);

    for (let j = i + 1; j < placements.length; j++) {
      const b = placements[j];
      const gap = Math.hypot(a.wx - b.wx, a.wy - b.wy);
      assert.ok(
        gap >= MEDALLION_WORLD_SIZE + 16,
        `메달 ${a.medallion.id}와 ${b.medallion.id} 간격 부족: ${gap.toFixed(1)}`,
      );
    }
  }

  // 6개 직업 시작 노드(±4.7°의 시작 소형 노드, r≈1695)와의 충분한 여유 거리 보장
  const starterAngles = [-94.7, -85.4, -34.4, -25.5, 25.4, 34.3, 85.4, 94.5, 145.6, 154.3, -154.3, -145.7];
  for (const deg of starterAngles) {
    const rad = (deg * Math.PI) / 180;
    const sx = Math.cos(rad) * 1695;
    const sy = Math.sin(rad) * 1695;
    for (const p of placements) {
      const d = Math.hypot(p.wx - sx, p.wy - sy);
      assert.ok(
        d >= 165,
        `메달 ${p.medallion.id}(${p.angleDeg.toFixed(1)}°)가 시작 노드(${deg}°)에 너무 가까움: ${d.toFixed(1)}`,
      );
    }
  }
});

test("resolveQuestMedallionState는 단일·다중 선택 보상과 원정 은혜 3종의 활성/명칭/아이콘을 정확히 해석한다", () => {
  const ngamahu = POE2_QUEST_MEDALLIONS.find((m) => m.id === "a4_ngamahu");
  const relics = POE2_QUEST_MEDALLIONS.find((m) => m.id === "a2_relics");
  const venom = POE2_QUEST_MEDALLIONS.find((m) => m.id === "a3_venom");
  const vorana = POE2_QUEST_MEDALLIONS.find((m) => m.id === "eg_vorana");
  assert.ok(ngamahu && relics && venom && vorana);

  // 미선택 상태
  const ngNone = resolveQuestMedallionState(ngamahu, {
    [ngamahu.configVar]: "None",
  });
  assert.equal(ngNone.active, false);
  assert.equal(ngNone.engineBacked, true);
  assert.equal(ngNone.titleKo, "나마후의 문신");
  assert.equal(ngNone.iconKey, "a4tattoostrunallocated");

  // 나마후의 화염 문신(+5% 화염 저항) 선택 시 공식 명칭·활성 아이콘 전환
  const ngFire = resolveQuestMedallionState(ngamahu, {
    [ngamahu.configVar]: "+5% to Fire Resistance",
  });
  assert.equal(ngFire.active, true);
  assert.equal(ngFire.activeChoiceIndex, 2);
  assert.equal(ngFire.titleKo, "나마후의 화염 문신");
  assert.equal(ngFire.titleEn, "Fire Tattoo of Ngamahu");
  assert.equal(ngFire.iconKey, "a4tattoostr");

  // 혈족 유물: 카발라(좌) vs 태양(우)
  const relSun = resolveQuestMedallionState(relics, {
    [relics.configVar]: "30% increased Charm Effect Duration\n\t+1 Charm Slot",
  });
  assert.equal(relSun.active, true);
  assert.equal(relSun.iconKey, "a2altarright");
  assert.equal(relSun.titleKo, "태양 혈족 유물");

  // 독액 영약: 명상(파랑)
  const venClarity = resolveQuestMedallionState(venom, {
    [venom.configVar]: "25% increased Mana Regeneration Rate",
  });
  assert.equal(venClarity.active, true);
  assert.equal(venClarity.iconKey, "a3potionblue");
  assert.equal(venClarity.activeChoiceIndex, 3);

  // 엔드게임 원정 은혜: 엔진 키 미포함 시 engineBacked=false, 포함+true 시 active=true
  const vUnbacked = resolveQuestMedallionState(vorana, {});
  assert.equal(vUnbacked.engineBacked, false);
  assert.equal(vUnbacked.active, false);

  const vBackedOn = resolveQuestMedallionState(vorana, {
    questPoe2VoranasBoon: true,
  });
  assert.equal(vBackedOn.engineBacked, true);
  assert.equal(vBackedOn.active, true);
  assert.equal(vBackedOn.iconKey, "endgamevorana");
});

test("hitTestQuestMedallion은 메달 중심을 정확히 판정하고 중앙/외곽 빈 공간을 무시한다", () => {
  const placements = computeQuestMedallionPlacements(0, 0);
  const target = placements.find((p) => p.medallion.id === "a4_ngamahu");
  assert.ok(target);

  const hit = hitTestQuestMedallion(placements, target.wx + 12, target.wy - 10, 0.25);
  assert.equal(hit?.medallion.id, "a4_ngamahu");

  assert.equal(hitTestQuestMedallion(placements, 0, 0, 0.25), null);
  assert.equal(hitTestQuestMedallion(placements, 5000, 5000, 0.25), null);
});
