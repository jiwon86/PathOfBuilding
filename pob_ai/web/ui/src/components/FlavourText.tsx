import { useGameI18n } from "../gameI18n";
import type { GameId } from "../types";

function plainLine(line: string): string {
  return line.replace(/<i>\{([^}]*)\}/g, "$1");
}

export function useFlavourText(game: GameId, useKo: boolean, original?: string[], officialKo?: string[]) {
  const { translateFlavourLine } = useGameI18n();
  const source = original?.map(plainLine) ?? [];
  if (!useKo || !source.length) return { lines: source, untranslated: [], hasMt: false };
  // 공식 번역은 영문과 줄 수가 다를 수 있어 문단 전체를 사용한다.
  if (officialKo?.some((line) => line.trim())) {
    return { lines: officialKo.map(plainLine), untranslated: [], hasMt: false };
  }
  const translated = source.map((line) => translateFlavourLine(game, line));
  return {
    lines: translated.map((line) => line.text),
    untranslated: translated.filter((line) => line.origin === "en" && /[a-z]/i.test(line.original)).map((line) => line.original),
    hasMt: translated.some((line) => line.origin === "mt"),
  };
}

export function FlavourText({ lines }: { lines: string[] }) {
  return <div className="poe-tt-flavour">{lines.join("\n")}</div>;
}
