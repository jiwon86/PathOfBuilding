// 최상위 React ErrorBoundary — 청크 불일치나 예기치 않은 렌더 오류 시 빈 검정 화면 대신 복구 UI를 표시한다.

import React from "react";
import { dismissBootMask } from "../bootMask";
import { PobLoadMask } from "./PobLoadMask";
import {
  clearChunkReloadGuard,
  isChunkLoadError,
  triggerChunkReloadOnce,
} from "../lazyWithRecovery";

interface AppErrorBoundaryProps {
  children: React.ReactNode;
}

interface AppErrorBoundaryState {
  error: Error | null;
  reloading: boolean;
}

function detectKo(): boolean {
  try {
    const saved = window.localStorage.getItem("pob_ai_lang");
    if (saved === "ko") return true;
    if (saved === "en") return false;
  } catch {
    // 스토리지 접근 불가 시 브라우저 언어 사용
  }
  try {
    const langs =
      Array.isArray(navigator.languages) && navigator.languages.length > 0
        ? navigator.languages
        : [navigator.language];
    return langs.some((loc) => typeof loc === "string" && loc.toLowerCase().startsWith("ko"));
  } catch {
    return true;
  }
}

export class AppErrorBoundary extends React.Component<
  AppErrorBoundaryProps,
  AppErrorBoundaryState
> {
  state: AppErrorBoundaryState = { error: null, reloading: false };

  static getDerivedStateFromError(error: unknown): AppErrorBoundaryState {
    const normalized = error instanceof Error ? error : new Error(String(error ?? "Unknown error"));
    return { error: normalized, reloading: false };
  }

  componentDidCatch(error: Error): void {
    dismissBootMask(true);
    if (isChunkLoadError(error) && triggerChunkReloadOnce()) {
      this.setState({ reloading: true });
      return;
    }
    // 콘솔에 원인을 남겨 로컬·운영 디버깅이 가능하게 유지한다.
    console.error("[POB AGENT] Uncaught UI error:", error);
  }

  private handleReload = () => {
    clearChunkReloadGuard();
    window.location.reload();
  };

  private handleGoHome = () => {
    clearChunkReloadGuard();
    window.location.assign("/");
  };

  render(): React.ReactNode {
    const { error, reloading } = this.state;
    if (!error) return this.props.children;

    const isKo = detectKo();
    const isChunk = isChunkLoadError(error);

    if (reloading) {
      return (
        <PobLoadMask
          variant="fullscreen"
          label={isKo ? "최신 버전으로 전환하는 중…" : "Updating to the latest version…"}
          detail={
            isKo
              ? "새로 배포된 화면 리소스를 불러오고 있습니다. 잠시만 기다려 주세요."
              : "Loading the newly deployed bundle. Please wait a moment."
          }
        />
      );
    }

    return (
      <div className="app-error-boundary" role="alert">
        <div className="app-error-card">
          <h1>
            {isChunk
              ? isKo
                ? "새 버전이 반영되어 새로고침이 필요합니다"
                : "A new version was deployed — refresh required"
              : isKo
                ? "화면을 표시하는 중 일시적인 오류가 발생했습니다"
                : "Something went wrong while rendering this view"}
          </h1>
          <p>
            {isChunk
              ? isKo
                ? "열려 있던 탭이 이전 버전 리소스를 참조하고 있습니다. 새로고침하면 최신 화면으로 바로 복구됩니다."
                : "This tab referenced an older bundle after an update. Refreshing will immediately load the latest version."
              : isKo
                ? "페이지를 새로고침하거나 홈으로 이동해 다시 시도해 주세요."
                : "Please reload the page or return home to continue."}
          </p>
          <div className="app-error-actions">
            <button type="button" className="app-error-btn is-primary" onClick={this.handleReload}>
              {isKo ? "새로고침" : "Reload Page"}
            </button>
            <button type="button" className="app-error-btn" onClick={this.handleGoHome}>
              {isKo ? "홈으로 이동" : "Go Home"}
            </button>
          </div>
          {error.message && (
            <details className="app-error-detail">
              <summary>{isKo ? "오류 상세 보기" : "Technical details"}</summary>
              <pre>{error.message}</pre>
            </details>
          )}
        </div>
      </div>
    );
  }
}
