// 관리자 대시보드 시계열 차트(트래픽·DB 조회) 공통 축/상단 읽기값 포맷터.
// 백엔드 시간 버킷은 UTC ISO-8601("2026-12-14T13:00:00Z")이며, 일별 버킷은 UTC 집계일("2026-12-14")이다.

export type AdminChartMode = "hourly" | "daily";

export interface AdminChartTimeOptions {
  timeZone?: string;
}

const DATE_ONLY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const ISO_DATETIME_RE =
  /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:?\d{2})$/i;
const BARE_HOUR_RE = /^\d{4}-\d{2}-\d{2}[ T](\d{2})(?::\d{2})?$/;

function parseIsoTimestampMs(raw: string): number | null {
  if (!ISO_DATETIME_RE.test(raw)) return null;
  const ms = Date.parse(raw);
  return Number.isFinite(ms) ? ms : null;
}

function normalizeZoneLabel(parts: Intl.DateTimeFormatPart[]): string {
  const rawTz = parts.find((p) => p.type === "timeZoneName")?.value?.trim() ?? "";
  if (!rawTz) return "";
  if (rawTz === "GMT" || rawTz === "UTC" || rawTz === "GMT+0" || rawTz === "GMT+00:00") {
    return "UTC";
  }
  if (rawTz.startsWith("GMT")) {
    return `UTC${rawTz.slice(3)}`;
  }
  return rawTz;
}

function formatLocalHourParts(
  ms: number,
  timeZone?: string,
): { month: string; day: string; hour: string; minute: string; zone: string } | null {
  let fmt: Intl.DateTimeFormat;
  try {
    fmt = new Intl.DateTimeFormat("en-GB", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
      timeZoneName: "shortOffset",
      timeZone,
    });
  } catch (err) {
    // 구형 브라우저의 shortOffset 미지원 또는 잘못된 시간대에서 현지 시각을 추측하지 않는다.
    if (err instanceof RangeError) return null;
    throw err;
  }
  const parts = fmt.formatToParts(new Date(ms));
  const pick = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((p) => p.type === type)?.value ?? "";
  return {
    month: pick("month"),
    day: pick("day"),
    hour: pick("hour"),
    minute: pick("minute"),
    zone: normalizeZoneLabel(parts),
  };
}

/** 차트 X축 눈금 라벨을 포맷한다. (시간별: 로컬 "HH시", 일별: UTC 집계일 "MM-DD") */
export function formatAdminChartTick(
  raw: string | null | undefined,
  mode: AdminChartMode,
  options?: AdminChartTimeOptions,
): string {
  const trimmed = (raw ?? "").trim();
  if (!trimmed) return "-";

  if (mode === "daily") {
    const dateMatch = trimmed.match(DATE_ONLY_RE);
    if (dateMatch) {
      return `${dateMatch[2]}-${dateMatch[3]}`;
    }
    const ms = parseIsoTimestampMs(trimmed);
    if (ms !== null) {
      return new Date(ms).toISOString().slice(5, 10);
    }
    return "-";
  }

  const ms = parseIsoTimestampMs(trimmed);
  if (ms !== null) {
    const local = formatLocalHourParts(ms, options?.timeZone);
    return local?.hour ? `${local.hour}시` : "-";
  }
  const bare = trimmed.match(BARE_HOUR_RE);
  if (bare) {
    return `${bare[1]}시`;
  }
  return "-";
}

/** 차트 상단 선택 구간 읽기값을 포맷한다. (시간별: "MM-DD HH:00 (UTC+9)", 일별: "YYYY-MM-DD (UTC)") */
export function formatAdminChartReadout(
  raw: string | null | undefined,
  mode: AdminChartMode,
  options?: AdminChartTimeOptions,
): string {
  const trimmed = (raw ?? "").trim();
  if (!trimmed) return "-";

  if (mode === "daily") {
    if (DATE_ONLY_RE.test(trimmed)) {
      return `${trimmed} (UTC)`;
    }
    const ms = parseIsoTimestampMs(trimmed);
    if (ms !== null) {
      const d = new Date(ms);
      const y = d.getUTCFullYear();
      const m = String(d.getUTCMonth() + 1).padStart(2, "0");
      const day = String(d.getUTCDate()).padStart(2, "0");
      return `${y}-${m}-${day} (UTC)`;
    }
    return "-";
  }

  const ms = parseIsoTimestampMs(trimmed);
  if (ms !== null) {
    const local = formatLocalHourParts(ms, options?.timeZone);
    if (!local) return "-";
    const suffix = local.zone ? ` (${local.zone})` : "";
    return `${local.month}-${local.day} ${local.hour}:${local.minute}${suffix}`;
  }
  const bare = trimmed.match(BARE_HOUR_RE);
  if (bare) {
    return `${trimmed.slice(5, 10)} ${bare[1]}:00`;
  }
  return "-";
}
