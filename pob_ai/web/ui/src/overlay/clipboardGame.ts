// 인게임 Ctrl+C / Ctrl+Alt+C 클립보드 원문의 구조만으로 PoE 1과 PoE 2를 판별한다.
// 실행 파일 이름이 두 게임에서 같아 프로세스로는 구분할 수 없으므로, 아이템 원문이 보조 근거가 된다.
//
// 단서는 두 게임 클라이언트 데이터에서 한쪽에만 있는 문자열만 쓴다.
//   - ClientStrings(Id 기준): PoE 1 3.30.0.9.2, PoE 2 1.0.0.4의 영어·한국어·일본어
//   - ItemClasses.Name: 같은 버전에서 세 언어 이름을 게임별로 모은 뒤 상대 게임에 없는 이름만
// 다음은 두 게임에서 같아 단서로 쓰지 않는다.
//   - 희귀도 라벨(ko는 두 게임 모두 '아이템 희귀도'), 영향력·결합 표시(쉐이퍼·엘더·결합된 아이템 등)
//   - 단독 'Requirements:' 줄(ItemPopupRequirements는 두 게임 공통이며 PoB 2도 이 줄을 받는다)
//   - 훼손 속성 헤더(ModDescriptionLineDesecrated는 PoE 1에도 있다), 영문·일문 'Charms'/'チャーム',
//     한국어 '부적'(PoE 1 Charms이자 PoE 2 Talismans)
// 단서가 없거나 두 게임의 단서가 함께 나오면 추측하지 않고 null을 반환한다.

export type ClipboardGameId = "poe1" | "poe2";

interface LineClue {
  readonly game: ClipboardGameId;
  readonly pattern: RegExp;
}

const LINE_CLUES: readonly LineClue[] = [
  // ItemRequirementsLabel: PoE 2 'Requires: ' / '요구 사항: ' / '装備条件：'는 같은 줄에 요구치를 잇는다.
  // PoE 1 라벨은 콜론이 없고('Requires ') 클립보드는 'Requirements:' 다음 줄에 요구치를 둔다.
  // PoE 1 상점 갱신 안내('Requires: {0} x{1}')와 겹치지 않도록 콜론 바로 뒤에 레벨·능력치가 와야 한다.
  {
    game: "poe2",
    pattern:
      /^(?:Requires|요구 사항|装備条件)\s*[:：]\s*(?:(?:Level|레벨|レベル)\s*\d|\d+\s*(?:\([^)]*\)\s*)?(?:레벨|Str|Dex|Int|힘|민첩|지능)|(?:힘|민첩|지능|筋力|器用さ|知性)\s*\d)/,
  },
  // ItemDisplayWeaponCriticalStrikeChance
  { game: "poe2", pattern: /^(?:Critical Hit Chance|치명타 명중 확률|クリティカルヒット率)\s*[:：]/ },
  { game: "poe1", pattern: /^(?:Critical Strike Chance|치명타 확률|クリティカル率)\s*[:：]/ },
  // ItemDisplayShieldBlockChance: 한국어·일본어는 두 게임이 같다.
  { game: "poe2", pattern: /^Block chance\s*:/ },
  { game: "poe1", pattern: /^Chance to Block\s*:/ },
  // ItemDisplayArmourWard: PoE 2도 'Ward'(OrbWardValue)·'Ward:'(용어집) 문자열을 그대로 가지고 있어
  // PoE 1의 'Ward:'는 단서로 쓰지 않는다.
  { game: "poe2", pattern: /^(?:Runic Ward|룬 수호|ルーンワード)\s*[:：]/ },
  // ItemDisplayMapTier
  { game: "poe2", pattern: /^(?:Waystone Tier|경로석 등급|ウェイストーンティア)\s*[:：]/ },
  { game: "poe1", pattern: /^(?:Map Tier|지도 등급|マップティア)\s*[:：]/ },
  // PoE 2에만 있는 속성: ItemDisplaySpiritValue, ItemDisplayBeltCharmSlots, ItemDisplayWeaponReloadTime
  { game: "poe2", pattern: /^(?:Spirit|정신력|スピリット)\s*[:：]/ },
  { game: "poe2", pattern: /^(?:Charm Slots|호신부 슬롯|チャームスロット)\s*[:：]/ },
  { game: "poe2", pattern: /^(?:Reload Time|재장전 시간|リロード時間)\s*[:：]/ },
  // ItemDisplayGrantedSkill, ItemDisplayShamanOnly(일본어는 콜론 없이 '絆 ' 뒤에 옵션이 온다)
  { game: "poe2", pattern: /^(?:Grants Skill|스킬 부여|スキルを付与)\s*[:：]/ },
  { game: "poe2", pattern: /^(?:Bonded|결속됨)\s*[:：]|^絆[:：]?\s+\S/ },
  // ItemDisplayVeiledPrefix·Suffix: 드러나지 않은 옵션 줄
  { game: "poe2", pattern: /^(?:Desecrated (?:Prefix|Suffix)|훼손된 (?:접두어|접미어)|冒涜(?:プレフィックス|サフィックス))$/ },
  { game: "poe1", pattern: /^(?:Veiled (?:Prefix|Suffix)|장막 (?:접두어|접미어)|ヴェール(?:プレフィックス|サフィックス))$/ },
  // ItemPopupSanctified, ItemPopupDoubleCorrupted(일본어만 두 게임 문구가 다르다)
  { game: "poe2", pattern: /^(?:Sanctified|축성|聖別化)$/ },
  { game: "poe2", pattern: /^ダブルコラプト状態$/ },
  { game: "poe1", pattern: /^二重コラプト$/ },
  // 고급 복사 헤더(ModDescriptionLine*)
  { game: "poe2", pattern: /^\{\s*(?:Crafted (?:Prefix|Suffix)|제작된 (?:접두어|접미어)|クラフト (?:プレフィックス|サフィックス))/ },
  { game: "poe1", pattern: /^\{\s*(?:Master Crafted|대가의 제작|マスタークラフト)\s/ },
  { game: "poe2", pattern: /^\{\s*(?:(?:Corruption )?Enhancement\b|(?:타락 )?향상(?=\s|\}|$)|(?:コラプト)?エンハンス)/ },
  { game: "poe2", pattern: /^\{\s*(?:Vaal Unique Modifier|바알 고유 속성|ヴァールユニークモッド)/ },
  {
    game: "poe1",
    pattern:
      /^\{\s*(?:Corruption Implicit Modifier|타락 고정 속성 부여|コラプト暗黙モッド|Enchantment Modifier|속성 부여 인챈트|エンチャントモッド)/,
  },
  {
    game: "poe1",
    pattern:
      /^\{\s*(?:Foulborn Unique Modifier|삿된 고유 속성|ファウルボーンユニークモッド|Vestigial Implicit Modifier|흔적 고정 속성|痕跡暗黙モッド|Rare-only|희귀만|レア限定|Allocated Crucible Passive Skill|시련 패시브 스킬 할당됨|クルーシブルパッシブスキルを割り当てる)/,
  },
];

// ItemDisplayStringClass는 두 게임 공통 라벨이다. 값(ItemClasses.Name)만 비교한다.
const ITEM_CLASS_LINE_RE = /^(?:Item Class|아이템 종류|アイテムクラス)\s*[:：]\s*(.+)$/;

// PoE 2 1.0.0.4 ItemClasses에만 있는 이름(en·ja·ko)
const POE2_ONLY_ITEM_CLASSES: ReadonlySet<string> = new Set([
  "Augment", "Bucklers", "Coin", "Crest Shields", "Crossbows", "Expedition Logbook", "Flails",
  "Foci", "Inscribed Ultimatum", "Omen", "Pinnacle Keys", "Quarterstaves", "Spears", "Tablet",
  "Talismans", "Targes", "Tower Shields", "Transcendent Arm", "Transcendent Leg", "Traps",
  "Trial Coins", "Uncut Skill Gems", "Uncut Spirit Gems", "Uncut Support Gems", "Waystones",
  "お告げ", "ウェイストーン", "オーグメント", "クォータースタッフ", "クレストシールド", "クロスボウ", "コイン", "サポートジェムの原石", "シャード",
  "スキルジェムの原石", "スピア", "スピリットジェムの原石", "タリスマン", "タワーシールド", "タージ", "トラップ", "バックラー", "ピナクルキー",
  "フォーカス", "フレイル", "レリック (中 )", "レリック (大 )", "レリック (小 )", "刻印されたアルティメイタム", "欠片", "石板", "記憶",
  "試練のコイン", "超越の義手", "超越の義足", "거대 방패", "경로석", "덫", "도리깨", "동전", "문양 방패", "미가공 보조 젬",
  "미가공 스킬 젬", "미가공 정신력 젬", "버클러", "새겨진 결전", "서판", "쇠뇌", "시련 주화", "육척봉", "증강물", "집중구", "징조",
  "창", "초월의 다리", "초월의 팔", "최종 열쇠", "타지", "호신부",
]);

// PoE 1 3.30.0.9.2 ItemClasses에만 있는 이름(en·ja·ko)
const POE1_ONLY_ITEM_CLASSES: ReadonlySet<string> = new Set([
  "Chart", "Corpses", "Critical Utility Flasks", "Cursed Ducat", "Embers of the Allflame",
  "Enshrouded Items", "Gold", "Hybrid Flasks", "Idols", "Labyrinth Items",
  "Labyrinth Map Items", "Labyrinth Trinkets", "Maps", "Metamorph Samples", "Rune Daggers",
  "Sanctum Research", "Shields", "Thrusting One Hand Swords", "Tinctures", "Utility Flasks",
  "Viscera", "Warstaves", "アイドル", "ウォースタッフ", "エンシュラウドアイテム", "オールフレイムの残り火", "クリティカルユーティリティフラスコ",
  "ゴールド", "サンクタム調査書", "スモールレリック", "チンキ", "ハイブリッドフラスコ", "マップ", "ミディアムレリック", "メタモルフサンプル", "メモリー",
  "ユニークのシャード", "ユニークのピース", "ユーティリティフラスコ", "ラビリンスアイテム", "ラビリンスマップアイテム", "ラビリンス宝飾品", "ラージレリック",
  "ルーンの短剣", "刺突剣", "呪われたダカット", "死体", "海図", "盾", "臓器", "강력한 특수 플라스크", "골드", "날카로운 한손 검", "룬 단검",
  "미궁 아이템", "미궁 장신구", "미궁 지도 아이템", "방패", "변형 샘플", "살덩이", "성역 연구", "시신", "올플레임의 잉걸불", "우상",
  "저주받은 두카트", "전쟁지팡이", "지도", "특수 플라스크", "팅크", "하이브리드 플라스크", "해도", "휩싸인 아이템",
]);

// ItemDisplayStringSockets는 두 게임 공통 라벨이다. 홈 문자는 PoE 2가 S(룬)·J(주얼),
// PoE 1이 R·G·B·W·A(PoB Item.lua 두 판의 홈 해석과 같다)로 서로 겹치지 않는다.
const SOCKET_LINE_RE = /^(?:Sockets|홈|ソケット)\s*[:：]\s*(.+)$/;

function gameFromSockets(value: string): ClipboardGameId | null {
  const letters = value.replace(/[\s-]+/g, "");
  if (/^[SJ]+$/.test(letters)) return "poe2";
  if (/^[RGBWA]+$/.test(letters)) return "poe1";
  return null;
}

function gameFromLine(line: string): ClipboardGameId | null {
  const itemClass = ITEM_CLASS_LINE_RE.exec(line);
  if (itemClass) {
    const name = itemClass[1].trim();
    if (POE2_ONLY_ITEM_CLASSES.has(name)) return "poe2";
    if (POE1_ONLY_ITEM_CLASSES.has(name)) return "poe1";
    return null;
  }
  const sockets = SOCKET_LINE_RE.exec(line);
  if (sockets) return gameFromSockets(sockets[1]);
  for (const clue of LINE_CLUES) {
    if (clue.pattern.test(line)) return clue.game;
  }
  return null;
}

/**
 * 클립보드 원문에서 한 게임에만 있는 구조 단서를 찾아 게임을 판별한다.
 * 단서가 없거나 두 게임 단서가 함께 나오면 null이며, 실행 감지·사용자 선택과의 우선순위는 호출부가 정한다.
 */
export function detectClipboardGame(raw: string): ClipboardGameId | null {
  let detected: ClipboardGameId | null = null;
  for (const rawLine of raw.replace(/\u200b/g, "").split(/\r\n?|\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    const game = gameFromLine(line);
    if (!game) continue;
    if (detected && detected !== game) return null;
    detected = game;
  }
  return detected;
}
