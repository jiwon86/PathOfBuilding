import { useEffect, useRef } from "react";
import { translateCostStringKo, useGameI18n, type TranslatedText } from "../gameI18n";
import { useI18n } from "../i18n";
import type { LocaleId } from "../locales/registry.ts";
import type { GameId } from "../types";
import { facetLabel } from "./rows";
import { formatCleanTransitionText, stripPobVersion } from "./patchVersionLabels";
import { splitInlineNumericDiff } from "./patchTooltipDiff";
import type {
  ChangeDirection, DbDiffChange, DbHistoryEntry, DbHistoryMeta, DbSnapshotChangeSummary, DbSnapshotMeta,
} from "./types";

const names: Record<ChangeDirection, { ko: string; en: string; ja: string }> = {
  buff: { ko: "상향", en: "Buff", ja: "上方修正" },
  nerf: { ko: "하향", en: "Nerf", ja: "下方修正" },
  adjusted: { ko: "조정", en: "Adjusted", ja: "調整" },
  added: { ko: "신규", en: "Added", ja: "追加" },
  removed: { ko: "삭제", en: "Removed", ja: "削除" },
};

const FIELD_LABELS_KO: Record<string, string> = {
  implicits: "고정 속성",
  explicits: "명시 속성",
  enchantModifiers: "인챈트",
  stats: "패시브 효과",
  recipe: "성유 레시피",
  level1Stats: "1레벨 효과",
  maxLevelStats: "최대 레벨 효과",
  quality: "퀄리티 효과",
  qualityStats: "퀄리티 효과",
  altQuality: "젬링 리저네어 퀄리티 효과",
  altQualityStats: "젬링 리저네어 퀄리티 효과",
  description: "설명",
  defaultLevel: "기본 레벨",
  "requirements.level": "요구 레벨",
  "requirements.str": "요구 힘",
  "requirements.dex": "요구 민첩",
  "requirements.int": "요구 지능",
  levelReq: "요구 레벨",
  reqLevel: "요구 레벨",
  reqStr: "요구 힘",
  reqDex: "요구 민첩",
  reqInt: "요구 지능",
  storedUses: "저장 사용 횟수",
  "properties.armour": "방어도",
  "properties.evasion": "회피",
  "properties.energyShield": "에너지 보호막",
  "properties.ward": "수호",
  "properties.blockChance": "막기 확률",
  "properties.physicalMin": "최소 물리 피해",
  "properties.physicalMax": "최대 물리 피해",
  "properties.fireMin": "최소 화염 피해",
  "properties.fireMax": "최대 화염 피해",
  "properties.coldMin": "최소 냉기 피해",
  "properties.coldMax": "최대 냉기 피해",
  "properties.lightningMin": "최소 번개 피해",
  "properties.lightningMax": "최대 번개 피해",
  "properties.chaosMin": "최소 카오스 피해",
  "properties.chaosMax": "최대 카오스 피해",
  "properties.critChance": "치명타 확률",
  "properties.attackRate": "공격 속도",
  "properties.weaponRange": "무기 사거리",
  "properties.reloadTime": "재장전 시간",
  "properties.lifeTotal": "생명력 회복",
  "properties.manaTotal": "마나 회복",
  "properties.duration": "지속시간",
  "properties.chargesUsed": "충전 소모",
  "properties.chargesMax": "최대 충전",
  "properties.cost": "소모",
  "properties.reservation": "점유",
  "properties.cooldown": "재사용 대기시간",
  "properties.castTime": "시전 시간",
  "properties.attackDamagePct": "공격 피해",
  "properties.attackSpeedPct": "공격 속도 배율",
  "properties.damageEffectiveness": "추가 피해 효율",
  "properties.costMultiplier": "소모 배율",
  "properties.reservationMultiplier": "점유 배율",
  "properties.additionalReservation": "추가 정신력 점유",
};

const FIELD_LABELS_EN: Record<string, string> = {
  implicits: "Implicits",
  explicits: "Explicits",
  enchantModifiers: "Enchants",
  stats: "Stats",
  recipe: "Anoint Recipe",
  level1Stats: "Lv.1 Stats",
  maxLevelStats: "Max Lv Stats",
  quality: "Quality Stats",
  qualityStats: "Quality Stats",
  altQuality: "Gemling Quality Stats",
  altQualityStats: "Gemling Quality Stats",
  description: "Description",
  defaultLevel: "Default Level",
  "requirements.level": "Required Level",
  "requirements.str": "Required Str",
  "requirements.dex": "Required Dex",
  "requirements.int": "Required Int",
  levelReq: "Required Level",
  reqLevel: "Required Level",
  reqStr: "Required Strength",
  reqDex: "Required Dexterity",
  reqInt: "Required Intelligence",
  storedUses: "Stored Uses",
  "properties.armour": "Armour",
  "properties.evasion": "Evasion",
  "properties.energyShield": "Energy Shield",
  "properties.ward": "Ward",
  "properties.blockChance": "Block Chance",
  "properties.physicalMin": "Min Physical Damage",
  "properties.physicalMax": "Max Physical Damage",
  "properties.fireMin": "Min Fire Damage",
  "properties.fireMax": "Max Fire Damage",
  "properties.coldMin": "Min Cold Damage",
  "properties.coldMax": "Max Cold Damage",
  "properties.lightningMin": "Min Lightning Damage",
  "properties.lightningMax": "Max Lightning Damage",
  "properties.chaosMin": "Min Chaos Damage",
  "properties.chaosMax": "Max Chaos Damage",
  "properties.critChance": "Critical Chance",
  "properties.attackRate": "Attacks per Second",
  "properties.cost": "Cost",
  "properties.reservation": "Reservation",
  "properties.cooldown": "Cooldown",
  "properties.castTime": "Cast Time",
  "properties.attackDamagePct": "Attack Damage",
  "properties.damageEffectiveness": "Damage Effectiveness",
};

const LEVEL_PROP_KO: Record<string, string> = {
  attackDamagePct: "공격 피해 배율",
  attackSpeedPct: "공격 속도 배율",
  castTime: "시전 시간",
  attackTime: "공격 시간",
  cooldown: "재사용 대기시간",
  storedUses: "저장 사용 횟수",
  cost: "소모",
  costMultiplier: "소모 배율",
  reservation: "점유",
  reservationMultiplier: "점유 배율",
  additionalReservation: "추가 정신력 점유",
  critChance: "치명타 확률",
  damageEffectiveness: "추가 피해 효율",
  reqLevel: "요구 레벨",
  reqStr: "요구 힘",
  reqDex: "요구 민첩",
  reqInt: "요구 지능",
};

const LEVEL_PROP_EN: Record<string, string> = {
  attackDamagePct: "Attack Damage %",
  attackSpeedPct: "Attack Speed %",
  castTime: "Cast Time",
  attackTime: "Attack Time",
  cooldown: "Cooldown",
  storedUses: "Stored Uses",
  cost: "Cost",
  costMultiplier: "Cost Multiplier %",
  reservation: "Reservation",
  reservationMultiplier: "Reservation Multiplier %",
  additionalReservation: "Additional Reservation",
  critChance: "Critical Chance %",
  damageEffectiveness: "Damage Effectiveness %",
  reqLevel: "Required Level",
  reqStr: "Required Str",
  reqDex: "Required Dex",
  reqInt: "Required Int",
};

const NATIVE_STAT_KO: Record<string, string> = {
  support_controlled_destruction_spell_damage_final: "적중 주문 피해 증폭",
  "support_controlled_destruction_spell_damage_+%_final": "적중 주문 피해 증폭",
  "armour_break_for_%_of_poison_damage_over_poison_duration": "중독 피해 대비 방어구 파괴",
  "support_rage_attack_speed_+%_while_not_at_maximum_rage": "최대 격노 미만 공격 속도",
  "arc_damage_+%_final_from_infusion_consumption": "번개 주입 소비 피해 증폭",
  "skill_enemies_affected_by_non_ailment_damage_over_time_life_regeneration_rate_+%":
    "비-상태 이상 지속 피해를 받는 적의 생명력 재생 속도",
  twister_hit_interval_ms: "적중 간격",
  "movement_speed_+%_final_while_performing_action": "동작 중 이동 속도",
};

const STAT_SET_LABELS_KO: Record<string, string> = {
  base: "기본",
  primary: "주 효과",
  explosion: "폭발",
  aftershock: "여진",
  mainhand: "주 무기",
  offhand: "보조 무기",
  "main hand": "주 무기",
  "off hand": "보조 무기",
};

const PERCENT_FIELDS = new Set([
  "attackDamagePct", "attackSpeedPct", "blockChance", "costMultiplier", "critChance",
  "damageEffectiveness", "reservationMultiplier",
]);
const SECOND_FIELDS = new Set(["attackTime", "castTime", "cooldown", "duration", "reloadTime"]);
const NO_PCT_FIELDS = new Set([
  "defaultLevel", "levelReq", "reqLevel", "reqStr", "reqDex", "reqInt", "storedUses",
  "requirements.level", "requirements.str", "requirements.dex", "requirements.int",
]);
const SLOT_PATH = /^slots\.([^.]+)(\.levelReq)?$/;
const NATIVE_STATS_PATH = /^native\.[^.]+\.stat\.(.+)$/;
const LEVEL_STATS_PATH = /^levels\.(\d+)\.stat\.(.+)$/;
const LEVEL_PROP_PATH = /^levels\.(\d+)\.([^.]+)$/;
const LEVEL_LINES_PATH = /^levels\.(\d+)\.(?:primary|stats(?:\.(.+))?)$/;

type DiffUnit = "percent" | "seconds" | "milliseconds" | "spirit" | "uses";

function displayText(text?: string): string | undefined {
  return typeof text === "string" && text.trim() ? text : undefined;
}

const ALT_QUALITY_STATS_PATH = /^altQuality\.(.+)$/;

function gemHistoryText(field: string): boolean {
  return LEVEL_LINES_PATH.test(field) ||
    ALT_QUALITY_STATS_PATH.test(field) ||
    ["description", "quality", "qualityStats", "altQuality", "altQualityStats", "level1Stats", "maxLevelStats"].includes(field);
}

function legacyGemStatAlias(raw: string): string {
  // PoB 스냅샷마다 표기가 다른 같은 효과는 공식 사전의 표현으로도 조회한다.
  const clean = raw.trim().replace(/[‘’]/g, "'").replace(/−/g, "-");
  if (/^Projectile count cannot be modified\.?$/i.test(clean)) {
    return "Number of Projectiles cannot be modified";
  }
  if (/^Knock Enemies Back on Hit\.?$/i.test(clean)) {
    return "Knocks Back Enemies on Hit";
  }
  if (/^Embers deal [+-]?\d+(?:\.\d+)?% (?:more|less) Damage for each previous Ember fired in sequence\.?$/i.test(clean)) {
    return clean.replace(/^Embers deal /i, "");
  }
  if (/^Maximum \d+ (?:Spikes|areas of Cursed Ground)\.?$/i.test(clean)) {
    return clean.replace(/^Maximum /i, "Limit ");
  }
  if (/^Chains \+\d+ additional times\.?$/i.test(clean)) {
    return clean.replace(" additional", "");
  }
  return clean
    .replace(/\bModifers\b/gi, "Modifiers")
    .replace(/^Activates when when /i, "Activates when ");
}

const ELEMENT_KO: Record<string, string> = {
  fire: "화염",
  cold: "냉기",
  lightning: "번개",
  physical: "물리",
  chaos: "카오스",
};

function formatStatId(statId: string, isKo: boolean): string {
  const spellMatch = statId.match(/^spell_(minimum|maximum)_base_(fire|cold|lightning|physical|chaos)_damage$/);
  if (spellMatch) {
    const [, bound, elem] = spellMatch;
    if (isKo) return `${ELEMENT_KO[elem] ?? elem} 기본 적중 피해 ${bound === "minimum" ? "최소" : "최대"}`;
    return `${bound === "minimum" ? "Min" : "Max"} Base ${elem[0].toUpperCase() + elem.slice(1)} Damage`;
  }
  if (isKo) return NATIVE_STAT_KO[statId] ?? "기본 효과 수치";
  return statId.replaceAll("_+%", " (%)").replaceAll("_%", " (%)").replaceAll("_", " ");
}

export function formatFieldLabel(
  field: string,
  isKo: boolean,
  translateSet?: (label: string) => string | undefined,
): string {
  const levelPrefix = (level: string) => isKo ? level + "레벨" : "Lv." + level;
  const table = isKo ? FIELD_LABELS_KO : FIELD_LABELS_EN;
  if (table[field]) return table[field];
  const slot = SLOT_PATH.exec(field);
  if (slot) {
    const label = facetLabel("slot", slot[1], "poe2", isKo);
    const fieldLabel = slot[2] ? table.levelReq : (isKo ? "장착 효과" : "Socket Effect");
    return `[${label}] ${fieldLabel}`;
  }
  if (field.startsWith("runeBySlot.")) {
    const slot = field.slice("runeBySlot.".length);
    return isKo ? `장착 부위 (${slot})` : `Slot (${slot})`;
  }
  const lvlLines = LEVEL_LINES_PATH.exec(field);
  if (lvlLines) {
    const [, level, rawLabel] = lvlLines;
    const label = rawLabel && (isKo ? translateSet?.(rawLabel) : rawLabel);
    const effects = isKo ? "효과" : "Effects";
    return levelPrefix(level) + " " + effects + (label ? " (" + label + ")" : "");
  }
  const lvlStat = LEVEL_STATS_PATH.exec(field);
  if (lvlStat) {
    return levelPrefix(lvlStat[1]) + " " + formatStatId(lvlStat[2], isKo);
  }
  const lvlProp = LEVEL_PROP_PATH.exec(field);
  if (lvlProp) {
    const label = (isKo ? LEVEL_PROP_KO : LEVEL_PROP_EN)[lvlProp[2]] ??
      (isKo ? "변경 수치" : lvlProp[2]);
    return levelPrefix(lvlProp[1]) + " " + label;
  }
  const nativeStat = NATIVE_STATS_PATH.exec(field);
  if (nativeStat) {
    return formatStatId(nativeStat[1], isKo);
  }
  const altQual = ALT_QUALITY_STATS_PATH.exec(field);
  if (altQual) {
    return isKo
      ? "젬링 리저네어 퀄리티 효과"
      : `Gemling Quality · ${formatStatId(altQual[1], false)}`;
  }
  return field.replace(/^properties\./, "").replace(/^requirements\./, "req.");
}

function getDiffUnit(field: string): DiffUnit | undefined {
  const statId = NATIVE_STATS_PATH.exec(field)?.[1] ?? LEVEL_STATS_PATH.exec(field)?.[2];
  if (statId) {
    if (statId.endsWith("_ms")) return "milliseconds";
    if (NATIVE_STAT_KO[statId]) return "percent";
    return undefined;
  }
  const property = LEVEL_PROP_PATH.exec(field)?.[2] ??
    (field.startsWith("properties.") ? field.slice("properties.".length) : undefined);
  if (property) {
    if (PERCENT_FIELDS.has(property)) return "percent";
    if (SECOND_FIELDS.has(property)) return "seconds";
    if (property === "additionalReservation") return "spirit";
    if (property === "storedUses") return "uses";
  }
  return undefined;
}

function appendUnit(value: string, unit: DiffUnit | undefined, isKo: boolean, isDelta = false): string {
  switch (unit) {
    case "percent": return value + (isDelta ? "%p" : "%");
    case "seconds": return value + (isKo ? "초" : " s");
    case "milliseconds": return value + " ms";
    case "spirit": return value + (isKo ? " 정신력" : " Spirit");
    case "uses": return value + (isKo ? "회" : " uses");
    default: return value;
  }
}

type DiffDisplay = { text: string; missing?: string[]; temporary?: boolean };
type TranslateHistory = (text: string) => TranslatedText;

const hasKorean = (text: string) => /[가-힣]/.test(text);
const isEnglishText = (text: string) => /[A-Za-z]{2}/.test(text) && !hasKorean(text);

export function splitHistoryText(text: string): string[] {
  return text.replace(/([.!?])[^\S\r\n]+/g, "$1\n")
    .split(/\r?\n/)
    .map((part) => part.trim())
    .filter(Boolean);
}

function historySentenceDelta(before: string, after: string) {
  const oldParts = splitHistoryText(before);
  const newParts = splitHistoryText(after);
  if (oldParts.length === newParts.length) return undefined;
  const added = oldParts.length < newParts.length;
  const shorter = added ? oldParts : newParts;
  const longer = added ? newParts : oldParts;
  if (!shorter.length) return undefined;
  let start = 0;
  while (start < shorter.length && shorter[start] === longer[start]) start += 1;
  const end = start + longer.length - shorter.length;
  if (longer.slice(end).some((part, i) => part !== shorter[start + i])) return undefined;
  return { added, start, end, parts: longer, whole: added ? after : before };
}

function localizeHistoryText(
  text: string,
  translate: TranslateHistory,
  allowLegacyAliases: boolean,
): DiffDisplay {
  const whole = translate(text);
  if (whole.origin === "official" || (whole.origin === "mt" && hasKorean(whole.text))) {
    return { text: whole.text, temporary: whole.origin === "mt" };
  }
  const missing: string[] = [];
  let temporary = false;
  const lines = splitHistoryText(whole.original).map((part) => {
    const line = part === whole.original ? whole : translate(part);
    if (line.origin === "official") return line.text;
    const alias = allowLegacyAliases ? legacyGemStatAlias(part) : part;
    if (alias !== part) {
      const match = translate(alias);
      if (match.origin === "official") return match.text;
    }
    if (line.origin === "mt" && hasKorean(line.text)) {
      temporary = true;
      return line.text;
    }
    if (isEnglishText(line.original)) missing.push(line.original);
    return line.original;
  });
  return { text: lines.join(" "), missing, temporary };
}

export function changeName(direction: ChangeDirection, langOrIsKo: boolean | LocaleId) {
  const uiLang: LocaleId =
    typeof langOrIsKo === "boolean" ? (langOrIsKo ? "ko" : "en") : langOrIsKo;
  const locale = uiLang === "ko" || uiLang === "ja" ? uiLang : "en";
  return names[direction]?.[locale] ?? (direction || "—");
}

export function ChangeBadge({ direction }: { direction: ChangeDirection }) {
  const { lang } = useI18n();
  return <span className={"db-badge change-" + direction}>{changeName(direction, lang)}</span>;
}

export function formatChangeCount(count: number | null | undefined) {
  return typeof count === "number" && Number.isFinite(count) ? count.toLocaleString() : "—";
}

export function SnapshotCounts({
  snapshot,
  summary,
}: {
  snapshot: DbSnapshotMeta;
  summary: DbSnapshotChangeSummary | null;
}) {
  const { t, isKo } = useI18n();
  // 변경 수량을 알 수 없을 때 전체 등록 수량으로 대체하지 않는다.
  const counts = summary ? summary.byCategory : snapshot.counts;
  return (
    <span className="db-snapshots-counts">
      {summary && <>{t("변경", "Changed")} {formatChangeCount(summary.total)}{isKo ? "건" : ""} · </>}
      {t("장비", "Items")} {formatChangeCount(counts?.items)} · {t("젬", "Gems")} {formatChangeCount(counts?.gems)} ·{" "}
      {t("패시브", "Passives")} {formatChangeCount(counts?.passives)} · {t("룬·주얼", "Socketables")}{" "}
      {formatChangeCount(counts?.socketables)}
    </span>
  );
}

export function DiffFields({ changes, game }: { changes: DbDiffChange[]; game?: GameId }) {
  const { isKo, t } = useI18n();
  const { packs, requestTempTranslate, translateGem, translateStatLine } = useGameI18n();
  const pack = game ? packs[game] : undefined;
  const list = useRef<HTMLUListElement>(null);
  const attempted = useRef(new Set<string>());
  const missingTexts = new Set<string>();
  const signed = new Intl.NumberFormat(isKo ? "ko" : "en", {
    signDisplay: "exceptZero",
    maximumFractionDigits: 2,
  });

  const translateSet = (raw: string) => {
    const suffix = /#\d+$/.exec(raw);
    const label = suffix ? raw.slice(0, suffix.index) : raw;
    if (label.toLowerCase() === "stats") return undefined;
    let localized = STAT_SET_LABELS_KO[label.toLowerCase()];
    if (!localized && game) {
      const gem = translateGem(game, label);
      const text = gem.origin === "en" ? translateStatLine(game, label) : gem;
      if (text.origin !== "en") localized = text.text;
    }
    return localized ? localized + (suffix ? " " + suffix[0] : "") : undefined;
  };

  const translate: TranslateHistory | undefined = isKo && game
    ? (text) => translateStatLine(game, text)
    : undefined;
  const formatValue = (
    val: string | number | null | undefined,
    field: string,
    unit: DiffUnit | undefined,
    localized?: string,
  ): DiffDisplay => {
    const text = displayText(localized);
    if (text) return { text };
    if (val == null) return { text: "" };
    if (typeof val === "number") return { text: appendUnit(String(val), unit, isKo) };
    if (isKo && /\.(?:cost|reservation)$/.test(field)) return { text: translateCostStringKo(val) };
    return translate && val.trim()
      ? localizeHistoryText(val, translate, gemHistoryText(field))
      : { text: val };
  };

  const rows = changes.map((c, i) => {
    const localized = isKo ? c.ko : undefined;
    const unit = getDiffUnit(c.field);
    const showRawDelta = localized?.hideRawDelta !== true;
    const prop = c.field.split(".").at(-1) ?? c.field;
    const absolute = displayText(localized?.delta) ??
      (showRawDelta && c.numericDelta != null
        ? appendUnit(signed.format(c.numericDelta), unit, isKo, true)
        : undefined);
    const relative = showRawDelta && c.numericPct != null && !NO_PCT_FIELDS.has(c.field) && !NO_PCT_FIELDS.has(prop)
      ? signed.format(c.numericPct) + "%"
      : undefined;
    const delta = [absolute, relative].filter(Boolean).join(" · ");
    const { before: oldValue, after: newValue } = c;
    const isTextPair = c.kind === "modified" && typeof oldValue === "string" && typeof newValue === "string";
    const textField = gemHistoryText(c.field) ||
      ["stats", "implicits", "explicits", "enchantModifiers"].includes(c.field) ||
      (SLOT_PATH.test(c.field) && prop !== "levelReq");
    const sentenceDelta = isTextPair && textField && !localized?.before && !localized?.after
      ? historySentenceDelta(oldValue, newValue)
      : undefined;
    let before = formatValue(oldValue, c.field, unit, localized?.before);
    let after = formatValue(newValue, c.field, unit, localized?.after);
    if (sentenceDelta) {
      const { added, start, end, parts, whole } = sentenceDelta;
      const changedText = parts.slice(start, end).join(" ");
      let changed = formatValue(changedText, c.field, unit);
      // 전체 설명의 공식 번역과 문장 경계가 일치하면 바뀐 부분만 표시한다.
      if (translate && changed.missing?.length) {
        const full = translate(whole);
        const translatedParts = splitHistoryText(full.text);
        if (full.origin === "official" && translatedParts.length === parts.length) {
          changed = { text: translatedParts.slice(start, end).join(" ") };
        }
      }
      before = added ? { text: "" } : changed;
      after = added ? changed : { text: "" };
    }
    if (textField) {
      for (const text of [...(before.missing ?? []), ...(after.missing ?? [])]) missingTexts.add(text);
    }
    const differentLanguages = () =>
      (isEnglishText(before.text) && hasKorean(after.text)) ||
      (hasKorean(before.text) && isEnglishText(after.text));
    const originalPair = isKo && isTextPair && !sentenceDelta &&
      !hasKorean(oldValue + newValue) &&
      Boolean(before.missing?.length || after.missing?.length || differentLanguages());
    if (originalPair) {
      before = { text: translate?.(oldValue).original ?? oldValue };
      after = { text: translate?.(newValue).original ?? newValue };
    }
    const separated = isKo && isTextPair && !sentenceDelta && differentLanguages();
    const english = isKo && (isEnglishText(before.text) || isEnglishText(after.text));
    const shownBefore = c.kind !== "added" && Boolean(before.text);
    const shownAfter = c.kind !== "removed" && Boolean(after.text);
    // 문장 틀이 같고 수치만 바뀐 변경은 문장 전체 빗금 대신 바뀐 수치만 인라인 빗금(~~구~~→신)으로 표기한다.
    const inlineSegments =
      c.kind === "modified" && !sentenceDelta && !separated && shownBefore && shownAfter
        ? splitInlineNumericDiff(before.text, after.text)
        : null;
    const useInlineNumeric = Boolean(inlineSegments && inlineSegments.some((seg) => seg.type === "text"));
    return (
      <li key={i} className={"db-change-item dir-" + c.direction}>
        <span className="db-change-field">
          {displayText(localized?.field) ?? formatFieldLabel(c.field, isKo, translateSet)}
        </span>
        <span className="db-values">
          {sentenceDelta && <small>{sentenceDelta.added ? t("추가됨", "Added") : t("삭제됨", "Removed")}</small>}
          {useInlineNumeric && inlineSegments ? (
            <span
              className="db-inline-num-line"
              lang={isKo && isEnglishText(after.text) ? "en" : undefined}
            >
              {inlineSegments.map((seg, si) =>
                seg.type === "text" ? (
                  <span key={si}>{seg.text}</span>
                ) : (
                  <span key={si} className="db-inline-num-diff">
                    <del>{seg.before}</del>
                    <i className="db-change-arrow" aria-label={t("에서", "to")}>
                      →
                    </i>
                    <ins>{seg.after}</ins>
                  </span>
                ),
              )}
            </span>
          ) : (
            <>
              {shownBefore && (
                <del lang={isKo && isEnglishText(before.text) ? "en" : undefined}>
                  {separated && <small>{t("이전", "Before")} </small>}{before.text}
                </del>
              )}
              {c.kind === "modified" && !sentenceDelta && !separated && shownBefore && shownAfter && (
                <i className="db-change-arrow" aria-label={t("에서", "to")}>
                  →
                </i>
              )}
              {shownAfter && (
                <ins lang={isKo && isEnglishText(after.text) ? "en" : undefined}>
                  {separated && <small>{t("이후", "After")} </small>}{after.text}
                </ins>
              )}
            </>
          )}
          {english && <small>{originalPair ? "영문 원문 비교" : "영문 원문"}</small>}
          {(before.temporary || after.temporary) && <small>임시 번역</small>}
          {delta && <small className={"db-change-delta change-" + c.direction}>{delta}</small>}
        </span>
      </li>
    );
  });

  const missingKey = JSON.stringify([...missingTexts].sort());
  useEffect(() => {
    if (!game || !pack || !list.current || missingKey === "[]") return;
    const encoder = new TextEncoder();
    const texts = (JSON.parse(missingKey) as string[]).filter((text) =>
      !attempted.current.has(`${game}:${text}`) && encoder.encode(text).byteLength <= 600,
    ).slice(0, 16);
    if (!texts.length) return;
    // 접힌 이력이나 화면 밖 카드는 번역 요청을 만들지 않는다.
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry?.isIntersecting) return;
      observer.disconnect();
      for (const text of texts) attempted.current.add(`${game}:${text}`);
      void requestTempTranslate(game, texts);
    });
    observer.observe(list.current);
    return () => observer.disconnect();
  }, [game, missingKey, pack, requestTempTranslate]);

  return <ul className="db-change-fields" ref={list}>{rows}</ul>;
}

// 트리 버전 문자열("1_0", "3_30" 등)에서 게임 패치 번호("1.0", "3.30")를 추출한다.
export function formatGameVersion(treeVersion?: string | null): string | null {
  if (!treeVersion) return null;
  const match = treeVersion.match(/^(\d+_\d+(?:_\d+)?)/);
  return match ? match[1].replaceAll("_", ".") : null;
}

// PoB의 "Current" 변형·이력 라벨에 현재 게임 버전을 함께 표기한다.
export function formatVariantLabel(
  label: string,
  treeVersion: string | null | undefined,
  langOrIsKo: boolean | LocaleId,
): string {
  const uiLang: LocaleId =
    typeof langOrIsKo === "boolean" ? (langOrIsKo ? "ko" : "en") : langOrIsKo;
  const trimmed = label.trim();
  const ver = formatGameVersion(treeVersion);
  const head = uiLang === "ko" ? "현재" : uiLang === "ja" ? "現在" : "Current";
  if (/^current$/i.test(trimmed)) {
    return ver ? `${head} (${ver})` : head;
  }
  if (/\bcurrent\b/i.test(trimmed)) {
    const tag = ver ? `${head} ${ver}` : head;
    return trimmed.replace(/\bCurrent\b/gi, tag);
  }
  return label;
}

export function EntryHistory({
  entries,
  meta,
  game,
  treeVersion,
}: {
  entries?: DbHistoryEntry[];
  meta?: DbHistoryMeta;
  game?: GameId;
  treeVersion?: string | null;
}) {
  const { tKey, isKo, lang } = useI18n();
  const cleanLatestLabel = stripPobVersion(meta?.latestLabel) || meta?.latestLabel || "";
  return (
    <section className="db-entry-history">
      <header>
        <h3>{tKey("db.history.title", "Version history")}</h3>
        {entries?.length ? <span className="db-history-count">{entries.length}</span> : null}
      </header>
      {!entries?.length ? (
        <p className="db-history-empty-note">
          {meta?.snapshotCount
            ? tKey(
                "db.history.baselineRecorded",
                "Baseline recorded ({label}) — nerfs & buffs will be tracked automatically from the next patch.",
                { label: cleanLatestLabel },
              )
            : tKey("db.history.empty", "No changes have been recorded for this entry yet.")}
        </p>
      ) : (
        entries.map((e, i) => {
          const fromDisp = formatVariantLabel(stripPobVersion(e.fromLabel || e.fromVersion) || e.fromVersion, treeVersion, lang);
          const toDisp = formatVariantLabel(stripPobVersion(e.toLabel || e.toVersion) || e.toVersion, treeVersion, lang);
          const heading = formatCleanTransitionText(fromDisp, toDisp, lang, e.capturedAt);
          return (
            <details
              className="db-entry-diff"
              key={e.source + "/" + e.fromVersion + "/" + e.toVersion + "/" + i}
              open={i === 0}
            >
              <summary>
                <ChangeBadge direction={e.direction} />
                <strong>{heading}</strong>
                <small className="db-history-source">
                  {e.source === "pob_variant"
                    ? tKey("db.history.sourceLegacy", "Legacy history")
                    : e.source === "client_ggpk"
                      ? tKey("db.history.sourceClient", "1.0 client GGPK")
                      : tKey("db.history.sourceSnapshot", "Patch snapshot")}
                </small>
              </summary>
              <DiffFields changes={e.changes} game={game} />
            </details>
          );
        })
      )}
    </section>
  );
}
