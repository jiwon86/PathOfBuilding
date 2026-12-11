const SLOT_LABELS_KO: Record<string, string> = {
  "Weapon 1": "주무기 I",
  "Weapon 2": "보조무기 I",
  "Weapon 1 Swap": "주무기 II",
  "Weapon 2 Swap": "보조무기 II",
  "Weapon 1 Set 3": "주무기 III",
  "Weapon 2 Set 3": "보조무기 III",
  Helmet: "투구",
  "Body Armour": "갑옷",
  Amulet: "목걸이",
  "Ring 1": "반지 1",
  "Ring 2": "반지 2",
  "Ring 3": "반지 3",
  Gloves: "장갑",
  Belt: "허리띠",
  Boots: "장화",
};

export function equipmentSlotLabel(name: string, isKo: boolean) {
  if (!isKo) return name;
  return SLOT_LABELS_KO[name] ?? name.replace(/^Flask /, "플라스크 ").replace(/^Charm /, "호신부 ").replace(/^Jewel /, "주얼 소켓 ").replace("Abyssal Socket", "심연 소켓");
}
