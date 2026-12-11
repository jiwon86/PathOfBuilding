import { buildHeaders } from './lib.mjs';

// dat-schema v7과 대상 클라이언트에서 검증한 후행 필드 폭이다.
const OBSERVED_LAYOUTS = {
  ActiveSkills: [338, 348],
  BaseItemTypes: [360, 365],
  GrantedEffectsPerLevel: [116, 120],
  GrantedEffectStatSets: [101, 125],
};

const ADDED_ATTACK_TIME = 'AddedAttackTime';
const [ATTACK_TIME_OFFSET, ATTACK_TIME_ROW_LENGTH] = OBSERVED_LAYOUTS.GrantedEffectsPerLevel;

function isScalarI32(column) {
  return column?.type === 'i32' && !column.array && !column.interval;
}

export function buildGemTableLayout(name, dat, definition, wanted, getHeaderLength) {
  const options = { getHeaderLength, strictColumns: true, observedLayout: OBSERVED_LAYOUTS[name] };
  if (name !== 'GrantedEffectsPerLevel') return buildHeaders(name, dat, definition, wanted, options);

  const named = definition.columns.find(column => column.name === ADDED_ATTACK_TIME);
  const wantedWithAttackTime = [...wanted, ADDED_ATTACK_TIME];
  const layout = buildHeaders(name, dat, definition, named ? wantedWithAttackTime : wanted, options);
  const knownRowLength = dat.rowLength === ATTACK_TIME_ROW_LENGTH;
  if (named) {
    const { offset } = layout.headers.get(ADDED_ATTACK_TIME);
    if (!isScalarI32(named) || (knownRowLength && offset !== ATTACK_TIME_OFFSET)) {
      throw new Error(name + ' has an unexpected AddedAttackTime layout');
    }
    return layout;
  }
  if (!knownRowLength) return layout;

  // 1.0의 116번 바이트를 구 스키마는 생략하며, 신 스키마는 익명 i32로 선언한다.
  // 지면 분쇄 700ms, 뼈 박살 450ms, 방어구 파괴자 150ms를 실제 값과 대조했다.
  const tail = definition.columns.at(-1);
  const attackTimeColumn = { name: ADDED_ATTACK_TIME, type: 'i32', array: false, interval: false };
  let columns;
  if (layout.schemaLength === ATTACK_TIME_OFFSET) {
    columns = [...definition.columns, attackTimeColumn];
  } else if (tail?.name == null && isScalarI32(tail)) {
    columns = [...definition.columns.slice(0, -1), attackTimeColumn];
  } else {
    throw new Error(name + ' does not contain the expected AddedAttackTime field at byte ' + ATTACK_TIME_OFFSET);
  }
  const { headers } = buildHeaders(name, dat, { ...definition, columns }, wantedWithAttackTime, options);
  // 원본 스키마의 폭은 추출 메타데이터에 그대로 남긴다.
  return { ...layout, headers };
}
