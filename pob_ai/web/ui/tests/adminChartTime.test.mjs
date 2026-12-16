import assert from "node:assert/strict";
import test from "node:test";
import { formatAdminChartReadout, formatAdminChartTick } from "../src/adminChartTime.ts";

test("시간별 UTC ISO 버킷은 0:00Z/.000Z 노출 없이 로컬 시각(KST/UTC)과 자정 경계를 정확히 표시한다", () => {
  // 백엔드 실포맷 (초 포함, 밀리초 없음)
  assert.equal(
    formatAdminChartTick("2026-12-14T13:00:00Z", "hourly", { timeZone: "Asia/Seoul" }),
    "22시",
  );
  assert.equal(
    formatAdminChartReadout("2026-12-14T13:00:00Z", "hourly", { timeZone: "Asia/Seoul" }),
    "12-14 22:00 (UTC+9)",
  );

  // 자정 넘김(15:00Z -> 익일 00시 KST)
  assert.equal(
    formatAdminChartTick("2026-12-14T15:00:00Z", "hourly", { timeZone: "Asia/Seoul" }),
    "00시",
  );
  assert.equal(
    formatAdminChartReadout("2026-12-14T15:00:00Z", "hourly", { timeZone: "Asia/Seoul" }),
    "12-15 00:00 (UTC+9)",
  );

  // 밀리초 .000Z 및 명시 오프셋 +09:00 모두 안전 변환
  assert.equal(
    formatAdminChartTick("2026-12-14T13:00:00.000Z", "hourly", { timeZone: "Asia/Seoul" }),
    "22시",
  );
  assert.equal(
    formatAdminChartTick("2026-12-14T22:00:00+09:00", "hourly", { timeZone: "Asia/Seoul" }),
    "22시",
  );
  assert.equal(
    formatAdminChartTick("2026-12-14T22:00:00+09:00", "hourly", { timeZone: "UTC" }),
    "13시",
  );
  assert.equal(
    formatAdminChartReadout("2026-12-14T22:00:00+09:00", "hourly", { timeZone: "UTC" }),
    "12-14 13:00 (UTC)",
  );
});

test("24시간 연속 버킷에 서로 다른 24개 눈금이 생성되며 0:00Z가 섞이지 않는다", () => {
  const startMs = Date.parse("2026-12-13T14:00:00Z");
  const ticks = Array.from({ length: 24 }, (_, idx) => {
    const iso = new Date(startMs + idx * 3600_000).toISOString().replace(".000Z", "Z");
    return formatAdminChartTick(iso, "hourly", { timeZone: "Asia/Seoul" });
  });
  assert.equal(new Set(ticks).size, 24);
  for (const tick of ticks) {
    assert.match(tick, /^\d{2}시$/);
    assert.equal(tick.includes("Z"), false);
  }
});

test("일별 버킷은 UTC 집계일을 유지하고 잘못된 값에는 안전 폴백('-')을 반환한다", () => {
  assert.equal(
    formatAdminChartTick("2026-12-14", "daily", { timeZone: "Asia/Seoul" }),
    "12-14",
  );
  assert.equal(
    formatAdminChartReadout("2026-12-14", "daily", { timeZone: "Asia/Seoul" }),
    "2026-12-14 (UTC)",
  );
  assert.equal(formatAdminChartTick("", "hourly"), "-");
  assert.equal(formatAdminChartTick(null, "hourly"), "-");
  assert.equal(formatAdminChartTick("not-a-timestamp", "hourly"), "-");
  assert.equal(formatAdminChartReadout("not-a-timestamp", "hourly"), "-");
  assert.equal(formatAdminChartTick("not-a-date", "daily"), "-");
  assert.equal(formatAdminChartReadout("not-a-date", "daily"), "-");
});

test("Intl에서 시간대를 처리할 수 없어도 차트는 잘못된 현지 시각을 표시하지 않는다", () => {
  const timestamp = "2026-12-14T23:30:00Z";
  const options = { timeZone: "Invalid/Region" };
  assert.equal(formatAdminChartTick(timestamp, "hourly", options), "-");
  assert.equal(formatAdminChartReadout(timestamp, "hourly", options), "-");
  assert.equal(formatAdminChartTick(timestamp, "daily", options), "12-14");
});
