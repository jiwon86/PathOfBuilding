// PoE 2 1.0 패시브 트리 중앙 어센던시 링 테두리 퀘스트 보상 메달 정의 · 배치 기하 · 상태 해석 모듈
// 공식 클라이언트 GGPK(PassiveSkillQuestStaticRewards + PassiveSkillVariants + bonusicons)와
// PoB2 엔진 Quest Rewards 설정 변수(var)를 1:1로 매핑한다.

export type QuestMedallionSpriteKey =
  | "bonusbg"
  | "bonusbghover"
  | "bonusbgcanallocate"
  | "bonusbglocked"
  | "a1wolfhead"
  | "a1wolfheadunallocated"
  | "a1skull"
  | "a1skullunallocated"
  | "a1candlemass"
  | "a1candlemassunallocated"
  | "a2altar"
  | "a2altarleft"
  | "a2altarright"
  | "a2altarunallocated"
  | "a2shrine"
  | "a2shrineunallocated"
  | "a3potion"
  | "a3potionred"
  | "a3potiongreen"
  | "a3potionblue"
  | "a3potionunallocated"
  | "a3flamecore"
  | "a3flamecoreunallocated"
  | "a3skull"
  | "a3skullunallocated"
  | "a4sharkfin"
  | "a4sharkfinunallocated"
  | "a4hinekora"
  | "a4hinekoraunallocated"
  | "a4tattoodex"
  | "a4tattoodexunallocated"
  | "a4tattooint"
  | "a4tattoointunallocated"
  | "a4tattoostr"
  | "a4tattoostrunallocated"
  | "a4goddess"
  | "a4goddessleft"
  | "a4goddessright"
  | "a4goddessunallocated"
  | "a5vial"
  | "a5vialunallocated"
  | "a5skull"
  | "a5skullunallocated"
  | "endgamevorana"
  | "endgamevoranaunallocated"
  | "endgameuhtred"
  | "endgameuhtredunallocated"
  | "endgamemedved"
  | "endgamemedvedunallocated";

export interface SpriteCellRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

const SHEET_CELL = 128;
const SHEET_COLS = 8;

const SPRITE_ORDER: readonly QuestMedallionSpriteKey[] = [
  "bonusbg",
  "bonusbghover",
  "bonusbgcanallocate",
  "bonusbglocked",
  "a1wolfhead",
  "a1wolfheadunallocated",
  "a1skull",
  "a1skullunallocated",
  "a1candlemass",
  "a1candlemassunallocated",
  "a2altar",
  "a2altarleft",
  "a2altarright",
  "a2altarunallocated",
  "a2shrine",
  "a2shrineunallocated",
  "a3potion",
  "a3potionred",
  "a3potiongreen",
  "a3potionblue",
  "a3potionunallocated",
  "a3flamecore",
  "a3flamecoreunallocated",
  "a3skull",
  "a3skullunallocated",
  "a4sharkfin",
  "a4sharkfinunallocated",
  "a4hinekora",
  "a4hinekoraunallocated",
  "a4tattoodex",
  "a4tattoodexunallocated",
  "a4tattooint",
  "a4tattoointunallocated",
  "a4tattoostr",
  "a4tattoostrunallocated",
  "a4goddess",
  "a4goddessleft",
  "a4goddessright",
  "a4goddessunallocated",
  "a5vial",
  "a5vialunallocated",
  "a5skull",
  "a5skullunallocated",
  "endgamevorana",
  "endgamevoranaunallocated",
  "endgameuhtred",
  "endgameuhtredunallocated",
  "endgamemedved",
  "endgamemedvedunallocated",
] as const;

export const QUEST_MEDALLION_SPRITES: Record<QuestMedallionSpriteKey, SpriteCellRect> =
  SPRITE_ORDER.reduce(
    (acc, key, idx) => {
      const row = Math.floor(idx / SHEET_COLS);
      const col = idx % SHEET_COLS;
      acc[key] = {
        x: col * SHEET_CELL,
        y: row * SHEET_CELL,
        w: SHEET_CELL,
        h: SHEET_CELL,
      };
      return acc;
    },
    {} as Record<QuestMedallionSpriteKey, SpriteCellRect>,
  );

export const QUEST_MEDALLION_SHEET_SIZE = {
  w: SHEET_COLS * SHEET_CELL,
  h: Math.ceil(SPRITE_ORDER.length / SHEET_COLS) * SHEET_CELL,
} as const;

export interface QuestMedallionChoice {
  /** 선택지 번호 (1-based) */
  index: number;
  /** PoB2 엔진 config.values에 전달되는 정확한 문자열 값 */
  engineValue: string;
  /** 선택 완료 시 툴팁 상단에 표기되는 공식 한국어/영어 명칭 */
  titleKo: string;
  titleEn: string;
  /** 선택지 스탯 텍스트 (한국어 / 영어) */
  statsKo: string[];
  statsEn: string[];
  /** 선택 시 표시할 메달 아이콘 키 */
  iconKey: QuestMedallionSpriteKey;
}

export interface QuestMedallionDef {
  id: string;
  /** PoB2 엔진 config.values 변수명 */
  configVar: string;
  kind: "check" | "list";
  /** 링 외곽 6개 호 중 속한 섹터 인덱스 (0: 1장 12→2시 ~ 5: 엔드게임 10→12시) */
  arcIndex: 0 | 1 | 2 | 3 | 4 | 5;
  actKo: string;
  actEn: string;
  titleKo: string;
  titleEn: string;
  hintKo: string;
  hintEn: string;
  /** 단일 보상(check)의 효과 줄 */
  statsKo?: string[];
  statsEn?: string[];
  /** 기본 활성/비활성 아이콘 키 */
  activeIconKey: QuestMedallionSpriteKey;
  inactiveIconKey: QuestMedallionSpriteKey;
  /** PoB2 엔진 미지정 시 기본 상태 (1~5장 체크 보상은 true, 엔드게임 은혜는 false) */
  defaultChecked?: boolean;
  /** 선택형 보상(list)의 선택지 목록 */
  choices?: QuestMedallionChoice[];
}

export interface QuestMedallionPlacement {
  medallion: QuestMedallionDef;
  wx: number;
  wy: number;
  angleDeg: number;
  radius: number;
}

export interface QuestMedallionResolvedState {
  active: boolean;
  engineBacked: boolean;
  activeChoice: QuestMedallionChoice | null;
  activeChoiceIndex: number | null;
  titleKo: string;
  titleEn: string;
  iconKey: QuestMedallionSpriteKey;
}

// PoE 2 1.0 공식 중앙 보너스 링(PassiveTreeMainCircleBonuses, 4000x4000, 청동 트랙 r=1449..1632)
// 이중 트랙 정중앙(r=1565)에 19개 메달을 삽입해 인게임과 동일한 일체형 테두리를 구성한다.
export const MEDALLION_RING_RADIUS = 1565;
export const MEDALLION_WORLD_SIZE = 166;
export const MEDALLION_ICON_SIZE = 138;
// BonusBGCanAllocate(248px) / BonusBG(188px) 비율을 그대로 유지해 황금 광륜을 맞춘다.
export const MEDALLION_GLOW_SIZE = Math.round((MEDALLION_WORLD_SIZE * 248) / 188);
export const MEDALLION_HIT_RADIUS = 88;

// 6개 캠페인/엔드게임 호의 중심 각도(도, 3시=0°, 시계방향 증가)와 슬롯 간격(도)
const ARC_LAYOUT: ReadonlyArray<{ centerDeg: number; stepDeg: number }> = [
  { centerDeg: -60, stepDeg: 10.6 }, // 1장 (12시 → 2시, 3개)
  { centerDeg: 0, stepDeg: 12.0 }, // 2장 (2시 → 4시, 2개)
  { centerDeg: 60, stepDeg: 10.6 }, // 3장 (4시 → 6시, 3개)
  { centerDeg: 120, stepDeg: 7.6 }, // 4장 (6시 → 8시, 6개)
  { centerDeg: 180, stepDeg: 12.0 }, // 5장 (8시 → 10시, 2개)
  { centerDeg: -120, stepDeg: 10.6 }, // 엔드게임 원정 (10시 → 12시, 3개)
];

export const POE2_QUEST_MEDALLIONS: readonly QuestMedallionDef[] = [
  // ── 1장 (12시 → 2시) ─────────────────────────────────────────────────
  {
    id: "a1_wolf",
    configVar: "questAct 1ClearfellBeira",
    kind: "check",
    arcIndex: 0,
    actKo: "1장 · 클리어펠",
    actEn: "Act 1 · Clearfell",
    titleKo: "겨울 늑대의 머리",
    titleEn: "Head of the Winter Wolf",
    hintKo: "클리어펠에서 '썩어가는 무리의 베이라' 처치 후 겨울 늑대의 머리 사용",
    hintEn: "Defeat Beira of the Rotten Pack in Clearfell and consume Head of the Winter Wolf",
    statsKo: ["냉기 저항 +10%"],
    statsEn: ["+10% to Cold Resistance"],
    activeIconKey: "a1wolfhead",
    inactiveIconKey: "a1wolfheadunallocated",
    defaultChecked: true,
  },
  {
    id: "a1_skull",
    configVar: "questAct 1FreythornKing In The Mists",
    kind: "check",
    arcIndex: 0,
    actKo: "1장 · 프레이쏜",
    actEn: "Act 1 · Freythorn",
    titleKo: "젬꽃 해골",
    titleEn: "Gembloom Skull",
    hintKo: "프레이쏜에서 '안개 속의 왕' 처치 후 젬꽃 해골 사용",
    hintEn: "Defeat the King in the Mists in Freythorn and consume Gembloom Skull",
    statsKo: ["정신력 +30"],
    statsEn: ["+30 to Spirit"],
    activeIconKey: "a1skull",
    inactiveIconKey: "a1skullunallocated",
    defaultChecked: true,
  },
  {
    id: "a1_candlemass",
    configVar: "questAct 1Ogham ManorCandlemass",
    kind: "check",
    arcIndex: 0,
    actKo: "1장 · 오검 저택",
    actEn: "Act 1 · Ogham Manor",
    titleKo: "양초덩어리의 정수",
    titleEn: "Candlemass' Essence",
    hintKo: "오검 저택에서 '살아 있는 의식, 양초덩어리' 처치 후 정수 사용",
    hintEn: "Defeat Candlemass, the Living Rite in Ogham Manor and consume Candlemass' Essence",
    statsKo: ["최대 생명력 +20"],
    statsEn: ["+20 to maximum Life"],
    activeIconKey: "a1candlemass",
    inactiveIconKey: "a1candlemassunallocated",
    defaultChecked: true,
  },

  // ── 2장 (2시 → 4시) ─────────────────────────────────────────────────
  {
    id: "a2_relics",
    configVar: "questAct 2Valley of the TitansMedallion",
    kind: "list",
    arcIndex: 1,
    actKo: "2장 · 거신의 계곡",
    actEn: "Act 2 · Valley of the Titans",
    titleKo: "혈족 유물",
    titleEn: "Clan Relics",
    hintKo: "케스(카발라) 또는 뼈 구덩이(태양)에서 유물 획득 후 거신의 계곡 제단에 장착 (변경 가능)",
    hintEn: "Obtain the Kabala Relic in Keth or Sun Relic in Bone Pits and socket it at the Valley of the Titans altar",
    activeIconKey: "a2altar",
    inactiveIconKey: "a2altarunallocated",
    choices: [
      {
        index: 1,
        engineValue: "30% increased Charm Charges Gained\n\t+1 Charm Slot",
        titleKo: "카발라 혈족 유물",
        titleEn: "Kabala Clan Relic",
        statsKo: ["부적 충전 획득량 30% 증가", "부적 슬롯 +1"],
        statsEn: ["30% increased Charm Charges Gained", "+1 Charm Slot"],
        iconKey: "a2altarleft",
      },
      {
        index: 2,
        engineValue: "30% increased Charm Effect Duration\n\t+1 Charm Slot",
        titleKo: "태양 혈족 유물",
        titleEn: "Sun Clan Relic",
        statsKo: ["부적 효과 지속시간 30% 증가", "부적 슬롯 +1"],
        statsEn: ["30% increased Charm Effect Duration", "+1 Charm Slot"],
        iconKey: "a2altarright",
      },
    ],
  },
  {
    id: "a2_shrine",
    configVar: "questAct 2Spires of DesharSisters of Garukhan Shrine",
    kind: "check",
    arcIndex: 1,
    actKo: "2장 · 데샤르의 첨탑",
    actEn: "Act 2 · Spires of Deshar",
    titleKo: "가루칸의 자매들",
    titleEn: "Sisters of Garukhan",
    hintKo: "데샤르의 첨탑에서 '가루칸의 자매들' 성소를 찾아 활성화",
    hintEn: "Activate the Sisters of Garukhan shrine in the Spires of Deshar",
    statsKo: ["번개 저항 +10%"],
    statsEn: ["+10% to Lightning Resistance"],
    activeIconKey: "a2shrine",
    inactiveIconKey: "a2shrineunallocated",
    defaultChecked: true,
  },

  // ── 3장 (4시 → 6시) ─────────────────────────────────────────────────
  {
    id: "a3_venom",
    configVar: "questAct 3Venom CryptsVenom Draught",
    kind: "list",
    arcIndex: 2,
    actKo: "3장 · 독액 지하실",
    actEn: "Act 3 · Venom Crypts",
    titleKo: "독액 영약",
    titleEn: "Venom Draught",
    hintKo: "독액 지하실에서 시체 독액 회수 후 세르비에게 전달해 3종 중 1개 선택",
    hintEn: "Retrieve Corpse-snake Venom in the Venom Crypts and give it to Servi to pick 1 of 3 draughts",
    activeIconKey: "a3potion",
    inactiveIconKey: "a3potionunallocated",
    choices: [
      {
        index: 1,
        engineValue: "25% increased Stun Threshold",
        titleKo: "돌의 독액 영약",
        titleEn: "Venom Draught of Stone",
        statsKo: ["기절 한계치 25% 증가"],
        statsEn: ["25% increased Stun Threshold"],
        iconKey: "a3potionred",
      },
      {
        index: 2,
        engineValue: "30% increased Elemental Ailment Threshold",
        titleKo: "장막의 독액 영약",
        titleEn: "Venom Draught of the Veil",
        statsKo: ["원소 상태 이상 한계치 30% 증가"],
        statsEn: ["30% increased Elemental Ailment Threshold"],
        iconKey: "a3potiongreen",
      },
      {
        index: 3,
        engineValue: "25% increased Mana Regeneration Rate",
        titleKo: "명상의 독액 영약",
        titleEn: "Venom Draught of Clarity",
        statsKo: ["마나 재생 속도 25% 증가"],
        statsEn: ["25% increased Mana Regeneration Rate"],
        iconKey: "a3potionblue",
      },
    ],
  },
  {
    id: "a3_flamecore",
    configVar: "questAct 3Jiquani's MachinariumBlackjaw",
    kind: "check",
    arcIndex: 2,
    actKo: "3장 · 지콰니의 기계실",
    actEn: "Act 3 · Jiquani's Machinarium",
    titleKo: "화염 핵",
    titleEn: "The Flame Core",
    hintKo: "지콰니의 기계실에서 '잔재, 검은턱' 처치 후 화염 핵 사용",
    hintEn: "Defeat Blackjaw, the Remnant in Jiquani's Machinarium and consume The Flame Core",
    statsKo: ["화염 저항 +10%"],
    statsEn: ["+10% to Fire Resistance"],
    activeIconKey: "a3flamecore",
    inactiveIconKey: "a3flamecoreunallocated",
    defaultChecked: true,
  },
  {
    id: "a3_skull",
    configVar: "questAct 3Azak BogIgnagduk",
    kind: "check",
    arcIndex: 2,
    actKo: "3장 · 아자크 습지대",
    actEn: "Act 3 · Azak Bog",
    titleKo: "마석부패 두개골",
    titleEn: "Gemrot Skull",
    hintKo: "아자크 습지대에서 '늪지 마녀, 이그나그둑' 처치 후 마석부패 두개골 사용",
    hintEn: "Defeat Ignagduk, the Bog Witch in the Azak Bog and consume Gemrot Skull",
    statsKo: ["정신력 +30"],
    statsEn: ["+30 to Spirit"],
    activeIconKey: "a3skull",
    inactiveIconKey: "a3skullunallocated",
    defaultChecked: true,
  },

  // ── 4장 (6시 → 8시) ─────────────────────────────────────────────────
  {
    id: "a4_karui",
    configVar: "questAct 4Eye of HinekoraTribal Medicine",
    kind: "list",
    arcIndex: 3,
    actKo: "4장 · 와카파누 섬",
    actEn: "Act 4 · Whakapanu Island",
    titleKo: "카루이의 가르침",
    titleEn: "Karui Lesson",
    hintKo: "와카파누 섬에서 '위대한 백상아리' 처치 후 카옴 / 라키아타의 가르침 중 선택",
    hintEn: "Hunt the Great White One on Whakapanu Island and choose Kaom's or Rakiata's Lesson",
    activeIconKey: "a4sharkfin",
    inactiveIconKey: "a4sharkfinunallocated",
    choices: [
      {
        index: 1,
        engineValue: "30% increased Global Armour, Evasion and Energy Shield",
        titleKo: "카옴의 가르침",
        titleEn: "Kaom's Lesson",
        statsKo: ["전체 방어도, 회피, 에너지 보호막 30% 증가"],
        statsEn: ["30% increased Global Armour, Evasion and Energy Shield"],
        iconKey: "a4sharkfin",
      },
      {
        index: 2,
        engineValue:
          "+15% of Armour also applies to Elemental Damage\n\tGain Deflection Rating equal to 12% of Evasion Rating\n\t12% faster start of Energy Shield Recharge",
        titleKo: "라키아타의 가르침",
        titleEn: "Rakiata's Lesson",
        statsKo: [
          "방어도의 15%가 원소 피해에도 적용",
          "회피의 12%에 해당하는 편향 수치 획득",
          "에너지 보호막 재충전 시작 12% 더 빠름",
        ],
        statsEn: [
          "+15% of Armour also applies to Elemental Damage",
          "Gain Deflection Rating equal to 12% of Evasion Rating",
          "12% faster start of Energy Shield Recharge",
        ],
        iconKey: "a4sharkfin",
      },
    ],
  },
  {
    id: "a4_hinekora",
    configVar: "questAct 4Eye of HinekoraSilent Hall",
    kind: "check",
    arcIndex: 3,
    actKo: "4장 · 히네코라의 눈",
    actEn: "Act 4 · Eye of Hinekora",
    titleKo: "히네코라의 눈",
    titleEn: "Eye of Hinekora",
    hintKo: "히네코라의 눈 침묵의 전당에서 나발리와 조우해 영구 축복 획득",
    hintEn: "Meet Navali in the Silent Hall within the Eye of Hinekora",
    statsKo: ["최대 마나 5% 증가"],
    statsEn: ["5% increased Maximum Mana"],
    activeIconKey: "a4hinekora",
    inactiveIconKey: "a4hinekoraunallocated",
    defaultChecked: true,
  },
  {
    id: "a4_tawhoa",
    configVar: "questAct 4Halls Of The DeadTawhoa's Test",
    kind: "list",
    arcIndex: 3,
    actKo: "4장 · 죽음의 전당",
    actEn: "Act 4 · Halls of the Dead",
    titleKo: "타호아의 문신",
    titleEn: "Tattoo of Tawhoa",
    hintKo: "죽음의 전당에서 타호아의 시험 완료 후 민첩 또는 번개 저항 문신 선택",
    hintEn: "Complete Tawhoa's trial in the Halls of the Dead and choose Dexterity or Lightning Resistance",
    activeIconKey: "a4tattoodex",
    inactiveIconKey: "a4tattoodexunallocated",
    choices: [
      {
        index: 1,
        engineValue: "+5 to Dexterity",
        titleKo: "타호아의 민첩 문신",
        titleEn: "Dexterity Tattoo of Tawhoa",
        statsKo: ["민첩 +5"],
        statsEn: ["+5 to Dexterity"],
        iconKey: "a4tattoodex",
      },
      {
        index: 2,
        engineValue: "+5% to Lightning Resistance",
        titleKo: "타호아의 번개 문신",
        titleEn: "Lightning Tattoo of Tawhoa",
        statsKo: ["번개 저항 +5%"],
        statsEn: ["+5% to Lightning Resistance"],
        iconKey: "a4tattoodex",
      },
    ],
  },
  {
    id: "a4_tasalio",
    configVar: "questAct 4Halls Of The DeadTasalio's Test",
    kind: "list",
    arcIndex: 3,
    actKo: "4장 · 죽음의 전당",
    actEn: "Act 4 · Halls of the Dead",
    titleKo: "타살리오의 문신",
    titleEn: "Tattoo of Tasalio",
    hintKo: "죽음의 전당에서 타살리오의 시험 완료 후 지능 또는 냉기 저항 문신 선택",
    hintEn: "Complete Tasalio's trial in the Halls of the Dead and choose Intelligence or Cold Resistance",
    activeIconKey: "a4tattooint",
    inactiveIconKey: "a4tattoointunallocated",
    choices: [
      {
        index: 1,
        engineValue: "+5 to Intelligence",
        titleKo: "타살리오의 지능 문신",
        titleEn: "Intelligence Tattoo of Tasalio",
        statsKo: ["지능 +5"],
        statsEn: ["+5 to Intelligence"],
        iconKey: "a4tattooint",
      },
      {
        index: 2,
        engineValue: "+5% to Cold Resistance",
        titleKo: "타살리오의 냉기 문신",
        titleEn: "Cold Tattoo of Tasalio",
        statsKo: ["냉기 저항 +5%"],
        statsEn: ["+5% to Cold Resistance"],
        iconKey: "a4tattooint",
      },
    ],
  },
  {
    id: "a4_ngamahu",
    configVar: "questAct 4Halls Of The DeadNgamahu's Test",
    kind: "list",
    arcIndex: 3,
    actKo: "4장 · 죽음의 전당",
    actEn: "Act 4 · Halls of the Dead",
    titleKo: "나마후의 문신",
    titleEn: "Tattoo of Ngamahu",
    hintKo: "죽음의 전당에서 나마후의 시험 완료 후 힘 또는 화염 저항 문신 선택",
    hintEn: "Complete Ngamahu's trial in the Halls of the Dead and choose Strength or Fire Resistance",
    activeIconKey: "a4tattoostr",
    inactiveIconKey: "a4tattoostrunallocated",
    choices: [
      {
        index: 1,
        engineValue: "+5 to Strength",
        titleKo: "나마후의 힘 문신",
        titleEn: "Strength Tattoo of Ngamahu",
        statsKo: ["힘 +5"],
        statsEn: ["+5 to Strength"],
        iconKey: "a4tattoostr",
      },
      {
        index: 2,
        engineValue: "+5% to Fire Resistance",
        titleKo: "나마후의 화염 문신",
        titleEn: "Fire Tattoo of Ngamahu",
        statsKo: ["화염 저항 +5%"],
        statsEn: ["+5% to Fire Resistance"],
        iconKey: "a4tattoostr",
      },
    ],
  },
  {
    id: "a4_goddess",
    configVar: "questAct 4Abandoned PrisonGoddess of Justice",
    kind: "list",
    arcIndex: 3,
    actKo: "4장 · 버려진 감옥",
    actEn: "Act 4 · Abandoned Prison",
    titleKo: "정의의 여신",
    titleEn: "Goddess of Justice",
    hintKo: "버려진 감옥 독방 감금 구역에서 정의의 여신 천칭 선택 (생명력 / 마나 플라스크)",
    hintEn: "Find the Goddess of Justice in Solitary Confinement and choose Life or Mana Flask recovery",
    activeIconKey: "a4goddess",
    inactiveIconKey: "a4goddessunallocated",
    choices: [
      {
        index: 1,
        engineValue: "30% increased Life Recovery from Flasks",
        titleKo: "정의의 여신 (생명력)",
        titleEn: "Goddess of Justice (Life)",
        statsKo: ["플라스크로 회복하는 생명력 30% 증가"],
        statsEn: ["30% increased Life Recovery from Flasks"],
        iconKey: "a4goddessleft",
      },
      {
        index: 2,
        engineValue: "30% increased Mana Recovery from Flasks",
        titleKo: "정의의 여신 (마나)",
        titleEn: "Goddess of Justice (Mana)",
        statsKo: ["플라스크로 회복하는 마나 30% 증가"],
        statsEn: ["30% increased Mana Recovery from Flasks"],
        iconKey: "a4goddessright",
      },
    ],
  },

  // ── 5장 (8시 → 10시) ─────────────────────────────────────────────────
  {
    id: "a5_vial",
    configVar: "questInterlude 2Khari CrossingMolten Shrine",
    kind: "check",
    arcIndex: 4,
    actKo: "5장 · 저수조",
    actEn: "Act 5 · The Cisterns",
    titleKo: "수수께끼의 시약",
    titleEn: "Mysterious Vial",
    hintKo: "5장 저수조의 막힌 구간 돌파 후 수수께끼의 시약 획득 및 사용",
    hintEn: "Clear the blockage in the Cisterns (Act 5) and consume the Mysterious Vial",
    statsKo: ["최대 생명력 5% 증가"],
    statsEn: ["5% increased maximum Life"],
    activeIconKey: "a5vial",
    inactiveIconKey: "a5vialunallocated",
    defaultChecked: true,
  },
  {
    id: "a5_skull",
    configVar: "questInterlude 3Kriar VillageLythara",
    kind: "check",
    arcIndex: 4,
    actKo: "5장 · 역병 걸린 지하실",
    actEn: "Act 5 · Blighted Crypt",
    titleKo: "젬껍질 해골",
    titleEn: "Gemcrust Skull",
    hintKo: "5장 역병 걸린 지하실 탐험 완료 후 젬껍질 해골 획득 및 사용",
    hintEn: "Explore the Blighted Crypt (Act 5) and consume the Gemcrust Skull",
    statsKo: ["정신력 +40"],
    statsEn: ["+40 to Spirit"],
    activeIconKey: "a5skull",
    inactiveIconKey: "a5skullunallocated",
    defaultChecked: true,
  },

  // ── 엔드게임 원정 은혜 (10시 → 12시) ───────────────────────────────────
  {
    id: "eg_vorana",
    configVar: "questPoe2VoranasBoon",
    kind: "check",
    arcIndex: 5,
    actKo: "엔드게임 · 원정",
    actEn: "Endgame · Expedition",
    titleKo: "보라나의 은혜",
    titleEn: "Vorana's Boon",
    hintKo: "엔드게임 원정 유물 조우 완료 후 보라나의 은혜 획득 및 사용",
    hintEn: "Complete Endgame Expedition Remnant encounters and consume Vorana's Boon",
    statsKo: ["모든 원소 저항 +5%"],
    statsEn: ["+5% to all Elemental Resistances"],
    activeIconKey: "endgamevorana",
    inactiveIconKey: "endgamevoranaunallocated",
    defaultChecked: false,
  },
  {
    id: "eg_uhtred",
    configVar: "questPoe2UhtredsBoon",
    kind: "check",
    arcIndex: 5,
    actKo: "엔드게임 · 원정",
    actEn: "Endgame · Expedition",
    titleKo: "우트레드의 은혜",
    titleEn: "Uhtred's Boon",
    hintKo: "엔드게임 원정 유물 조우 완료 후 우트레드의 은혜 획득 및 사용",
    hintEn: "Complete Endgame Expedition Remnant encounters and consume Uhtred's Boon",
    statsKo: ["정신력 +10"],
    statsEn: ["+10 to Spirit"],
    activeIconKey: "endgameuhtred",
    inactiveIconKey: "endgameuhtredunallocated",
    defaultChecked: false,
  },
  {
    id: "eg_medved",
    configVar: "questPoe2MedvedsBoon",
    kind: "check",
    arcIndex: 5,
    actKo: "엔드게임 · 원정",
    actEn: "Endgame · Expedition",
    titleKo: "메드베드의 은혜",
    titleEn: "Medved's Boon",
    hintKo: "엔드게임 원정 유물 조우 완료 후 메드베드의 은혜 획득 및 사용",
    hintEn: "Complete Endgame Expedition Remnant encounters and consume Medved's Boon",
    statsKo: ["최대 생명력 5% 증가", "최대 마나 5% 증가"],
    statsEn: ["5% increased Maximum Life", "5% increased Maximum Mana"],
    activeIconKey: "endgamemedved",
    inactiveIconKey: "endgamemedvedunallocated",
    defaultChecked: false,
  },
];

/**
 * 중앙 초상화 중심(centerX, centerY) 기준으로 19개 퀘스트 보상 메달의 월드 좌표를 계산한다.
 */
export function computeQuestMedallionPlacements(
  centerX: number,
  centerY: number,
  ringRadius = MEDALLION_RING_RADIUS,
): QuestMedallionPlacement[] {
  const byArc: QuestMedallionDef[][] = [[], [], [], [], [], []];
  for (const m of POE2_QUEST_MEDALLIONS) {
    byArc[m.arcIndex].push(m);
  }
  const placements: QuestMedallionPlacement[] = [];
  for (let arcIdx = 0; arcIdx < byArc.length; arcIdx++) {
    const items = byArc[arcIdx];
    const { centerDeg, stepDeg } = ARC_LAYOUT[arcIdx];
    const halfSpan = ((items.length - 1) * stepDeg) / 2;
    for (let i = 0; i < items.length; i++) {
      const angleDeg = centerDeg - halfSpan + i * stepDeg;
      const rad = (angleDeg * Math.PI) / 180;
      placements.push({
        medallion: items[i],
        wx: centerX + Math.cos(rad) * ringRadius,
        wy: centerY + Math.sin(rad) * ringRadius,
        angleDeg,
        radius: MEDALLION_HIT_RADIUS,
      });
    }
  }
  return placements;
}

/**
 * 현재 세션의 config.values로부터 각 메달의 활성 상태·선택 옵션·표시 아이콘을 해석한다.
 */
export function resolveQuestMedallionState(
  medallion: QuestMedallionDef,
  configValues?: Record<string, unknown> | null,
): QuestMedallionResolvedState {
  const hasKey = Boolean(
    configValues && Object.prototype.hasOwnProperty.call(configValues, medallion.configVar),
  );
  const rawVal = hasKey ? configValues?.[medallion.configVar] : undefined;

  if (medallion.kind === "check") {
    const active =
      typeof rawVal === "boolean"
        ? rawVal
        : typeof rawVal === "number"
          ? rawVal !== 0
          : Boolean(medallion.defaultChecked && !hasKey);
    return {
      active,
      engineBacked: hasKey,
      activeChoice: null,
      activeChoiceIndex: null,
      titleKo: medallion.titleKo,
      titleEn: medallion.titleEn,
      iconKey: active ? medallion.activeIconKey : medallion.inactiveIconKey,
    };
  }

  const strVal = typeof rawVal === "string" ? rawVal : "None";
  const choices = medallion.choices ?? [];
  const matched =
    strVal && strVal !== "None"
      ? choices.find((c) => c.engineValue === strVal) ??
        choices.find((c) => c.engineValue.trim() === strVal.trim()) ??
        null
      : null;

  return {
    active: Boolean(matched),
    engineBacked: hasKey,
    activeChoice: matched,
    activeChoiceIndex: matched ? matched.index : null,
    titleKo: matched ? matched.titleKo : medallion.titleKo,
    titleEn: matched ? matched.titleEn : medallion.titleEn,
    iconKey: matched ? matched.iconKey : medallion.inactiveIconKey,
  };
}

/**
 * 월드 좌표(wx, wy)에서 가장 가까운 퀘스트 메달을 판정한다.
 */
export function hitTestQuestMedallion(
  placements: readonly QuestMedallionPlacement[],
  wx: number,
  wy: number,
  zoom: number,
  touchBoost = false,
): QuestMedallionPlacement | null {
  const minWorldR = (touchBoost ? 28 : 10) / Math.max(zoom, 0.005);
  let best: QuestMedallionPlacement | null = null;
  let bestD2 = Infinity;
  for (let i = 0; i < placements.length; i++) {
    const p = placements[i];
    const hitR = Math.max(p.radius, minWorldR);
    const dx = p.wx - wx;
    if (dx > hitR || dx < -hitR) continue;
    const dy = p.wy - wy;
    if (dy > hitR || dy < -hitR) continue;
    const d2 = dx * dx + dy * dy;
    if (d2 <= hitR * hitR && d2 < bestD2) {
      bestD2 = d2;
      best = p;
    }
  }
  return best;
}
