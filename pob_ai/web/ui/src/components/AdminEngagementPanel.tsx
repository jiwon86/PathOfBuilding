import React, { useState } from "react";
import type { AdminEngagement } from "../types";

const TAB_LABELS: Record<string, string> = {
  tree: "패시브 트리",
  skills: "스킬 · 젬",
  items: "장비 · 룬",
  config: "전투 설정",
  calcs: "계산 · 진단",
};

function duration(ms: number) {
  if (ms > 0 && ms < 1000) return "1초 미만";
  const seconds = Math.floor(ms / 1000);
  const minutes = Math.floor(seconds / 60);
  if (minutes >= 60) return `${Math.floor(minutes / 60).toLocaleString()}시간 ${minutes % 60}분`;
  return minutes ? `${minutes}분 ${seconds % 60}초` : `${seconds}초`;
}

export function AdminEngagementPanel({ usage }: { usage: AdminEngagement }) {
  const [period, setPeriod] = useState<"24h" | "7d">("24h");
  const active = usage[`activeMs${period}`];
  const users = usage[`activeUv${period}`];
  const views = usage.tabs.reduce((sum, tab) => sum + tab[`views${period}`], 0);

  return (
    <section className="admin-engagement">
      <div className="admin-panel-head">
        <h3>탭 조회 · 활성 이용 시간</h3>
        <div className="admin-seg" role="group" aria-label="이용 시간 집계 기간">
          {(["24h", "7d"] as const).map((value) => (
            <button
              key={value}
              type="button"
              className={period === value ? "active" : ""}
              aria-pressed={period === value}
              onClick={() => setPeriod(value)}
            >
              {value === "24h" ? "최근 24시간" : "최근 7일"}
            </button>
          ))}
        </div>
      </div>
      <dl className="admin-engagement-stats">
        <div><dt>탭 조회수</dt><dd>{views.toLocaleString()}회</dd></div>
        <div><dt>전체 활성 UV</dt><dd>{users.toLocaleString()}</dd></div>
        <div><dt>전체 활성 시간</dt><dd>{duration(active)}</dd></div>
        <div><dt>활성 UV당 평균</dt><dd>{users ? duration(active / users) : "—"}</dd></div>
      </dl>
      <table aria-label="빌드 및 가이드의 탭별 이용 통계">
        <thead>
          <tr><th scope="col">탭</th><th scope="col">조회수</th><th scope="col">UV</th><th scope="col">활성 시간</th></tr>
        </thead>
        <tbody>
          {usage.tabs.map((tab) => (
            <tr key={tab.screen}>
              <th scope="row">{TAB_LABELS[tab.screen] ?? tab.screen}</th>
              <td>{tab[`views${period}`].toLocaleString()}</td>
              <td>{tab[`uv${period}`].toLocaleString()}</td>
              <td>{duration(tab[`activeMs${period}`])}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="admin-subpanel-note">
        빌드와 가이드의 첫 탭 표시 및 탭 전환을 PV와 별도로 셉니다.
        <br />
        활성 시간은 사이트 전체에서 창이 보이고 포커스가 있을 때 마지막 조작 후 최대 30초까지 추정합니다.
        UV는 매일 한국시간 오전 9시에 초기화됩니다.
      </div>
    </section>
  );
}
