// Tauri 2 로컬 전용 오버레이 창 UI — 웹 공용 파서·판정 카드(src/overlay/*)를 그대로 재사용한다.
// 장기 기기 토큰·고정 HTTPS 통신·수동 1회 클립보드 읽기는 모두 Rust 코어가 소유한다.

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { Keyboard, Loader2, LogOut, RefreshCw, ShieldAlert, X } from "lucide-react";
import type {
  ClipboardNormalizationReport,
  EconomyLookupResponse,
  GameId,
  ItemCompareSlotsResponse,
} from "../../web/ui/src/types";
import {
  looksLikeItemClipboard,
  parseItemClipboard,
  type ParsedClipboardItem,
} from "../../web/ui/src/overlay/itemClipboardParser";
import { evaluateItemDecision } from "../../web/ui/src/overlay/itemDecisionRules";
import {
  ItemDecisionCard,
  type EconomyCardState,
  type SlotComparisonCardState,
} from "../../web/ui/src/overlay/ItemDecisionCard";

interface PairedBuildSummary {
  sessionId: string;
  name: string;
  game: GameId;
  revision?: number;
  treeVersion?: string | null;
}

interface OverlayConnectionState {
  apiOrigin: string;
  hotkey: string;
  paired: boolean;
  userName?: string | null;
  deviceName?: string | null;
  activeBuild?: PairedBuildSummary | null;
  builds: PairedBuildSummary[];
  statusError?: string | null;
  isElevated?: boolean;
  needsAdminForGame?: boolean;
}

interface GoogleAuthUpdatePayload {
  status: "approved" | "cancelled" | "timeout" | "error";
  message?: string | null;
  state?: OverlayConnectionState | null;
}

interface ClipboardCapturePayload {
  text?: string | null;
  rejectedReason?: string | null;
  elevationRequired?: boolean;
}

interface OverlayCompareOutcome {
  ok: boolean;
  data?: ItemCompareSlotsResponse | null;
  blockedNormalization?: ClipboardNormalizationReport | null;
  errorCode?: string | null;
  errorMessage?: string | null;
}

const SLOT_LABELS_KO: Record<string, string> = {
  "Ring 1": "반지 1",
  "Ring 2": "반지 2",
  Amulet: "목걸이",
  Belt: "허리띠",
  Helmet: "투구",
  "Body Armour": "갑옷",
  Gloves: "장갑",
  Boots: "장화",
  "Weapon 1": "주무기",
  "Weapon 2": "보조장비",
};

function resolveEconomyKind(parsed: ParsedClipboardItem): "unique" | "exchange" | null {
  if (parsed.unidentified) return null;
  if (parsed.rarity === "unique") return "unique";
  if (
    parsed.rarity === "currency" ||
    parsed.category === "currency" ||
    parsed.category === "rune" ||
    parsed.category === "soul_core"
  ) {
    return "exchange";
  }
  return null;
}

/** Google 공식 4색 G 마크 SVG */
const GoogleGIcon: React.FC = () => (
  <svg
    width="14"
    height="14"
    viewBox="0 0 18 18"
    aria-hidden="true"
    style={{ display: "block", flexShrink: 0 }}
  >
    <path
      fill="#4285F4"
      d="M17.64 9.205c0-.639-.057-1.252-.164-1.841H9v3.481h4.844a4.14 4.14 0 0 1-1.796 2.716v2.259h2.908c1.702-1.567 2.684-3.875 2.684-6.615z"
    />
    <path
      fill="#34A853"
      d="M9 18c2.43 0 4.467-.806 5.956-2.18l-2.908-2.259c-.806.54-1.837.86-3.048.86-2.344 0-4.328-1.584-5.036-3.711H.957v2.332A8.997 8.997 0 0 0 9 18z"
    />
    <path
      fill="#FBBC05"
      d="M3.964 10.71A5.41 5.41 0 0 1 3.682 9c0-.593.102-1.17.282-1.71V4.958H.957A8.996 8.996 0 0 0 0 9c0 1.452.348 2.827.957 4.042l3.007-2.332z"
    />
    <path
      fill="#EA4335"
      d="M9 3.58c1.321 0 2.508.454 3.44 1.345l2.582-2.58C13.463.891 11.426 0 9 0A8.997 8.997 0 0 0 .957 4.958L3.964 7.29C4.672 5.163 6.656 3.58 9 3.58z"
    />
  </svg>
);

const MODIFIER_CODES = new Set([
  "ControlLeft",
  "ControlRight",
  "AltLeft",
  "AltRight",
  "ShiftLeft",
  "ShiftRight",
  "MetaLeft",
  "MetaRight",
]);

/** KeyboardEvent를 Rust overlay_set_hotkey가 이해하는 정규 단축키 문자열로 변환한다. */
function keyboardEventToHotkey(e: KeyboardEvent): string | null {
  if (MODIFIER_CODES.has(e.code)) return null;
  if (e.metaKey) return "Meta+Unsupported";

  let keyPart: string | null = null;
  if (/^Key[A-Z]$/.test(e.code)) {
    keyPart = e.code.slice(3);
  } else if (/^Digit[0-9]$/.test(e.code)) {
    keyPart = e.code.slice(5);
  } else if (/^F([1-9]|1[0-2])$/.test(e.code)) {
    keyPart = e.code;
  } else if (
    [
      "Space",
      "Backquote",
      "Minus",
      "Equal",
      "BracketLeft",
      "BracketRight",
      "Semicolon",
      "Quote",
      "Comma",
      "Period",
      "Slash",
      "Insert",
      "Home",
      "End",
      "PageUp",
      "PageDown",
    ].includes(e.code)
  ) {
    keyPart = e.code;
  }
  if (!keyPart) return null;

  const parts: string[] = [];
  if (e.ctrlKey) parts.push("Ctrl");
  if (e.altKey) parts.push("Alt");
  if (e.shiftKey) parts.push("Shift");
  parts.push(keyPart);
  return parts.join("+");
}

function isNonEquippable(parsed: ParsedClipboardItem): boolean {
  return (
    parsed.unidentified ||
    parsed.rarity === "currency" ||
    parsed.rarity === "gem" ||
    parsed.category === "currency" ||
    parsed.category === "rune" ||
    parsed.category === "soul_core" ||
    parsed.category === "gem"
  );
}

export const OverlayApp: React.FC = () => {
  const [lang, setLang] = useState<"ko" | "en">("ko");
  const isKo = lang === "ko";
  const t = (ko: string, en: string) => (isKo ? ko : en);

  const [game, setGame] = useState<GameId>("poe2");
  const [conn, setConn] = useState<OverlayConnectionState>({
    apiOrigin: "https://pobagent.com",
    hotkey: "Ctrl+D",
    paired: false,
    builds: [],
  });
  const [authInFlight, setAuthInFlight] = useState(false);
  const [authNotice, setAuthNotice] = useState<string | null>(null);
  const [refreshingState, setRefreshingState] = useState(false);
  const [hotkeyRecording, setHotkeyRecording] = useState(false);
  const [hotkeyError, setHotkeyError] = useState<string | null>(null);

  const [rawText, setRawText] = useState<string>("");
  const [captureNotice, setCaptureNotice] = useState<string | null>(null);
  const [elevationRequired, setElevationRequired] = useState<boolean>(false);
  const [restartingAdmin, setRestartingAdmin] = useState<boolean>(false);
  const [economyState, setEconomyState] = useState<EconomyCardState | null>(null);
  const [slotState, setSlotState] = useState<SlotComparisonCardState | null>(null);
  const [busyCompare, setBusyCompare] = useState(false);

  const seqRef = useRef(0);

  const refreshState = useCallback(async () => {
    setRefreshingState(true);
    try {
      const next = await invoke<OverlayConnectionState>("overlay_get_state");
      setConn(next);
      if (next.isElevated) {
        setElevationRequired(false);
      } else if (next.needsAdminForGame) {
        setElevationRequired(true);
      }
      if (next.activeBuild?.game) {
        setGame(next.activeBuild.game);
      }
    } catch (err) {
      setCaptureNotice(String(err));
    } finally {
      setRefreshingState(false);
    }
  }, []);

  useEffect(() => {
    void refreshState();
  }, [refreshState]);

  const parsed = useMemo(
    () => (looksLikeItemClipboard(rawText) ? parseItemClipboard(rawText) : null),
    [rawText],
  );
  const decision = useMemo(() => (parsed ? evaluateItemDecision(parsed) : null), [parsed]);

  const analyzeClipboardText = useCallback(
    async (text: string, activeGame: GameId) => {
      if (!looksLikeItemClipboard(text)) {
        setCaptureNotice(
          isKo
            ? "PoE 아이템 텍스트가 아닙니다. 인게임에서 아이템 위에 마우스를 올리고 Ctrl+Alt+C 또는 Ctrl+C 후 단축키를 누르세요."
            : "Clipboard does not contain a PoE item. Copy an item with Ctrl+Alt+C / Ctrl+C first.",
        );
        return;
      }
      const seq = ++seqRef.current;
      setCaptureNotice(null);
      setRawText(text);
      // 시세 판단 우선: 새 아이템을 읽으면 이전 빌드 비교 결과를 비우고 시세만 즉시 조회한다.
      setSlotState(null);
      setBusyCompare(false);
      const itemParsed = parseItemClipboard(text);
      const ecoKind = resolveEconomyKind(itemParsed);

      // 공개 참고 시세(poe.ninja) 비동기 조회 — 한·영 모두 직접 조회
      if (ecoKind) {
        const queryName = (itemParsed.name || itemParsed.baseType).trim();
        const queryBase =
          ecoKind === "unique" && itemParsed.lang === "en" && itemParsed.baseType !== queryName
            ? itemParsed.baseType
            : undefined;
        setEconomyState({ loading: true, data: null, error: null });
        void invoke<EconomyLookupResponse>("overlay_lookup_economy", {
          game: activeGame,
          name: queryName,
          kind: ecoKind,
          base: queryBase ?? null,
          corrupted: ecoKind === "unique" ? itemParsed.corrupted : null,
        })
          .then((data) => {
            if (seq !== seqRef.current) return;
            setEconomyState({ loading: false, data, error: null });
          })
          .catch((err) => {
            if (seq !== seqRef.current) return;
            setEconomyState({ loading: false, data: null, error: String(err) });
          });
      } else {
        setEconomyState(null);
      }
    },
    [isKo],
  );

  // 온디맨드 내 빌드 비교 — 유저가 [내 빌드와 비교] 버튼을 클릭할 때만 실행한다.
  const handleRunBuildCompare = useCallback(async () => {
    if (!rawText || !parsed || !conn.paired || !conn.activeBuild || isNonEquippable(parsed) || busyCompare) return;
    const seq = seqRef.current;
    setBusyCompare(true);
    setCaptureNotice(null);
    setSlotState({ loading: true, data: null, activeSlot: null, blockedNormalization: null });
    try {
      const outcome = await invoke<OverlayCompareOutcome>("overlay_compare_slots", {
        raw: rawText,
      });
      if (seq !== seqRef.current) return;
      if (outcome.ok && outcome.data) {
        const firstOk = outcome.data.results.find((r) => r.ok)?.slot ?? outcome.data.results[0]?.slot ?? null;
        setSlotState({
          loading: false,
          data: outcome.data,
          activeSlot: firstOk,
          blockedNormalization: null,
        });
      } else {
        setSlotState({
          loading: false,
          data: null,
          activeSlot: null,
          error: outcome.errorMessage ?? null,
          blockedNormalization: outcome.blockedNormalization ?? null,
        });
        if (outcome.errorCode === "auth_invalid" || outcome.errorCode === "build_unavailable") {
          void refreshState();
        }
        if (outcome.errorMessage) {
          setCaptureNotice(outcome.errorMessage);
        }
      }
    } catch (err) {
      if (seq !== seqRef.current) return;
      setSlotState(null);
      setCaptureNotice(String(err));
    } finally {
      if (seq === seqRef.current) setBusyCompare(false);
    }
  }, [rawText, parsed, conn.paired, conn.activeBuild, busyCompare, refreshState]);

  // Rust 단축키(기본 Ctrl+D)에서 지정된 overlay 창으로만 전송된 1회 클립보드 이벤트 수신
  useEffect(() => {
    const unlistenPromise = listen<ClipboardCapturePayload>("overlay-clipboard-item", (event) => {
      const payload = event.payload;
      if (payload.elevationRequired) {
        setElevationRequired(true);
        setCaptureNotice(null);
        return;
      }
      if (payload.rejectedReason) {
        setCaptureNotice(payload.rejectedReason);
        return;
      }
      if (payload.text) {
        setElevationRequired(false);
        void analyzeClipboardText(payload.text, conn.activeBuild?.game ?? game);
      }
    });
    return () => {
      void unlistenPromise.then((fn) => fn());
    };
  }, [analyzeClipboardText, conn.activeBuild?.game, game]);

  const handleRestartAsAdmin = async () => {
    setRestartingAdmin(true);
    setCaptureNotice(null);
    try {
      await invoke("overlay_restart_as_admin");
    } catch (err) {
      setRestartingAdmin(false);
      setCaptureNotice(String(err));
    }
  };

  // 단축키 변경 녹화 모드: ESC는 녹화 취소, 그 외 키 조합은 Rust 전역 단축키로 즉시 등록·저장
  const stopHotkeyRecording = useCallback(async () => {
    setHotkeyRecording(false);
    setHotkeyError(null);
    try {
      await invoke("overlay_set_hotkey_recording", { recording: false });
    } catch {
      // 이미 복구됨
    }
  }, []);

  const toggleHotkeyRecording = async () => {
    if (hotkeyRecording) {
      await stopHotkeyRecording();
      return;
    }
    setHotkeyError(null);
    setHotkeyRecording(true);
    try {
      await invoke("overlay_set_hotkey_recording", { recording: true });
    } catch (err) {
      setHotkeyRecording(false);
      setHotkeyError(String(err));
    }
  };

  const applyHotkeyString = useCallback(async (hotkeyStr: string) => {
    setHotkeyError(null);
    try {
      const next = await invoke<OverlayConnectionState>("overlay_set_hotkey", {
        hotkey: hotkeyStr,
      });
      setConn(next);
      setHotkeyRecording(false);
    } catch (err) {
      setHotkeyError(String(err));
    }
  }, []);

  // ESC 키 처리: 단축키 녹화 중이면 녹화만 취소, 평소에는 오버레이 숨김
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (hotkeyRecording) {
        e.preventDefault();
        e.stopPropagation();
        if (e.key === "Escape") {
          void stopHotkeyRecording();
          return;
        }
        const combo = keyboardEventToHotkey(e);
        if (combo) {
          void applyHotkeyString(combo);
        }
        return;
      }
      if (e.key === "Escape") {
        void invoke("overlay_hide");
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [hotkeyRecording, stopHotkeyRecording, applyHotkeyString]);

  // Rust 루프백 Google OAuth 완료/취소/오류 이벤트 수신
  useEffect(() => {
    const unlistenPromise = listen<GoogleAuthUpdatePayload>("overlay-auth-updated", (event) => {
      const payload = event.payload;
      setAuthInFlight(false);
      if (payload.status === "approved" && payload.state) {
        setAuthNotice(null);
        setCaptureNotice(null);
        setConn(payload.state);
        if (payload.state.activeBuild?.game) {
          setGame(payload.state.activeBuild.game);
        }
        return;
      }
      if (payload.message) {
        setAuthNotice(payload.message);
      }
    });
    return () => {
      void unlistenPromise.then((fn) => fn());
    };
  }, []);

  const handleStartGoogleLogin = async () => {
    setAuthNotice(null);
    setCaptureNotice(null);
    setAuthInFlight(true);
    try {
      await invoke("overlay_start_google_login");
    } catch (err) {
      setAuthInFlight(false);
      setAuthNotice(String(err));
    }
  };

  const handleCancelGoogleLogin = async () => {
    setAuthInFlight(false);
    try {
      await invoke("overlay_cancel_google_login");
    } catch {
      // 이미 종료된 리스너는 무시
    }
  };

  const handleRevoke = async () => {
    setAuthInFlight(false);
    setAuthNotice(null);
    try {
      const next = await invoke<OverlayConnectionState>("overlay_revoke_pairing");
      setConn(next);
      setSlotState(null);
    } catch (err) {
      setCaptureNotice(String(err));
    }
  };

  const handleSwitchBuild = async (opaqueSessionId: string) => {
    if (!opaqueSessionId) return;
    try {
      const next = await invoke<OverlayConnectionState>("overlay_switch_build", {
        sessionId: opaqueSessionId,
      });
      setConn(next);
      if (next.activeBuild?.game) setGame(next.activeBuild.game);
      setSlotState(null);
      if (rawText) {
        void analyzeClipboardText(rawText, next.activeBuild?.game ?? game);
      }
    } catch (err) {
      setCaptureNotice(String(err));
    }
  };

  const slotLabel = (slot: string) => (isKo ? SLOT_LABELS_KO[slot] ?? slot : slot);

  return (
    <div className="hud-shell">
      <header className="hud-titlebar" data-tauri-drag-region>
        <div className="hud-brand" data-tauri-drag-region>
          <span>POB AGENT</span>
          <span className="hud-pill">OVERLAY</span>
        </div>
        <div className="hud-controls">
          <button
            type="button"
            className={`hud-btn hud-hotkey-btn ${hotkeyRecording ? "is-recording" : ""}`}
            onClick={() => void toggleHotkeyRecording()}
            title={t("단축키 변경 (클릭 후 원하는 키 조합 입력)", "Change hotkey")}
          >
            <Keyboard size={12} />
            <kbd className="hud-hotkey-kbd">
              {hotkeyRecording ? t("키 입력 중…", "Press key…") : conn.hotkey}
            </kbd>
          </button>
          <button
            type="button"
            className="hud-btn"
            onClick={() => setLang((prev) => (prev === "ko" ? "en" : "ko"))}
          >
            {isKo ? "KOR" : "ENG"}
          </button>
          <button
            type="button"
            className="hud-btn hud-btn-icon"
            onClick={() => void invoke("overlay_hide")}
            title={t("숨기기 (Esc)", "Hide (Esc)")}
            aria-label={t("숨기기", "Hide")}
          >
            <X size={13} />
          </button>
        </div>
      </header>

      <div className="hud-bar">
        {conn.paired ? (
          <>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span style={{ fontSize: 11, color: "#87e4a3", fontWeight: 700 }}>
                ● {conn.userName || t("로그인됨", "Signed in")}
              </span>
              {conn.builds.length > 0 ? (
                <select
                  className="hud-select"
                  value={conn.activeBuild?.sessionId ?? ""}
                  onChange={(e) => void handleSwitchBuild(e.target.value)}
                  aria-label={t("비교 기준 빌드 선택", "Select comparison build")}
                >
                  {!conn.activeBuild && (
                    <option value="" disabled>
                      {t("비교할 빌드 선택…", "Select a build…")}
                    </option>
                  )}
                  {conn.builds.map((b) => (
                    <option key={b.sessionId} value={b.sessionId}>
                      [{b.game.toUpperCase()}] {b.name}
                    </option>
                  ))}
                </select>
              ) : (
                <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                  {t("저장된 빌드 없음", "No saved builds")}
                </span>
              )}
              <button
                type="button"
                className="hud-btn hud-btn-icon"
                disabled={refreshingState}
                onClick={() => void refreshState()}
                title={t("빌드 목록 새로고침", "Refresh build list")}
                aria-label={t("빌드 목록 새로고침", "Refresh build list")}
              >
                <RefreshCw size={11} className={refreshingState ? "spin" : undefined} />
              </button>
            </div>
            <button type="button" className="hud-btn" onClick={() => void handleRevoke()}>
              <LogOut size={11} />
              {t("로그아웃", "Sign Out")}
            </button>
          </>
        ) : (
          <>
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <select
                className="hud-select"
                value={game}
                onChange={(e) => setGame(e.target.value as GameId)}
                aria-label={t("게임 선택", "Select game")}
              >
                <option value="poe2">PoE 2</option>
                <option value="poe1">PoE 1</option>
              </select>
              <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                {t("비로그인 (시세·롤 사용 가능)", "Guest (price & rolls available)")}
              </span>
            </div>
            <button
              type="button"
              className="hud-btn hud-btn-google"
              disabled={authInFlight}
              onClick={() => void handleStartGoogleLogin()}
            >
              {authInFlight ? <Loader2 size={13} className="spin" /> : <GoogleGIcon />}
              <span>{t("Google로 로그인", "Sign in with Google")}</span>
            </button>
          </>
        )}
      </div>

      <main className="hud-body">
        {hotkeyRecording && (
          <div className="hud-hotkey-box" role="status">
            <div className="hud-hotkey-row">
              <span className="hud-hotkey-title">
                {t("새 단축키 조합을 눌러 주세요", "Press your new hotkey combination")}
              </span>
              <div className="hud-hotkey-actions">
                <button
                  type="button"
                  className="hud-btn"
                  onClick={() => void applyHotkeyString("Ctrl+D")}
                >
                  {t("기본값 (Ctrl+D)", "Default (Ctrl+D)")}
                </button>
                <button
                  type="button"
                  className="hud-btn"
                  onClick={() => void stopHotkeyRecording()}
                >
                  {t("취소", "Cancel")}
                </button>
              </div>
            </div>
            <div className="hud-hotkey-hint">
              {t(
                "예: Ctrl+D, Alt+D, Ctrl+Shift+D, F2 (Esc로 취소 · 설정은 자동 저장됩니다)",
                "e.g. Ctrl+D, Alt+D, Ctrl+Shift+D, F2 (Esc to cancel · saved automatically)",
              )}
            </div>
            {hotkeyError && <div className="hud-notice">{hotkeyError}</div>}
          </div>
        )}
        {authInFlight && (
          <div className="hud-pair-box" role="status">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <span style={{ fontSize: 11.5, fontWeight: 700, color: "var(--gold-bright)" }}>
                <Loader2 size={12} className="spin" style={{ verticalAlign: "-2px", marginRight: 5 }} />
                {t("브라우저에서 Google 계정을 선택해 주세요", "Choose your Google account in your browser")}
              </span>
              <button
                type="button"
                className="hud-btn"
                onClick={() => void handleCancelGoogleLogin()}
              >
                {t("취소", "Cancel")}
              </button>
            </div>
            <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
              {t(
                "로그인이 완료되면 별도 코드 입력 없이 오버레이에 자동으로 연결됩니다.",
                "Once signed in, the overlay connects automatically without entering any code.",
              )}
            </div>
          </div>
        )}

        {authNotice && <div className="hud-notice">{authNotice}</div>}
        {conn.statusError && <div className="hud-notice">{conn.statusError}</div>}
        {(elevationRequired || conn.needsAdminForGame) && !conn.isElevated && (
          <div className="hud-admin-box" role="alert">
            <div className="hud-admin-head">
              <span className="hud-admin-title">
                <ShieldAlert size={13} />
                {t("관리자 권한 실행 필요 (카카오 PoE 호환)", "Administrator privileges required")}
              </span>
              <button
                type="button"
                className="hud-btn hud-btn-gold"
                disabled={restartingAdmin}
                onClick={() => void handleRestartAsAdmin()}
              >
                {restartingAdmin && <Loader2 size={11} className="spin" />}
                {t("관리자 권한으로 다시 실행", "Restart as Admin")}
              </button>
            </div>
            <div className="hud-admin-desc">
              {t(
                `Path of Exile이 관리자 권한으로 실행 중이라 Windows 보안 정책으로 ${conn.hotkey} 자동 복사가 차단되었습니다. 위 버튼을 눌러 한 번만 승인하면 ${conn.hotkey} 즉시 검색이 정상 작동합니다.`,
                `Path of Exile is running as Administrator, so Windows UIPI blocks ${conn.hotkey} auto-copy. Restart elevated once to enable instant ${conn.hotkey} price checks.`,
              )}
            </div>
          </div>
        )}
        {captureNotice && <div className="hud-notice">{captureNotice}</div>}

        {parsed && decision ? (
          <>
            <ItemDecisionCard
              game={conn.activeBuild?.game ?? game}
              lang={lang}
              parsed={parsed}
              decision={decision}
              economy={economyState}
              slotComparison={slotState}
              slotLabel={slotLabel}
              compact
            />
            {conn.paired && !isNonEquippable(parsed) && (
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                  {!conn.activeBuild
                    ? t("상단에서 비교할 빌드를 먼저 선택하세요.", "Select a build above to compare.")
                    : slotState?.data
                      ? t("내 빌드 슬롯 비교가 표시되었습니다.", "Build slot comparison loaded.")
                      : t("필요할 때만 내 빌드 장착 변화를 계산합니다.", "Compare with your build only when needed.")}
                </span>
                <button
                  type="button"
                  className="hud-btn hud-btn-gold"
                  disabled={busyCompare || !conn.activeBuild}
                  onClick={() => void handleRunBuildCompare()}
                >
                  {busyCompare && <Loader2 size={12} className="spin" />}
                  {slotState?.data
                    ? t("다시 비교", "Re-compare")
                    : t("내 빌드와 비교", "Compare with Build")}
                </button>
              </div>
            )}
          </>
        ) : (
          <div className="hud-empty">
            <strong style={{ color: "var(--gold-bright)", fontSize: 13 }}>
              {t("인게임 아이템 시세 확인 대기 중", "Ready for price check")}
            </strong>
            <div>
              {t("게임에서 아이템 위에 마우스를 올리고 ", "Hover an item in game and press ")}
              <kbd>{conn.hotkey}</kbd>
            </div>
            <div style={{ fontSize: 11.5 }}>
              {t(
                "내부에서 자동으로 아이템을 복사·파싱해 시세와 가변 롤을 즉시 표시합니다.",
                "Automatically copies and parses the hovered item to show price & roll quality.",
              )}
            </div>
          </div>
        )}
      </main>

      <footer className="hud-foot">
        <span>
          {t(
            `${conn.hotkey} 시세 확인 · 상단 단축키 클릭 시 변경 · 숨기기 Esc`,
            `${conn.hotkey} price check · Click hotkey above to customize · Esc to hide`,
          )}
        </span>
        <span>{conn.apiOrigin.replace(/^https?:\/\//, "")}</span>
      </footer>
    </div>
  );
};
