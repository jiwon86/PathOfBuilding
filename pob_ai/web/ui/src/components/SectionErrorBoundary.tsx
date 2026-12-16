// 화면 단위(탭·모달·툴팁·사이드 패널) 격리용 React ErrorBoundary
// 개별 위젯/패널 오류가 최상위 AppErrorBoundary로 번져 전체 작업 화면을 덮는 현상을 방지한다.

import React from "react";
import {
  clearChunkReloadGuard,
  isChunkLoadError,
  isChunkReloadInProgress,
  normalizeThrownError,
} from "../lazyWithRecovery";
import { reportClientUiError } from "./AppErrorBoundary";

export interface SectionErrorBoundaryProps {
  /** 에러 로그 및 진단용 섹션 식별자 (예: "sin-advisor", "workspace-tab:items", "granted-skill-tooltip") */
  name: string;
  /** 폴백 렌더링 모드: "card"(기본 인라인 복구 카드) | "silent"(null 반환, 툴팁·장식용) */
  mode?: "card" | "silent";
  /** 값이 변경되면 오류 상태를 자동으로 초기화한다 (예: activeTab, pathname, sessionId) */
  resetKey?: string | number | null;
  /** 커스텀 폴백 요소(지정 시 기본 카드 대신 렌더) */
  fallback?: React.ReactNode;
  /** 모달 등 닫을 수 있는 영역에서 오류 발생 시 닫기 버튼을 제공하기 위한 선택 콜백 */
  onDismiss?: () => void;
  children: React.ReactNode;
}

interface SectionErrorBoundaryState {
  error: Error | null;
  retryNonce: number;
  copied: boolean;
}

type UiLang = "ko" | "ja" | "en";

function detectLang(): UiLang {
  try {
    const saved = window.localStorage.getItem("pob_ai_lang");
    if (saved === "ko" || saved === "ja" || saved === "en") return saved;
  } catch {
    // 스토리지 접근 불가 시 브라우저 언어 사용
  }
  try {
    const langs =
      Array.isArray(navigator.languages) && navigator.languages.length > 0
        ? navigator.languages
        : [navigator.language];
    for (const loc of langs) {
      if (typeof loc !== "string") continue;
      const lower = loc.toLowerCase();
      if (lower.startsWith("ko")) return "ko";
      if (lower.startsWith("ja")) return "ja";
      if (lower.startsWith("en")) return "en";
    }
  } catch {
    return "ko";
  }
  return "ko";
}

export class SectionErrorBoundary extends React.Component<
  SectionErrorBoundaryProps,
  SectionErrorBoundaryState
> {
  state: SectionErrorBoundaryState = { error: null, retryNonce: 0, copied: false };

  static getDerivedStateFromError(error: unknown): Partial<SectionErrorBoundaryState> {
    return { error: normalizeThrownError(error), copied: false };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    const normalized = normalizeThrownError(error);
    reportClientUiError(normalized, {
      boundary: `section:${this.props.name}`,
      componentStack: info?.componentStack ?? undefined,
      isChunk: isChunkLoadError(normalized),
    });
    console.error(`[POB AGENT] SectionErrorBoundary(${this.props.name}):`, normalized);
  }

  componentDidUpdate(prevProps: SectionErrorBoundaryProps): void {
    if (this.state.error !== null && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ error: null, copied: false });
    }
  }

  private handleRetry = () => {
    this.setState((prev) => ({ error: null, retryNonce: prev.retryNonce + 1, copied: false }));
  };

  private handleReload = () => {
    clearChunkReloadGuard();
    window.location.reload();
  };

  private handleDismiss = () => {
    this.setState({ error: null, copied: false });
    this.props.onDismiss?.();
  };

  private handleCopy = () => {
    const { error } = this.state;
    if (!error || typeof navigator === "undefined" || !navigator.clipboard?.writeText) return;
    // 사용자 식별자나 빌드 원문 없이 섹션명과 오류 요약만 복사한다.
    const summary = `section:${this.props.name} | ${error.name || "Error"}: ${error.message || ""}`.trim();
    void navigator.clipboard
      .writeText(summary)
      .then(() => this.setState({ copied: true }))
      .catch(() => {
        // 클립보드 권한 거부 시 조용히 무시한다.
      });
  };

  render(): React.ReactNode {
    const { error, retryNonce, copied } = this.state;
    if (!error) {
      // retryNonce 변화 시 하위 트리를 깨끗하게 재마운트해 일시적 상태 오류를 복구한다.
      return retryNonce > 0 ? (
        <React.Fragment key={retryNonce}>{this.props.children}</React.Fragment>
      ) : (
        this.props.children
      );
    }

    if (this.props.mode === "silent") {
      return null;
    }
    if (this.props.fallback !== undefined) {
      return this.props.fallback;
    }

    const lang = detectLang();
    const isChunk = isChunkLoadError(error) || isChunkReloadInProgress();
    const copy =
      lang === "ko"
        ? {
            chunkTitle: "이 영역의 최신 리소스를 불러오지 못했습니다",
            renderTitle: "이 영역을 표시하는 중 일시적인 오류가 발생했습니다",
            chunkBody:
              "새 버전 배포 직후이거나 네트워크가 일시적으로 불안정합니다. 새로고침하면 바로 복구됩니다.",
            renderBody:
              "작업 중인 빌드와 다른 탭(패시브 트리·스킬·계산)은 그대로 사용할 수 있습니다. 다시 시도하거나 새로고침해 주세요.",
            retry: "다시 시도",
            reload: "새로고침",
            close: "닫기",
            copyDetail: copied ? "복사됨" : "오류 정보 복사",
            details: "오류 상세 보기",
          }
        : lang === "ja"
          ? {
              chunkTitle: "この領域の最新リソースを読み込めませんでした",
              renderTitle: "この領域の表示中に一時的なエラーが発生しました",
              chunkBody:
                "新バージョン公開直後かネットワークが一時的に不安定です。再読み込みすると復旧します。",
              renderBody:
                "作業中のビルドと他のタブ（パッシブツリー・スキル・計算）はそのまま利用できます。再試行または再読み込みしてください。",
              retry: "再試行",
              reload: "再読み込み",
              close: "閉じる",
              copyDetail: copied ? "コピー済み" : "エラー情報をコピー",
              details: "エラー詳細を表示",
            }
          : {
              chunkTitle: "Failed to load the latest view module",
              renderTitle: "A temporary error occurred in this section",
              chunkBody:
                "A recent update or brief network issue interrupted loading. Refreshing will restore this view.",
              renderBody:
                "Your build and other tabs remain intact and usable. Try again or reload the page.",
              retry: "Retry",
              reload: "Reload",
              close: "Close",
              copyDetail: copied ? "Copied" : "Copy details",
              details: "Technical details",
            };
    const card = (
      <div
        className="section-error-card"
        role="alert"
        style={{
          margin: this.props.onDismiss ? "0 auto" : "12px auto",
          maxWidth: 520,
          width: "100%",
          padding: "16px 18px",
          borderRadius: 10,
          border: "1px solid rgba(200, 165, 103, 0.32)",
          background: "rgba(18, 17, 23, 0.96)",
          color: "#ece3d2",
          display: "flex",
          flexDirection: "column",
          gap: 10,
          boxShadow: this.props.onDismiss ? "0 18px 48px rgba(0, 0, 0, 0.72)" : undefined,
        }}
      >
        <strong style={{ fontSize: 14, color: "#f3d796" }}>
          {isChunk ? copy.chunkTitle : copy.renderTitle}
        </strong>
        <p style={{ margin: 0, fontSize: 12.5, color: "#b6ae9f", lineHeight: 1.45 }}>
          {isChunk ? copy.chunkBody : copy.renderBody}
        </p>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {!isChunk && (
            <button
              type="button"
              className="app-error-btn is-primary"
              onClick={this.handleRetry}
            >
              {copy.retry}
            </button>
          )}
          <button
            type="button"
            className={isChunk ? "app-error-btn is-primary" : "app-error-btn"}
            onClick={this.handleReload}
          >
            {copy.reload}
          </button>
          {error.message && (
            <button type="button" className="app-error-btn" onClick={this.handleCopy}>
              {copy.copyDetail}
            </button>
          )}
          {this.props.onDismiss && (
            <button
              type="button"
              className="app-error-btn"
              onClick={this.handleDismiss}
            >
              {copy.close}
            </button>
          )}
        </div>
        {error.message && (
          <details className="app-error-detail">
            <summary>{copy.details}</summary>
            <pre>{`${error.name || "Error"}: ${error.message}`}</pre>
          </details>
        )}
      </div>
    );

    if (this.props.onDismiss) {
      return (
        <div
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 9999,
            background: "rgba(6, 6, 10, 0.72)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: 16,
          }}
        >
          {card}
        </div>
      );
    }

    return card;
  }
}
