// 시스템 기본 브라우저에서 Tauri 2 데스크톱 오버레이 기기를 안전하게 페어링 승인·해지하는 전용 페이지 (/overlay/pair).
// 보안 원칙:
// 1) 주소창 프래그먼트(#code=XXXX-XXXX)로 전달된 코드는 즉시 읽고 URL에서 지운다(로그·Referer·OAuth next 유출 차단).
// 2) Google 로그인 완료 후에도 next=/overlay/pair만 사용해 코드가 외부 리디렉션에 남지 않게 한다.
// 3) 게스트 쿠키 빌드가 아닌 Google 계정 소유 빌드만 연결하며, 웹 로그아웃과 별개로 유지되는 기기 토큰을 언제든 즉시 해지할 수 있다.

import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Laptop,
  Loader2,
  LogIn,
  ShieldCheck,
  Trash2,
  XCircle,
} from "lucide-react";
import { api, formatApiError } from "../api";
import { LangToggle, useI18n } from "../i18n";
import type {
  AuthStatus,
  OverlayDeviceRecord,
  OverlayPairingInfoResponse,
} from "../types";
import "./OverlayPairPage.css";

interface Props {
  onExit: () => void;
}

function readAndStripFragmentCode(): string {
  if (typeof window === "undefined") return "";
  const hash = window.location.hash ?? "";
  const m = /(?:^#|&)code=([A-Za-z0-9-]{4,16})/i.exec(hash);
  if (!m) return "";
  const code = m[1].toUpperCase();
  try {
    // 프래그먼트의 코드를 메모리로 옮긴 즉시 주소창에서 제거한다.
    window.history.replaceState(null, "", window.location.pathname);
  } catch {
    // 히스토리 API 제한 무시
  }
  return code;
}

function fmtDate(unixSec: number | null | undefined, isKo: boolean): string {
  if (typeof unixSec !== "number" || !Number.isFinite(unixSec) || unixSec <= 0) return "-";
  try {
    return new Date(unixSec * 1000).toLocaleString(isKo ? "ko-KR" : "en-US", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "-";
  }
}

export const OverlayPairPage: React.FC<Props> = ({ onExit }) => {
  const { isKo, t } = useI18n();
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [authLoading, setAuthLoading] = useState(true);

  const [codeInput, setCodeInput] = useState<string>(() => readAndStripFragmentCode());
  const [info, setInfo] = useState<OverlayPairingInfoResponse | null>(null);
  const [infoLoading, setInfoLoading] = useState(false);
  const [selectedSessionId, setSelectedSessionId] = useState<string>("");

  const [submitting, setSubmitting] = useState(false);
  const [decisionResult, setDecisionResult] = useState<"approved" | "denied" | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [devices, setDevices] = useState<OverlayDeviceRecord[]>([]);
  const [devicesLoading, setDevicesLoading] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  const loadDevices = useCallback(async () => {
    setDevicesLoading(true);
    try {
      const res = await api.myOverlayDevices();
      setDevices(res.devices ?? []);
    } catch {
      // 비로그인 또는 일시 오류 시 빈 목록 유지
    } finally {
      setDevicesLoading(false);
    }
  }, []);

  const lookupCode = useCallback(
    async (rawCode: string) => {
      const normalized = rawCode.trim().toUpperCase();
      if (!normalized) return;
      setInfoLoading(true);
      setErrorMsg(null);
      setDecisionResult(null);
      try {
        const res = await api.overlayPairingInfo(normalized);
        setInfo(res);
        setSelectedSessionId(res.builds[0]?.sessionId ?? "");
      } catch (err) {
        setInfo(null);
        setErrorMsg(formatApiError(err, isKo));
      } finally {
        setInfoLoading(false);
      }
    },
    [isKo],
  );

  useEffect(() => {
    let alive = true;
    (async () => {
      setAuthLoading(true);
      try {
        const me = await api.authMe();
        if (!alive) return;
        setAuth(me);
        if (me.user) {
          void loadDevices();
          if (codeInput) {
            void lookupCode(codeInput);
          }
        }
      } catch (err) {
        if (!alive) return;
        setErrorMsg(formatApiError(err, isKo));
      } finally {
        if (alive) setAuthLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
    // 최초 마운트 시 1회 실행(프래그먼트 초기 코드 포함)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleApprove = async () => {
    if (!info || !selectedSessionId || submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await api.overlayPairingApprove({
        userCode: info.userCode,
        sessionId: selectedSessionId,
      });
      setDecisionResult(res.status);
      setInfo((prev) => (prev ? { ...prev, status: res.status } : null));
      void loadDevices();
    } catch (err) {
      setErrorMsg(formatApiError(err, isKo));
    } finally {
      setSubmitting(false);
    }
  };

  const handleDeny = async () => {
    if (!info || submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await api.overlayPairingApprove({
        userCode: info.userCode,
        decision: "deny",
      });
      setDecisionResult(res.status);
      setInfo((prev) => (prev ? { ...prev, status: res.status } : null));
    } catch (err) {
      setErrorMsg(formatApiError(err, isKo));
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevokeOne = async (tokenId: string) => {
    setRevokingId(tokenId);
    setErrorMsg(null);
    try {
      await api.revokeOverlayDevice(tokenId);
      setDevices((prev) => prev.filter((d) => d.tokenId !== tokenId));
    } catch (err) {
      setErrorMsg(formatApiError(err, isKo));
    } finally {
      setRevokingId(null);
    }
  };

  const handleRevokeAll = async () => {
    setRevokingId("__all__");
    setErrorMsg(null);
    try {
      await api.revokeAllOverlayDevices();
      setDevices([]);
    } catch (err) {
      setErrorMsg(formatApiError(err, isKo));
    } finally {
      setRevokingId(null);
    }
  };

  return (
    <div className="ovp-page">
      <header className="ovp-topbar">
        <button type="button" className="ovp-brand" onClick={onExit}>
          <span>POB AGENT</span>
          <span className="brand-beta-badge is-compact">OVERLAY</span>
        </button>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <LangToggle />
          <button type="button" className="btn btn-sm" onClick={onExit}>
            {t("웹 빌더로 돌아가기", "Back to Builder")}
          </button>
        </div>
      </header>

      <main className="ovp-main">
        <section className="ovp-card" aria-label={t("데스크톱 오버레이 기기 연결", "Desktop Overlay Pairing")}>
          <h1 className="ovp-heading">
            <ShieldCheck size={20} />
            {t("POB AGENT 데스크톱 오버레이 기기 연결", "Connect POB AGENT Desktop Overlay")}
          </h1>
          <p className="ovp-desc">
            {t(
              "데스크톱 앱에 표시된 8자리 기기 코드를 확인하고, 비교 기준으로 사용할 내 계정 빌드를 선택해 승인합니다.",
              "Verify the 8-character code shown in the desktop app and select one of your account builds for overlay item comparisons.",
            )}
          </p>

          {authLoading ? (
            <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--text-muted)" }}>
              <Loader2 size={16} className="spin" />
              {t("로그인 상태 확인 중…", "Checking sign-in status…")}
            </div>
          ) : !auth?.user ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div className="ovp-policy">
                {t(
                  "오버레이 기기 연결은 Google 로그인한 계정이 소유한 빌드에서만 사용할 수 있습니다. 로그인 후 이 페이지로 바로 돌아옵니다.",
                  "Desktop overlay pairing is available for builds owned by a Google-signed-in account. You will return here right after signing in.",
                )}
              </div>
              {auth?.enabled ? (
                <div>
                  <a className="btn btn-gold" href={api.googleLoginUrl("/overlay/pair")}>
                    <LogIn size={15} />
                    {t("Google 계정으로 로그인", "Sign in with Google")}
                  </a>
                </div>
              ) : (
                <div className="ovp-status-banner is-err">
                  {t(
                    "현재 로컬 환경에는 Google OAuth가 비활성화되어 있습니다.",
                    "Google OAuth is disabled in this environment.",
                  )}
                </div>
              )}
            </div>
          ) : (
            <>
              <form
                className="ovp-code-form"
                onSubmit={(e) => {
                  e.preventDefault();
                  void lookupCode(codeInput);
                }}
              >
                <input
                  type="text"
                  className="ovp-code-input"
                  value={codeInput}
                  maxLength={12}
                  placeholder="ABCD-1234"
                  aria-label={t("기기 페어링 코드", "Device pairing code")}
                  onChange={(e) => setCodeInput(e.target.value.toUpperCase())}
                />
                <button
                  type="submit"
                  className="btn btn-gold"
                  disabled={infoLoading || !codeInput.trim()}
                >
                  {infoLoading && <Loader2 size={14} className="spin" />}
                  {t("코드 확인", "Verify")}
                </button>
              </form>

              {errorMsg && (
                <div className="ovp-status-banner is-err" role="alert">
                  <XCircle size={15} />
                  <span>{errorMsg}</span>
                </div>
              )}

              {decisionResult === "approved" && (
                <div className="ovp-status-banner is-ok" role="status">
                  <CheckCircle2 size={16} />
                  <span>
                    {t(
                      "기기 연결을 승인했습니다! 이제 이 창을 닫고 POB AGENT 데스크톱 앱으로 돌아가세요.",
                      "Device approved! You can close this tab and return to the POB AGENT desktop app.",
                    )}
                  </span>
                </div>
              )}

              {decisionResult === "denied" && (
                <div className="ovp-status-banner is-err" role="status">
                  <XCircle size={16} />
                  <span>
                    {t("기기 연결 요청을 거부했습니다.", "Device pairing request denied.")}
                  </span>
                </div>
              )}

              {info && info.status === "pending" && (
                <>
                  <div className="ovp-meta-box">
                    <div className="ovp-meta-row">
                      <span className="ovp-meta-k">{t("요청 기기", "Device")}</span>
                      <span className="ovp-meta-v">{info.deviceName}</span>
                    </div>
                    <div className="ovp-meta-row">
                      <span className="ovp-meta-k">{t("확인 코드", "Code")}</span>
                      <span className="ovp-meta-v">{info.userCode}</span>
                    </div>
                    <div className="ovp-meta-row">
                      <span className="ovp-meta-k">{t("승인 계정", "Account")}</span>
                      <span className="ovp-meta-v">
                        {info.user.name} ({info.user.email})
                      </span>
                    </div>
                    <div className="ovp-meta-row">
                      <span className="ovp-meta-k">{t("부여 권한", "Scope")}</span>
                      <span className="ovp-meta-v">
                        {t("읽기 전용 아이템 슬롯 비교 (overlay:compare)", "Read-only item slot compare (overlay:compare)")}
                      </span>
                    </div>
                  </div>

                  {info.builds.length === 0 ? (
                    <div className="ovp-status-banner is-err">
                      {t(
                        "계정에 저장된 빌드가 없습니다. 먼저 웹 빌더에서 빌드를 1개 이상 저장해 주세요.",
                        "No saved account builds found. Save at least one build in the web builder first.",
                      )}
                    </div>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                      <strong style={{ fontSize: 12.5, color: "var(--gold)" }}>
                        {t("처음 비교할 계정 빌드 선택", "Choose the initial build to compare")}
                      </strong>
                      <div className="ovp-builds-list" role="radiogroup">
                        {info.builds.map((b) => {
                          const selected = selectedSessionId === b.sessionId;
                          return (
                            <button
                              key={b.sessionId}
                              type="button"
                              role="radio"
                              aria-checked={selected}
                              className={`ovp-build-opt ${selected ? "is-selected" : ""}`}
                              onClick={() => setSelectedSessionId(b.sessionId)}
                            >
                              <div>
                                <div className="ovp-build-title">{b.name}</div>
                                <div className="ovp-build-sub">
                                  {b.game.toUpperCase()} · Lv.{b.summary?.level ?? 1}{" "}
                                  {b.summary?.ascendClassName || b.summary?.className || ""}
                                </div>
                              </div>
                              <span className="ov-meta-pill">rev.{b.revision}</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  <div className="ovp-policy">
                    {t(
                      "안내: 선택한 빌드는 처음 비교할 기준 빌드이며, 연결된 기기에서 본인 계정 소유 빌드 목록(추후 추가되는 빌드 포함)을 확인하고 비교 대상을 전환할 수 있습니다. 웹 브라우저에서 로그아웃해도 기기 연결은 최대 30일간 유지되며, 원본 빌드 XML 공유 권한은 부여되지 않고 아래 목록에서 언제든 즉시 해지할 수 있습니다.",
                      "Note: The selected build is your initial target; the paired device can list your account-owned builds (including future ones) and switch the active comparison target. Device pairing stays active for up to 30 days independently of web logout, grants no raw XML share access, and can be revoked instantly below.",
                    )}
                  </div>

                  <div className="ovp-actions">
                    <button
                      type="button"
                      className="btn btn-danger"
                      disabled={submitting}
                      onClick={() => void handleDeny()}
                    >
                      {t("거부", "Deny")}
                    </button>
                    <button
                      type="button"
                      className="btn btn-gold"
                      disabled={submitting || !selectedSessionId}
                      onClick={() => void handleApprove()}
                    >
                      {submitting && <Loader2 size={14} className="spin" />}
                      {t("이 기기 연결 승인", "Approve Device")}
                    </button>
                  </div>
                </>
              )}

              {info && info.status !== "pending" && !decisionResult && (
                <div className="ovp-status-banner is-err">
                  {t(
                    `이 코드는 이미 처리되었거나 만료되었습니다 (상태: ${info.status}). 데스크톱 앱에서 새 코드를 발급해 주세요.`,
                    `This code is no longer pending (status: ${info.status}). Request a new code in the desktop app.`,
                  )}
                </div>
              )}
            </>
          )}
        </section>

        {/* 연결된 데스크톱 기기 관리 (개별 / 일괄 즉시 해지) */}
        {auth?.user && (
          <section className="ovp-card" aria-label={t("연결된 오버레이 기기", "Connected Overlay Devices")}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
              <h2 className="ovp-heading" style={{ fontSize: 15 }}>
                <Laptop size={17} />
                {t(`연결된 데스크톱 기기 (${devices.length})`, `Connected Desktop Devices (${devices.length})`)}
              </h2>
              {devices.length > 0 && (
                <button
                  type="button"
                  className="btn btn-sm btn-danger"
                  disabled={revokingId !== null}
                  onClick={() => void handleRevokeAll()}
                >
                  {t("전체 해제", "Revoke All")}
                </button>
              )}
            </div>

            {devicesLoading ? (
              <div style={{ display: "flex", alignItems: "center", gap: 6, color: "var(--text-muted)", fontSize: 12.5 }}>
                <Loader2 size={14} className="spin" />
                {t("기기 목록 불러오는 중…", "Loading connected devices…")}
              </div>
            ) : devices.length === 0 ? (
              <p className="ovp-desc">
                {t("현재 연결된 데스크톱 오버레이 기기가 없습니다.", "No connected desktop overlay devices.")}
              </p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {devices.map((dev) => (
                  <div key={dev.tokenId} className="ovp-device-row">
                    <div className="ovp-device-info">
                      <span className="ovp-device-name">{dev.deviceName}</span>
                      <span className="ovp-device-sub">
                        {dev.buildName
                          ? `${dev.game ? dev.game.toUpperCase() + " · " : ""}${dev.buildName}`
                          : t("연결된 빌드 없음", "No linked build")}
                        {" · "}
                        {t("만료", "Expires")} {fmtDate(dev.expiresAt, isKo)}
                        {dev.lastUsedAt ? ` · ${t("최근 사용", "Last used")} ${fmtDate(dev.lastUsedAt, isKo)}` : ""}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-sm btn-danger"
                      disabled={revokingId !== null}
                      onClick={() => void handleRevokeOne(dev.tokenId)}
                    >
                      <Trash2 size={13} />
                      {t("해제", "Revoke")}
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  );
};
