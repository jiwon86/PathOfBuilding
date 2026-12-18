// POB AGENT 운영자 전용 실시간 관리자 대시보드 (/admin)
// 방문자 추이(UV/PV) · 동시접속 · 게임/모바일 비율 · 엔진/메모리 상태 · 버그 제보/건의 관리

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  Database,
  Eye,
  Globe,
  Hammer,
  Loader2,
  Lock,
  LogIn,
  LogOut,
  MessageSquare,
  Monitor,
  Radar,
  RefreshCw,
  Server,
  ShieldAlert,
  Smartphone,
  Users,
} from "lucide-react";
import { ApiError, api } from "../api";
import { formatAdminChartReadout, formatAdminChartTick } from "../adminChartTime";
import { BRAND_NAME } from "../brand";
import { PobLoadMask } from "./PobLoadMask";
import { copyTextToClipboard, formatRelativeTime } from "../sessionStorage";
import type {
  AdminAuthStatus,
  AdminCraftTrafficPoint,
  AdminDbTrafficPoint,
  AdminErrorLogCounts,
  AdminFeedbackDetail,
  AdminFeedbackRow,
  AdminFeedbackStatus,
  AdminOverview,
  AdminTrafficPoint,
  AdminUpdateWatchSummary,
  AdminUserSummary,
} from "../types";
import { AdminErrorsPanel } from "./AdminErrorsPanel";
import { AdminEngagementPanel } from "./AdminEngagementPanel";
import { AdminUpdatesPanel } from "./AdminUpdatesPanel";
import { AdminUsersPanel } from "./AdminUsersPanel";
import { BetaBadge } from "./BrandPrimitives";
import { PoeBrandEmblem } from "./PoeIcons";
import "../admin.css";

interface Props {
  onExitAdmin: () => void;
}

type AdminPage = "overview" | "users" | "errors" | "updates";

function readAdminPageFromLocation(): AdminPage {
  if (typeof window === "undefined") return "overview";
  const p = window.location.pathname;
  if (p === "/admin/users" || p.startsWith("/admin/users/")) return "users";
  if (p === "/admin/errors" || p.startsWith("/admin/errors/")) return "errors";
  if (p === "/admin/updates" || p.startsWith("/admin/updates/")) return "updates";
  return "overview";
}

const FEATURE_LABELS: Record<string, string> = {
  import: "빌드 가져오기 (코드·URL·XML)",
  new: "새 빌드 시작",
  recommend: "빌드 추천 실행",
  sin_ask: "씬(Sin) 조언 질문",
  share_restore: "공유 빌드 불러오기",
  feedback: "버그 제보 · 건의 접수",
  item_compare: "아이템 단일 비교",
  item_compare_slots: "아이템 슬롯 비교",
  overlay_compare: "오버레이 빌드 비교",
  overlay_price_check: "앱 오버레이 시세 검색",
  overlay_craft_upside: "앱 크래프팅 호가 비교",
  overlay_session: "앱 세션 동기화",
  overlay_passive_guide: "앱 패시브 가이드 HUD",
  overlay_build_export: "앱 빌드 플래너 적용 (.build)",
  desktop_login: "데스크톱 앱 로그인",
  desktop_heartbeat: "앱 실행 · 업데이트 확인",
  desktop_download: "설치 파일 다운로드 (.exe)",
  craft_import: "크래프팅 아이템 붙여넣기 · 불러오기",
};

const COUNTRY_ACTION_LABELS: Record<string, string> = {
  pageview: "페이지 방문",
  edit: "빌드 편집",
  import: "빌드 가져오기",
  new: "새 빌드 시작",
  recommend: "빌드 추천",
  sin_ask: "씬 질문",
  share_restore: "공유 링크 복원",
  feedback: "버그·건의 접수",
  item_compare: "아이템 비교",
  item_compare_slots: "아이템 슬롯 비교",
  overlay_compare: "오버레이 비교",
  overlay_price_check: "앱 시세 검색",
  overlay_craft_upside: "앱 크래프팅 비교",
  overlay_session: "앱 세션 동기화",
  overlay_passive_guide: "앱 패시브 가이드",
  overlay_build_export: "앱 빌드 적용",
  desktop_login: "앱 로그인",
  desktop_heartbeat: "앱 실행 확인",
  desktop_download: "설치 파일 다운로드",
  craft_import: "크래프팅 아이템 반입",
};

const CRAFT_ACTION_LABELS: Record<string, string> = {
  apply: "화폐 · 뼈 · 에센스 · 징조 · 룬 적용",
  desecrate_reveal: "영혼의 우물 훼손 공개",
  select_base: "제작 베이스 선택",
  autoroll: "목표 자동 굴림 실행",
  montecarlo: "몬테카를로 시뮬레이션",
  import_paste: "아이템 붙여넣기 (Ctrl+C)",
  import_slot: "내 빌드 슬롯에서 불러오기",
  copy_pob: "PoB 원문 복사",
  equip_build: "제작 아이템 내 빌드 장착",
};

const CRAFT_TOOL_CATEGORY_LABELS: Record<string, string> = {
  currency: "화폐",
  desecrate: "훼손",
  essence: "에센스",
  omen: "징조",
  rune: "룬",
};

function formatClientKindBadge(
  clientKind: string | null | undefined,
  mobile: boolean,
): { label: string; cls: string } {
  if (clientKind === "desktop_overlay") {
    return { label: "앱 오버레이", cls: "is-desktop-overlay" };
  }
  if (clientKind === "desktop_app") {
    return { label: "앱 본창", cls: "is-desktop-app" };
  }
  if (clientKind === "mobile" || mobile) {
    return { label: "모바일", cls: "is-mobile" };
  }
  return { label: "PC 웹", cls: "is-web" };
}

const regionDisplayNamesKo: Intl.DisplayNames | null = (() => {
  try {
    if (typeof Intl !== "undefined" && typeof Intl.DisplayNames === "function") {
      return new Intl.DisplayNames(["ko"], { type: "region" });
    }
  } catch {
    // 일부 구형 환경에서는 Intl.DisplayNames가 없을 수 있음
  }
  return null;
})();

function countryNameKo(code: string): string {
  if (code === "T1") return "Tor 네트워크";
  try {
    return regionDisplayNamesKo?.of(code) || code;
  } catch {
    return code;
  }
}

function fmtIsoShort(iso: string | null | undefined): string {
  if (!iso) return "-";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "-";
  return new Date(ms).toLocaleString("ko-KR", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function fmtIsoTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "-";
  return new Date(ms).toLocaleTimeString("ko-KR", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

const DB_SECTION_LABELS: Record<string, string> = {
  items: "장비",
  gems: "스킬 젬",
  classes: "클래스",
  passives: "패시브",
  socketables: "룬·주얼",
  affixes: "어픽스",
  history: "패치 이력",
};

const DB_FETCH_LABELS: Record<string, string> = {
  index: "인덱스 (/index)",
  items: "장비 상세 (/items)",
  gems: "젬 상세 (/gems)",
  socketables: "룬·주얼 상세 (/socketables)",
  affixes: "어픽스 (/affixes)",
  history: "패치 이력 (/history)",
  diff: "버전 비교 (/diff)",
};

function fmtNum(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "-";
  return Math.round(v).toLocaleString();
}

function fmtPct(v: number | null | undefined, digits = 1): string {
  return v != null && Number.isFinite(v) ? `${v.toFixed(digits)}%` : "-";
}

function roundedPct(v: number | undefined) {
  return v == null ? null : Math.max(0, Math.min(100, Math.round(v)));
}

// 한쪽 집계가 없을 때 다른 쪽을 100%로 표시하지 않는다.
function gameRatio(poe1?: number, poe2?: number) {
  if (poe1 == null || poe2 == null) return null;
  const total = poe1 + poe2;
  const poe2Pct = total > 0 ? Math.round((poe2 / total) * 100) : 0;
  return { poe1Pct: total > 0 ? 100 - poe2Pct : 0, poe2Pct };
}

// 관리자 화면은 서버의 error 원문을 그대로 보여준다. formatApiError는 모든 503을 계산 혼잡 안내로 바꾸므로
// (예: 관리자 저장소 503) 이 화면에서는 쓰지 않는다.
function adminErrorText(err: unknown): string {
  if (err instanceof ApiError) {
    return err.message.includes(`HTTP ${err.status}`)
      ? err.message
      : `${err.message} (HTTP ${err.status})`;
  }
  const detail = err instanceof Error ? err.message : String(err);
  return `서버에 연결할 수 없습니다 (${detail})`;
}

// 관리자 인증 확인이 일시 오류로 실패했을 때의 자동 재시도 간격.
// 배포 재시작(정지 유예 15초 + 부팅)을 넘길 수 있게 점점 늘리고, 서버의 Retry-After가 더 길면 그 값을 따른다.
const ADMIN_AUTH_RETRY_DELAYS_MS = [2_000, 5_000, 10_000, 10_000];
const ADMIN_AUTH_RETRY_MAX_MS = 60_000;

const OAUTH_ERROR_TEXT: Record<string, string> = {
  cancelled: "Google 로그인이 취소되었습니다.",
  suspended: "정지된 계정에서는 관리자 페이지에 로그인할 수 없습니다.",
  not_configured: "서버에 Google 로그인 설정이 구성되지 않았습니다.",
  invalid_state: "로그인 인증 상태가 만료되었습니다. 다시 시도해 주세요.",
  oauth_failed: "Google 계정 인증에 실패했습니다. 잠시 후 다시 시도해 주세요.",
};

function adminAuthRetryDelay(err: unknown, attempt: number): number | null {
  const base = ADMIN_AUTH_RETRY_DELAYS_MS[attempt];
  if (base === undefined) return null;
  const serverMs =
    err instanceof ApiError && typeof err.retryAfter === "number" && err.retryAfter > 0
      ? err.retryAfter * 1000
      : 0;
  return Math.min(ADMIN_AUTH_RETRY_MAX_MS, Math.max(base, serverMs));
}

const AdminAuthBrand: React.FC = () => (
  <div className="admin-auth-brand">
    <PoeBrandEmblem size={22} />
    <strong>{BRAND_NAME}</strong>
    <BetaBadge compact />
    <span className="admin-badge">OPS ADMIN</span>
  </div>
);

function toEpochMs(ts: number): number {
  return ts < 1_000_000_000_000 ? ts * 1000 : ts;
}

function fmtUptime(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return "-";
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (d > 0) return `${d}일 ${h}시간 ${m}분`;
  if (h > 0) return `${h}시간 ${m}분`;
  return `${m}분`;
}

function fmtIdleTtl(sec: number): string {
  if (sec < 60) return `${Math.round(sec)}초`;
  if (sec < 3600) return `${Math.round(sec / 60)}분`;
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return m > 0 ? `${h}시간 ${m}분` : `${h}시간`;
}

type AdminRealtime = AdminOverview["realtime"];

// 상주 워커의 세부 구성. 서버가 보낸 항목만 표시하고, 없는 항목을 0으로 지어내지 않는다.
function workerBreakdown(rt: AdminRealtime): string {
  const parts: Array<[string, number | undefined]> = [
    ["실행", rt.busyEngines],
    ["웜풀", rt.idleRecommendEngines],
    ["대기", rt.workersWaiting],
  ];
  return parts
    .filter((part): part is [string, number] => typeof part[1] === "number")
    .map(([label, count]) => `${label} ${fmtNum(count)}`)
    .join(" · ");
}

function workerHint(rt: AdminRealtime | undefined): string {
  const ttl = rt?.sessionIdleTtlSec;
  const lines = [
    typeof ttl === "number" && Number.isFinite(ttl) && ttl > 0
      ? `유휴 세션은 빠른 응답을 위해 캐시되며 ${fmtIdleTtl(ttl)} 동안 쓰이지 않으면 자동 반납됩니다.`
      : "유휴 세션은 빠른 응답을 위해 캐시되며 일정 시간 미사용 시 자동 반납됩니다.",
    "실행: 요청을 처리 중인 세션 · 웜풀: 추천용으로 대기 중인 유휴 엔진 · 대기: 워커 슬롯을 기다리는 요청",
  ];
  if (typeof rt?.workersActive === "number" && typeof rt?.workersLimit === "number") {
    lines.push(`PoB 워커 전체: ${fmtNum(rt.workersActive)} / ${fmtNum(rt.workersLimit)} 사용 중`);
  }
  return lines.join("\n");
}

// 외부 라이브러리 없이 깔끔하게 그리는 반응형 SVG 트래픽 막대 차트
const TrafficSvgChart: React.FC<{
  points: AdminTrafficPoint[];
  mode: "hourly" | "daily";
}> = ({ points, mode }) => {
  const [activeIdx, setActiveIdx] = useState<number | null>(null);

  if (!points.length) {
    return (
      <div className="admin-empty-box">
        아직 수집된 트래픽 데이터가 없습니다.
      </div>
    );
  }

  const maxPv = Math.max(1, ...points.map((p) => Math.max(p.pv, p.uv)));
  const W = 680;
  const H = 190;
  const padL = 36;
  const padR = 12;
  const padT = 16;
  const padB = 30;
  const innerW = W - padL - padR;
  const innerH = H - padT - padB;
  const step = innerW / points.length;
  const barW = Math.max(4, Math.min(22, step * 0.64));

  const labelFor = (p: AdminTrafficPoint) =>
    formatAdminChartTick(mode === "hourly" ? p.hour : p.date, mode);

  const selected = activeIdx !== null ? points[activeIdx] : points[points.length - 1];

  return (
    <div className="admin-chart-wrap">
      {selected && (
        <div className="admin-chart-readout">
          <span className="admin-chart-ts">
            {formatAdminChartReadout(
              mode === "hourly" ? selected.hour : selected.date,
              mode,
            )}
          </span>
          <span className="tone-gold">UV {fmtNum(selected.uv)}</span>
          <span className="tone-info">PV {fmtNum(selected.pv)}</span>
          <span className="tone-good">추천 {fmtNum(selected.recommends)}</span>
          <span className="tone-muted">임포트 {fmtNum(selected.imports)}</span>
        </div>
      )}
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="admin-chart-svg"
        role="img"
        aria-label={mode === "hourly" ? "최근 24시간 방문자 차트" : "최근 14일 방문자 차트"}
      >
        {[0, 0.5, 1].map((ratio) => {
          const y = padT + innerH * (1 - ratio);
          const val = Math.round(maxPv * ratio);
          return (
            <g key={ratio}>
              <line
                x1={padL}
                x2={W - padR}
                y1={y}
                y2={y}
                stroke="rgba(200, 165, 103, 0.14)"
                strokeDasharray={ratio === 0 ? undefined : "3 3"}
              />
              <text
                x={padL - 6}
                y={y + 4}
                textAnchor="end"
                fontSize="10"
                fill="rgba(180, 174, 162, 0.72)"
              >
                {val}
              </text>
            </g>
          );
        })}

        {points.map((pt, idx) => {
          const cx = padL + idx * step + step / 2;
          const pvH = Math.max(pt.pv > 0 ? 2 : 0, (pt.pv / maxPv) * innerH);
          const uvH = Math.max(pt.uv > 0 ? 2 : 0, (pt.uv / maxPv) * innerH);
          const isAct = activeIdx === idx;
          const showTick =
            points.length <= 14 || idx % 3 === 0 || idx === points.length - 1;
          return (
            <g
              key={`${pt.hour ?? pt.date}-${idx}`}
              className="admin-chart-col"
              onMouseEnter={() => setActiveIdx(idx)}
              onClick={() => setActiveIdx(idx)}
            >
              <rect
                x={cx - step / 2}
                y={padT}
                width={step}
                height={innerH}
                fill={isAct ? "rgba(200, 165, 103, 0.08)" : "transparent"}
              />
              {/* PV 배경 막대 */}
              <rect
                x={cx - barW / 2}
                y={padT + innerH - pvH}
                width={barW}
                height={pvH}
                rx={2}
                fill="rgba(96, 165, 250, 0.36)"
              />
              {/* UV 전경 막대 */}
              <rect
                x={cx - barW / 2}
                y={padT + innerH - uvH}
                width={barW}
                height={uvH}
                rx={2}
                fill="#c8a567"
              />
              {showTick && (
                <text
                  x={cx}
                  y={H - 9}
                  textAnchor="middle"
                  fontSize="9.5"
                  fill="rgba(180, 174, 162, 0.78)"
                >
                  {labelFor(pt)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <div className="admin-chart-legend">
        <span>
          <i className="swatch is-uv" /> 순 방문자 (UV)
        </span>
        <span>
          <i className="swatch is-pv" /> 페이지뷰 (PV)
        </span>
      </div>
    </div>
  );
};

// DB 조회 추이 전용 반응형 SVG 막대 차트 (전체 화면 조회 + 상세 열기 겹침 표시)
const DbUsageSvgChart: React.FC<{
  points: AdminDbTrafficPoint[];
  mode: "hourly" | "daily";
}> = ({ points, mode }) => {
  const [activeIdx, setActiveIdx] = useState<number | null>(null);

  if (!points.length) {
    return <div className="admin-empty-box">아직 수집된 DB 조회 추이가 없습니다.</div>;
  }

  const maxVal = Math.max(1, ...points.map((p) => Math.max(p.views, p.detail)));
  const W = 680;
  const H = 184;
  const padL = 36;
  const padR = 12;
  const padT = 16;
  const padB = 30;
  const innerW = W - padL - padR;
  const innerH = H - padT - padB;
  const step = innerW / points.length;
  const barW = Math.max(4, Math.min(22, step * 0.64));

  const labelFor = (p: AdminDbTrafficPoint) =>
    formatAdminChartTick(mode === "hourly" ? p.hour : p.date, mode);

  const selected = activeIdx !== null ? points[activeIdx] : points[points.length - 1];

  return (
    <div className="admin-chart-wrap">
      {selected && (
        <div className="admin-chart-readout">
          <span className="admin-chart-ts">
            {formatAdminChartReadout(
              mode === "hourly" ? selected.hour : selected.date,
              mode,
            )}
          </span>
          <span className="tone-info">조회 {fmtNum(selected.views)}</span>
          <span className="tone-gold">UV {fmtNum(selected.uv)}</span>
          <span className="tone-good">상세 {fmtNum(selected.detail)}</span>
          <span className="tone-muted">목록 {fmtNum(selected.list)}</span>
          <span className="tone-muted">서버 API {fmtNum(selected.fetches)}</span>
        </div>
      )}
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="admin-chart-svg"
        role="img"
        aria-label={mode === "hourly" ? "최근 24시간 DB 조회 차트" : "최근 14일 DB 조회 차트"}
      >
        {[0, 0.5, 1].map((ratio) => {
          const y = padT + innerH * (1 - ratio);
          const val = Math.round(maxVal * ratio);
          return (
            <g key={ratio}>
              <line
                x1={padL}
                x2={W - padR}
                y1={y}
                y2={y}
                stroke="rgba(200, 165, 103, 0.14)"
                strokeDasharray={ratio === 0 ? undefined : "3 3"}
              />
              <text
                x={padL - 6}
                y={y + 4}
                textAnchor="end"
                fontSize="10"
                fill="rgba(180, 174, 162, 0.72)"
              >
                {val}
              </text>
            </g>
          );
        })}
        {points.map((pt, idx) => {
          const cx = padL + idx * step + step / 2;
          const totalH = Math.max(pt.views > 0 ? 2 : 0, (pt.views / maxVal) * innerH);
          const detailH = Math.max(pt.detail > 0 ? 2 : 0, (pt.detail / maxVal) * innerH);
          const isAct = activeIdx === idx;
          const showTick = points.length <= 14 || idx % 3 === 0 || idx === points.length - 1;
          return (
            <g
              key={`${pt.hour ?? pt.date}-${idx}`}
              className="admin-chart-col"
              onMouseEnter={() => setActiveIdx(idx)}
              onClick={() => setActiveIdx(idx)}
            >
              <rect
                x={cx - step / 2}
                y={padT}
                width={step}
                height={innerH}
                fill={isAct ? "rgba(200, 165, 103, 0.08)" : "transparent"}
              />
              <rect
                x={cx - barW / 2}
                y={padT + innerH - totalH}
                width={barW}
                height={totalH}
                rx={2}
                fill="rgba(56, 189, 248, 0.36)"
              />
              <rect
                x={cx - barW / 2}
                y={padT + innerH - detailH}
                width={barW}
                height={detailH}
                rx={2}
                fill="#4ade80"
              />
              {showTick && (
                <text
                  x={cx}
                  y={H - 9}
                  textAnchor="middle"
                  fontSize="9.5"
                  fill="rgba(180, 174, 162, 0.78)"
                >
                  {labelFor(pt)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <div className="admin-chart-legend">
        <span>
          <i className="swatch is-db-total" /> 전체 화면 조회 (목록+상세)
        </span>
        <span>
          <i className="swatch is-db-detail" /> 상세 항목 열기
        </span>
      </div>
    </div>
  );
};

// 크래프팅 매니저(/craft) 사용 추이 전용 반응형 SVG 막대 차트 (제작 실행 · 방문 · 훼손 겹침 표시)
const CraftUsageSvgChart: React.FC<{
  points: AdminCraftTrafficPoint[];
  mode: "hourly" | "daily";
}> = ({ points, mode }) => {
  const [activeIdx, setActiveIdx] = useState<number | null>(null);

  if (!points.length) {
    return <div className="admin-empty-box">아직 수집된 크래프팅 사용 추이가 없습니다.</div>;
  }

  const maxVal = Math.max(
    1,
    ...points.map((p) => Math.max(p.actions, p.visits, p.desecrate)),
  );
  const W = 680;
  const H = 184;
  const padL = 36;
  const padR = 12;
  const padT = 16;
  const padB = 30;
  const innerW = W - padL - padR;
  const innerH = H - padT - padB;
  const step = innerW / points.length;
  const barW = Math.max(4, Math.min(22, step * 0.64));

  const labelFor = (p: AdminCraftTrafficPoint) =>
    formatAdminChartTick(mode === "hourly" ? p.hour : p.date, mode);

  const selected = activeIdx !== null ? points[activeIdx] : points[points.length - 1];

  return (
    <div className="admin-chart-wrap">
      {selected && (
        <div className="admin-chart-readout">
          <span className="admin-chart-ts">
            {formatAdminChartReadout(
              mode === "hourly" ? selected.hour : selected.date,
              mode,
            )}
          </span>
          <span className="tone-gold">제작 실행 {fmtNum(selected.actions)}</span>
          <span className="tone-info">방문 {fmtNum(selected.visits)}</span>
          <span className="tone-good">훼손 {fmtNum(selected.desecrate)}</span>
          <span className="tone-muted">UV {fmtNum(selected.uv)}</span>
        </div>
      )}
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="admin-chart-svg"
        role="img"
        aria-label={mode === "hourly" ? "최근 24시간 크래프팅 사용 차트" : "최근 14일 크래프팅 사용 차트"}
      >
        {[0, 0.5, 1].map((ratio) => {
          const y = padT + innerH * (1 - ratio);
          const val = Math.round(maxVal * ratio);
          return (
            <g key={ratio}>
              <line
                x1={padL}
                x2={W - padR}
                y1={y}
                y2={y}
                stroke="rgba(200, 165, 103, 0.14)"
                strokeDasharray={ratio === 0 ? undefined : "3 3"}
              />
              <text
                x={padL - 6}
                y={y + 4}
                textAnchor="end"
                fontSize="10"
                fill="rgba(180, 174, 162, 0.72)"
              >
                {val}
              </text>
            </g>
          );
        })}
        {points.map((pt, idx) => {
          const cx = padL + idx * step + step / 2;
          const actH = Math.max(pt.actions > 0 ? 2 : 0, (pt.actions / maxVal) * innerH);
          const visH = Math.max(pt.visits > 0 ? 2 : 0, (pt.visits / maxVal) * innerH);
          const desH = Math.max(pt.desecrate > 0 ? 2 : 0, (pt.desecrate / maxVal) * innerH);
          const isAct = activeIdx === idx;
          const showTick = points.length <= 14 || idx % 3 === 0 || idx === points.length - 1;
          return (
            <g
              key={`${pt.hour ?? pt.date}-${idx}`}
              className="admin-chart-col"
              onMouseEnter={() => setActiveIdx(idx)}
              onClick={() => setActiveIdx(idx)}
            >
              <rect
                x={cx - step / 2}
                y={padT}
                width={step}
                height={innerH}
                fill={isAct ? "rgba(200, 165, 103, 0.08)" : "transparent"}
              />
              <rect
                x={cx - barW / 2}
                y={padT + innerH - actH}
                width={barW}
                height={actH}
                rx={2}
                fill="rgba(223, 190, 127, 0.42)"
              />
              <rect
                x={cx - barW / 2}
                y={padT + innerH - visH}
                width={Math.max(2, barW * 0.55)}
                height={visH}
                rx={2}
                fill="rgba(96, 165, 250, 0.72)"
              />
              {desH > 0 && (
                <rect
                  x={cx - barW / 2 + Math.max(2, barW * 0.55)}
                  y={padT + innerH - desH}
                  width={Math.max(2, barW - Math.max(2, barW * 0.55))}
                  height={desH}
                  rx={2}
                  fill="#86d136"
                />
              )}
              {showTick && (
                <text
                  x={cx}
                  y={H - 9}
                  textAnchor="middle"
                  fontSize="9.5"
                  fill="rgba(180, 174, 162, 0.78)"
                >
                  {labelFor(pt)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <div className="admin-chart-legend">
        <span>
          <i className="swatch is-craft-actions" /> 제작 실행
        </span>
        <span>
          <i className="swatch is-craft-visits" /> 페이지 방문 (PV)
        </span>
        <span>
          <i className="swatch is-craft-desecrate" /> 훼손 제작 · 공개
        </span>
      </div>
    </div>
  );
};

export const AdminDashboard: React.FC<Props> = ({ onExitAdmin }) => {
  const [auth, setAuth] = useState<AdminAuthStatus | null>(null);
  const [switchBusy, setSwitchBusy] = useState(false);
  const [loginErr, setLoginErr] = useState<string | null>(null);

  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [feedbackRows, setFeedbackRows] = useState<AdminFeedbackRow[] | null>(null);
  const [statusFilter, setStatusFilter] = useState<"all" | AdminFeedbackStatus>("open");
  const [kindFilter, setKindFilter] = useState<"all" | "bug" | "suggestion">("all");
  const [selectedFeedback, setSelectedFeedback] = useState<AdminFeedbackDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [updatingStatusId, setUpdatingStatusId] = useState<string | null>(null);
  const [copiedCode, setCopiedCode] = useState(false);

  const [chartMode, setChartMode] = useState<"hourly" | "daily">("hourly");
  const [dbChartMode, setDbChartMode] = useState<"hourly" | "daily">("hourly");
  const [craftChartMode, setCraftChartMode] = useState<"hourly" | "daily">("hourly");
  const [countryRange, setCountryRange] = useState<"today" | "24h" | "7d" | "14d">("24h");
  const [selectedCountry, setSelectedCountry] = useState<string | null>(null);
  const [activePage, setActivePage] = useState<AdminPage>(() => readAdminPageFromLocation());
  const [usersSummary, setUsersSummary] = useState<AdminUserSummary | null>(null);
  const [usersRefreshSeq, setUsersRefreshSeq] = useState(0);
  const [errorsSummary, setErrorsSummary] = useState<AdminErrorLogCounts | null>(null);
  const [errorsRefreshSeq, setErrorsRefreshSeq] = useState(0);
  const [updatesSummary, setUpdatesSummary] = useState<AdminUpdateWatchSummary | null>(null);
  const [updatesRefreshSeq, setUpdatesRefreshSeq] = useState(0);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [loadingData, setLoadingData] = useState(false);
  const [dataErr, setDataErr] = useState<string | null>(null);
  const [lastRefreshedAt, setLastRefreshedAt] = useState<number | null>(null);
  // 인증 확인이 일시 오류로 실패한 상태 (잠김과 구분) · 진행 중 여부 · [다시 확인] 요청 번호
  const [authCheckErr, setAuthCheckErr] = useState<{
    message: string;
    retryInSec: number | null;
    attempt: number;
  } | null>(null);
  const [authChecking, setAuthChecking] = useState(false);
  const [authCheckSeq, setAuthCheckSeq] = useState(0);
  // overview 상태를 useEffect 의존성에 넣지 않고 최초 동기화 여부와 최신 요청 순번만 추적해 무한 루프를 막는다.
  const hasLoadedOverviewRef = useRef(false);
  const overviewReqSeqRef = useRef(0);
  const subnavInnerRef = useRef<HTMLDivElement | null>(null);

  // Google OAuth 리다이렉트 복귀 시 ?auth_error=... 안내를 읽어 표시하고 URL 쿼리를 정리한다.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const url = new URL(window.location.href);
    const errCode = url.searchParams.get("auth_error");
    if (!errCode) return;
    setLoginErr(OAUTH_ERROR_TEXT[errCode] ?? "Google 계정 로그인 중 오류가 발생했습니다.");
    url.searchParams.delete("auth_error");
    const clean = `${url.pathname}${url.search}${url.hash}`;
    window.history.replaceState(null, "", clean || "/admin");
  }, []);

  // 일시 연결 오류(5xx·429·네트워크 끊김)만 연결 오류 카드로 보여주고 백오프로 재시도한다.
  useEffect(() => {
    let cancelled = false;
    let retryTimer: number | null = null;
    const check = async (attempt: number) => {
      setAuthChecking(true);
      try {
        const status = await api.adminMe();
        if (cancelled) return;
        setAuthCheckErr(null);
        setAuth(status);
      } catch (err) {
        if (cancelled) return;
        const delay = adminAuthRetryDelay(err, attempt);
        setAuthCheckErr({
          message: adminErrorText(err),
          retryInSec: delay === null ? null : Math.ceil(delay / 1000),
          attempt,
        });
        if (delay !== null) {
          retryTimer = window.setTimeout(() => void check(attempt + 1), delay);
        }
      } finally {
        if (!cancelled) setAuthChecking(false);
      }
    };
    void check(0);
    return () => {
      cancelled = true;
      if (retryTimer !== null) window.clearTimeout(retryTimer);
    };
  }, [authCheckSeq]);

  useEffect(() => {
    const onPop = () => setActivePage(readAdminPageFromLocation());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  // 모바일 가로 스크롤 탭 바에서 현재 활성 탭이 화면 밖으로 잘리지 않게 자동 중앙 정렬한다.
  useEffect(() => {
    const container = subnavInnerRef.current;
    if (!container) return;
    const activeTab = container.querySelector<HTMLElement>(".admin-nav-tab.active");
    activeTab?.scrollIntoView({ inline: "center", block: "nearest", behavior: "auto" });
  }, [activePage, auth?.authenticated]);

  const navigateAdminPage = useCallback((next: AdminPage) => {
    setActivePage(next);
    setDataErr(null);
    const targetPath =
      next === "users"
        ? "/admin/users"
        : next === "errors"
          ? "/admin/errors"
          : next === "updates"
            ? "/admin/updates"
            : "/admin";
    if (window.location.pathname !== targetPath) {
      window.history.pushState(null, "", targetPath);
    }
  }, []);

  // 로그인 뒤 데이터 요청 실패: 401/admin_forbidden은 권한 상태를 즉시 재확인하고
  // 일시 오류(5xx·429·네트워크)는 배너에 원문을 띄우고 로그인을 유지한다.
  const showDataError = useCallback((err: unknown) => {
    if (err instanceof ApiError && err.status === 401) {
      hasLoadedOverviewRef.current = false;
      setLoginErr("로그인 세션이 만료되었습니다. Google 계정으로 다시 로그인해 주세요.");
      setAuth((prev) =>
        prev
          ? { ...prev, authenticated: false, reason: "unauthenticated", user: null }
          : { authenticated: false, configured: true, reason: "unauthenticated", user: null },
      );
      return;
    }
    if (err instanceof ApiError && err.status === 403 && err.code === "admin_forbidden") {
      hasLoadedOverviewRef.current = false;
      setAuthCheckSeq((seq) => seq + 1);
      return;
    }
    setDataErr(adminErrorText(err));
  }, []);

  const loadDashboard = useCallback(
    async (silent = false) => {
      if (!auth?.authenticated) return;
      const reqSeq = ++overviewReqSeqRef.current;
      if (!silent) setLoadingData(true);
      setDataErr(null);
      try {
        const [ov, fb] = await Promise.all([
          api.adminOverview(),
          api.adminFeedbackList({
            status: statusFilter,
            kind: kindFilter,
            limit: 60,
          }),
        ]);
        if (reqSeq !== overviewReqSeqRef.current) return;
        hasLoadedOverviewRef.current = true;
        setOverview(ov);
        if (ov.userCounts) {
          setUsersSummary(ov.userCounts);
        }
        if (ov.errorLogCounts) {
          setErrorsSummary(ov.errorLogCounts);
        }
        setUpdatesSummary(ov.updateWatchSummary ?? null);
        setFeedbackRows(fb?.items ?? null);
        setLastRefreshedAt(Date.now());
      } catch (err) {
        if (reqSeq !== overviewReqSeqRef.current) return;
        showDataError(err);
      } finally {
        if (!silent && reqSeq === overviewReqSeqRef.current) {
          setLoadingData(false);
        }
      }
    },
    [auth?.authenticated, statusFilter, kindFilter, showDataError],
  );

  useEffect(() => {
    if (!auth?.authenticated) {
      hasLoadedOverviewRef.current = false;
      return;
    }
    if (activePage === "overview") {
      void loadDashboard(false);
    } else if (!hasLoadedOverviewRef.current) {
      // /admin/users 직접 진입 시에도 상단 배지용 요약을 1회 가볍게 동기화한다
      void loadDashboard(true);
    }
  }, [auth?.authenticated, activePage, loadDashboard]);

  const handleRefreshNow = useCallback(
    (silent = false) => {
      if (activePage === "users") {
        setDataErr(null);
        setUsersRefreshSeq((seq) => seq + 1);
      } else if (activePage === "errors") {
        setDataErr(null);
        setErrorsRefreshSeq((seq) => seq + 1);
      } else if (activePage === "updates") {
        setDataErr(null);
        setUpdatesRefreshSeq((seq) => seq + 1);
      } else {
        void loadDashboard(silent);
      }
    },
    [activePage, loadDashboard],
  );

  useEffect(() => {
    if (!auth?.authenticated || !autoRefresh) return;
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      handleRefreshNow(true);
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [auth?.authenticated, autoRefresh, handleRefreshNow]);

  const adminNextPath =
    activePage === "users"
      ? "/admin/users"
      : activePage === "errors"
        ? "/admin/errors"
        : activePage === "updates"
          ? "/admin/updates"
          : "/admin";

  const handleGoogleLogin = useCallback(() => {
    setLoginErr(null);
    window.location.assign(api.googleLoginUrl(adminNextPath));
  }, [adminNextPath]);

  const handleSwitchGoogleAccount = useCallback(async () => {
    setSwitchBusy(true);
    setLoginErr(null);
    try {
      await api.adminLogout();
    } catch {
      // 로그아웃 실패 여부와 무관하게 Google 계정 선택 화면으로 이동한다.
    } finally {
      window.location.assign(api.googleLoginUrl(adminNextPath));
    }
  }, [adminNextPath]);

  const handleLogout = async () => {
    hasLoadedOverviewRef.current = false;
    try {
      const next = await api.adminLogout();
      setAuth(next);
    } catch {
      setAuth((prev) =>
        prev
          ? { ...prev, authenticated: false, reason: "unauthenticated", user: null }
          : { authenticated: false, configured: true, reason: "unauthenticated", user: null },
      );
    } finally {
      setOverview(null);
      setFeedbackRows([]);
      setSelectedFeedback(null);
      setUsersSummary(null);
      setErrorsSummary(null);
      setUpdatesSummary(null);
    }
  };

  // AdminUsersPanel에 안정된 콜백 참조를 전달해 부모 리렌더 시 무한 재조회가 일어나지 않게 한다.
  const handleUsersUnauthorized = useCallback(() => {
    hasLoadedOverviewRef.current = false;
    setLoginErr("로그인 세션이 만료되었습니다. Google 계정으로 다시 로그인해 주세요.");
    setAuth((prev) =>
      prev
        ? { ...prev, authenticated: false, reason: "unauthenticated", user: null }
        : { authenticated: false, configured: true, reason: "unauthenticated", user: null },
    );
  }, []);

  const handleUsersForbidden = useCallback(() => {
    hasLoadedOverviewRef.current = false;
    setAuthCheckSeq((seq) => seq + 1);
  }, []);

  const handleUsersSummaryChange = useCallback((nextSummary: AdminUserSummary) => {
    setUsersSummary(nextSummary);
    setLastRefreshedAt(Date.now());
  }, []);

  // AdminErrorsPanel에서 집계된 최근 24시간 에러·이상 건수를 상단 탭 배지에 반영한다.
  const handleErrorsSummaryChange = useCallback((nextCounts: AdminErrorLogCounts) => {
    setErrorsSummary(nextCounts);
    setLastRefreshedAt(Date.now());
  }, []);

  // AdminUpdatesPanel의 원격 패치·누락 감시 요약을 상단 탭 배지에 반영한다.
  const handleUpdatesSummaryChange = useCallback((nextSummary: AdminUpdateWatchSummary | null) => {
    setUpdatesSummary(nextSummary);
    setLastRefreshedAt(Date.now());
  }, []);

  const handleOpenFeedback = async (id: string) => {
    setLoadingDetail(true);
    setCopiedCode(false);
    try {
      const detail = await api.adminFeedbackDetail(id);
      setSelectedFeedback(detail);
    } catch (err) {
      showDataError(err);
    } finally {
      setLoadingDetail(false);
    }
  };

  const handleToggleFeedbackStatus = async (row: AdminFeedbackRow) => {
    const nextStatus: AdminFeedbackStatus = row.status === "open" ? "resolved" : "open";
    setUpdatingStatusId(row.id);
    try {
      await api.adminFeedbackUpdateStatus(row.id, nextStatus);
      setFeedbackRows((prev) =>
        prev?.map((item) => (item.id === row.id ? { ...item, status: nextStatus } : item))
          .filter((item) => statusFilter === "all" || item.status === statusFilter) ?? null,
      );
      setSelectedFeedback((prev) =>
        prev && prev.id === row.id ? { ...prev, status: nextStatus } : prev,
      );
      void loadDashboard(true);
    } catch (err) {
      showDataError(err);
    } finally {
      setUpdatingStatusId(null);
    }
  };

  const maxFeature24h = useMemo(
    () => Math.max(1, ...(overview?.features ?? []).map((f) => f.count24h)),
    [overview],
  );

  // ── 인증 확인이 일시 오류로 실패: 잠김이 아니라 연결 오류 (원문 · 자동 재시도 · 다시 확인) ──────
  if (!auth && authCheckErr) {
    return (
      <div className="admin-shell admin-center">
        <div className="admin-auth-card">
          <AdminAuthBrand />
          <div className="admin-locked-box is-conn-error" role="alert">
            <AlertTriangle size={20} color="#fbbf24" />
            <div>
              <strong>관리자 서버에 연결하지 못했습니다</strong>
              <p className="admin-conn-detail">{authCheckErr.message}</p>
              <p>
                {authChecking
                  ? "다시 확인하는 중..."
                  : authCheckErr.retryInSec !== null
                    ? `${authCheckErr.retryInSec}초 뒤 자동으로 다시 확인합니다 (${authCheckErr.attempt + 1}/${ADMIN_AUTH_RETRY_DELAYS_MS.length}).`
                    : "자동 재시도를 모두 마쳤습니다. 아래 버튼으로 다시 확인해 주세요."}
              </p>
            </div>
          </div>
          <button
            type="button"
            className="btn btn-gold"
            disabled={authChecking}
            onClick={() => setAuthCheckSeq((seq) => seq + 1)}
            style={{ width: "100%", justifyContent: "center", minHeight: 42 }}
          >
            <RefreshCw size={15} className={authChecking ? "spin" : undefined} />
            <span>다시 확인</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={onExitAdmin}>
            <ArrowLeft size={14} />
            <span>POB AGENT 메인으로 돌아가기</span>
          </button>
        </div>
      </div>
    );
  }

  // ── 초기 인증 상태 확인 중 ─────────────────────────────────────────────
  if (!auth) {
    return (
      <div className="admin-shell">
        <PobLoadMask variant="fullscreen" label="관리자 세션을 확인하는 중…" />
      </div>
    );
  }

  // ── 미인증 / 권한 없음 / 미구성 로그인 게이트 ──────────────────────────────────────
  if (!auth.authenticated) {
    const isForbidden = auth.reason === "forbidden" && Boolean(auth.user);
    return (
      <div className="admin-shell admin-center">
        <div className="admin-auth-card">
          <AdminAuthBrand />

          {isForbidden && auth.user ? (
            <>
              <div className="admin-locked-box" role="alert">
                <ShieldAlert size={20} color="#f87171" />
                <div>
                  <strong>관리자 권한이 없는 계정입니다</strong>
                  <p>
                    현재 로그인한 계정(<code>{auth.user.email}</code>)에는 관리자 권한이 부여되어 있지 않습니다.
                    관리자 권한이 있는 Google 계정으로 다시 로그인하세요.
                  </p>
                </div>
              </div>
              <div className="admin-auth-account-box">
                {auth.user.avatarUrl ? (
                  <img
                    src={auth.user.avatarUrl}
                    alt=""
                    className="admin-user-avatar"
                    referrerPolicy="no-referrer"
                  />
                ) : (
                  <span className="admin-user-avatar-fallback" aria-hidden="true">
                    {(auth.user.name || auth.user.email || "U").trim().charAt(0).toUpperCase()}
                  </span>
                )}
                <div className="admin-auth-account-meta">
                  <strong>{auth.user.name}</strong>
                  <span>{auth.user.email}</span>
                </div>
              </div>
              {loginErr && <div className="admin-err-inline">{loginErr}</div>}
              <button
                type="button"
                className="btn btn-gold"
                disabled={switchBusy}
                onClick={() => void handleSwitchGoogleAccount()}
                style={{ width: "100%", justifyContent: "center", minHeight: 42 }}
              >
                {switchBusy ? <Loader2 size={15} className="spin" /> : <LogIn size={15} />}
                <span>다른 Google 계정으로 로그인</span>
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={switchBusy}
                onClick={() => void handleLogout()}
              >
                <LogOut size={14} />
                <span>현재 계정 로그아웃</span>
              </button>
            </>
          ) : !auth.configured ? (
            <div className="admin-locked-box">
              <Lock size={20} color="#f87171" />
              <div>
                <strong>Google 로그인이 구성되지 않았습니다</strong>
                <p>
                  서버 환경변수 <code>POB_GOOGLE_CLIENT_ID</code>와 <code>POB_GOOGLE_CLIENT_SECRET</code>이
                  설정되어 있어야 관리자 계정 로그인을 사용할 수 있습니다.
                </p>
              </div>
            </div>
          ) : (
            <div className="admin-login-form">
              <p className="admin-auth-desc">
                관리자 권한이 부여된 Google 계정으로 로그인해 운영 대시보드와 회원 관리에 접근합니다.
              </p>
              {loginErr && <div className="admin-err-inline">{loginErr}</div>}
              <button
                type="button"
                className="btn btn-gold"
                onClick={handleGoogleLogin}
                style={{ width: "100%", justifyContent: "center", minHeight: 42 }}
              >
                <LogIn size={15} />
                <span>Google 계정으로 관리자 로그인</span>
              </button>
            </div>
          )}

          <button type="button" className="btn btn-sm" onClick={onExitAdmin}>
            <ArrowLeft size={14} />
            <span>POB AGENT 메인으로 돌아가기</span>
          </button>
        </div>
      </div>
    );
  }

  // ── 인증 완료: 실시간 운영 대시보드 ───────────────────────────────────
  const rt = overview?.realtime;
  const workerParts = rt ? workerBreakdown(rt) : "";
  const sm = overview?.summary;
  const fc = overview?.feedbackCounts;
  const ec = errorsSummary ?? overview?.errorLogCounts;
  const ecWarnings = ec ? ec.importAnomalies24h + ec.itemErrors24h : 0;
  const uw = updatesSummary;
  const trafficRatio = gameRatio(sm?.poe1Events, sm?.poe2Events);
  const mobilePct = roundedPct(sm?.mobileRatioPct);
  const desktopApp = overview?.desktopApp;
  const desktopPct = roundedPct(sm?.desktopRatioPct ?? desktopApp?.sharePct24h);
  const overlayEvents = desktopApp?.overlayEvents24h;
  const mainEvents = desktopApp?.mainWindowEvents24h;
  const desktopOverlayPct = overlayEvents == null || mainEvents == null
    ? null
    : overlayEvents > 0 ? (overlayEvents / (overlayEvents + mainEvents)) * 100 : 0;
  // 이전 서버의 5xx 집계에는 혼잡 응답이 포함될 수 있어 집계 범위를 함께 표시한다.
  const failed5xx = sm?.failed5xx_24h;
  const legacy5xx = sm?.unexpectedErrors5xx_24h;
  const shown5xx = failed5xx ?? legacy5xx ?? sm?.errors5xx_24h;
  const label5xx =
    failed5xx != null ? "장애 5xx" : legacy5xx != null ? "호버 혼잡 제외 5xx" : "전체 5xx";
  const has5xx = shown5xx != null && shown5xx > 0;
  const rateLimit429 = sm?.rateLimit429_24h;
  const busy503 = sm?.busy503_24h;
  const db = overview?.dbUsage;
  const dbSummary = db?.summary;
  const dbRatio = gameRatio(dbSummary?.poe1Views24h, dbSummary?.poe2Views24h);
  const db304Pct = dbSummary?.fetches24h == null || dbSummary.fetches304_24h == null
    ? null
    : dbSummary.fetches24h > 0 ? (dbSummary.fetches304_24h / dbSummary.fetches24h) * 100 : 0;
  const maxDbSection24h = Math.max(1, ...(db?.sections ?? []).map((s) => s.views24h));
  const dbFirstLabel = db?.firstObservedAt
    ? fmtIsoShort(db.firstObservedAt)
    : null;
  const craft = overview?.craftUsage;
  const craftSummary = craft?.summary;
  const maxCraftAction24h = Math.max(1, ...(craft?.actions ?? []).map((a) => a.count24h));
  const craftFirstLabel = craft?.firstObservedAt ? fmtIsoShort(craft.firstObservedAt) : null;
  const countries = overview?.countries;
  const countrySummary = countries?.summary;
  const countryFirstLabel = countries?.firstObservedAt
    ? fmtIsoShort(countries.firstObservedAt)
    : null;
  const countryMetricsFor = (row: NonNullable<AdminOverview["countries"]>["ranking"][number]) => {
    switch (countryRange) {
      case "today":
        return { uv: row.todayUv, pv: row.todayPv, share: row.sharePctToday };
      case "7d":
        return { uv: row.uv7d, pv: row.pv7d, share: row.sharePct7d };
      case "14d":
        return { uv: row.uv14d, pv: row.pv14d, share: row.sharePct14d };
      default:
        return { uv: row.uv24h, pv: row.pv24h, share: row.sharePct24h };
    }
  };
  const countryRanking = [...(countries?.ranking ?? [])]
    .sort((a, b) => {
      const ma = countryMetricsFor(a);
      const mb = countryMetricsFor(b);
      if (mb.uv !== ma.uv) return mb.uv - ma.uv;
      if (mb.pv !== ma.pv) return mb.pv - ma.pv;
      return b.uv14d - a.uv14d || a.code.localeCompare(b.code);
    })
    .filter((row) => countryMetricsFor(row).uv > 0 || countryRange === "14d");
  const maxCountryUv = Math.max(1, ...countryRanking.map((r) => countryMetricsFor(r).uv));
  const topCountry = countryRanking[0] ?? null;
  const topCountryMetric = topCountry ? countryMetricsFor(topCountry) : null;
  const countryRecentRows = (countries?.recent ?? []).filter(
    (row) => !selectedCountry || row.country === selectedCountry,
  );
  const overseasPct24h = countrySummary?.overseasRatioPct24h;
  const countryRangeLabel =
    countryRange === "today"
      ? "오늘"
      : countryRange === "7d"
        ? "7일"
        : countryRange === "14d"
          ? "14일"
          : "24시간";

  return (
    <div className="admin-shell">
      <div className="admin-topbar">
        <header className="admin-header">
          <div className="admin-header-left">
            <div className="admin-brand-group">
              <PoeBrandEmblem size={18} />
              <strong className="admin-brand-title">{BRAND_NAME}</strong>
              <span className="admin-badge">
                <span className="admin-badge-full">OPS ADMIN</span>
                <span className="admin-badge-short" aria-hidden="true">ADMIN</span>
              </span>
            </div>
            <div className="admin-header-meta">
              {auth.user?.email && (
                <span className="admin-account-chip" title={auth.user.email}>
                  {auth.user.email}
                </span>
              )}
              {lastRefreshedAt && (
                <span className="admin-updated-at">
                  갱신: {new Date(lastRefreshedAt).toLocaleTimeString("ko-KR", { hour12: false })}
                </span>
              )}
            </div>
          </div>
          <div className="admin-header-actions">
            <label
              className={`admin-auto-toggle ${autoRefresh ? "is-on" : ""}`}
              title="30초마다 자동으로 새로고침"
            >
              <input
                type="checkbox"
                checked={autoRefresh}
                onChange={(e) => setAutoRefresh(e.target.checked)}
              />
              <span className="admin-auto-dot" aria-hidden="true" />
              <span className="admin-auto-label-full">30초 자동갱신</span>
              <span className="admin-auto-label-short">30s</span>
            </label>
            <button
              type="button"
              className="btn btn-sm admin-action-btn"
              disabled={loadingData}
              onClick={() => handleRefreshNow(false)}
              title="지금 새로고침"
              aria-label="새로고침"
            >
              <RefreshCw size={13} className={loadingData ? "spin" : undefined} />
              <span className="admin-action-label">새로고침</span>
            </button>
            <button
              type="button"
              className="btn btn-sm admin-action-btn"
              onClick={onExitAdmin}
              title="POB AGENT 서비스로 돌아가기"
              aria-label="서비스로 이동"
            >
              <ArrowLeft size={13} />
              <span className="admin-action-label">서비스</span>
            </button>
            <button
              type="button"
              className="btn btn-sm btn-danger admin-action-btn"
              onClick={() => void handleLogout()}
              title="관리자 로그아웃"
              aria-label="로그아웃"
            >
              <LogOut size={13} />
              <span className="admin-action-label">로그아웃</span>
            </button>
          </div>
        </header>

        <nav className="admin-subnav" aria-label="관리자 메뉴">
          <div className="admin-subnav-inner" ref={subnavInnerRef}>
            <button
              type="button"
              className={`admin-nav-tab ${activePage === "overview" ? "active" : ""}`}
              onClick={() => navigateAdminPage("overview")}
            >
              <Activity size={14} />
              <span>운영 현황</span>
              {fc && fc.open > 0 && <span className="admin-nav-pill is-warn">{fmtNum(fc.open)}</span>}
            </button>
            <button
              type="button"
              className={`admin-nav-tab ${activePage === "users" ? "active" : ""}`}
              onClick={() => navigateAdminPage("users")}
            >
              <Users size={14} />
              <span>유저 관리</span>
              {(usersSummary ?? overview?.userCounts) && (
                <span className="admin-nav-pill">
                  {fmtNum((usersSummary ?? overview?.userCounts)?.total)}명
                </span>
              )}
              {((usersSummary ?? overview?.userCounts)?.suspended ?? 0) > 0 && (
                <span className="admin-nav-pill is-err">
                  정지 {fmtNum((usersSummary ?? overview?.userCounts)?.suspended)}
                </span>
              )}
            </button>
            <button
              type="button"
              className={`admin-nav-tab ${activePage === "errors" ? "active" : ""}`}
              onClick={() => navigateAdminPage("errors")}
            >
              <AlertTriangle size={14} />
              <span>에러 로그</span>
              {ec && ec.serverErrors24h > 0 && (
                <span className="admin-nav-pill is-err">5xx {fmtNum(ec.serverErrors24h)}</span>
              )}
              {ec && ecWarnings > 0 && (
                <span className="admin-nav-pill is-warn">이상 {fmtNum(ecWarnings)}</span>
              )}
              {ec && ec.serverErrors24h === 0 && ecWarnings === 0 && ec.total24h > 0 && (
                <span className="admin-nav-pill">{fmtNum(ec.total24h)}</span>
              )}
            </button>
            <button
              type="button"
              className={`admin-nav-tab ${activePage === "updates" ? "active" : ""}`}
              onClick={() => navigateAdminPage("updates")}
            >
              <Radar size={14} />
              <span>패치·데이터 감시</span>
              {uw && uw.newAlertCount > 0 && (
                <span className="admin-nav-pill is-warn">신규 {fmtNum(uw.newAlertCount)}</span>
              )}
              {uw && uw.newAlertCount === 0 && uw.status === "error" && (
                <span className="admin-nav-pill is-err">오류</span>
              )}
              {uw && uw.newAlertCount === 0 && uw.status === "attention" && uw.attentionCount > 0 && (
                <span className="admin-nav-pill is-warn">확인 {fmtNum(uw.attentionCount)}</span>
              )}
              {uw && uw.status === "ok" && (
                <span className="admin-nav-pill is-ok">정상</span>
              )}
            </button>
          </div>
        </nav>
      </div>

      <main className="admin-main">
        {(auth.user?.email || lastRefreshedAt) && (
          <div className="admin-mobile-meta">
            {auth.user?.email && (
              <span className="admin-mobile-meta-email" title={auth.user.email}>
                {auth.user.email}
              </span>
            )}
            {lastRefreshedAt && (
              <span className="admin-mobile-meta-time">
                갱신 {new Date(lastRefreshedAt).toLocaleTimeString("ko-KR", { hour12: false })}
              </span>
            )}
          </div>
        )}
        {dataErr && (
          <div className="admin-err-banner">
            <AlertTriangle size={15} />
            <span>{dataErr}</span>
          </div>
        )}

        {activePage === "users" ? (
          <AdminUsersPanel
            refreshSeq={usersRefreshSeq}
            currentAdminUserId={auth.user?.id ?? null}
            onUnauthorized={handleUsersUnauthorized}
            onForbidden={handleUsersForbidden}
            onError={showDataError}
            onSummaryChange={handleUsersSummaryChange}
          />
        ) : activePage === "errors" ? (
          <AdminErrorsPanel
            refreshSeq={errorsRefreshSeq}
            onUnauthorized={handleUsersUnauthorized}
            onForbidden={handleUsersForbidden}
            onError={showDataError}
            onSummaryChange={handleErrorsSummaryChange}
          />
        ) : activePage === "updates" ? (
          <AdminUpdatesPanel
            refreshSeq={updatesRefreshSeq}
            onUnauthorized={handleUsersUnauthorized}
            onForbidden={handleUsersForbidden}
            onError={showDataError}
            onSummaryChange={handleUpdatesSummaryChange}
          />
        ) : (
          <>
            {/* 1. 핵심 실시간 KPI 6카드 */}
        <section className="admin-kpi-grid">
          <div className="admin-kpi-card is-accent">
            <div className="admin-kpi-head">
              <span>현재 활성 접속 (5분)</span>
              <Activity size={15} />
            </div>
            <strong className="admin-kpi-val gold">{fmtNum(rt?.activeVisitors5m)}</strong>
            <span className="admin-kpi-sub">일일 솔트 해시 UV 기준</span>
          </div>

          <div className="admin-kpi-card">
            <div className="admin-kpi-head">
              <span>오늘 방문자 (UV / PV)</span>
              <Users size={15} />
            </div>
            <strong className="admin-kpi-val">
              {fmtNum(sm?.todayUv)} <small>/ {fmtNum(sm?.todayPv)}</small>
            </strong>
            <span className="admin-kpi-sub">UTC 오늘 누적 · JS 검증 · 봇 제외</span>
          </div>

          <div className="admin-kpi-card">
            <div className="admin-kpi-head">
              <span>최근 24시간 · 7일 UV</span>
              <Eye size={15} />
            </div>
            <strong className="admin-kpi-val">
              {fmtNum(sm?.uv24h)} <small>· 7일 {fmtNum(sm?.uv7d)}</small>
            </strong>
            <span className="admin-kpi-sub">
              24h PV {fmtNum(sm?.pv24h)} · 7일 PV {fmtNum(sm?.pv7d)}
            </span>
          </div>

          <div className="admin-kpi-card">
            <div className="admin-kpi-head">
              <span>접속 환경 (24h)</span>
              <Smartphone size={15} />
            </div>
            <strong className="admin-kpi-val">
              모바일 {fmtPct(mobilePct, 0)} <small>· PC {fmtPct(mobilePct == null ? null : 100 - mobilePct, 0)}</small>
            </strong>
            <div className="admin-ratio-bar">
              {mobilePct != null && <div className="bar-a" style={{ width: `${mobilePct}%` }} />}
            </div>
            <span className="admin-kpi-sub">
              데스크톱 앱 {fmtPct(desktopPct, 0)} · 24h {fmtNum(desktopApp?.uv24h)}명 (5분{" "}
              {fmtNum(desktopApp?.activeVisitors5m)}명)
            </span>
          </div>

          <div className="admin-kpi-card">
            <div className="admin-kpi-head">
              <span>PoE 2 vs PoE 1 비중 (24h)</span>
              <Cpu size={15} />
            </div>
            <strong className="admin-kpi-val">
              PoE2 {fmtPct(trafficRatio?.poe2Pct, 0)} <small>· PoE1 {fmtPct(trafficRatio?.poe1Pct, 0)}</small>
            </strong>
            <div className="admin-ratio-bar">
              {trafficRatio && <div className="bar-poe2" style={{ width: `${trafficRatio.poe2Pct}%` }} />}
            </div>
          </div>

          <div
            className={`admin-kpi-card ${has5xx || (rateLimit429 != null && rateLimit429 > 20) ? "is-warn" : ""}`}
          >
            <div className="admin-kpi-head">
              <span>요청 오류 · 혼잡 (24h)</span>
              <AlertTriangle size={15} />
            </div>
            <strong className="admin-kpi-val">
              <span className={has5xx ? (failed5xx != null ? "tone-err" : "tone-warn") : undefined}>
                {fmtNum(shown5xx)}
              </span>{" "}
              <small>{label5xx}</small>
            </strong>
            <span className="admin-kpi-sub">
              <span className={busy503 != null && busy503 > 0 ? "tone-warn" : undefined}>
                전체 혼잡 503 {fmtNum(busy503)}
              </span>
              {" · "}호버 {fmtNum(sm?.hoverBusy503_24h)} · 번역 {fmtNum(sm?.translateBusy503_24h)}
            </span>
            <span className="admin-kpi-sub">
              <span className={rateLimit429 != null && rateLimit429 > 0 ? "tone-warn" : undefined}>
                429 제한 {fmtNum(rateLimit429)}
              </span>
              {" · "}미처리 제보 {fmtNum(fc?.open)}건
            </span>
          </div>
        </section>

        {/* 2. 서버 · 엔진 실시간 헬스 스트립 */}
        <section className="admin-panel admin-health-bar">
          <div className="admin-health-item">
            <Server size={14} color="var(--gold)" />
            <span>엔진</span>
            {(["poe1", "poe2"] as const).map((game) => {
              const online = rt?.games?.[game];
              return (
                <strong key={game} className={online == null ? "tone-muted" : online ? "tone-good" : "tone-err"}>
                  {game === "poe1" ? "PoE1" : "PoE2"} {online == null ? "-" : online ? "ON" : "OFF"}
                </strong>
              );
            })}
          </div>
          <div className="admin-health-item" title={workerHint(rt)} style={{ cursor: "help" }}>
            <span>상주 워커(캐시)</span>
            <strong>
              {fmtNum(rt?.liveEngines)} / {fmtNum(rt?.maxLiveEngines)}
            </strong>
            {workerParts && <span className="tone-muted">{workerParts}</span>}
          </div>
          <div className="admin-health-item">
            <span>영속 세션</span>
            <strong>{fmtNum(rt?.persistedSessions)}</strong>
          </div>
          <div className="admin-health-item">
            <span>추천 큐</span>
            <strong>
              실행 {fmtNum(rt?.recommendRunning)} · 대기 {fmtNum(rt?.recommendQueued)}
            </strong>
          </div>
          <div className="admin-health-item">
            <span>RSS 메모리</span>
            <strong>{rt?.memoryRssMb != null ? `${Math.round(rt.memoryRssMb)} MB` : "-"}</strong>
          </div>
          <div className="admin-health-item">
            <span>업타임</span>
            <strong>{rt ? fmtUptime(rt.uptimeSec) : "-"}</strong>
          </div>
          {rt?.poe2Revision && (
            <div className="admin-health-item">
              <span>PoE2 SHA</span>
              <code>{rt.poe2Revision.slice(0, 10)}</code>
            </div>
          )}
          {overview?.bots && (
            <div
              className="admin-health-item"
              title={`Googlebot·Bingbot·Yeti·AI 크롤러 및 비브라우저 HTML 스캐너는 방문자·국가·모바일·DB 통계에서 자동 제외됩니다 (오늘 ${fmtNum(overview.bots.today)}건 · 7일 ${fmtNum(overview.bots.hits7d)}건)`}
              style={{ cursor: "help" }}
            >
              <span>봇 · 스캐너 제외 (24h)</span>
              <strong>{fmtNum(overview.bots.hits24h)}건</strong>
              <span className="tone-muted">
                페이지 {fmtNum(overview.bots.pageviews24h)} · DB{" "}
                {fmtNum(overview.bots.dbViews24h + overview.bots.dbFetches24h)}
              </span>
            </div>
          )}
        </section>

        {/* 3. 트래픽 추이 차트 + 기능별 사용량 */}
        <section className="admin-grid-2">
          <div className="admin-panel">
            <div className="admin-panel-head">
              <h3>방문자 · 페이지뷰 추이</h3>
              <div className="admin-seg">
                <button
                  type="button"
                  className={chartMode === "hourly" ? "active" : ""}
                  onClick={() => setChartMode("hourly")}
                >
                  24시간 (시간별)
                </button>
                <button
                  type="button"
                  className={chartMode === "daily" ? "active" : ""}
                  onClick={() => setChartMode("daily")}
                >
                  14일 (일별)
                </button>
              </div>
            </div>
            <TrafficSvgChart
              points={chartMode === "hourly" ? overview?.hourly ?? [] : overview?.daily ?? []}
              mode={chartMode}
            />
            {overview?.engagement && <AdminEngagementPanel usage={overview.engagement} />}
          </div>

          <div className="admin-panel">
            <div className="admin-panel-head">
              <h3>기능별 실행 횟수 · 이용자 수</h3>
            </div>
            <div className="admin-usage-columns admin-subpanel-note">
              <span>기능 · 막대는 24시간 실행량</span>
              <span>24시간 건 / UV</span>
              <span>7일 건 / UV</span>
            </div>
            <div className="admin-feature-list">
              {(overview?.features ?? []).length === 0 ? (
                <div className="admin-empty-box">아직 기록된 기능 이벤트가 없습니다.</div>
              ) : (
                (overview?.features ?? []).map((f) => {
                  const pct = Math.round((f.count24h / maxFeature24h) * 100);
                  return (
                    <div key={f.name} className="admin-feature-row">
                      <div className="admin-usage-columns">
                        <span>{FEATURE_LABELS[f.name] ?? f.name}</span>
                        <span>{fmtNum(f.count24h)} / <b>{fmtNum(f.uv24h)}</b></span>
                        <span>{fmtNum(f.count7d)} / <b>{fmtNum(f.uv7d)}</b></span>
                      </div>
                      <div className="admin-feature-track">
                        <div className="admin-feature-fill" style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  );
                })
              )}
            </div>
            <div className="admin-subpanel-note">
              UV는 기능별로 같은 날의 중복 사용을 한 번만 세며, 한국시간 오전 9시에 새로 집계합니다.
            </div>
          </div>
        </section>

        {/* 3.2. 데스크톱 앱(Windows 네이티브) 접속 현황 */}
        <section className="admin-panel admin-desktop-panel">
          <div className="admin-panel-head">
            <div className="admin-fb-title">
              <Monitor size={15} color="var(--gold)" />
              <h3>Windows 데스크톱 앱 접속 현황 (POB AGENT Desktop)</h3>
              <span className="admin-pill tone-gold">
                실시간 5분 {fmtNum(desktopApp?.activeVisitors5m)}명
              </span>
            </div>
            <span className="admin-subpanel-note">
              User-Agent (`POB-AGENT-Desktop`) · 업데이트 확인 · 오버레이 API 기준 자동 판별
            </span>
          </div>

          <div className="admin-db-kpi-grid">
            <div className="admin-db-kpi">
              <span>앱 순방문자 (오늘 / 24h / 7일)</span>
              <strong className="gold">
                {fmtNum(desktopApp?.uv24h)}{" "}
                <small>
                  명 (전체 {fmtPct(desktopApp?.sharePct24h)})
                </small>
              </strong>
              <small>
                오늘 {fmtNum(desktopApp?.todayUv)}명 · 7일 {fmtNum(desktopApp?.uv7d)}명
              </small>
            </div>

            <div className="admin-db-kpi">
              <span>웹 설치 파일 다운로드 (.exe)</span>
              <strong>
                {fmtNum(desktopApp?.downloads24h)}{" "}
                <small>
                  건 (24h · {fmtNum(desktopApp?.downloadUv24h)}명)
                </small>
              </strong>
              <small>
                오늘 {fmtNum(desktopApp?.downloadsToday)}건 · 7일{" "}
                {fmtNum(desktopApp?.downloads7d)}건 ({fmtNum(desktopApp?.downloadUv7d)}명)
              </small>
            </div>

            <div className="admin-db-kpi">
              <span>앱 요청 · 표면 비중 (24h)</span>
              <strong>
                {fmtNum(desktopApp?.events24h)}{" "}
                <small>건 · 7일 {fmtNum(desktopApp?.events7d)}건</small>
              </strong>
              <small>
                오버레이 {fmtNum(overlayEvents)}건 ({fmtPct(desktopOverlayPct, 0)}) ·
                앱 본창 {fmtNum(mainEvents)}건
              </small>
            </div>

            <div className="admin-db-kpi">
              <span>연동 기기 (Google 로그인)</span>
              <strong>
                {fmtNum(desktopApp?.pairedDevicesActive24h)}{" "}
                <small>/ 전체 {fmtNum(desktopApp?.pairedDevicesTotal)}대</small>
              </strong>
              <small>
                최근 7일 활성 기기 {fmtNum(desktopApp?.pairedDevicesActive7d)}대
              </small>
            </div>

            <div className="admin-db-kpi">
              <span>활성 앱 버전 분포 (24h)</span>
              {(desktopApp?.versions ?? []).length === 0 ? (
                <small>수집된 앱 버전 기록이 아직 없습니다.</small>
              ) : (
                <div className="admin-desktop-versions">
                  {(desktopApp?.versions ?? []).slice(0, 4).map((v) => (
                    <span key={v.version} className="admin-client-pill is-desktop-app">
                      v{v.version} · {fmtNum(v.uv24h)}명 ({fmtNum(v.events24h)}건)
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="admin-subpanel">
            <div className="admin-subpanel-head">
              <h4>최근 데스크톱 앱 접속 기록</h4>
              <span className="admin-subpanel-note">
                최근 {fmtNum(desktopApp?.recent?.length)}건 (오버레이 · 앱 본창 통합)
              </span>
            </div>
            {(desktopApp?.recent ?? []).length === 0 ? (
              <div className="admin-empty-box">
                아직 데스크톱 앱으로 접속된 기록이 없습니다. 앱 실행 후 로그인·시세 검색·창 열기를
                수행하면 실시간으로 집계됩니다.
              </div>
            ) : (
              <div className="admin-desktop-recent-table">
                <div className="admin-desktop-recent-row is-head">
                  <span>시각</span>
                  <span>클라이언트</span>
                  <span>버전</span>
                  <span>활동</span>
                  <span>게임</span>
                  <span>국가</span>
                </div>
                {(desktopApp?.recent ?? []).slice(0, 20).map((ev, idx) => {
                  const evMs = ev.occurredAt ? Date.parse(ev.occurredAt) : NaN;
                  const badge =
                    ev.surface === "app"
                      ? { label: "앱 본창", cls: "is-desktop-app" }
                      : { label: "앱 오버레이", cls: "is-desktop-overlay" };
                  return (
                    <div
                      key={`${ev.occurredAt ?? "ts"}-${ev.surface}-${idx}`}
                      className="admin-desktop-recent-row"
                    >
                      <span
                        className="tone-muted"
                        title={ev.occurredAt ? fmtIsoShort(ev.occurredAt) : undefined}
                      >
                        {fmtIsoTime(ev.occurredAt)}
                        {Number.isFinite(evMs) && (
                          <small className="admin-country-rel">
                            {" "}
                            {formatRelativeTime(evMs, true)}
                          </small>
                        )}
                      </span>
                      <span>
                        <span className={`admin-client-pill ${badge.cls}`}>{badge.label}</span>
                      </span>
                      <span className="tone-muted">
                        {ev.version ? `v${ev.version}` : "-"}
                      </span>
                      <span>{COUNTRY_ACTION_LABELS[ev.action] ?? ev.action}</span>
                      <span>
                        {ev.game ? (
                          <span className={`pill game-${ev.game}`}>
                            {ev.game === "poe2" ? "PoE2" : "PoE1"}
                          </span>
                        ) : (
                          <span className="tone-muted">-</span>
                        )}
                      </span>
                      <span className="tone-muted">{ev.country || "-"}</span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </section>

        {/* 3.5. 국가별 접속 기록 (Cloudflare GeoIP) */}
        <section className="admin-panel admin-country-panel">
          <div className="admin-panel-head">
            <div className="admin-fb-title">
              <Globe size={15} color="var(--gold)" />
              <h3>국가별 접속 기록 (Cloudflare GeoIP)</h3>
              <span className="admin-db-since">
                {countryFirstLabel
                  ? `수집 시작: ${countryFirstLabel} · 최근 14일 보존 · 봇 제외`
                  : "Cloudflare 경유 접속부터 자동 집계됩니다 (봇 제외)"}
              </span>
            </div>
            <div className="admin-seg">
              {(
                [
                  ["today", "오늘"],
                  ["24h", "24시간"],
                  ["7d", "7일"],
                  ["14d", "14일"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className={countryRange === key ? "active" : ""}
                  onClick={() => setCountryRange(key)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div className="admin-db-kpi-grid">
            <div className="admin-db-kpi">
              <span>접속 국가 수 (24h / 7d)</span>
              <strong>
                {fmtNum(countrySummary?.countries24h)}개국{" "}
                <small>/ 7일 {fmtNum(countrySummary?.countries7d)}개국</small>
              </strong>
              <small>
                5분 활성 {fmtNum(countrySummary?.activeCountries5m)}개국 · 14일{" "}
                {fmtNum(countrySummary?.countries14d)}개국
              </small>
            </div>
            <div className="admin-db-kpi">
              <span>해외 접속 비중 (24h)</span>
              <strong>
                해외 {fmtPct(overseasPct24h)}{" "}
                <small>· 한국 {fmtPct(overseasPct24h == null ? null : 100 - overseasPct24h)}</small>
              </strong>
              <div className="admin-ratio-bar">
                {overseasPct24h != null && (
                  <div className="bar-poe2" style={{ width: `${roundedPct(overseasPct24h)}%` }} />
                )}
              </div>
              <small>
                7일 해외 {fmtPct(countrySummary?.overseasRatioPct7d)} (KR 제외 기준)
              </small>
            </div>
            <div className="admin-db-kpi">
              <span>최다 접속 국가 ({countryRangeLabel})</span>
              <strong>
                {topCountry ? (
                  <>
                    {countryNameKo(topCountry.code)}{" "}
                    <small>({topCountry.code})</small>
                  </>
                ) : (
                  "-"
                )}
              </strong>
              <small>
                {topCountry && topCountryMetric
                  ? `UV ${fmtNum(topCountryMetric.uv)} · 점유율 ${fmtPct(topCountryMetric.share)}`
                  : "수집된 국가 데이터 대기 중"}
              </small>
            </div>
            <div className="admin-db-kpi">
              <span>국가 식별 UV (24h)</span>
              <strong>
                {fmtNum(countrySummary?.trackedUv24h)}{" "}
                <small>/ 전체 {fmtNum(sm?.uv24h)}</small>
              </strong>
              <small>
                오늘 {fmtNum(countrySummary?.trackedUvToday)} · 7일{" "}
                {fmtNum(countrySummary?.trackedUv7d)} (로컬·이전 기록 미분류)
              </small>
            </div>
          </div>

          <div className="admin-grid-2">
            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>국가별 접속 순위 ({countryRangeLabel})</h4>
                <span className="admin-subpanel-note">
                  행 클릭 시 우측 접속 기록 필터링
                </span>
              </div>
              {countryRanking.length === 0 ? (
                <div className="admin-empty-box">
                  아직 수집된 국가별 접속 통계가 없습니다. Cloudflare 프록시(CF-IPCountry) 경유 요청부터 자동 집계됩니다.
                </div>
              ) : (
                <div className="admin-country-rank-list">
                  {countryRanking.map((row, idx) => {
                    const metric = countryMetricsFor(row);
                    const pct = Math.max(2, Math.round((metric.uv / maxCountryUv) * 100));
                    const isSelected = selectedCountry === row.code;
                    const lastMs = row.lastSeenAt ? Date.parse(row.lastSeenAt) : NaN;
                    return (
                      <button
                        key={row.code}
                        type="button"
                        className={`admin-country-rank-row ${isSelected ? "is-selected" : ""}`}
                        onClick={() =>
                          setSelectedCountry((prev) => (prev === row.code ? null : row.code))
                        }
                      >
                        <div className="admin-country-rank-top">
                          <span className="admin-country-rank-left">
                            <span className="rank">{idx + 1}</span>
                            <span className="admin-country-code-pill">{row.code}</span>
                            <strong className="admin-country-name">{countryNameKo(row.code)}</strong>
                            {row.active5m > 0 && (
                              <span
                                className="admin-country-live-pill"
                                title={`최근 5분 활성 UV ${row.active5m}`}
                              >
                                <span className="admin-country-live-dot" />
                                {fmtNum(row.active5m)}
                              </span>
                            )}
                          </span>
                          <span className="admin-country-rank-right">
                            <strong>UV {fmtNum(metric.uv)}</strong>
                            <small>
                              PV {fmtNum(metric.pv)} · {fmtPct(metric.share)}
                            </small>
                          </span>
                        </div>
                        <div className="admin-feature-track">
                          <div
                            className={`admin-feature-fill ${row.code === "KR" ? "" : "is-db"}`}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <div className="admin-db-sec-sub">
                          <span>
                            24h PoE2 {fmtNum(row.poe2Events24h)} · PoE1 {fmtNum(row.poe1Events24h)}
                          </span>
                          <span>
                            최근 접속 {Number.isFinite(lastMs) ? formatRelativeTime(lastMs, true) : "-"}
                          </span>
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>
                  최근 국가별 접속 기록
                  {selectedCountry && (
                    <button
                      type="button"
                      className="admin-country-filter-chip"
                      onClick={() => setSelectedCountry(null)}
                      title="국가 필터 해제"
                    >
                      {selectedCountry} {countryNameKo(selectedCountry)} ×
                    </button>
                  )}
                </h4>
                <span className="admin-subpanel-note">
                  최근 {fmtNum(countryRecentRows.length)}건 (익명 이벤트 · IP 미저장)
                </span>
              </div>
              {countryRecentRows.length === 0 ? (
                <div className="admin-empty-box">
                  {selectedCountry
                    ? `${countryNameKo(selectedCountry)}(${selectedCountry})의 최근 기록이 현재 목록에 없습니다.`
                    : "아직 수집된 국가별 접속 기록이 없습니다."}
                </div>
              ) : (
                <div className="admin-country-recent-table">
                  <div className="admin-country-recent-row is-head">
                    <span>시각</span>
                    <span>국가</span>
                    <span>활동</span>
                    <span>게임</span>
                    <span>기기</span>
                  </div>
                  {countryRecentRows.map((ev, idx) => {
                    const evMs = ev.occurredAt ? Date.parse(ev.occurredAt) : NaN;
                    return (
                      <div
                        key={`${ev.occurredAt ?? "ts"}-${ev.country}-${idx}`}
                        className="admin-country-recent-row"
                      >
                        <span
                          className="tone-muted"
                          title={ev.occurredAt ? fmtIsoShort(ev.occurredAt) : undefined}
                        >
                          {fmtIsoTime(ev.occurredAt)}
                          {Number.isFinite(evMs) && (
                            <small className="admin-country-rel">
                              {" "}
                              {formatRelativeTime(evMs, true)}
                            </small>
                          )}
                        </span>
                        <span className="admin-country-recent-geo">
                          <span className="admin-country-code-pill is-sm">{ev.country}</span>
                          <span>{countryNameKo(ev.country)}</span>
                        </span>
                        <span>{COUNTRY_ACTION_LABELS[ev.action] ?? ev.action}</span>
                        <span>
                          {ev.game ? (
                            <span className={`pill game-${ev.game}`}>
                              {ev.game === "poe2" ? "PoE2" : "PoE1"}
                            </span>
                          ) : (
                            <span className="tone-muted">-</span>
                          )}
                        </span>
                        <span>
                          {(() => {
                            const badge = formatClientKindBadge(ev.clientKind, ev.mobile);
                            return (
                              <span className={`admin-client-pill ${badge.cls}`}>
                                {badge.label}
                              </span>
                            );
                          })()}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </section>

        {/* 4. DB 조회 현황 (브라우저 화면 조회 · 서버 API 관측 분리) */}
        <section className="admin-panel admin-db-panel">
          <div className="admin-panel-head">
            <div className="admin-fb-title">
              <Database size={15} color="var(--gold)" />
              <h3>DB 조회 현황 (화면 조회 · 서버 API 분리)</h3>
              <span className="admin-db-since">
                {dbFirstLabel
                  ? `수집 시작: ${dbFirstLabel} (이전 구간 미수집)`
                  : "아직 수집된 DB 조회 내역이 없습니다"}
              </span>
            </div>
            <div className="admin-seg">
              <button
                type="button"
                className={dbChartMode === "hourly" ? "active" : ""}
                onClick={() => setDbChartMode("hourly")}
              >
                24시간 (시간별)
              </button>
              <button
                type="button"
                className={dbChartMode === "daily" ? "active" : ""}
                onClick={() => setDbChartMode("daily")}
              >
                14일 (일별)
              </button>
            </div>
          </div>

          <div className="admin-db-kpi-grid">
            <div className="admin-db-kpi">
              <span>오늘 DB 조회 (PV / UV)</span>
              <strong>
                {fmtNum(dbSummary?.todayViews)} <small>/ {fmtNum(dbSummary?.todayUv)}</small>
              </strong>
              <small>UTC 오늘 · 호버 제외 화면 진입</small>
            </div>
            <div className="admin-db-kpi">
              <span>최근 24시간 화면 조회</span>
              <strong>
                {fmtNum(dbSummary?.views24h)} <small>· UV {fmtNum(dbSummary?.uv24h)}</small>
              </strong>
              <small>
                목록 {fmtNum(dbSummary?.list24h)} · 상세 {fmtNum(dbSummary?.detail24h)} · 7일{" "}
                {fmtNum(dbSummary?.views7d)}
              </small>
            </div>
            <div className="admin-db-kpi">
              <span>DB 게임 비중 (24h)</span>
              <strong>
                PoE2 {fmtPct(dbRatio?.poe2Pct, 0)} <small>· PoE1 {fmtPct(dbRatio?.poe1Pct, 0)}</small>
              </strong>
              <div className="admin-ratio-bar">
                {dbRatio && <div className="bar-poe2" style={{ width: `${dbRatio.poe2Pct}%` }} />}
              </div>
            </div>
            <div className="admin-db-kpi">
              <span>서버 DB API 요청 (24h)</span>
              <strong>
                {fmtNum(dbSummary?.fetches24h)} <small>· 304 캐시 {fmtPct(db304Pct, 0)}</small>
              </strong>
              <small>
                7일 {fmtNum(dbSummary?.fetches7d)} · GET 방문자 중 비컨 미수신(참고){" "}
                {fmtPct(dbSummary?.beaconMissPct24h)}
              </small>
            </div>
          </div>

          <div className="admin-grid-2">
            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>DB 조회 추이</h4>
                <span className="admin-subpanel-note">
                  브라우저 보고 기준 (패시브·캐시 이동 포함)
                </span>
              </div>
              <DbUsageSvgChart
                points={dbChartMode === "hourly" ? db?.hourly ?? [] : db?.daily ?? []}
                mode={dbChartMode}
              />
            </div>

            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>분류별 DB 조회 (24h / 7d)</h4>
                <span className="admin-subpanel-note">목록 · 상세 · PoE2/PoE1</span>
              </div>
              <div className="admin-feature-list">
                {(db?.sections ?? []).length === 0 ? (
                  <div className="admin-empty-box">분류별 DB 집계 대기 중입니다.</div>
                ) : (
                  (db?.sections ?? []).map((sec) => {
                    const pct = Math.round((sec.views24h / maxDbSection24h) * 100);
                    return (
                      <div key={sec.section} className="admin-feature-row">
                        <div className="admin-feature-meta">
                          <span>{DB_SECTION_LABELS[sec.section] ?? sec.section}</span>
                          <strong>
                            {fmtNum(sec.views24h)}{" "}
                            <small>
                              (목록 {fmtNum(sec.list24h)} · 상세 {fmtNum(sec.detail24h)}) / 7일{" "}
                              {fmtNum(sec.views7d)}
                            </small>
                          </strong>
                        </div>
                        <div className="admin-feature-track">
                          <div className="admin-feature-fill is-db" style={{ width: `${pct}%` }} />
                        </div>
                        <div className="admin-db-sec-sub">
                          <span>UV {fmtNum(sec.uv24h)}</span>
                          <span>
                            PoE2 {fmtNum(sec.poe2Views24h)} · PoE1 {fmtNum(sec.poe1Views24h)}
                          </span>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          </div>

          <div className="admin-grid-2">
            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>인기 DB 상세 항목 Top 10 (최근 7일)</h4>
                <span className="admin-subpanel-note">정적 번들 검증 ID만 집계</span>
              </div>
              {(db?.topItems ?? []).length === 0 ? (
                <div className="admin-empty-box">아직 집계된 인기 상세 항목이 없습니다.</div>
              ) : (
                <ol className="admin-db-top-list">
                  {(db?.topItems ?? []).map((item, idx) => (
                    <li key={`${item.game}:${item.section}:${item.id}`}>
                      <span className="rank">{idx + 1}</span>
                      <span className={`pill game-${item.game}`}>
                        {item.game === "poe2" ? "PoE2" : "PoE1"}
                      </span>
                      <span className="pill sec">
                        {DB_SECTION_LABELS[item.section] ?? item.section}
                      </span>
                      <span className="name">
                        <strong>{item.nameKo || item.name}</strong>
                        {item.nameKo && item.nameKo !== item.name && <small>{item.name}</small>}
                      </span>
                      <span className="cnt">
                        <b>{fmtNum(item.views7d)}</b>
                        <small>24h {fmtNum(item.views24h)}</small>
                      </span>
                    </li>
                  ))}
                </ol>
              )}
            </div>

            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>서버 DB API 관측 (GET 200·304)</h4>
                <span className="admin-subpanel-note">브라우저 5분 캐시 히트 제외</span>
              </div>
              {(db?.fetches ?? []).length === 0 ? (
                <div className="admin-empty-box">아직 서버 DB API 요청이 없습니다.</div>
              ) : (
                <div className="admin-db-fetch-table">
                  <div className="admin-db-fetch-row is-head">
                    <span>자원</span>
                    <span>24h</span>
                    <span>304</span>
                    <span>7일</span>
                    <span>PoE2/1</span>
                  </div>
                  {(db?.fetches ?? []).map((row) => (
                    <div key={row.resource} className="admin-db-fetch-row">
                      <span>{DB_FETCH_LABELS[row.resource] ?? row.resource}</span>
                      <strong>{fmtNum(row.count24h)}</strong>
                      <span className="tone-muted">{fmtNum(row.notModified24h)}</span>
                      <span>{fmtNum(row.count7d)}</span>
                      <span className="tone-muted">
                        {fmtNum(row.poe2Count24h)}/{fmtNum(row.poe1Count24h)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </section>

        {/* 4.5. 크래프팅 매니저(/craft) 사용 추이 */}
        <section className="admin-panel admin-db-panel">
          <div className="admin-panel-head">
            <div className="admin-fb-title">
              <Hammer size={15} color="var(--gold)" />
              <h3>크래프팅 매니저 사용 추이 (/craft)</h3>
              <span className="admin-pill tone-gold">
                실시간 5분 {fmtNum(craftSummary?.activeVisitors5m)}명
              </span>
              <span className="admin-db-since">
                {craftFirstLabel
                  ? `수집 시작: ${craftFirstLabel} · 최근 14일 보존 · 봇 제외`
                  : "크래프팅 페이지 방문 및 제작 실행부터 자동 집계됩니다"}
              </span>
            </div>
            <div className="admin-seg">
              <button
                type="button"
                className={craftChartMode === "hourly" ? "active" : ""}
                onClick={() => setCraftChartMode("hourly")}
              >
                24시간 (시간별)
              </button>
              <button
                type="button"
                className={craftChartMode === "daily" ? "active" : ""}
                onClick={() => setCraftChartMode("daily")}
              >
                14일 (일별)
              </button>
            </div>
          </div>

          <div className="admin-db-kpi-grid">
            <div className="admin-db-kpi">
              <span>오늘 크래프팅 방문 (PV / UV)</span>
              <strong>
                {fmtNum(craftSummary?.todayVisits)}{" "}
                <small>/ {fmtNum(craftSummary?.todayUv)}명</small>
              </strong>
              <small>UTC 오늘 · 제작 실행 {fmtNum(craftSummary?.todayActions)}회</small>
            </div>
            <div className="admin-db-kpi">
              <span>최근 24시간 방문 · UV</span>
              <strong>
                {fmtNum(craftSummary?.visits24h)}{" "}
                <small>· UV {fmtNum(craftSummary?.uv24h)}명</small>
              </strong>
              <small>
                7일 방문 {fmtNum(craftSummary?.visits7d)} · UV {fmtNum(craftSummary?.uv7d)}명 · 모바일{" "}
                {fmtPct(craftSummary?.mobileRatioPct24h)}
              </small>
            </div>
            <div className="admin-db-kpi">
              <span>24시간 제작 실행 (훼손 포함)</span>
              <strong className="gold">
                {fmtNum(craftSummary?.actions24h)}{" "}
                <small>회 · 7일 {fmtNum(craftSummary?.actions7d)}회</small>
              </strong>
              <small>
                훼손 제작·공개 24h {fmtNum(craftSummary?.desecrate24h)}회 · 7일{" "}
                {fmtNum(craftSummary?.desecrate7d)}회
              </small>
            </div>
            <div className="admin-db-kpi">
              <span>시뮬레이션 · 아이템 연동 (24h)</span>
              <strong>
                시뮬 {fmtNum(craftSummary?.simulations24h)}{" "}
                <small>· 반입 {fmtNum(craftSummary?.imports24h)}건</small>
              </strong>
              <small>
                7일 자동굴림·MC {fmtNum(craftSummary?.simulations7d)}회 · 반입{" "}
                {fmtNum(craftSummary?.imports7d)}건
              </small>
            </div>
          </div>

          <div className="admin-grid-2">
            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>크래프팅 방문 · 제작 실행 추이</h4>
                <span className="admin-subpanel-note">
                  연타 배치 합산 · 페이지 진입 비컨 통합
                </span>
              </div>
              <CraftUsageSvgChart
                points={craftChartMode === "hourly" ? craft?.hourly ?? [] : craft?.daily ?? []}
                mode={craftChartMode}
              />
            </div>

            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>크래프팅 기능별 사용량 (24h / 7d)</h4>
                <span className="admin-subpanel-note">실행 횟수 · 24h 순방문자(UV)</span>
              </div>
              <div className="admin-feature-list">
                {(craft?.actions ?? []).length === 0 ? (
                  <div className="admin-empty-box">아직 집계된 크래프팅 실행 내역이 없습니다.</div>
                ) : (
                  (craft?.actions ?? []).map((act) => {
                    const pct = Math.round((act.count24h / maxCraftAction24h) * 100);
                    return (
                      <div key={act.event} className="admin-feature-row">
                        <div className="admin-feature-meta">
                          <span>{CRAFT_ACTION_LABELS[act.event] ?? act.event}</span>
                          <strong>
                            {fmtNum(act.count24h)}{" "}
                            <small>
                              (UV {fmtNum(act.uv24h)}) / 7일 {fmtNum(act.count7d)}
                            </small>
                          </strong>
                        </div>
                        <div className="admin-feature-track">
                          <div className="admin-feature-fill is-craft" style={{ width: `${pct}%` }} />
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          </div>

          <div className="admin-grid-2">
            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>인기 제작 베이스 Top 10 (최근 7일)</h4>
                <span className="admin-subpanel-note">베이스 선택 · 아이템 반입 합산</span>
              </div>
              {(craft?.topBases ?? []).length === 0 ? (
                <div className="admin-empty-box">아직 집계된 인기 제작 베이스가 없습니다.</div>
              ) : (
                <ol className="admin-db-top-list is-craft-bases">
                  {(craft?.topBases ?? []).map((base, idx) => (
                    <li key={base.name}>
                      <span className="rank">{idx + 1}</span>
                      <span className="name">
                        <strong>{base.nameKo || base.name}</strong>
                        {base.nameKo && base.nameKo !== base.name && <small>{base.name}</small>}
                      </span>
                      <span className="cnt">
                        <b>{fmtNum(base.count7d)}</b>
                        <small>24h {fmtNum(base.count24h)}</small>
                      </span>
                    </li>
                  ))}
                </ol>
              )}
            </div>

            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>많이 쓴 화폐 · 뼈 · 에센스 Top 10 (최근 7일)</h4>
                <span className="admin-subpanel-note">소모 화폐 · 징조 · 훼손 뼈 기준</span>
              </div>
              {(craft?.topTools ?? []).length === 0 ? (
                <div className="admin-empty-box">아직 집계된 제작 화폐 사용 내역이 없습니다.</div>
              ) : (
                <ol className="admin-db-top-list is-craft-tools">
                  {(craft?.topTools ?? []).map((tool, idx) => (
                    <li key={tool.toolId}>
                      <span className="rank">{idx + 1}</span>
                      <span className={`pill craft-${tool.category}`}>
                        {CRAFT_TOOL_CATEGORY_LABELS[tool.category] ?? tool.category}
                      </span>
                      <span className="name">
                        <strong>{tool.nameKo || tool.name}</strong>
                        {tool.nameKo && tool.nameKo !== tool.name && <small>{tool.name}</small>}
                      </span>
                      <span className="cnt">
                        <b>{fmtNum(tool.count7d)}</b>
                        <small>24h {fmtNum(tool.count24h)}</small>
                      </span>
                    </li>
                  ))}
                </ol>
              )}
            </div>
          </div>
        </section>

        {/* 5. 버그 제보 & 기능 건의 통합 관리 */}
        <section className="admin-panel">
          <div className="admin-panel-head">
            <div className="admin-fb-title">
              <MessageSquare size={15} color="var(--gold)" />
              <h3>버그 제보 · 기능 건의 ({fmtNum(fc?.total)}건)</h3>
              <span className="admin-pill tone-err">미처리 버그 {fmtNum(fc?.bugsOpen)}</span>
              <span className="admin-pill tone-gold">미처리 건의 {fmtNum(fc?.suggestionsOpen)}</span>
            </div>
            <div className="admin-fb-filters">
              <div className="admin-seg">
                {(["open", "resolved", "all"] as const).map((s) => (
                  <button
                    key={s}
                    type="button"
                    className={statusFilter === s ? "active" : ""}
                    onClick={() => setStatusFilter(s)}
                  >
                    {s === "open" ? "미처리" : s === "resolved" ? "처리 완료" : "전체"}
                  </button>
                ))}
              </div>
              <div className="admin-seg">
                {(["all", "bug", "suggestion"] as const).map((k) => (
                  <button
                    key={k}
                    type="button"
                    className={kindFilter === k ? "active" : ""}
                    onClick={() => setKindFilter(k)}
                  >
                    {k === "all" ? "전체 유형" : k === "bug" ? "버그" : "건의"}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="admin-fb-split">
            <div className="admin-fb-list">
              {!feedbackRows ? (
                <div className="admin-empty-box">제보/건의 목록을 확인할 수 없습니다.</div>
              ) : feedbackRows.length === 0 ? (
                <div className="admin-empty-box">조건에 맞는 제보/건의가 없습니다.</div>
              ) : (
                feedbackRows.map((row) => {
                  const isSel = selectedFeedback?.id === row.id;
                  return (
                    <div
                      key={row.id}
                      className={`admin-fb-row ${isSel ? "is-selected" : ""} is-${row.status}`}
                      onClick={() => void handleOpenFeedback(row.id)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          void handleOpenFeedback(row.id);
                        }
                      }}
                    >
                      <div className="admin-fb-row-top">
                        <span className={`admin-pill ${row.kind === "bug" ? "tone-err" : "tone-gold"}`}>
                          {row.kind === "bug" ? "버그" : "건의"}
                        </span>
                        <span className={`admin-pill ${row.status === "resolved" ? "tone-good" : "tone-muted"}`}>
                          {row.status === "resolved" ? "완료" : "미처리"}
                        </span>
                        {row.game && <span className="admin-pill">{row.game.toUpperCase()}</span>}
                        <span className="admin-fb-time">
                          {formatRelativeTime(toEpochMs(row.createdAt), true)}
                        </span>
                      </div>
                      <strong className="admin-fb-row-title">{row.title}</strong>
                      <div className="admin-fb-row-foot">
                        <code>{row.id}</code>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={updatingStatusId === row.id}
                          onClick={(e) => {
                            e.stopPropagation();
                            void handleToggleFeedbackStatus(row);
                          }}
                        >
                          <CheckCircle2 size={12} />
                          <span>{row.status === "open" ? "완료 처리" : "다시 열기"}</span>
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            <div className="admin-fb-detail">
              {loadingDetail ? (
                <PobLoadMask variant="compact" label="제보 상세를 불러오는 중…" />
              ) : !selectedFeedback ? (
                <div className="admin-empty-box">
                  좌측 목록에서 제보 항목을 선택하면 상세 본문과 첨부된 PoB 공유코드를 확인할 수
                  있습니다.
                </div>
              ) : (
                <div className="admin-fb-detail-card">
                  <div className="admin-fb-detail-head">
                    <div>
                      <div className="admin-fb-row-top">
                        <span
                          className={`admin-pill ${selectedFeedback.kind === "bug" ? "tone-err" : "tone-gold"}`}
                        >
                          {selectedFeedback.kind === "bug" ? "버그 제보" : "기능 건의"}
                        </span>
                        <code>{selectedFeedback.id}</code>
                        <span className="admin-fb-time">
                          {new Date(toEpochMs(selectedFeedback.createdAt)).toLocaleString()}
                        </span>
                      </div>
                      <h4>{selectedFeedback.title}</h4>
                    </div>
                    <button
                      type="button"
                      className={`btn btn-sm ${selectedFeedback.status === "open" ? "btn-gold" : ""}`}
                      disabled={updatingStatusId === selectedFeedback.id}
                      onClick={() => void handleToggleFeedbackStatus(selectedFeedback)}
                    >
                      <CheckCircle2 size={13} />
                      <span>
                        {selectedFeedback.status === "open" ? "처리 완료로 변경" : "미처리로 되돌리기"}
                      </span>
                    </button>
                  </div>

                  <pre className="admin-fb-desc">{selectedFeedback.description}</pre>

                  {selectedFeedback.contact && (
                    <div className="admin-fb-meta-row">
                      <span>연락처:</span>
                      <strong>{selectedFeedback.contact}</strong>
                    </div>
                  )}

                  {selectedFeedback.context && (
                    <div className="admin-fb-context">
                      <div className="admin-fb-context-grid">
                        {selectedFeedback.context.game && (
                          <span>게임: {selectedFeedback.context.game.toUpperCase()}</span>
                        )}
                        {selectedFeedback.context.className && (
                          <span>
                            직업: {selectedFeedback.context.className}
                            {selectedFeedback.context.ascendancy
                              ? ` / ${selectedFeedback.context.ascendancy}`
                              : ""}
                          </span>
                        )}
                        {selectedFeedback.context.activeTab && (
                          <span>탭: {selectedFeedback.context.activeTab}</span>
                        )}
                        {selectedFeedback.context.viewport && (
                          <span>화면: {selectedFeedback.context.viewport}</span>
                        )}
                        {selectedFeedback.context.urlPath && (
                          <span>경로: {selectedFeedback.context.urlPath}</span>
                        )}
                      </div>

                      {selectedFeedback.context.recentErrors &&
                        selectedFeedback.context.recentErrors.length > 0 && (
                          <div className="admin-fb-errors">
                            <strong>최근 오류 로그</strong>
                            {selectedFeedback.context.recentErrors.map((e, i) => (
                              <code key={i}>{e}</code>
                            ))}
                          </div>
                        )}

                      {selectedFeedback.context.shareCode && (
                        <div className="admin-fb-share">
                          <button
                            type="button"
                            className="btn btn-sm btn-gold"
                            onClick={async () => {
                              const ok = await copyTextToClipboard(
                                selectedFeedback.context!.shareCode!,
                              );
                              if (ok) setCopiedCode(true);
                            }}
                          >
                            {copiedCode ? <Check size={13} /> : <Copy size={13} />}
                            <span>
                              {copiedCode
                                ? "첨부 PoB 공유코드 복사됨"
                                : "첨부 PoB 공유코드 복사"}
                            </span>
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </section>
          </>
        )}
      </main>
    </div>
  );
};
