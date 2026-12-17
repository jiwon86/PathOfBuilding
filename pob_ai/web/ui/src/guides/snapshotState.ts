// GuideStageSnapshot을 기존 PoB SkillsTab·ItemsTab·CalcsDiagnoseTab(readOnly)용 BuildState로 변환

import type { BuildState, SlotEntry } from "../types";
import type { GuideStageSnapshot } from "./types";

const POE2_EQUIPMENT_SLOTS = [
  "Weapon 1",
  "Weapon 2",
  "Weapon 1 Swap",
  "Weapon 2 Swap",
  "Helmet",
  "Body Armour",
  "Gloves",
  "Boots",
  "Amulet",
  "Ring 1",
  "Ring 2",
  "Belt",
];

const POE1_EQUIPMENT_SLOTS = [
  "Weapon 1",
  "Weapon 2",
  "Weapon 1 Swap",
  "Weapon 2 Swap",
  "Helmet",
  "Body Armour",
  "Gloves",
  "Boots",
  "Amulet",
  "Ring 1",
  "Ring 2",
  "Belt",
];

const POE2_FLASK_SLOTS = ["Flask 1", "Flask 2"];
const POE1_FLASK_SLOTS = ["Flask 1", "Flask 2", "Flask 3", "Flask 4", "Flask 5"];
const POE2_CHARM_SLOTS = ["Charm 1", "Charm 2", "Charm 3"];
const POE2_COIN_SLOTS = ["Prospero's Coin 1", "Prospero's Coin 2"];

function ensureStandardSlots(snapshot: GuideStageSnapshot): SlotEntry[] {
  const byName = new Map<string, SlotEntry>();
  for (const s of snapshot.slots ?? []) {
    byName.set(s.name, s);
  }
  const result: SlotEntry[] = [...(snapshot.slots ?? [])];
  const eqSlots = snapshot.game === "poe2" ? POE2_EQUIPMENT_SLOTS : POE1_EQUIPMENT_SLOTS;
  for (const name of eqSlots) {
    if (!byName.has(name)) {
      result.push({ name, kind: "equipment", active: true });
    }
  }
  const flaskSlots = snapshot.game === "poe2" ? POE2_FLASK_SLOTS : POE1_FLASK_SLOTS;
  for (const name of flaskSlots) {
    if (!byName.has(name)) {
      result.push({ name, kind: "flask", active: true });
    }
  }
  if (snapshot.game === "poe2") {
    for (const name of POE2_CHARM_SLOTS) {
      if (!byName.has(name)) {
        result.push({ name, kind: "charm", active: true });
      }
    }
  }
  return result;
}

export function snapshotToBuildState(
  guideId: string,
  title: string,
  snapshot: GuideStageSnapshot,
): BuildState {
  const numericStats: Record<string, number | string> = {};
  for (const [k, v] of Object.entries(snapshot.stats ?? {})) {
    if (typeof v === "number" || typeof v === "string") {
      numericStats[k] = v;
    }
  }
  const isPoe2 = snapshot.game === "poe2";
  const eqSlots = isPoe2 ? POE2_EQUIPMENT_SLOTS : POE1_EQUIPMENT_SLOTS;
  const flaskSlots = isPoe2 ? POE2_FLASK_SLOTS : POE1_FLASK_SLOTS;
  const charmSlots = isPoe2 ? POE2_CHARM_SLOTS : [];
  const coinSlots = isPoe2 ? POE2_COIN_SLOTS : [];

  return {
    sessionId: `guide:${guideId}:${snapshot.snapshotId}`,
    game: snapshot.game,
    profile: {
      equipmentSlots: eqSlots,
      flaskSlots,
      charmSlots,
      coinSlots,
      hasClusters: !isPoe2,
      hasSpirit: isPoe2,
      hasRunes: isPoe2,
      hasBloodline: Boolean(snapshot.bloodline),
      equipmentLinksSkills: !isPoe2,
      maxSupports: 5,
    },
    summary: {
      name: title,
      className: snapshot.className,
      ascendClassName: snapshot.ascendancy,
      secondaryAscendClassName: snapshot.bloodline,
      level: snapshot.level,
      treeVersion: snapshot.treeVersion,
      points: snapshot.tree.points ?? {},
      activeWeaponSet: snapshot.tree.activeWeaponSet ?? 1,
      calculationWeaponSet: snapshot.tree.activeWeaponSet ?? 1,
      weaponSetCount: snapshot.tree.weaponSetCount ?? 2,
    },
    mainSkill: {
      name: snapshot.mainSkill,
    },
    stats: numericStats,
    warnings: {
      blocking: [],
      advice: snapshot.warnings ?? [],
    },
    validation: {
      canBePlayedAsCalculated: (snapshot.warnings?.length ?? 0) === 0,
      findings: (snapshot.warnings ?? []).map((msg) => ({
        weight: "caution",
        rule: "snapshot_warning",
        message: msg,
      })),
      assumptions: [],
      unmodelled:
        snapshot.unsupportedLines && snapshot.unsupportedLines.length > 0
          ? { snapshot: snapshot.unsupportedLines }
          : {},
      emptySlots: [],
      charms: [],
    },
    skills: snapshot.skills,
    slots: ensureStandardSlots(snapshot),
    characterRunes: snapshot.characterRunes,
    tree: {
      ...snapshot.tree,
      points: snapshot.tree.points ?? {},
    },
    config: {
      changed: {},
      customMods: "",
    },
  };
}
