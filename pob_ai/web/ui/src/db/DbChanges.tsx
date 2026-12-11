import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import type { GameId } from "../types";
import type { ChangeDirection, DbDiffChange, DbHistoryEntry, DbHistoryMeta } from "./types";

const names = {
  buff: ["상향", "Buff"],
  nerf: ["하향", "Nerf"],
  adjusted: ["조정", "Adjusted"],
  added: ["신규", "Added"],
  removed: ["삭제", "Removed"],
} as const;

const FIELD_LABELS_KO: Record<string, string> = {
  implicits: "고정 속성",
  explicits: "명시 속성",
  enchantModifiers: "인챈트",
  stats: "패시브 효과",
  recipe: "성유 레시피",
  level1Stats: "1레벨 효과",
  maxLevelStats: "최대 레벨 효과",
  qualityStats: "퀄리티 효과",
  "requirements.level": "요구 레벨",
  "requirements.str": "요구 힘",
  "requirements.dex": "요구 민첩",
  "requirements.int": "요구 지능",
  reqLevel: "요구 레벨",
  "properties.armour": "방어도",
  "properties.evasion": "회피",
  "properties.energyShield": "에너지 보호막",
  "properties.ward": "수호",
  "properties.blockChance": "막기 확률",
  "properties.physicalMin": "최소 물리 피해",
  "properties.physicalMax": "최대 물리 피해",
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
  qualityStats: "Quality Stats",
  "requirements.level": "Required Level",
  "requirements.str": "Required Str",
  "requirements.dex": "Required Dex",
  "requirements.int": "Required Int",
  reqLevel: "Required Level",
  "properties.armour": "Armour",
  "properties.evasion": "Evasion",
  "properties.energyShield": "Energy Shield",
  "properties.ward": "Ward",
  "properties.blockChance": "Block Chance",
  "properties.physicalMin": "Min Physical Damage",
  "properties.physicalMax": "Max Physical Damage",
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
  cost: "마나 소모",
  costMultiplier: "소모 배율",
  reservation: "정신력 점유",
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
  cost: "Mana Cost",
  costMultiplier: "Cost Multiplier %",
  reservation: "Spirit Reservation",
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
  support_controlled_destruction_spell_damage_final: "적중 주문 피해 증폭 (%)",
  "support_controlled_destruction_spell_damage_+%_final": "적중 주문 피해 증폭 (%)",
  "armour_break_for_%_of_poison_damage_over_poison_duration": "중독 피해 대비 방어구 파괴 (%)",
  "support_rage_attack_speed_+%_while_not_at_maximum_rage": "격노 최대치 미만 공격 속도 (%)",
  "arc_damage_+%_final_from_infusion_consumption": "번개 주입 소비 피해 증폭 (%)",
  twister_hit_interval_ms: "적중 간격 (ms)",
  "movement_speed_+%_final_while_performing_action": "시전 중 이동 속도 (%)",
};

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
  if (isKo && NATIVE_STAT_KO[statId]) return NATIVE_STAT_KO[statId];
  return statId.replaceAll("_+%", " (%)").replaceAll("_%", " (%)").replaceAll("_", " ");
}

function formatFieldLabel(field: string, isKo: boolean): string {
  const table = isKo ? FIELD_LABELS_KO : FIELD_LABELS_EN;
  if (table[field]) return table[field];
  if (field.startsWith("runeBySlot.")) {
    const slot = field.slice("runeBySlot.".length);
    return isKo ? `장착 부위 (${slot})` : `Slot (${slot})`;
  }
  const lvlStat = field.match(/^levels\.(\d+)\.stat\.(.+)$/);
  if (lvlStat) {
    return `Lv.${lvlStat[1]} ${formatStatId(lvlStat[2], isKo)}`;
  }
  const lvlProp = field.match(/^levels\.(\d+)\.([^.]+)$/);
  if (lvlProp) {
    const label = (isKo ? LEVEL_PROP_KO : LEVEL_PROP_EN)[lvlProp[2]] ?? lvlProp[2];
    return `Lv.${lvlProp[1]} ${label}`;
  }
  const nativeStat = field.match(/^native\.[^.]+\.stat\.(.+)$/);
  if (nativeStat) {
    return formatStatId(nativeStat[1], isKo);
  }
  return field.replace(/^properties\./, "").replace(/^requirements\./, "req.");
}

export function changeName(direction: ChangeDirection, ko: boolean) {
  return names[direction][ko ? 0 : 1];
}

export function ChangeBadge({ direction }: { direction: ChangeDirection }) {
  const { isKo } = useI18n();
  return <span className={"db-badge change-" + direction}>{changeName(direction, isKo)}</span>;
}

export function DiffFields({ changes, game }: { changes: DbDiffChange[]; game?: GameId }) {
  const { isKo, t } = useI18n();
  const { translateStatLine } = useGameI18n();
  const signed = new Intl.NumberFormat(isKo ? "ko" : "en", {
    signDisplay: "exceptZero",
    maximumFractionDigits: 2,
  });

  const formatVal = (val: string | number | null | undefined) => {
    if (val == null) return "";
    if (typeof val === "number") return String(val);
    if (isKo && game && val.trim()) {
      return translateStatLine(game, val).text;
    }
    return val;
  };

  return (
    <ul className="db-change-fields">
      {changes.map((c, i) => (
        <li key={i} className={"db-change-item dir-" + c.direction}>
          <span className="db-change-field">{formatFieldLabel(c.field, isKo)}</span>
          <span className="db-values">
            {c.kind !== "added" && c.before != null && <del>{formatVal(c.before)}</del>}
            {c.kind === "modified" && (
              <i className="db-change-arrow" aria-label={t("에서", "to")}>
                →
              </i>
            )}
            {c.kind !== "removed" && c.after != null && <ins>{formatVal(c.after)}</ins>}
            {(c.numericDelta != null || c.numericPct != null) && (
              <small className={"db-change-delta change-" + c.direction}>
                {[
                  c.numericDelta != null ? signed.format(c.numericDelta) : null,
                  c.numericPct != null ? signed.format(c.numericPct) + "%" : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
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
  isKo: boolean,
): string {
  const trimmed = label.trim();
  const ver = formatGameVersion(treeVersion);
  if (/^current$/i.test(trimmed)) {
    const head = isKo ? "현재" : "Current";
    return ver ? `${head} (${ver})` : head;
  }
  if (/\bcurrent\b/i.test(trimmed)) {
    const tag = ver ? (isKo ? `현재 ${ver}` : `Current ${ver}`) : (isKo ? "현재" : "Current");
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
  const { t, isKo } = useI18n();
  return (
    <section className="db-entry-history">
      <header>
        <h3>{t("버전 변경 이력", "Version history")}</h3>
        {entries?.length ? <span className="db-history-count">{entries.length}</span> : null}
      </header>
      {!entries?.length ? (
        <p className="db-history-empty-note">
          {meta?.snapshotCount
            ? t(
                `기준 스냅샷 기록됨 (${meta.latestLabel}) — 다음 패치부터 너프·버프 변경 내역이 자동 추적됩니다.`,
                `Baseline recorded (${meta.latestLabel}) — nerfs & buffs will be tracked automatically from the next patch.`,
              )
            : t(
                "이 항목에는 아직 기록된 변경 이력이 없습니다.",
                "No changes have been recorded for this entry yet.",
              )}
        </p>
      ) : (
        entries.map((e, i) => (
          <details
            className="db-entry-diff"
            key={e.source + "/" + e.fromVersion + "/" + e.toVersion + "/" + i}
            open={i === 0}
          >
            <summary>
              <ChangeBadge direction={e.direction} />
              <strong>
                {formatVariantLabel(e.fromLabel || e.fromVersion, treeVersion, isKo)} →{" "}
                {formatVariantLabel(e.toLabel || e.toVersion, treeVersion, isKo)}
              </strong>
              <small className="db-history-source">
                {e.source === "pob_variant"
                  ? t("PoB 레거시 이력", "PoB legacy history")
                  : e.source === "client_ggpk"
                    ? t("클라이언트 1.0 실측", "1.0 client GGPK")
                    : t("패치 스냅샷", "Patch snapshot")}
              </small>
            </summary>
            <DiffFields changes={e.changes} game={game} />
          </details>
        ))
      )}
    </section>
  );
}
