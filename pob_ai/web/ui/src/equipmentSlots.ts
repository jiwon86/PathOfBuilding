import type { LocaleId } from "./locales/registry.ts";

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
  "Prospero's Coin 1": "프로스페로의 동전 1",
  "Prospero's Coin 2": "프로스페로의 동전 2",
};

// PoE 2 공식 일본어 장비 슬롯 명칭(rows.ts 패싯 용어와 일치)
const SLOT_LABELS_JA: Record<string, string> = {
  "Weapon 1": "メイン武器 I",
  "Weapon 2": "サブ武器 I",
  "Weapon 1 Swap": "メイン武器 II",
  "Weapon 2 Swap": "サブ武器 II",
  "Weapon 1 Set 3": "メイン武器 III",
  "Weapon 2 Set 3": "サブ武器 III",
  Helmet: "兜",
  "Body Armour": "鎧",
  Amulet: "アミュレット",
  "Ring 1": "指輪 1",
  "Ring 2": "指輪 2",
  "Ring 3": "指輪 3",
  Gloves: "手袋",
  Belt: "ベルト",
  Boots: "靴",
  "Prospero's Coin 1": "プロスペロのコイン 1",
  "Prospero's Coin 2": "プロスペロのコイン 2",
};

const ABYSSAL_SOCKET_RE = /^(.+?)\s+Abyssal Socket(?:\s+(\d+))?$/;

export function equipmentSlotLabel(name: string, langOrIsKo: boolean | LocaleId): string {
  const uiLang: LocaleId =
    typeof langOrIsKo === "boolean" ? (langOrIsKo ? "ko" : "en") : langOrIsKo;
  if (uiLang !== "ko" && uiLang !== "ja") return name;

  const abyssal = name.match(ABYSSAL_SOCKET_RE);
  if (abyssal) {
    const [, parentSlot, index] = abyssal;
    const parentLabel = equipmentSlotLabel(parentSlot, uiLang);
    const socketLabel = uiLang === "ko" ? "심연 소켓" : "アビスソケット";
    return index ? `${parentLabel} ${socketLabel} ${index}` : `${parentLabel} ${socketLabel}`;
  }

  if (uiLang === "ko") {
    return (
      SLOT_LABELS_KO[name] ??
      name
        .replace(/^Flask /, "플라스크 ")
        .replace(/^Charm /, "호신부 ")
        .replace(/^Prospero's Coin /, "프로스페로의 동전 ")
        .replace(/^Jewel /, "주얼 소켓 ")
        .replace("Abyssal Socket", "심연 소켓")
    );
  }
  return (
    SLOT_LABELS_JA[name] ??
    name
      .replace(/^Flask /, "フラスコ ")
      .replace(/^Charm /, "チャーム ")
      .replace(/^Prospero's Coin /, "プロスペロのコイン ")
      .replace(/^Jewel /, "ジュエルソケット ")
      .replace("Abyssal Socket", "アビスソケット")
  );
}
