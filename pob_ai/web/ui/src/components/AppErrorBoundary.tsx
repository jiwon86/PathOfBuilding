// 최상위 React ErrorBoundary — 청크 불일치나 예기치 않은 렌더 오류 시 빈 검정 화면 대신 복구 UI를 표시하고
// 운영 에러 로그(/api/client-errors)로 비식별 크래시 정보를 비동기 전송한다.

import React from "react";
import { dismissBootMask } from "../bootMask";
import { PobLoadMask } from "./PobLoadMask";
import {
  clearChunkReloadGuard,
  isChunkLoadError,
  isChunkReloadInProgress,
  isRecentPreloadFailure,
  normalizeThrownError,
  triggerChunkReloadOnce,
} from "../lazyWithRecovery";

interface AppErrorBoundaryProps {
  children: React.ReactNode;
}

interface AppErrorBoundaryState {
  error: Error | null;
  componentStack: string;
  reloading: boolean;
  retryNonce: number;
  copied: boolean;
}

const REPORTED_SIGNATURES = new Map<string, number>();
const REPORT_DEDUP_MS = 30_000;

export interface ClientUiErrorMeta {
  boundary: string;
  componentStack?: string;
  isChunk?: boolean;
}

import {
  CLIENT_ERROR_COMPONENTS,
  CLIENT_ERROR_METHODS,
  CLIENT_ERROR_REASONS,
  classifyClientErrorReason,
  extractSafeComponentName,
  extractSafeNotAFunctionMethod,
  sanitizeClientBuildId,
  sanitizeTelemetryPagePath,
  type ClientErrorComponent,
  type ClientErrorMethod,
  type ClientErrorReason,
} from "../clientErrorTelemetry";

export {
  CLIENT_ERROR_COMPONENTS,
  CLIENT_ERROR_METHODS,
  CLIENT_ERROR_REASONS,
  classifyClientErrorReason,
  extractSafeComponentName,
  extractSafeNotAFunctionMethod,
  sanitizeClientBuildId,
  sanitizeTelemetryPagePath,
  type ClientErrorComponent,
  type ClientErrorMethod,
  type ClientErrorReason,
};

const SAFE_ERROR_NAME_RE = /^[A-Za-z][A-Za-z0-9_]{0,39}$/;

function sanitizeErrorName(raw: unknown): string {
  if (typeof raw === "string") {
    const trimmed = raw.trim();
    if (SAFE_ERROR_NAME_RE.test(trimmed)) return trimmed;
  }
  return "Error";
}

/**
 * ErrorBoundary가 포착한 프론트엔드 크래시를 서버(/api/client-errors)로 fire-and-forget 전송한다.
 * 프라이버시 보호를 위해 원문 message·스택·viewport·세션 ID는 전송하지 않고
 * 고정된 kind·boundary·오류 타입명·페이지 범주·열거형 원인·허용 컴포넌트명만 30초 중복 제거 후 보낸다.
 */
export function reportClientUiError(error: Error, meta: ClientUiErrorMeta): void {
  if (typeof window === "undefined") return;
  try {
    const kind = meta.isChunk ? "chunk_load_error" : "ui_render_error";
    const boundary = meta.boundary.slice(0, 64);
    const name = sanitizeErrorName(error.name);
    const path = sanitizeTelemetryPagePath(window.location.pathname || "/");
    const reason = classifyClientErrorReason(error, Boolean(meta.isChunk));
    const component = extractSafeComponentName(meta.componentStack);
    const method = extractSafeNotAFunctionMethod(error, reason);
    const build = sanitizeClientBuildId(
      typeof __POB_BUILD_ID__ === "string" ? __POB_BUILD_ID__ : undefined,
    );
    const sig = `${kind}|${boundary}|${name}|${reason}|${component}|${method ?? ""}|${build ?? ""}|${path}`;
    const now = Date.now();
    const prevAt = REPORTED_SIGNATURES.get(sig);
    if (prevAt !== undefined && now - prevAt < REPORT_DEDUP_MS) {
      return;
    }
    REPORTED_SIGNATURES.set(sig, now);
    if (REPORTED_SIGNATURES.size > 40) {
      const oldestKey = REPORTED_SIGNATURES.keys().next().value;
      if (oldestKey !== undefined) REPORTED_SIGNATURES.delete(oldestKey);
    }

    const reportBody: Record<string, string> = {
      kind,
      boundary,
      name,
      path,
      reason,
      component,
    };
    if (method) reportBody.method = method;
    if (build) reportBody.build = build;
    const payload = JSON.stringify(reportBody);

    if (typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function") {
      const blob = new Blob([payload], { type: "application/json" });
      if (navigator.sendBeacon("/api/client-errors", blob)) {
        return;
      }
    }
    if (typeof fetch === "function") {
      void fetch("/api/client-errors", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: payload,
        credentials: "same-origin",
        keepalive: true,
      }).catch(() => {
        // 텔레메트리 실패는 조용히 무시한다.
      });
    }
  } catch {
    // 텔레메트리 직렬화 실패는 복구 화면을 방해하지 않는다.
  }
}

function detectKo(): boolean {
  try {
    const saved = window.localStorage.getItem("pob_ai_lang");
    if (saved === "ko") return true;
    if (saved === "en" || saved === "ja") return false;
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
  state: AppErrorBoundaryState = {
    error: null,
    componentStack: "",
    reloading: false,
    retryNonce: 0,
    copied: false,
  };

  private reloadFallbackTimer: number | null = null;

  static getDerivedStateFromError(error: unknown): Partial<AppErrorBoundaryState> {
    const normalized = normalizeThrownError(error);
    // 이미 청크 리로드가 진행 중이라면 1프레임 오류 카드 깜빡임 없이 바로 로딩 마스크를 표시한다.
    const alreadyReloading = isChunkReloadInProgress();
    return {
      error: normalized,
      reloading: alreadyReloading,
      copied: false,
    };
  }

  componentDidMount(): void {
    if (typeof window !== "undefined") {
      window.addEventListener("popstate", this.handlePopState);
    }
  }

  componentWillUnmount(): void {
    if (typeof window !== "undefined") {
      window.removeEventListener("popstate", this.handlePopState);
    }
    if (this.reloadFallbackTimer !== null) {
      window.clearTimeout(this.reloadFallbackTimer);
      this.reloadFallbackTimer = null;
    }
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    dismissBootMask(true);
    const normalized = normalizeThrownError(error);
    const isChunk = isChunkLoadError(normalized) || isRecentPreloadFailure();
    const stack = info?.componentStack ?? "";

    reportClientUiError(normalized, {
      boundary: "app-root",
      componentStack: stack,
      isChunk,
    });

    if (isChunk && triggerChunkReloadOnce()) {
      this.setState({ reloading: true, componentStack: stack });
      // beforeunload 취소 등으로 새로고침이 보류된 경우 영구 로딩에 갇히지 않게 복구 카드로 전환한다.
      if (this.reloadFallbackTimer !== null) {
        window.clearTimeout(this.reloadFallbackTimer);
      }
      this.reloadFallbackTimer = window.setTimeout(() => {
        this.reloadFallbackTimer = null;
        this.setState((prev) => (prev.reloading ? { reloading: false } : null));
      }, 4500);
      return;
    }

    this.setState({ componentStack: stack });
    console.error("[POB AGENT] Uncaught UI error:", normalized, stack);
  }

  private handlePopState = () => {
    if (this.state.error !== null) {
      this.setState((prev) => ({
        error: null,
        componentStack: "",
        reloading: false,
        copied: false,
        retryNonce: prev.retryNonce + 1,
      }));
    }
  };

  private handleRetry = () => {
    this.setState((prev) => ({
      error: null,
      componentStack: "",
      reloading: false,
      copied: false,
      retryNonce: prev.retryNonce + 1,
    }));
  };

  private handleReload = () => {
    clearChunkReloadGuard();
    window.location.reload();
  };

  private handleGoHome = () => {
    clearChunkReloadGuard();
    window.location.assign("/");
  };

  private handleCopyDetail = () => {
    const { error, componentStack } = this.state;
    if (!error) return;
    const text = [
      `${error.name || "Error"}: ${error.message || ""}`,
      `Path: ${window.location.pathname}${window.location.search}`,
      componentStack ? `Components:${componentStack}` : "",
    ]
      .filter(Boolean)
      .join("\n");
    try {
      void navigator.clipboard?.writeText(text).then(() => {
        this.setState({ copied: true });
      });
    } catch {
      // 클립보드 권한이 없는 환경은 무시한다.
    }
  };

  render(): React.ReactNode {
    const { error, componentStack, reloading, retryNonce, copied } = this.state;
    if (!error) {
      return retryNonce > 0 ? (
        <React.Fragment key={retryNonce}>{this.props.children}</React.Fragment>
      ) : (
        this.props.children
      );
    }

    const isKo = detectKo();
    const isChunk = isChunkLoadError(error) || isRecentPreloadFailure();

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

    const detailLines = [
      `${error.name || "Error"}: ${error.message || "Unknown error"}`,
      componentStack
        ? componentStack
            .split("\n")
            .map((l) => l.trim())
            .filter(Boolean)
            .slice(0, 6)
            .join("\n")
        : "",
    ]
      .filter(Boolean)
      .join("\n\n");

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
                ? "다시 시도하거나 페이지를 새로고침해 주세요."
                : "Please try again or reload the page to continue."}
          </p>
          <div className="app-error-actions">
            {!isChunk && (
              <button
                type="button"
                className="app-error-btn is-primary"
                onClick={this.handleRetry}
              >
                {isKo ? "다시 시도" : "Try Again"}
              </button>
            )}
            <button
              type="button"
              className={isChunk ? "app-error-btn is-primary" : "app-error-btn"}
              onClick={this.handleReload}
            >
              {isKo ? "새로고침" : "Reload Page"}
            </button>
            <button type="button" className="app-error-btn" onClick={this.handleGoHome}>
              {isKo ? "홈으로 이동" : "Go Home"}
            </button>
          </div>
          {detailLines && (
            <details className="app-error-detail">
              <summary>{isKo ? "오류 상세 보기" : "Technical details"}</summary>
              <pre>{detailLines}</pre>
              <button
                type="button"
                className="app-error-btn"
                style={{ marginTop: 8, fontSize: 12, padding: "4px 10px" }}
                onClick={this.handleCopyDetail}
              >
                {copied
                  ? isKo
                    ? "오류 내용 복사됨"
                    : "Copied"
                  : isKo
                    ? "오류 내용 복사"
                    : "Copy details"}
              </button>
            </details>
          )}
        </div>
      </div>
    );
  }
}
