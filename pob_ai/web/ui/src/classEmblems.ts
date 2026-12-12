// PoE 1 / PoE 2 공식 직업 엠블럼 초상화 및 속성 컬러 메타데이터 (가이드 디렉터리·필터 공용)

import type { GameId } from "./types";
import poe2WitchIconUrl from "./assets/classes/poe2/witch.webp";
import poe2SorceressIconUrl from "./assets/classes/poe2/sorceress.webp";
import poe2ShadowIconUrl from "./assets/classes/poe2/shadow.webp";
import poe2MonkIconUrl from "./assets/classes/poe2/monk.webp";
import poe2RangerIconUrl from "./assets/classes/poe2/ranger.webp";
import poe2HuntressIconUrl from "./assets/classes/poe2/huntress.webp";
import poe2DuelistIconUrl from "./assets/classes/poe2/duelist.webp";
import poe2MercenaryIconUrl from "./assets/classes/poe2/mercenary.webp";
import poe2WarriorIconUrl from "./assets/classes/poe2/warrior.webp";
import poe2MarauderIconUrl from "./assets/classes/poe2/marauder.webp";
import poe2DruidIconUrl from "./assets/classes/poe2/druid.webp";
import poe2TemplarIconUrl from "./assets/classes/poe2/templar.webp";
import poe1WitchIconUrl from "./assets/classes/poe1/witch.webp";
import poe1ShadowIconUrl from "./assets/classes/poe1/shadow.webp";
import poe1RangerIconUrl from "./assets/classes/poe1/ranger.webp";
import poe1DuelistIconUrl from "./assets/classes/poe1/duelist.webp";
import poe1MarauderIconUrl from "./assets/classes/poe1/marauder.webp";
import poe1TemplarIconUrl from "./assets/classes/poe1/templar.webp";
import poe1ScionIconUrl from "./assets/classes/poe1/scion.webp";

export interface ClassMeta {
  id: string;
  ko: string;
  /** 카드 배너·필터 글로우에 쓰는 RGB 트리플 (예: "94, 194, 133") */
  accentRgb: string;
}

export const POE2_CLASS_EMBLEMS: Readonly<Record<string, string>> = {
  Witch: poe2WitchIconUrl,
  Sorceress: poe2SorceressIconUrl,
  Shadow: poe2ShadowIconUrl,
  Monk: poe2MonkIconUrl,
  Ranger: poe2RangerIconUrl,
  Huntress: poe2HuntressIconUrl,
  Duelist: poe2DuelistIconUrl,
  Mercenary: poe2MercenaryIconUrl,
  Warrior: poe2WarriorIconUrl,
  Marauder: poe2MarauderIconUrl,
  Druid: poe2DruidIconUrl,
  Templar: poe2TemplarIconUrl,
};

export const POE1_CLASS_EMBLEMS: Readonly<Record<string, string>> = {
  Witch: poe1WitchIconUrl,
  Shadow: poe1ShadowIconUrl,
  Ranger: poe1RangerIconUrl,
  Duelist: poe1DuelistIconUrl,
  Marauder: poe1MarauderIconUrl,
  Templar: poe1TemplarIconUrl,
  Scion: poe1ScionIconUrl,
};

// PoE 2 1.0 기준 플레이 가능 직업 순서 (필터 스트립 노출 우선순위)
export const POE2_FILTER_CLASSES: readonly ClassMeta[] = [
  { id: "Ranger", ko: "레인저", accentRgb: "96, 196, 132" },
  { id: "Huntress", ko: "헌트리스", accentRgb: "110, 204, 148" },
  { id: "Mercenary", ko: "머서너리", accentRgb: "218, 152, 84" },
  { id: "Monk", ko: "몽크", accentRgb: "88, 192, 184" },
  { id: "Shadow", ko: "쉐도우", accentRgb: "92, 180, 178" },
  { id: "Sorceress", ko: "소서리스", accentRgb: "96, 168, 232" },
  { id: "Witch", ko: "위치", accentRgb: "132, 148, 232" },
  { id: "Warrior", ko: "워리어", accentRgb: "218, 102, 88" },
  { id: "Druid", ko: "드루이드", accentRgb: "178, 136, 214" },
  { id: "Duelist", ko: "듀얼리스트", accentRgb: "220, 142, 86" },
  { id: "Marauder", ko: "머라우더", accentRgb: "214, 96, 86" },
  { id: "Templar", ko: "템플러", accentRgb: "184, 140, 214" },
];

export const POE1_FILTER_CLASSES: readonly ClassMeta[] = [
  { id: "Ranger", ko: "레인저", accentRgb: "96, 196, 132" },
  { id: "Shadow", ko: "쉐도우", accentRgb: "92, 180, 178" },
  { id: "Witch", ko: "위치", accentRgb: "112, 156, 232" },
  { id: "Templar", ko: "템플러", accentRgb: "184, 140, 214" },
  { id: "Marauder", ko: "머라우더", accentRgb: "214, 96, 86" },
  { id: "Duelist", ko: "듀얼리스트", accentRgb: "220, 142, 86" },
  { id: "Scion", ko: "사이온", accentRgb: "216, 182, 118" },
];

// 카탈로그 API 다운로드 전에도 즉시 노출할 PoE 1 / PoE 2 기본 시작 직업 목록 (패시브 트리 시계방향 기준)
export const POE1_CLASS_CLOCKWISE_ORDER: readonly string[] = [
  "Witch",    // 12시 (INT)
  "Shadow",   // 2시 (DEX/INT)
  "Ranger",   // 4시 (DEX)
  "Duelist",  // 6시 (STR/DEX)
  "Marauder", // 8시 (STR)
  "Templar",  // 10시 (STR/INT)
  "Scion",    // 중앙 (ALL)
];

export const POE2_CLASS_CLOCKWISE_ORDER: readonly string[] = [
  "Witch",     // 12시 (INT)
  "Sorceress", // 12시 (INT)
  "Shadow",    // 2시 (INT/DEX)
  "Monk",      // 2시 (INT/DEX)
  "Ranger",    // 4시 (DEX)
  "Huntress",  // 4시 (DEX)
  "Duelist",   // 6시 (DEX/STR)
  "Mercenary", // 6시 (DEX/STR)
  "Warrior",   // 8시 (STR)
  "Marauder",  // 8시 (STR, 추후 추가 대비)
  "Druid",     // 10시 (STR/INT)
  "Templar",   // 10시 (STR/INT, 추후 추가 대비)
];

export const POE1_DEFAULT_START_CLASSES: ReadonlyArray<{ name: string }> =
  POE1_CLASS_CLOCKWISE_ORDER.map((name) => ({ name }));

export const POE2_DEFAULT_START_CLASSES: ReadonlyArray<{ name: string }> = [
  { name: "Witch" },
  { name: "Sorceress" },
  { name: "Shadow" },
  { name: "Monk" },
  { name: "Ranger" },
  { name: "Huntress" },
  { name: "Duelist" },
  { name: "Mercenary" },
  { name: "Warrior" },
  { name: "Druid" },
];

/** 패시브 트리 시작점 기준 12시 → 시계방향 순서로 직업 목록을 정렬한다. */
export function sortClassesClockwise<T extends { name: string }>(
  game: GameId,
  classes?: readonly T[],
): Array<T | { name: string }> {
  const source: readonly (T | { name: string })[] =
    classes && classes.length > 0
      ? classes
      : game === "poe2"
        ? POE2_DEFAULT_START_CLASSES
        : POE1_DEFAULT_START_CLASSES;
  const order =
    game === "poe2" ? POE2_CLASS_CLOCKWISE_ORDER : POE1_CLASS_CLOCKWISE_ORDER;
  const rank = new Map<string, number>(order.map((name, index) => [name, index]));
  return source
    .map((c, index) => ({ c, index }))
    .sort((a, b) => {
      const ra = rank.get(a.c.name) ?? Number.MAX_SAFE_INTEGER;
      const rb = rank.get(b.c.name) ?? Number.MAX_SAFE_INTEGER;
      return ra !== rb ? ra - rb : a.index - b.index;
    })
    .map((entry) => entry.c);
}

const CLASS_META_MAP: Readonly<Record<string, ClassMeta>> = Object.fromEntries(
  [...POE2_FILTER_CLASSES, ...POE1_FILTER_CLASSES].map((item) => [item.id, item]),
);

const DEFAULT_ACCENT_RGB = "208, 170, 102";

// PoE 2 1.0 공식 어센던시 일러스트 스프라이트 키 (TreeAssetManifest.ascendancies 기준)
export const POE2_ASCENDANCY_ART_KEYS: Readonly<Record<string, string>> = {
  "Abyssal Lich": "classWitch:Class4",
  "Acolyte of Chayula": "classMonk:Class3",
  Amazon: "classHuntress:Class1",
  Assassin: "classShadow:Class1",
  "Blood Mage": "classWitch:Class2",
  Chronomancer: "classSorceress:Class2",
  Deadeye: "classRanger:Class1",
  "Disciple of Varashta": "classSorceress:Class3",
  "Gemling Legionnaire": "classMercenary:Class3",
  Infernalist: "classWitch:Class1",
  Infiltrator: "classShadow:Class2",
  Invoker: "classMonk:Class2",
  Knight: "classDuelist:Class2",
  Lich: "classWitch:Class3",
  "Martial Artist": "classMonk:Class1",
  "Master at Arms": "classDuelist:Class1",
  Oracle: "classDruid:Class1",
  Pathfinder: "classRanger:Class3",
  Ritualist: "classHuntress:Class3",
  Shaman: "classDruid:Class2",
  "Smith of Kitava": "classWarrior:Class3",
  "Spirit Walker": "classHuntress:Class2",
  Stormweaver: "classSorceress:Class1",
  Tactician: "classMercenary:Class1",
  Titan: "classWarrior:Class1",
  Warbringer: "classWarrior:Class2",
  Witchhunter: "classMercenary:Class2",
};

// PoE 1 공식 어센던시 일러스트 스프라이트 키 (TreeAssetManifest.ascendancies 기준)
export const POE1_ASCENDANCY_ART_KEYS: Readonly<Record<string, string>> = {
  Ascendant: "ClassesAscendant",
  Assassin: "ClassesAssassin",
  Berserker: "ClassesBerserker",
  Champion: "ClassesChampion",
  Chieftain: "ClassesChieftain",
  Deadeye: "ClassesDeadeye",
  Elementalist: "ClassesElementalist",
  Gladiator: "ClassesGladiator",
  Guardian: "ClassesGuardian",
  Hierophant: "ClassesHierophant",
  Inquisitor: "ClassesInquisitor",
  Juggernaut: "ClassesJuggernaut",
  Necromancer: "ClassesNecromancer",
  Occultist: "ClassesOccultist",
  Pathfinder: "ClassesPathfinder",
  Reliquarian: "ClassesReliquarian",
  Saboteur: "ClassesSaboteur",
  Slayer: "ClassesSlayer",
  Trickster: "ClassesTrickster",
  Warden: "ClassesRaider",
};

export type SkillElementKind =
  | "lightning"
  | "fire"
  | "cold"
  | "chaos"
  | "minion"
  | "physical"
  | "arcane";

export interface SkillElementTheme {
  kind: SkillElementKind;
  primaryRgb: string;
  secondaryRgb: string;
  tagLabelKo: string;
  tagLabelEn: string;
}

const ELEMENT_THEMES: Readonly<Record<SkillElementKind, SkillElementTheme>> = {
  lightning: {
    kind: "lightning",
    primaryRgb: "74, 172, 255",
    secondaryRgb: "166, 224, 255",
    tagLabelKo: "번개",
    tagLabelEn: "Lightning",
  },
  fire: {
    kind: "fire",
    primaryRgb: "255, 114, 44",
    secondaryRgb: "255, 196, 92",
    tagLabelKo: "화염",
    tagLabelEn: "Fire",
  },
  cold: {
    kind: "cold",
    primaryRgb: "86, 210, 255",
    secondaryRgb: "188, 242, 255",
    tagLabelKo: "냉기",
    tagLabelEn: "Cold",
  },
  chaos: {
    kind: "chaos",
    primaryRgb: "172, 98, 255",
    secondaryRgb: "72, 204, 146",
    tagLabelKo: "카오스",
    tagLabelEn: "Chaos",
  },
  minion: {
    kind: "minion",
    primaryRgb: "78, 212, 174",
    secondaryRgb: "218, 192, 124",
    tagLabelKo: "소환수",
    tagLabelEn: "Minion",
  },
  physical: {
    kind: "physical",
    primaryRgb: "224, 96, 82",
    secondaryRgb: "224, 168, 96",
    tagLabelKo: "물리",
    tagLabelEn: "Physical",
  },
  arcane: {
    kind: "arcane",
    primaryRgb: "212, 174, 102",
    secondaryRgb: "126, 170, 232",
    tagLabelKo: "스킬",
    tagLabelEn: "Skill",
  },
};

/** 게임·어센던시·기본 직업에 대응하는 TreeAssetManifest.ascendancies 키를 반환한다. */
export function getAscendancyArtKey(
  game: GameId,
  ascendancy: string | null | undefined,
  className: string | null | undefined,
): string | null {
  const asc = (ascendancy || "").trim();
  const cls = (className || "").trim();
  if (game === "poe2") {
    if (asc && POE2_ASCENDANCY_ART_KEYS[asc]) return POE2_ASCENDANCY_ART_KEYS[asc];
    if (cls) return `class${cls}:Class0`;
    return null;
  }
  if (asc && POE1_ASCENDANCY_ART_KEYS[asc]) return POE1_ASCENDANCY_ART_KEYS[asc];
  if (asc) return `Classes${asc.replace(/\s+/g, "")}`;
  return null;
}

/** 메인 스킬의 DB 태그(로딩 전에는 스킬명 휴리스틱 포함)로 카드 배경 속성 합성 테마를 결정한다. */
export function resolveSkillElementTheme(
  tags?: readonly string[] | null,
  skillName?: string | null,
): SkillElementTheme {
  const tagSet = new Set((tags ?? []).map((tag) => tag.trim().toLowerCase()));
  const checkTag = (...keys: string[]) => keys.some((k) => tagSet.has(k));

  if (checkTag("lightning", "shock", "electrocute")) return ELEMENT_THEMES.lightning;
  if (checkTag("fire", "ignite", "burning")) return ELEMENT_THEMES.fire;
  if (checkTag("cold", "freeze", "chill")) return ELEMENT_THEMES.cold;
  if (checkTag("chaos", "poison", "wither", "curse", "hex")) return ELEMENT_THEMES.chaos;
  if (checkTag("minion", "companion", "totem")) return ELEMENT_THEMES.minion;
  if (checkTag("physical", "bleed", "bleeding", "slam", "strike", "melee", "warcry")) {
    return ELEMENT_THEMES.physical;
  }

  // DB 인덱스 로딩 전 초기 프레임에서 번쩍임을 막기 위한 스킬명 키워드 폴백
  const name = (skillName || "").toLowerCase();
  if (name) {
    if (/(lightning|spark|arc|shock|thunder|storm|tempest|voltaic|galvanic|plasma)/.test(name)) {
      return ELEMENT_THEMES.lightning;
    }
    if (/(fire|flame|ember|infernal|magma|detonate|incinerate|ignite|solar|lava|explosive|molten)/.test(name)) {
      return ELEMENT_THEMES.fire;
    }
    if (/(ice|frost|cold|glacial|freeze|comet|blizzard|winter|shatter|arctic)/.test(name)) {
      return ELEMENT_THEMES.cold;
    }
    if (/(chaos|poison|contagion|essence drain|desecrate|hex|blight|toxic|viper|plague|wither|abyss)/.test(name)) {
      return ELEMENT_THEMES.chaos;
    }
    if (/(skeleton|zombie|spectre|minion|golem|raging spirit|unearthed|totem|ballista)/.test(name)) {
      return ELEMENT_THEMES.minion;
    }
    if (/(bleed|sunder|slam|cyclone|earthshatter|bone|impale|cleave|lacerate|rake|spear)/.test(name)) {
      return ELEMENT_THEMES.physical;
    }
  }
  return ELEMENT_THEMES.arcane;
}

/** 게임·직업명에 맞는 공식 엠블럼 이미지 URL을 돌려준다. */
export function getClassEmblem(game: GameId | "", className: string | null | undefined): string | null {
  if (!className) return null;
  if (game === "poe1") {
    return POE1_CLASS_EMBLEMS[className] ?? POE2_CLASS_EMBLEMS[className] ?? null;
  }
  return POE2_CLASS_EMBLEMS[className] ?? POE1_CLASS_EMBLEMS[className] ?? null;
}

/** 직업의 속성 테마 RGB 트리플을 돌려준다. */
export function getClassAccentRgb(className: string | null | undefined): string {
  if (!className) return DEFAULT_ACCENT_RGB;
  return CLASS_META_MAP[className]?.accentRgb ?? DEFAULT_ACCENT_RGB;
}

/** i18n 팩 로드 전에도 일관된 기본 한글 직업명을 제공한다. */
export function getClassFallbackKo(className: string): string {
  return CLASS_META_MAP[className]?.ko ?? className;
}

/** 현재 게임 필터와 패싯 기준으로 필터 스트립에 노출할 직업 목록을 조합한다. */
export function getFilterClassesForGame(
  game: GameId | "",
  facetCounts?: Record<string, number>,
): ClassMeta[] {
  const base: readonly ClassMeta[] =
    game === "poe1"
      ? POE1_FILTER_CLASSES
      : game === "poe2"
        ? POE2_FILTER_CLASSES.slice(0, 10)
        : [
            ...POE2_FILTER_CLASSES.slice(0, 10),
            POE1_FILTER_CLASSES[4], // Marauder
            POE1_FILTER_CLASSES[3], // Templar
            POE1_FILTER_CLASSES[6], // Scion
          ];

  const seen = new Set<string>();
  const result: ClassMeta[] = [];
  for (const item of base) {
    if (!seen.has(item.id)) {
      seen.add(item.id);
      result.push(item);
    }
  }
  // 패싯에 잡힌 기타 직업이 있으면 빠뜨리지 않고 뒤에 추가
  if (facetCounts) {
    for (const id of Object.keys(facetCounts)) {
      if (id && !seen.has(id)) {
        seen.add(id);
        result.push(CLASS_META_MAP[id] ?? { id, ko: id, accentRgb: DEFAULT_ACCENT_RGB });
      }
    }
  }
  return result;
}
