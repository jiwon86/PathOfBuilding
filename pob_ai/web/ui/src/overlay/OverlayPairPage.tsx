// 연결된 Windows PC 관리 및 8자리 수동 기기 승인 전용 페이지 (/overlay/pair).
// 보안 원칙:
// 1) 주소창 프래그먼트(#code=XXXX-XXXX)로 전달된 코드는 즉시 읽고 URL에서 지운다(로그·Referer·리디렉션 유출 차단).
// 2) Google 로그인 완료 후에도 next=/overlay/pair만 사용해 코드가 외부 리디렉션에 남지 않게 한다.
// 3) 웹 로그아웃과 별개로 유지되는 Windows 앱 연결을 언제든 원격으로 즉시 해제할 수 있다.

import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  Download,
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
  onGoDownload?: () => void;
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

function fmtDate(unixSec: number | null | undefined, lang: string): string {
  if (typeof unixSec !== "number" || !Number.isFinite(unixSec) || unixSec <= 0) return "-";
  try {
    const locale = lang === "ko" ? "ko-KR" : lang === "ja" ? "ja-JP" : "en-US";
    return new Date(unixSec * 1000).toLocaleString(locale, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "-";
  }
}

export const OverlayPairPage: React.FC<Props> = ({ onExit, onGoDownload }) => {
  const { isKo, lang } = useI18n();
  const L = useCallback(
    (ko: string, en: string, ja: string) =>
      lang === "ko" ? ko : lang === "ja" ? ja : en,
    [lang],
  );

  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [authLoading, setAuthLoading] = useState(true);

  const [initialCode] = useState<string>(() => readAndStripFragmentCode());
  const [codeInput, setCodeInput] = useState<string>(initialCode);
  const [info, setInfo] = useState<OverlayPairingInfoResponse | null>(null);
  const [infoLoading, setInfoLoading] = useState(false);
  const [selectedSessionId, setSelectedSessionId] = useState<string>("");

  const [submitting, setSubmitting] = useState(false);
  const [decisionResult, setDecisionResult] = useState<"approved" | "denied" | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [devices, setDevices] = useState<OverlayDeviceRecord[]>([]);
  const [devicesLoading, setDevicesLoading] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  useEffect(() => {
    document.title = L(
      "연결된 PC 관리 — POB AGENT",
      "Linked Windows PCs — POB AGENT",
      "連携済み Windows PC 管理 — POB AGENT",
    );
  }, [L]);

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
          if (initialCode) {
            void lookupCode(initialCode);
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
        passiveAccess: true,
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

  const renderManualPairingBody = () => (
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
          aria-label={L("8자리 연결 코드", "8-character link code", "8桁の連携コード")}
          onChange={(e) => setCodeInput(e.target.value.toUpperCase())}
        />
        <button
          type="submit"
          className="btn btn-gold"
          disabled={infoLoading || !codeInput.trim()}
        >
          {infoLoading && <Loader2 size={14} className="spin" />}
          {L("코드 확인", "Verify", "確認")}
        </button>
      </form>

      {decisionResult === "approved" && (
        <div className="ovp-status-banner is-ok" role="status">
          <CheckCircle2 size={16} />
          <span>
            {L(
              "PC 연결을 승인했습니다. 이 창을 닫고 Windows 앱으로 돌아가세요.",
              "PC linked! You can close this tab and return to the Windows app.",
              "PC の連携を承認しました。このタブを閉じて Windows アプリに戻ってください。",
            )}
          </span>
        </div>
      )}

      {decisionResult === "denied" && (
        <div className="ovp-status-banner is-err" role="status">
          <XCircle size={16} />
          <span>
            {L(
              "연결 요청을 거부했습니다.",
              "Link request denied.",
              "連携リクエストを拒否しました。",
            )}
          </span>
        </div>
      )}

      {info && info.status === "pending" && (
        <>
          <div className="ovp-meta-box">
            <div className="ovp-meta-row">
              <span className="ovp-meta-k">{L("요청 PC", "PC", "リクエスト元 PC")}</span>
              <span className="ovp-meta-v">{info.deviceName}</span>
            </div>
            <div className="ovp-meta-row">
              <span className="ovp-meta-k">{L("확인 코드", "Code", "確認コード")}</span>
              <span className="ovp-meta-v">{info.userCode}</span>
            </div>
            <div className="ovp-meta-row">
              <span className="ovp-meta-k">{L("로그인 계정", "Account", "アカウント")}</span>
              <span className="ovp-meta-v">
                {info.user.name} ({info.user.email})
              </span>
            </div>
            <div className="ovp-meta-row">
              <span className="ovp-meta-k">{L("허용 범위", "Access", "許可範囲")}</span>
              <span className="ovp-meta-v">
                {L(
                  "선택한 빌드의 장비 비교 · 패시브 트리 조회 · PoE 2 인게임(.build) 내보내기 (빌드 수정·삭제 불가)",
                  "Read-only item comparison, passive tree guide lookup, and PoE 2 in-game (.build) export",
                  "選択ビルドの装備比較・パッシブツリー参照・PoE 2 ゲーム内(.build)出力専用（編集・削除不可）",
                )}
              </span>
            </div>
          </div>

          {info.builds.length === 0 ? (
            <div className="ovp-status-banner is-err">
              {L(
                "계정에 저장된 빌드가 없습니다. 먼저 웹에서 빌드를 1개 이상 저장해 주세요.",
                "No saved account builds found. Save at least one build on the web first.",
                "アカウントに保存済みのビルドがありません。先にブラウザでビルドを1件以上保存してください。",
              )}
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <strong style={{ fontSize: 12.5, color: "var(--gold)" }}>
                {L(
                  "처음 비교할 내 빌드 선택",
                  "Choose initial build to compare",
                  "最初に比較するビルドを選択",
                )}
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
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="ovp-policy">
            {L(
              "연결된 PC는 최대 30일간 유지되며, 웹에서 로그아웃해도 이 페이지에서 언제든 원격으로 연결을 끊을 수 있습니다.",
              "Linked PCs stay signed in for up to 30 days and can be disconnected anytime from this page.",
              "連携した PC は最大 30 日間維持され、このページからいつでも遠隔で解除できます。",
            )}
          </div>

          <div className="ovp-actions">
            <button
              type="button"
              className="btn btn-danger"
              disabled={submitting}
              onClick={() => void handleDeny()}
            >
              {L("거부", "Deny", "拒否")}
            </button>
            <button
              type="button"
              className="btn btn-gold"
              disabled={submitting || !selectedSessionId}
              onClick={() => void handleApprove()}
            >
              {submitting && <Loader2 size={14} className="spin" />}
              {L("이 PC 연결 승인", "Approve PC", "この PC を承認")}
            </button>
          </div>
        </>
      )}

      {info && info.status !== "pending" && !decisionResult && (
        <div className="ovp-status-banner is-err">
          {L(
            "이미 사용되었거나 만료된 코드입니다. Windows 앱에서 새 연결을 시작해 주세요.",
            "This code has already been used or expired. Start a new sign-in from the Windows app.",
            "このコードは使用済みまたは期限切れです。Windows アプリから再度接続してください。",
          )}
        </div>
      )}
    </>
  );

  return (
    <div className="ovp-page">
      <header className="ovp-topbar">
        <button type="button" className="ovp-brand" onClick={onExit}>
          <span>POB AGENT</span>
          <span className="brand-beta-badge is-compact">WINDOWS</span>
        </button>
        <div className="ovp-topbar-actions">
          {onGoDownload && (
            <button
              type="button"
              className="ovp-top-btn is-gold"
              onClick={onGoDownload}
            >
              <Download size={13} aria-hidden="true" />
              <span>{L("Windows 앱 다운로드", "Windows App", "Windowsアプリ")}</span>
            </button>
          )}
          <LangToggle />
          <button type="button" className="ovp-top-btn" onClick={onExit}>
            {L("홈으로", "Home", "ホーム")}
          </button>
        </div>
      </header>

      <main className="ovp-main">
        {/* 주소창 #code=... 로 진입한 경우에만 수동 코드 승인 카드를 최상단에 표시 */}
        {Boolean(initialCode) && auth?.user && (
          <section
            className="ovp-card"
            aria-label={L("Windows PC 연결 승인", "Approve Windows PC", "Windows PC 連携承認")}
          >
            <h1 className="ovp-heading">
              <ShieldCheck size={20} />
              {L("Windows PC 연결 승인", "Approve Windows PC Link", "Windows PC 連携の承認")}
            </h1>
            <p className="ovp-desc">
              {L(
                "Windows 앱에 표시된 8자리 코드를 확인하고 내 빌드 비교 연결을 승인합니다.",
                "Confirm the 8-character code from your Windows app to approve build comparison access.",
                "Windows アプリに表示された 8 桁のコードを確認して連携を承認します。",
              )}
            </p>
            {renderManualPairingBody()}
          </section>
        )}

        {/* 주 화면: 연결된 Windows PC 관리 */}
        <section
          className="ovp-card"
          aria-label={L("연결된 Windows PC 관리", "Linked Windows PCs", "連携済み Windows PC 管理")}
        >
          <div className="ovp-card-head">
            <h1 className="ovp-heading">
              <Laptop size={19} />
              {auth?.user
                ? L(
                    `연결된 Windows PC (${devices.length})`,
                    `Linked Windows PCs (${devices.length})`,
                    `連携済み Windows PC (${devices.length})`,
                  )
                : L(
                    "연결된 Windows PC 관리",
                    "Manage Linked Windows PCs",
                    "連携済み Windows PC 管理",
                  )}
            </h1>
            {auth?.user && devices.length > 0 && (
              <button
                type="button"
                className="btn btn-sm btn-danger"
                disabled={revokingId !== null}
                onClick={() => void handleRevokeAll()}
              >
                {L("전체 연결 해제", "Disconnect All", "すべて解除")}
              </button>
            )}
          </div>

          <p className="ovp-desc">
            {L(
              "POB AGENT Windows 앱에서 Google 계정으로 로그인한 PC 목록을 확인하고, 사용하지 않는 PC의 연결을 언제든 원격으로 끊을 수 있습니다.",
              "View PCs signed into the POB AGENT Windows app with your Google account and disconnect any device remotely at any time.",
              "POB AGENT Windows アプリで Google ログイン中の PC 一覧を確認し、不要な PC の連携をいつでも遠隔で解除できます。",
            )}
          </p>

          {errorMsg && (
            <div className="ovp-status-banner is-err" role="alert">
              <XCircle size={15} />
              <span>{errorMsg}</span>
            </div>
          )}

          {authLoading ? (
            <div className="ovp-loading-row">
              <Loader2 size={16} className="spin" />
              <span>{L("로그인 상태 확인 중…", "Checking sign-in status…", "ログイン状態を確認中…")}</span>
            </div>
          ) : !auth?.user ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div className="ovp-policy">
                {L(
                  "연결된 PC 목록을 보거나 해제하려면 Windows 앱에서 사용한 것과 동일한 Google 계정으로 로그인해 주세요. 로그인 후 이 화면으로 바로 돌아옵니다.",
                  "Sign in with the same Google account used in the Windows app to view or disconnect linked PCs. You will return here right after signing in.",
                  "連携済み PC を確認・解除するには、Windows アプリと同じ Google アカウントでログインしてください。ログイン後すぐにこの画面へ戻ります。",
                )}
              </div>
              {auth?.enabled ? (
                <div>
                  <a className="btn btn-gold" href={api.googleLoginUrl("/overlay/pair")}>
                    <LogIn size={15} />
                    {L("Google 계정으로 로그인", "Sign in with Google", "Googleアカウントでログイン")}
                  </a>
                </div>
              ) : (
                <div className="ovp-status-banner is-info">
                  <ShieldCheck size={15} />
                  <span>
                    {L(
                      "현재 로컬 미리보기 서버에는 Google 로그인이 설정되어 있지 않습니다. pobagent.com 운영 사이트에서 로그인하면 연결된 PC를 확인하고 해제할 수 있습니다.",
                      "Google sign-in is not configured on this local preview server. Sign in on pobagent.com to view and manage your linked PCs.",
                      "このローカルプレビュー環境では Google ログインが未設定です。pobagent.com 本番サイトでログインすると連携済み PC を管理できます。",
                    )}
                  </span>
                </div>
              )}
            </div>
          ) : devicesLoading ? (
            <div className="ovp-loading-row">
              <Loader2 size={14} className="spin" />
              <span>
                {L("연결된 PC 목록 불러오는 중…", "Loading linked PCs…", "連携済み PC を読み込み中…")}
              </span>
            </div>
          ) : devices.length === 0 ? (
            <div className="ovp-empty-box">
              <p className="ovp-desc">
                {L(
                  "현재 연결된 Windows PC가 없습니다. Windows 앱 상단에서 Google 계정으로 로그인하면 이 목록에 자동으로 표시됩니다.",
                  "No Windows PCs are currently linked. Sign in with Google inside the Windows app and it will appear here automatically.",
                  "現在連携されている Windows PC はありません。Windows アプリ上部から Google ログインすると自動的に表示されます。",
                )}
              </p>
              {onGoDownload && (
                <div>
                  <button
                    type="button"
                    className="btn btn-sm btn-gold"
                    onClick={onGoDownload}
                  >
                    <Download size={13} />
                    {L("Windows 앱 다운로드", "Download Windows App", "Windowsアプリをダウンロード")}
                  </button>
                </div>
              )}
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {devices.map((dev) => (
                <div key={dev.tokenId} className="ovp-device-row">
                  <div className="ovp-device-info">
                    <span className="ovp-device-name">{dev.deviceName}</span>
                    <span className="ovp-device-sub">
                      {dev.buildName
                        ? `${dev.game ? dev.game.toUpperCase() + " · " : ""}${dev.buildName}`
                        : L("선택된 빌드 없음", "No build selected", "ビルド未選択")}
                      {" · "}
                      {L("만료", "Expires", "有効期限")} {fmtDate(dev.expiresAt, lang)}
                      {dev.lastUsedAt
                        ? ` · ${L("최근 사용", "Last used", "最終利用")} ${fmtDate(dev.lastUsedAt, lang)}`
                        : ""}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="btn btn-sm btn-danger"
                    disabled={revokingId !== null}
                    onClick={() => void handleRevokeOne(dev.tokenId)}
                  >
                    <Trash2 size={13} />
                    {L("연결 해제", "Disconnect", "解除")}
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* 일반 진입 시 구버전 8자리 코드 수동 연결은 접힘 영역으로 하위 호환 유지 */}
        {auth?.user && !initialCode && (
          <details className="ovp-card ovp-manual-details">
            <summary className="ovp-manual-summary">
              <span>
                {L(
                  "8자리 코드로 수동 연결 (구버전 앱용)",
                  "Manual 8-character code link (legacy)",
                  "8桁コードで手動連携（旧バージョン用）",
                )}
              </span>
              <ChevronDown size={14} aria-hidden="true" />
            </summary>
            <div className="ovp-manual-body">{renderManualPairingBody()}</div>
          </details>
        )}
      </main>
    </div>
  );
};
