/**
 * DB 탭 화면 조회(목록 진입 · 고정 상세 열기 · 패치 비교)를 프라이버시 안전 비컨으로 서버에 보고한다.
 * - 쿠키/인증 정보(credentials: "omit") 및 Referer(referrerPolicy: "no-referrer")를 전송하지 않는다.
 * - 호버 미리보기·검색/필터/페이지·언어 전환·오류 화면은 호출하지 않는다.
 */
import type { GameId } from "../types";
import type { DbSection } from "./types";

export interface DbViewReport {
  game: GameId;
  section: DbSection;
  event: "list" | "detail";
  id?: string;
}

// 연속 중복(StrictMode 이중 마운트·옵션/언어 전환 재렌더)만 제거하고, 다른 항목/탭 이동 후 명시적 재열기는 정상 집계한다.
let lastListKey = "";
let lastDetailKey = "";

export function clearActiveDbDetail(): void {
  lastDetailKey = "";
}

export function reportDbView(report: DbViewReport): void {
  if (typeof window === "undefined" || typeof fetch !== "function") return;
  const { game, section, event, id } = report;

  if (event === "list") {
    const key = `${game}:${section}`;
    if (lastListKey === key) return;
    lastListKey = key;
    lastDetailKey = "";
  } else {
    const cleanId = id?.trim();
    if (!cleanId) return;
    const key = `${game}:${section}:${cleanId}`;
    if (lastDetailKey === key) return;
    lastDetailKey = key;
  }

  const body =
    event === "detail" && id
      ? JSON.stringify({ section, event, id: id.trim() })
      : JSON.stringify({ section, event });

  void fetch(`/api/db/${game}/views`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    credentials: "omit",
    referrerPolicy: "no-referrer",
    keepalive: true,
  }).catch(() => {
    // 텔레메트리 전송 실패는 사용자 DB 탐색에 영향을 주지 않는다.
  });
}
