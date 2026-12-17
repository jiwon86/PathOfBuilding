// 정복전 아틀라스 규칙 탭 문구(KO/EN/JA).
// "공식" 항목은 PoE 2 클라이언트 문구(ClientStrings, ConquerorsFactions)에 있는 내용만 쓰고, note는 클라이언트 원문 그대로다.
// 클라이언트가 말하지 않는 규칙(희귀도 보너스 공식, 보호받음 조건, 혈월 효과 등)은 적지 않는다.
// "지도 안내" 항목은 POB AGENT 지도(WarAtlasCanvas)가 실제로 그리는 방식에 대한 설명이다.

import type { LocaleId } from "../locales/registry";
import type { WarFaction } from "./types";

/** 공식 규칙 항목 아이콘. 그림 파일은 WarIntelPanel이 매핑한다. */
export type WarRuleIcon = "factionCastles" | "shield" | "bloodmoon" | "siege" | "crest";

export interface WarRuleEntry {
  id: string;
  icon: WarRuleIcon;
  title: string;
  desc: string;
  /** 클라이언트 원문 인용. */
  note: string;
}

export type WarRulesFaction = Exclude<WarFaction, "Neutral">;

export interface WarRulesFactionEntry {
  faction: WarRulesFaction;
  /** ConquerorsFactions의 거점 이름. */
  stronghold: string;
  /** ConquerorsFactions.Description 원문. */
  desc: string;
}

export interface WarRulesTip {
  id: string;
  title: string;
  desc: string;
}

export interface WarRulesContent {
  /** 로고 대체 텍스트(리그 이름). */
  logoAlt: string;
  /** 리그 소개 문구(LeagueStandardConquerors 첫 문단). */
  tagline: string;
  sourcePill: string;
  officialTag: string;
  guideTag: string;
  mechanicsTitle: string;
  factionsTitle: string;
  tipsTitle: string;
  mechanics: WarRuleEntry[];
  factions: WarRulesFactionEntry[];
  tips: WarRulesTip[];
}

const KO: WarRulesContent = {
  logoAlt: "레이클라스트의 정복자들",
  tagline: "군대를 양성하여 레이클라스트 전역에서 적을 정복하십시오.",
  sourcePill: "게임 클라이언트 문구 기준",
  officialTag: "공식",
  guideTag: "POB AGENT 안내",
  mechanicsTitle: "공식 리그 규칙",
  factionsTitle: "세 진영",
  tipsTitle: "이 지도 읽는 법",
  mechanics: [
    {
      id: "factions",
      icon: "factionCastles",
      title: "진영 선택 · 영향력 · 배신",
      desc: "전쟁에 나서면 세 진영 중 하나를 선택합니다. 진영 영향력 패널은 성마다 이름·소유자·위력·속성을 보여 주고, 점령 중인 성과 희귀도 보너스도 표시합니다. 진영 배신하기는 대기 시간이 지난 뒤에 쓸 수 있습니다.",
      note: "진영 영향력 패널 · 점령 중인 성 · 희귀도 보너스 · 진영 배신하기",
    },
    {
      id: "missions",
      icon: "shield",
      title: "임무 노드와 성 공격",
      desc: "성을 공격하기 전에 그 성에 연결된 임무 노드를 모두 끝내야 합니다. 임무에서는 내 위력과 적 위력이 맞붙습니다. 진영 영향력 패널에는 성마다 '보호받음' 표시가 있습니다.",
      note: "성을 공격하려면 먼저 연결된 임무 노드를 모두 완료해야 합니다.",
    },
    {
      id: "siege-lock",
      icon: "bloodmoon",
      title: "공성 잠금과 혈월",
      desc: "다른 플레이어가 이미 공격 중인 성은 공격할 수 없고, 성 점령에 시간이 너무 오래 걸리면 잠금이 풀립니다. 실라스의 징표는 상대 진영이 점령 중이고 주변 성의 공성을 당하고 있는 성에만 쓸 수 있으며, 이미 혈월이 떠 있거나 현재 공격받고 있는 성에는 쓸 수 없습니다.",
      note: "실라스의 징표: 성에 혈월을 적용하여 시간이 지남에 따라 주둔군의 위력을 감소시킵니다.",
    },
    {
      id: "bastion",
      icon: "siege",
      title: "보루 · 병력 고용 · 생산",
      desc: "마을에서 바릭과 대화해 전쟁에 나섭니다. 보루에 건물을 건설하면 유닛 생산이 열리고, 병력은 골드나 비취를 내고 고용해 임무에서 군대로 씁니다. 성 정보에는 시간당 병력 생산량이 표시됩니다.",
      note: "고용 전초기지: 이 전초기지에 연결된 지도를 완료하면 이곳에서 병력을 고용할 수 있습니다. 완료 시 연결된 지도의 난이도에 따라 고용할 수 있는 병력의 수가 결정됩니다.",
    },
    {
      id: "forgemark",
      icon: "crest",
      title: "제련의 징표와 재련",
      desc: "재련의 재화를 아이템에 사용해 속성 하나에 제련의 징표를 적용합니다. 재련 작업대에 아이템을 넣고 재련하면 제련의 징표 속성이 분열합니다.",
      note: "제련의 징표 속성에는 적용할 수 없습니다. · 피의 징표 속성은 최대 1개만 보유할 수 있습니다.",
    },
  ],
  factions: [
    {
      faction: "Ezomyte",
      stronghold: "강 성채",
      desc: "에조미어인은 전통적인 전투 기법과 다양한 옛 마법에서 힘을 얻습니다. 궁수부터 주문 시전자까지 다양한 원거리 전투원을 보유하고 있습니다.",
    },
    {
      faction: "Maraketh",
      stronghold: "사막 성벽",
      desc: "마라케스인은 사막 평원에서 온 규율 잡힌 산병입니다. 이들에게 쓰러진 자는 이들을 위해 싸우게 됩니다. 번개를 능숙하게 다루며 신속하게 전투를 펼칩니다.",
    },
    {
      faction: "Karui",
      stronghold: "섬 요새",
      desc: "카루이인은 바다를 누비는 사나운 전사입니다. 근접 전투에서 잔혹함을 발휘하고, 원소를 유리하게 활용하며, 선조를 불러 승리로 이끌어 주기를 청합니다.",
    },
  ],
  tips: [
    {
      id: "strength",
      title: "방어력 게이지와 약한 전선 찾기",
      desc: "성 테두리의 원호는 방어력(0~100%)만큼 12시 방향부터 시계 방향으로 찹니다. 타겟 탭이나 조준경 버튼으로 가장 약한 전선 성을 찾고, 불꽃 버튼으로 공격받는 성으로 이동합니다.",
    },
    {
      id: "tiers",
      title: "요새 크기와 왕관",
      desc: "사령관이 400명 이상인 성은 대요새(특수 테두리·방패 문장·왕관), 80명 이상은 왕관 요새, 그보다 적으면 일반 성으로 그립니다. 노드 크기도 사령관 수에 따라 커집니다.",
    },
    {
      id: "frontline",
      title: "전선과 추정 좌표",
      desc: "중립이 아닌 다른 세력의 성과 이웃하면 전선, 아니면 후방으로 표시합니다. 이 구분은 POB AGENT가 인접 관계로 계산한 것이며 게임의 '보호받음' 판정과 같다는 보장은 없습니다. 공식 좌표가 없는 미점령 성(예: #79)은 이웃 성들의 평균 위치로 추정해 그립니다.",
    },
    {
      id: "refresh",
      title: "갱신 주기와 두 가지 재생",
      desc: "서버가 공식 데이터를 45초마다 받아 오고, 화면은 바뀐 내용이 있을 때만 다시 받습니다. 기록 타임랩스는 서버가 실제로 저장한 스냅샷을 재생하고, 점령 연대기는 현재 성들의 공식 점령 시각 순서로 다시 그린 재구성입니다.",
    },
  ],
};

const EN: WarRulesContent = {
  logoAlt: "Conquerors of Wraeclast",
  tagline: "Raise an army and conquer your foes across Wraeclast.",
  sourcePill: "From the game client text",
  officialTag: "Official",
  guideTag: "POB AGENT guide",
  mechanicsTitle: "Official league rules",
  factionsTitle: "The three factions",
  tipsTitle: "Reading this map",
  mechanics: [
    {
      id: "factions",
      icon: "factionCastles",
      title: "Factions, influence and betrayal",
      desc: "When you go to war you choose one of three factions. The Faction Influence Panel lists each Castle's name, owner, power and modifiers, and also shows Castles Controlled and a Rarity Bonus. Betray Faction becomes available after a waiting time.",
      note: "Faction Influence Panel · Castles Controlled · Rarity Bonus · Betray Faction",
    },
    {
      id: "missions",
      icon: "shield",
      title: "Mission nodes before attacking",
      desc: "Before you can attack a Castle you must complete every Mission node connected to it. Missions pit your power against the enemy's power. The Faction Influence Panel also marks Castles as Protected.",
      note: "You must complete all connected Mission nodes before you can attack the Castle.",
    },
    {
      id: "siege-lock",
      icon: "bloodmoon",
      title: "Siege lock and Bloodmoon",
      desc: "You cannot attack a Castle another player is already attacking, and the lock ends if you take too long to capture it. Mark of Silas can only be used on a Castle controlled by an opposing faction and under siege from nearby Castles, and not on one where a Bloodmoon already hangs or that is currently being attacked.",
      note: "Mark of Silas: Apply a Bloodmoon to a Castle, draining the garrison power over time",
    },
    {
      id: "bastion",
      icon: "siege",
      title: "Bastion, hiring and production",
      desc: "Speak to Varric in Town to wage war. Constructing a building in your Bastion unlocks unit production; troops are hired for gold or Jade and join your Army on Missions. Castle info shows Troop Production per Hour.",
      note: "Recruitment Outpost: Completing the Map connected to this Outpost will allow you to recruit Troops here. The difficulty of the connected Map when completed determines the number of Troops made available.",
    },
    {
      id: "forgemark",
      icon: "crest",
      title: "Forgemarks and reforging",
      desc: "Use Reforging Currency on an item to Forgemark one of its modifiers. Place the item in the Reforging Bench and Reforge it to Fracture its Forgemarks.",
      note: "Cannot be applied to Forgemark modifiers. · Cannot have more than 1 Bloodmark modifier.",
    },
  ],
  factions: [
    {
      faction: "Ezomyte",
      stronghold: "River Keep",
      desc: "The Ezomytes find strength in traditional warfare techniques and a variety of old magicks. They have many ranged combatants, from bowmen to spell casters.",
    },
    {
      faction: "Maraketh",
      stronghold: "Desert Rampart",
      desc: "The Maraketh are disciplined skirmishers from the desert plains. Those who fall to them, fight for them. They are masters of lightning and fast-paced combat.",
    },
    {
      faction: "Karui",
      stronghold: "Island Stronghold",
      desc: "The Karui are fierce seafaring warriors. They are brutal in close combat, utilise the elements to their advantage, and call upon their ancestors to guide them to victory.",
    },
  ],
  tips: [
    {
      id: "strength",
      title: "Strength gauge and weak frontlines",
      desc: "The arc around each castle fills clockwise from 12 o'clock with its strength (0-100%). Use the Targets tab or the crosshair button to find the weakest frontline castle, and the flame button to jump to castles under attack.",
    },
    {
      id: "tiers",
      title: "Fortress size and crowns",
      desc: "Castles with 400 or more commanders are drawn as citadels (special frame, shield crest and crown), 80 or more as crowned fortresses, and the rest as ordinary castles. Node size also grows with commanders.",
    },
    {
      id: "frontline",
      title: "Frontlines and estimated positions",
      desc: "A castle next to a castle of another, non-neutral faction is marked frontline, otherwise interior. POB AGENT computes this from adjacency, and it is not guaranteed to match the game's Protected status. Unclaimed castles without official coordinates (such as #79) are placed at the average position of their neighbours.",
    },
    {
      id: "refresh",
      title: "Refresh and the two replays",
      desc: "The server fetches the official data every 45 seconds, and the page downloads it again only when something changed. Recorded timelapse replays snapshots the server actually stored; the capture chronicle is a reconstruction ordered by each current castle's official capture time.",
    },
  ],
};

const JA: WarRulesContent = {
  logoAlt: "Conquerors of Wraeclast",
  tagline: "軍勢を率いてレイクラスト各地の敵を征服せよ。",
  sourcePill: "ゲームクライアントの文言より",
  officialTag: "公式",
  guideTag: "POB AGENTガイド",
  mechanicsTitle: "公式リーグルール",
  factionsTitle: "三つの派閥",
  tipsTitle: "このマップの見方",
  mechanics: [
    {
      id: "factions",
      icon: "factionCastles",
      title: "派閥の選択・影響力・裏切り",
      desc: "戦争を始めると三つの派閥から一つを選ぶ。派閥の影響力パネルには城ごとの城名・所有者・パワー・モッドが並び、支配している城の数とレアリティボーナスも表示される。派閥を裏切るは待機時間が過ぎると利用できる。",
      note: "派閥の影響力パネル · 支配している城の数 · レアリティボーナス · 派閥を裏切る",
    },
    {
      id: "missions",
      icon: "shield",
      title: "ミッションノードと城攻撃",
      desc: "城を攻撃する前に、その城に接続された全てのミッションノードを完了する必要がある。ミッションでは自軍のパワーと敵軍のパワーがぶつかる。派閥の影響力パネルでは城に「保護中」の表示も付く。",
      note: "城を攻撃するには、接続されている全てのミッションノードを完了する必要がある。",
    },
    {
      id: "siege-lock",
      icon: "bloodmoon",
      title: "攻城ロックとブラッドムーン",
      desc: "他のプレイヤーが攻撃中の城は攻撃できず、制圧に時間がかかり過ぎるとロックが解除される。サイラスの印は敵対派閥が支配し、近隣の城から包囲攻撃を受けている城にのみ使用でき、既にブラッドムーンが昇っている城や現在攻撃を受けている城には使用できない。",
      note: "サイラスの印: 城にブラッドムーンを適用し、時間経過とともに守備隊の戦力を削ぐ。",
    },
    {
      id: "bastion",
      icon: "siege",
      title: "砦・部隊の雇用・生産",
      desc: "街にいるヴァリックに話しかけて戦争を始める。砦に建築物を建てると部隊の生産がアンロックされ、部隊はゴールドやヒスイで雇いミッションで軍勢に編成する。城の情報には1時間あたりの部隊生産数が表示される。",
      note: "徴兵用前哨基地: この前哨基地に接続されたマップを完了すると、ここで部隊を雇用できる。雇用可能な部隊数は、完了時のマップの難易度によって決まる。",
    },
    {
      id: "forgemark",
      icon: "crest",
      title: "フォージマークとリフォージ",
      desc: "リフォージカレンシーをアイテムに使い、モッドにフォージマークを付与する。アイテムをリフォージベンチに置いてリフォージすると、フォージマークがフラクチャーされる。",
      note: "フォージマークモッドには適用できません · ブラッドマークは1個より多く持てません",
    },
  ],
  factions: [
    {
      faction: "Ezomyte",
      stronghold: "河の城塞",
      desc: "エゾマイトは伝統的な戦術と多種多様な古の魔術を強みとする。弓兵から術者まで、多くの遠距離戦闘員を擁している。",
    },
    {
      faction: "Maraketh",
      stronghold: "砂漠の城壁",
      desc: "マラケスは砂漠の平原を故郷とする規律正しき遊撃兵たちだ。彼らに討たれた者は、彼らのために戦うこととなる。雷の扱いと迅速な戦闘を得意とする。",
    },
    {
      faction: "Karui",
      stronghold: "島の要塞",
      desc: "カルイは海を渡る獰猛な戦士たちだ。近接戦闘では容赦なく、元素の力を巧みに利用し、祖先の導きによって勝利を掴む。",
    },
  ],
  tips: [
    {
      id: "strength",
      title: "防御力ゲージと弱い前線の探し方",
      desc: "城の周りの円弧が防御力(0〜100%)の分だけ12時の位置から時計回りに満ちる。ターゲットタブや照準ボタンで最も弱い前線の城を探し、炎ボタンで攻撃を受けている城へ移動できる。",
    },
    {
      id: "tiers",
      title: "要塞の大きさと王冠",
      desc: "司令官が400人以上の城は大要塞(特別な枠・盾の紋章・王冠)、80人以上は王冠付きの要塞、それ未満は通常の城として描く。ノードの大きさも司令官数に応じて大きくなる。",
    },
    {
      id: "frontline",
      title: "前線と推定座標",
      desc: "中立以外の他勢力の城と隣接していれば前線、そうでなければ後方と表示する。この区分はPOB AGENTが隣接関係から計算したもので、ゲームの「保護中」判定と一致する保証はない。公式座標のない未占領の城(例: #79)は、隣接する城の平均位置に推定して描く。",
    },
    {
      id: "refresh",
      title: "更新間隔と2種類の再生",
      desc: "サーバーは45秒ごとに公式データを取得し、画面は変更があったときだけ再取得する。記録タイムラプスはサーバーが実際に保存したスナップショットを再生し、占領クロニクルは現在の各城の公式占領日時の順に描き直した再構成である。",
    },
  ],
};

const RULES: Record<"ko" | "en" | "ja", WarRulesContent> = { ko: KO, en: EN, ja: JA };

/** 현재 언어의 규칙 탭 문구. 그 밖의 언어는 영어를 쓴다. */
export function warRules(lang: LocaleId): WarRulesContent {
  return lang === "ko" ? RULES.ko : lang === "ja" ? RULES.ja : RULES.en;
}
