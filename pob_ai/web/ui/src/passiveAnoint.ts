import type { GameId } from "./types";

interface MaterialName {
  en: string;
  ko: string;
  fullEn: string;
  fullKo: string;
}

function oil(en: string, ko: string, fullKo = `${ko} 성유`): MaterialName {
  return { en, ko, fullEn: `${en} Oil`, fullKo };
}

const oils = new Map([
  oil("Clear", "투명", "투명한 성유"), oil("Sepia", "황갈색"), oil("Amber", "호박색"),
  oil("Verdant", "신록색"), oil("Teal", "청록색"), oil("Azure", "하늘색"),
  oil("Indigo", "남색"), oil("Violet", "보라색"), oil("Crimson", "진홍색"),
  oil("Black", "검은색"), oil("Opalescent", "유백색"), oil("Silver", "은빛"),
  oil("Golden", "황금"), oil("Prismatic", "분광"),
].map((material) => [`${material.en}Oil`, material]));

const liquidNames = {
  diluted: ["Diluted Liquid", "희석된 액체"],
  ordinary: ["Liquid", "액체"],
  concentrated: ["Concentrated Liquid", "농축된 액체"],
  potent: ["Potent Liquid", "강력한 액체"],
} as const;

function emotion(en: string, ko: string, grade: keyof typeof liquidNames): MaterialName {
  const [enType, koType] = liquidNames[grade];
  return { en, ko, fullEn: `${enType} ${en}`, fullKo: `${koType} ${ko}` };
}

const emotions = new Map([
  emotion("Ire", "진노", "diluted"), emotion("Guilt", "죄책감", "diluted"),
  emotion("Greed", "탐욕", "diluted"), emotion("Paranoia", "집착", "ordinary"),
  emotion("Envy", "선망", "ordinary"), emotion("Disgust", "혐오", "ordinary"),
  emotion("Despair", "절망", "ordinary"), emotion("Fear", "두려움", "concentrated"),
  emotion("Suffering", "고통", "concentrated"), emotion("Isolation", "고립", "concentrated"),
  emotion("Contempt", "경멸", "potent"), emotion("Ferocity", "흉포", "potent"),
  emotion("Melancholy", "우울", "potent"),
].map((material) => [material.en, material]));

export function passiveAnointMaterial(game: GameId, key: string): MaterialName {
  // 새 버전에서 추가된 재료도 순서와 원래 식별자를 잃지 않는다.
  return (game === "poe2" ? emotions : oils).get(key) ??
    { en: key, ko: key, fullEn: key, fullKo: key };
}
