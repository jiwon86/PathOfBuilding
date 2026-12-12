// 공략 디렉터리·작성기·열람기 공용 태그 및 5항목 레이팅 메타데이터

import type { GuideRatings } from "./types";

export interface GuideTagDef {
  key: string;
  ko: string;
  en: string;
}

export const GUIDE_TAGS: readonly GuideTagDef[] = [
  { key: "league-starter", ko: "리그 스타터", en: "League Starter" },
  { key: "endgame", ko: "엔드게임", en: "Endgame" },
  { key: "mapping", ko: "맵핑", en: "Mapping" },
  { key: "bossing", ko: "보스", en: "Bossing" },
  { key: "budget", ko: "가성비", en: "Budget" },
  { key: "all-rounder", ko: "올라운더", en: "All-Rounder" },
  { key: "ssf", ko: "SSF", en: "SSF" },
  { key: "hc", ko: "하드코어", en: "HC" },
  { key: "minion", ko: "소환수", en: "Minion" },
  { key: "leveling", ko: "레벨링", en: "Leveling" },
];

export const GUIDE_TAG_MAP: Record<string, GuideTagDef> = Object.fromEntries(
  GUIDE_TAGS.map((tag) => [tag.key, tag]),
);

export const GUIDE_RATING_FIELDS: ReadonlyArray<{
  key: keyof GuideRatings;
  ko: string;
  en: string;
}> = [
  { key: "mapping", ko: "맵핑", en: "Mapping" },
  { key: "bossing", ko: "보스", en: "Bossing" },
  { key: "defense", ko: "생존", en: "Defense" },
  { key: "budget", ko: "가성비", en: "Budget" },
  { key: "leveling", ko: "레벨링", en: "Leveling" },
];

export function formatGuideTag(key: string, isKo: boolean): string {
  const found = GUIDE_TAG_MAP[key];
  if (!found) return key;
  return isKo ? found.ko : found.en;
}
