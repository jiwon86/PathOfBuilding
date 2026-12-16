import React, { useEffect } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";
import splashEmblemUrl from "./assets/splash-emblem.webp";
import type { OverlayLang } from "./overlayHotkeys";
import {
  clampUpdatePercent,
  computeOrbitalTipPoint,
  computeUpdateStageStep,
  formatUpdateBytes,
  isUpdateBusyStage,
  type UpdateStage,
  type UpdateStatusSnapshot,
} from "./overlayUpdater";

export interface OverlayUpdateModalProps {
  open: boolean;
  lang: OverlayLang;
  status: UpdateStatusSnapshot;
  onClose: () => void;
  onCheckUpdate: () => Promise<void>;
  onInstallUpdate: () => Promise<void>;
}

interface StageItem {
  step: number;
  labelKo: string;
  labelEn: string;
  labelJa: string;
}

const PIPELINE_STAGES: StageItem[] = [
  { step: 1, labelKo: "버전 확인", labelEn: "Check", labelJa: "確認" },
  { step: 2, labelKo: "다운로드", labelEn: "Download", labelJa: "取得" },
  { step: 3, labelKo: "서명 검증", labelEn: "Verify", labelJa: "署名検証" },
  { step: 4, labelKo: "설치·재시작", labelEn: "Install", labelJa: "適用・再起動" },
];

const EMBLEM_CX = 400;
const EMBLEM_CY = 225;
const ORBIT_RADIUS = 198;

function formatStageHeadline(stage: UpdateStage, targetVersion: string | null, lang: OverlayLang): string {
  const ver = targetVersion ? `v${targetVersion}` : "";
  const pick = (ko: string, en: string, ja: string) =>
    lang === "ko" ? ko : lang === "ja" ? ja : en;
  switch (stage) {
    case "checking":
      return pick("새 버전을 확인하는 중...", "Checking for updates...", "新バージョンを確認中...");
    case "available":
      return pick(
        `새 버전 ${ver} 업데이트 준비됨`.trim(),
        `Update ${ver} Ready`.trim(),
        `新バージョン ${ver} の準備完了`.trim(),
      );
    case "up_to_date":
      return pick("최신 버전을 사용 중입니다", "POB AGENT is up to date", "最新バージョンを使用中です");
    case "downloading":
      return pick(
        `${ver || "업데이트"} 패키지 다운로드 중...`,
        `Downloading ${ver || "update"} package...`,
        `${ver || "更新"} パッケージをダウンロード中...`,
      );
    case "verifying":
      return pick(
        "Ed25519 디지털 서명 검증 중...",
        "Verifying Ed25519 signature...",
        "Ed25519 電子署名を検証中...",
      );
    case "installing":
      return pick(
        "패키지 적용 및 설치 준비 중...",
        "Applying package update...",
        "パッケージを適用しています...",
      );
    case "restarting":
      return pick(
        "설치 후 앱을 다시 시작합니다",
        "Installing and restarting app...",
        "インストール後にアプリを再起動します",
      );
    case "error":
      return pick(
        "업데이트를 완료하지 못했습니다",
        "Update could not be completed",
        "アップデートを完了できませんでした",
      );
    default:
      return pick("앱 업데이트 관리", "App Update Center", "アプリ更新管理");
  }
}

export const OverlayUpdateModal: React.FC<OverlayUpdateModalProps> = ({
  open,
  lang,
  status,
  onClose,
  onCheckUpdate,
  onInstallUpdate,
}) => {
  const t = (ko: string, en: string, ja: string) =>
    lang === "ko" ? ko : lang === "ja" ? ja : en;
  const { progress, lastCheck, currentVersion } = status;
  const stage: UpdateStage =
    progress.stage === "idle" && lastCheck
      ? lastCheck.error
        ? "error"
        : lastCheck.available
          ? "available"
          : "up_to_date"
      : progress.stage;
  const busy = status.busy || isUpdateBusyStage(stage);
  const targetVersion = progress.version ?? lastCheck?.version ?? null;
  const pct = clampUpdatePercent(progress.percent);
  const activeStep = computeUpdateStageStep(stage);
  const headline = formatStageHeadline(stage, targetVersion, lang);
  const errorText =
    stage === "error"
      ? progress.message ||
        lastCheck?.error ||
        t(
          "네트워크 또는 서명 확인 오류",
          "Network or signature error",
          "ネットワークまたは署名検証エラー",
        )
      : null;

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) {
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [open, busy, onClose]);

  if (!open) return null;

  const emblemMoodClass =
    stage === "error"
      ? "is-error"
      : stage === "up_to_date"
        ? "is-success"
        : stage === "verifying" || stage === "installing" || stage === "restarting"
          ? "is-verified"
          : busy
            ? "is-active"
            : stage === "available"
              ? "is-available"
              : "is-idle";

  const showSweepArc =
    stage === "checking" || (stage === "downloading" && pct === null);
  const isCompletedRing =
    stage === "verifying" || stage === "installing" || stage === "restarting";
  const ringPercent = isCompletedRing
    ? 100
    : stage === "downloading" && pct !== null
      ? pct
      : 0;
  const showTipSpark = stage === "downloading" && ringPercent > 0 && ringPercent < 100;
  const tipPoint = showTipSpark
    ? computeOrbitalTipPoint(ringPercent, EMBLEM_CX, EMBLEM_CY, ORBIT_RADIUS)
    : null;

  return (
    <div
      className="hud-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t("POB AGENT 업데이트", "POB AGENT Update", "POB AGENT アップデート")}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div className="hud-update-modal">
        <div className="hud-update-ambient" aria-hidden="true" />

        <div className="hud-update-header">
          <div className="hud-update-title-group">
            <Download size={14} className="hud-update-title-icon" />
            <span>
              {t("POB AGENT 자동 업데이트", "POB AGENT Auto-Updater", "POB AGENT 自動アップデート")}
            </span>
          </div>
          {!busy && (
            <button
              type="button"
              className="hud-btn hud-btn-icon"
              onClick={onClose}
              title={t("닫기 (Esc)", "Close (Esc)", "閉じる (Esc)")}
              aria-label={t("닫기", "Close", "閉じる")}
            >
              <X size={14} />
            </button>
          )}
        </div>

        <div className="hud-update-body">
          {/* 단일 SVG 좌표계(190 15 420 420): 원본 엠블럼 스파이크를 그대로 살리고 외곽 r=198에 단일 진행 호와 광점을 결합 */}
          <div
            className={`hud-update-emblem-stage ${emblemMoodClass}`}
            role={busy ? "progressbar" : undefined}
            aria-valuemin={busy ? 0 : undefined}
            aria-valuemax={busy ? 100 : undefined}
            aria-valuenow={busy && !showSweepArc ? ringPercent : undefined}
          >
            <svg
              className="hud-update-svg"
              viewBox="190 15 420 420"
              aria-hidden="true"
            >
              <defs>
                {/* 불투명 원본 배경만 r=191~210 구간에서 부드럽게 소거해 스파이크 윤곽을 자연스럽게 유지 */}
                <radialGradient id="hud-emblem-mask-grad" cx="400" cy="225" r="210" gradientUnits="userSpaceOnUse">
                  <stop offset="0%" stopColor="#ffffff" stopOpacity="1" />
                  <stop offset="90.5%" stopColor="#ffffff" stopOpacity="1" />
                  <stop offset="96%" stopColor="#ffffff" stopOpacity="0.45" />
                  <stop offset="100%" stopColor="#ffffff" stopOpacity="0" />
                </radialGradient>
                <mask id="hud-emblem-mask" maskUnits="userSpaceOnUse" x="190" y="15" width="420" height="420">
                  <circle cx={EMBLEM_CX} cy={EMBLEM_CY} r="210" fill="url(#hud-emblem-mask-grad)" />
                </mask>
                <radialGradient id="hud-gem-amber" cx="50%" cy="50%" r="50%">
                  <stop offset="0%" stopColor="#fff6d4" stopOpacity="0.78" />
                  <stop offset="44%" stopColor="#f2b84b" stopOpacity="0.34" />
                  <stop offset="100%" stopColor="#f2b84b" stopOpacity="0" />
                </radialGradient>
                <radialGradient id="hud-gem-ok" cx="50%" cy="50%" r="50%">
                  <stop offset="0%" stopColor="#c8f7d6" stopOpacity="0.56" />
                  <stop offset="50%" stopColor="#74d694" stopOpacity="0.2" />
                  <stop offset="100%" stopColor="#74d694" stopOpacity="0" />
                </radialGradient>
                <radialGradient id="hud-gem-err" cx="50%" cy="50%" r="50%">
                  <stop offset="0%" stopColor="#ffd0d0" stopOpacity="0.58" />
                  <stop offset="50%" stopColor="#e56d6d" stopOpacity="0.22" />
                  <stop offset="100%" stopColor="#e56d6d" stopOpacity="0" />
                </radialGradient>
                <linearGradient id="hud-orbit-gold" x1="0%" y1="0%" x2="100%" y2="100%">
                  <stop offset="0%" stopColor="#c79545" />
                  <stop offset="55%" stopColor="#f2cf82" />
                  <stop offset="100%" stopColor="#fff2c8" />
                </linearGradient>
                <linearGradient id="hud-orbit-sweep" x1="0%" y1="0%" x2="100%" y2="0%">
                  <stop offset="0%" stopColor="#f2cf82" stopOpacity="0" />
                  <stop offset="55%" stopColor="#f2cf82" stopOpacity="0.88" />
                  <stop offset="100%" stopColor="#fff4d2" stopOpacity="1" />
                </linearGradient>
                <radialGradient id="hud-tip-glow" cx="50%" cy="50%" r="50%">
                  <stop offset="0%" stopColor="#fff8dc" stopOpacity="1" />
                  <stop offset="45%" stopColor="#f5c663" stopOpacity="0.72" />
                  <stop offset="100%" stopColor="#f5c663" stopOpacity="0" />
                </radialGradient>
              </defs>

              <image
                href={splashEmblemUrl}
                x="0"
                y="0"
                width="800"
                height="450"
                mask="url(#hud-emblem-mask)"
              />

              {/* 중앙 보석 코어 광량(상태에 따라 위상·색상 동기화) */}
              <circle
                className="hud-update-gem-core"
                cx={EMBLEM_CX}
                cy={EMBLEM_CY}
                r="42"
                fill={
                  stage === "error"
                    ? "url(#hud-gem-err)"
                    : stage === "up_to_date"
                      ? "url(#hud-gem-ok)"
                      : "url(#hud-gem-amber)"
                }
              />

              {/* 고정 외곽 헤어라인 궤도 */}
              <circle
                className="hud-update-orbit-track"
                cx={EMBLEM_CX}
                cy={EMBLEM_CY}
                r={ORBIT_RADIUS}
                fill="none"
              />

              {/* 크기 미상·확인 중: 단일 짧은 호만 부드럽게 회전 */}
              {showSweepArc && (
                <g className="hud-update-orbit-sweep-group">
                  <circle
                    cx={EMBLEM_CX}
                    cy={EMBLEM_CY}
                    r={ORBIT_RADIUS}
                    fill="none"
                    stroke="url(#hud-orbit-sweep)"
                    strokeWidth="4.4"
                    strokeLinecap="round"
                    pathLength={100}
                    strokeDasharray="24 76"
                  />
                </g>
              )}

              {/* 다운로드 진행률(0~100%) 및 검증 완료(100% 고정 원) */}
              {!showSweepArc && ringPercent > 0 && (
                <circle
                  className="hud-update-orbit-arc"
                  cx={EMBLEM_CX}
                  cy={EMBLEM_CY}
                  r={ORBIT_RADIUS}
                  fill="none"
                  stroke="url(#hud-orbit-gold)"
                  strokeWidth="4.2"
                  strokeLinecap="round"
                  pathLength={100}
                  strokeDasharray="100"
                  strokeDashoffset={100 - ringPercent}
                  transform={`rotate(-90 ${EMBLEM_CX} ${EMBLEM_CY})`}
                />
              )}

              {/* 끝점 광점: 다운로드 중(0 < p < 100)에만 같은 p로 동기화 표시 */}
              {tipPoint && (
                <g className="hud-update-orbit-tip">
                  <circle cx={tipPoint.x} cy={tipPoint.y} r="13" fill="url(#hud-tip-glow)" />
                  <circle cx={tipPoint.x} cy={tipPoint.y} r="3.6" fill="#fff8de" />
                </g>
              )}
            </svg>

            {stage === "up_to_date" && (
              <span className="hud-update-status-badge is-ok" aria-hidden="true">
                <CheckCircle2 size={15} />
              </span>
            )}
            {(stage === "verifying" || stage === "installing" || stage === "restarting") && (
              <span className="hud-update-status-badge is-gold" aria-hidden="true">
                <ShieldCheck size={15} />
              </span>
            )}
            {stage === "error" && (
              <span className="hud-update-status-badge is-err" aria-hidden="true">
                <AlertTriangle size={15} />
              </span>
            )}
          </div>

          {/* 버전 전환 칩 */}
          <div className="hud-update-version-row">
            <span className="hud-update-ver-pill">v{currentVersion}</span>
            {targetVersion && targetVersion !== currentVersion && (
              <>
                <span className="hud-update-ver-arrow" aria-hidden="true">
                  →
                </span>
                <span className="hud-update-ver-pill is-target">v{targetVersion}</span>
              </>
            )}
          </div>

          <h3 className="hud-update-headline">{headline}</h3>

          {progress.message && stage !== "error" && (
            <p className="hud-update-subcopy">{progress.message}</p>
          )}

          {/* 4단계 파이프라인 표시 */}
          <ol
            className="hud-update-pipeline"
            aria-label={t("업데이트 진행 단계", "Update stages", "アップデート進行段階")}
          >
            {PIPELINE_STAGES.map((item) => {
              const isDone =
                stage === "restarting" ||
                (stage === "up_to_date" && item.step === 1) ||
                activeStep > item.step;
              const isCurrent =
                activeStep === item.step &&
                stage !== "up_to_date" &&
                stage !== "idle" &&
                stage !== "error";
              return (
                <li
                  key={item.step}
                  className={`hud-update-step ${isDone ? "is-done" : ""} ${
                    isCurrent ? "is-current" : ""
                  }`}
                >
                  <span className="hud-update-step-dot" aria-hidden="true" />
                  <span>{t(item.labelKo, item.labelEn, item.labelJa)}</span>
                </li>
              );
            })}
          </ol>

          {/* 원형 궤도와 동기화된 경량 진행률 요약(중복 바 애니메이션 제거) */}
          {(busy || stage === "available") && (
            <div className="hud-update-telemetry">
              <span className="hud-update-telemetry-text">
                {stage === "downloading"
                  ? progress.totalBytes
                    ? `${formatUpdateBytes(progress.downloadedBytes)} / ${formatUpdateBytes(progress.totalBytes)}`
                    : formatUpdateBytes(progress.downloadedBytes)
                  : stage === "verifying"
                    ? t(
                        "Ed25519 공개키·서명 버전 무결성 검증 중",
                        "Verifying Ed25519 signature & version",
                        "Ed25519 公開鍵・バージョン署名を検証中",
                      )
                    : stage === "installing" || stage === "restarting"
                      ? t(
                          "서명 검증 완료 — 설치기를 적용한 뒤 재시작합니다",
                          "Signature verified — applying installer",
                          "署名検証完了 — インストーラー適用後に再起動します",
                        )
                      : stage === "checking"
                        ? t(
                            "pobagent.com 릴리즈 확인 중",
                            "Querying pobagent.com release feed",
                            "pobagent.com のリリースを確認中",
                          )
                        : t(
                            "Ed25519 서명 검증 후 안전하게 설치됩니다",
                            "Verified via Ed25519 before installation",
                            "Ed25519 署名検証後に安全にインストールされます",
                          )}
              </span>
              {stage === "downloading" && pct !== null && (
                <strong className="hud-update-progress-pct">{pct.toFixed(0)}%</strong>
              )}
            </div>
          )}

          {/* 패치 노트 */}
          {lastCheck?.notes && (stage === "available" || busy) && (
            <div className="hud-update-notes">
              <div className="hud-update-notes-label">
                {t("이번 업데이트 변경 사항", "Release Notes", "今回の変更点")}
                {lastCheck.pubDate && (
                  <span className="hud-update-notes-date">
                    {lastCheck.pubDate.slice(0, 10)}
                  </span>
                )}
              </div>
              <p className="hud-update-notes-text">{lastCheck.notes}</p>
            </div>
          )}

          {/* 에러 배너 */}
          {errorText && (
            <div className="hud-update-error" role="alert">
              <AlertTriangle size={13} />
              <span>{errorText}</span>
            </div>
          )}
        </div>

        <div className="hud-update-footer">
          {stage === "available" && (
            <>
              <button
                type="button"
                className="hud-btn"
                onClick={onClose}
                disabled={busy}
              >
                {t("나중에", "Later", "後で")}
              </button>
              <button
                type="button"
                className="hud-btn hud-btn-gold"
                onClick={() => void onInstallUpdate()}
                disabled={busy}
              >
                <Download size={12} />
                {t(
                  `v${targetVersion ?? ""} 지금 업데이트`,
                  `Install v${targetVersion ?? ""}`,
                  `v${targetVersion ?? ""} 今すぐ更新`,
                )}
              </button>
            </>
          )}
          {(stage === "idle" || stage === "up_to_date") && (
            <>
              <button
                type="button"
                className="hud-btn"
                onClick={() => void onCheckUpdate()}
                disabled={busy}
              >
                <RefreshCw size={12} />
                {t("다시 확인", "Check Again", "再確認")}
              </button>
              <button type="button" className="hud-btn hud-btn-gold" onClick={onClose}>
                {t("확인", "Done", "完了")}
              </button>
            </>
          )}
          {stage === "error" && (
            <>
              <button type="button" className="hud-btn" onClick={onClose}>
                {t("닫기", "Close", "閉じる")}
              </button>
              <button
                type="button"
                className="hud-btn hud-btn-gold"
                onClick={() =>
                  void (lastCheck?.available ? onInstallUpdate() : onCheckUpdate())
                }
              >
                <RefreshCw size={12} />
                {t("다시 시도", "Retry", "再試行")}
              </button>
            </>
          )}
          {busy && (
            <span className="hud-update-busy-note">
              <ShieldCheck size={12} />
              {t(
                "업데이트 진행 중입니다. 설치 후 자동으로 재시작됩니다.",
                "Update in progress. The app will restart after installation.",
                "アップデート進行中です。適用後に自動で再起動します。",
              )}
            </span>
          )}
        </div>
      </div>
    </div>
  );
};
