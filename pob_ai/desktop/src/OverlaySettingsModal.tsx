// 데스크톱 앱 전용 설정 팝업 — 4종 전역 단축키(시세 확인 · 크래프팅 바로 열기 · POB AGENT 창 · 패시브 가이드 HUD), 동작 옵션, 자동 업데이트, 진단 로그 관리.

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  AppWindow,
  Check,
  Copy,
  Download,
  FolderOpen,
  Keyboard,
  Loader2,
  RefreshCw,
  RotateCcw,
  Settings,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  CRAFT_HOTKEY_PRESETS,
  DEFAULT_CRAFT_HOTKEY,
  DEFAULT_PASSIVE_HUD_HOTKEY,
  DEFAULT_PRICE_HOTKEY,
  DEFAULT_TOGGLE_APP_HOTKEY,
  PASSIVE_HUD_HOTKEY_PRESETS,
  PRICE_HOTKEY_PRESETS,
  TOGGLE_APP_HOTKEY_PRESETS,
  describePoeConflictHint,
  keyboardEventToHotkey,
  validateOverlayHotkey,
  type HotkeyTarget,
  type OverlayLang,
} from "./overlayHotkeys";
import type { UpdateStatusSnapshot } from "./overlayUpdater";

export type { OverlayLang };

export interface OverlayAppSettings {
  lang: OverlayLang;
  hideOnBlur: boolean;
  restoreClipboard: boolean;
  launchAtLogin: boolean;
  passiveHudOpacity?: number;
}

export interface OverlaySettingsModalProps {
  open: boolean;
  lang: OverlayLang;
  appVersion: string;
  apiOrigin: string;
  priceHotkey: string;
  toggleAppHotkey: string;
  passiveHudHotkey?: string;
  craftHotkey?: string;
  priceHotkeyConflict?: string | null;
  toggleAppHotkeyConflict?: string | null;
  passiveHudHotkeyConflict?: string | null;
  craftHotkeyConflict?: string | null;
  isElevated: boolean;
  needsAdminForGame: boolean;
  restartingAdmin: boolean;
  runningGame?: "poe1" | "poe2" | null;
  settings: OverlayAppSettings;
  updateStatus?: UpdateStatusSnapshot;
  onClose: () => void;
  onSetHotkeyRecording: (recording: boolean) => Promise<void>;
  onSavePriceHotkey: (hotkey: string) => Promise<void>;
  onSaveToggleAppHotkey: (hotkey: string) => Promise<void>;
  onSavePassiveHudHotkey?: (hotkey: string) => Promise<void>;
  onSaveCraftHotkey?: (hotkey: string) => Promise<void>;
  onUpdateSettings: (patch: Partial<OverlayAppSettings>) => Promise<void>;
  onOpenMainApp: () => Promise<void>;
  onRestartAsAdmin: () => Promise<void>;
  onOpenLogsDir: () => Promise<void>;
  onCopyDiagnostics: () => Promise<boolean>;
  onCheckUpdate?: () => Promise<void>;
  onOpenUpdateModal?: () => void;
}

export const OverlaySettingsModal: React.FC<OverlaySettingsModalProps> = ({
  open,
  lang,
  appVersion,
  apiOrigin,
  priceHotkey,
  toggleAppHotkey,
  passiveHudHotkey = DEFAULT_PASSIVE_HUD_HOTKEY,
  craftHotkey = DEFAULT_CRAFT_HOTKEY,
  priceHotkeyConflict,
  toggleAppHotkeyConflict,
  passiveHudHotkeyConflict,
  craftHotkeyConflict,
  isElevated,
  needsAdminForGame,
  restartingAdmin,
  runningGame,
  settings,
  updateStatus,
  onClose,
  onSetHotkeyRecording,
  onSavePriceHotkey,
  onSaveToggleAppHotkey,
  onSavePassiveHudHotkey,
  onSaveCraftHotkey,
  onUpdateSettings,
  onOpenMainApp,
  onRestartAsAdmin,
  onOpenLogsDir,
  onCopyDiagnostics,
  onCheckUpdate,
  onOpenUpdateModal,
}) => {
  const t = (ko: string, en: string, ja: string) =>
    lang === "ko" ? ko : lang === "ja" ? ja : en;

  const [recordingTarget, setRecordingTarget] = useState<HotkeyTarget | null>(null);
  const [savingTarget, setSavingTarget] = useState<HotkeyTarget | null>(null);
  const [hotkeyError, setHotkeyError] = useState<string | null>(null);
  const [settingsError, setSettingsError] = useState<string | null>(null);
  const [savingSettingKey, setSavingSettingKey] = useState<string | null>(null);
  const [copiedDiag, setCopiedDiag] = useState(false);

  // 팝업이 닫힐 때 단축키 녹화 중이었다면 전역 단축키를 즉시 복구한다.
  useEffect(() => {
    if (!open && recordingTarget) {
      setRecordingTarget(null);
      setHotkeyError(null);
      void onSetHotkeyRecording(false);
    }
  }, [open, recordingTarget, onSetHotkeyRecording]);

  const stopRecording = async () => {
    setRecordingTarget(null);
    setHotkeyError(null);
    try {
      await onSetHotkeyRecording(false);
    } catch {
      // 이미 복구됨
    }
  };

  const startRecording = async (target: HotkeyTarget) => {
    setHotkeyError(null);
    if (recordingTarget === target) {
      await stopRecording();
      return;
    }
    const wasRecording = recordingTarget !== null;
    setRecordingTarget(target);
    if (!wasRecording) {
      try {
        await onSetHotkeyRecording(true);
      } catch (err) {
        setRecordingTarget(null);
        setHotkeyError(String(err));
      }
    }
  };

  const applyHotkey = async (target: HotkeyTarget, combo: string) => {
    const others =
      target === "price"
        ? [toggleAppHotkey, passiveHudHotkey, craftHotkey]
        : target === "toggleApp"
          ? [priceHotkey, passiveHudHotkey, craftHotkey]
          : target === "passiveHud"
            ? [priceHotkey, toggleAppHotkey, craftHotkey]
            : [priceHotkey, toggleAppHotkey, passiveHudHotkey];
    const validationErr = validateOverlayHotkey(combo, others, lang);
    if (validationErr) {
      setHotkeyError(validationErr);
      return;
    }
    setHotkeyError(null);
    setSavingTarget(target);
    try {
      if (target === "price") {
        await onSavePriceHotkey(combo);
      } else if (target === "toggleApp") {
        await onSaveToggleAppHotkey(combo);
      } else if (target === "passiveHud" && onSavePassiveHudHotkey) {
        await onSavePassiveHudHotkey(combo);
      } else if (target === "craft" && onSaveCraftHotkey) {
        await onSaveCraftHotkey(combo);
      }
      setRecordingTarget(null);
    } catch (err) {
      // OS 전역 등록 실패 시 Rust가 기존 단축키를 복구하므로 녹화 상태도 즉시 해제한다.
      setRecordingTarget(null);
      setHotkeyError(String(err));
    } finally {
      setSavingTarget(null);
    }
  };

  // 팝업이 열려 있을 때 키 입력 가로채기: 녹화 중이면 새 조합 캡처, 아니면 Esc로 설정 팝업만 닫는다.
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (recordingTarget) {
        e.preventDefault();
        e.stopPropagation();
        // 저장 중이거나 키 길게 누름(repeat) 중에는 중복 캡처를 차단한다.
        if (savingTarget || e.repeat) {
          return;
        }
        if (e.key === "Escape") {
          void stopRecording();
          return;
        }
        const combo = keyboardEventToHotkey(e);
        if (combo) {
          void applyHotkey(recordingTarget, combo);
        }
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    open,
    recordingTarget,
    savingTarget,
    priceHotkey,
    toggleAppHotkey,
    passiveHudHotkey,
    craftHotkey,
    lang,
    onClose,
  ]);

  const handleToggleSetting = async (
    key: keyof OverlayAppSettings,
    value: OverlayAppSettings[keyof OverlayAppSettings],
  ) => {
    setSettingsError(null);
    setSavingSettingKey(key);
    try {
      await onUpdateSettings({ [key]: value } as Partial<OverlayAppSettings>);
    } catch (err) {
      setSettingsError(String(err));
    } finally {
      setSavingSettingKey(null);
    }
  };

  const handleCopyDiagClick = async () => {
    setSettingsError(null);
    try {
      const ok = await onCopyDiagnostics();
      if (ok) {
        setCopiedDiag(true);
        window.setTimeout(() => setCopiedDiag(false), 2000);
      }
    } catch (err) {
      setSettingsError(String(err));
    }
  };

  if (!open) return null;

  const priceHint = describePoeConflictHint(priceHotkey, lang);
  const toggleHint = describePoeConflictHint(toggleAppHotkey, lang);
  const passiveHudHint = describePoeConflictHint(passiveHudHotkey, lang);
  const craftHint = describePoeConflictHint(craftHotkey, lang);

  return (
    <div
      className="hud-modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !recordingTarget) {
          onClose();
        }
      }}
    >
      <div
        className="hud-settings-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="hud-settings-title"
      >
        <header className="hud-settings-head">
          <div className="hud-settings-title" id="hud-settings-title">
            <Settings size={14} />
            <span>{t("POB AGENT 앱 설정", "POB AGENT Settings", "POB AGENT アプリ設定")}</span>
            <span className="hud-settings-ver">v{appVersion}</span>
          </div>
          <button
            type="button"
            className="hud-btn hud-btn-icon"
            onClick={() => {
              if (recordingTarget) {
                void stopRecording().then(onClose);
              } else {
                onClose();
              }
            }}
            aria-label={t("설정 닫기", "Close settings", "設定を閉じる")}
            title={t("닫기 (Esc)", "Close (Esc)", "閉じる (Esc)")}
          >
            <X size={13} />
          </button>
        </header>

        <div className="hud-settings-body">
          {/* 1. 전역 단축키 섹션 */}
          <section className="hud-settings-section">
            <div className="hud-settings-sec-head">
              <span className="hud-settings-sec-title">
                <Keyboard size={13} />
                {t("전역 단축키", "Global Hotkeys", "グローバルショートカット")}
              </span>
              <span className="hud-settings-sec-sub">
                {t(
                  "PoE 인게임 키(P·I·C·F1·F8·Ctrl+C) 및 한영 전환(Ctrl+Space) 충돌 자동 차단",
                  "Automatically blocks PoE in-game & IME conflicting shortcuts",
                  "PoEゲーム内キー(P・I・C・F1・F8・Ctrl+C)およびIME切替との競合を自動防止",
                )}
              </span>
            </div>

            {/* 시세 검색 단축키 */}
            <div
              className={`hud-settings-hotkey-card ${
                recordingTarget === "price" ? "is-recording" : ""
              } ${priceHotkeyConflict ? "is-conflict" : ""}`}
            >
              <div className="hud-settings-hotkey-top">
                <div className="hud-settings-item-info">
                  <strong>{t("아이템 시세 확인", "Item Price Check", "アイテム相場チェック")}</strong>
                  <span>
                    {t(
                      "게임에서 아이템에 마우스를 올린 채 누르면 자동 복사 후 시세를 표시합니다.",
                      "Hover an item in game and press to auto-copy and open price check.",
                      "ゲーム内でアイテムにカーソルを合わせて押すと自動コピーして相場を表示します。",
                    )}
                  </span>
                </div>
                <div className="hud-settings-hotkey-ctrl">
                  <kbd className="hud-settings-kbd">
                    {recordingTarget === "price"
                      ? t("키 조합 입력 중…", "Press keys…", "キー入力中…")
                      : priceHotkey}
                  </kbd>
                  <button
                    type="button"
                    className={`hud-btn ${recordingTarget === "price" ? "hud-btn-gold" : ""}`}
                    disabled={savingTarget !== null}
                    onClick={() => void startRecording("price")}
                  >
                    {savingTarget === "price" ? (
                      <Loader2 size={11} className="spin" />
                    ) : recordingTarget === "price" ? (
                      t("취소", "Cancel", "キャンセル")
                    ) : (
                      t("변경", "Change", "変更")
                    )}
                  </button>
                  {priceHotkey !== DEFAULT_PRICE_HOTKEY && (
                    <button
                      type="button"
                      className="hud-btn hud-btn-icon"
                      disabled={savingTarget !== null}
                      onClick={() => void applyHotkey("price", DEFAULT_PRICE_HOTKEY)}
                      title={t(
                        `기본값(${DEFAULT_PRICE_HOTKEY}) 복원`,
                        `Reset to ${DEFAULT_PRICE_HOTKEY}`,
                        `既定値(${DEFAULT_PRICE_HOTKEY})に戻す`,
                      )}
                    >
                      <RotateCcw size={11} />
                    </button>
                  )}
                </div>
              </div>
              {priceHotkeyConflict && (
                <div className="hud-settings-conflict">
                  <AlertTriangle size={12} />
                  <span>{priceHotkeyConflict}</span>
                </div>
              )}
              {priceHint && <div className="hud-settings-hint">{priceHint}</div>}
              {(recordingTarget === "price" || priceHotkeyConflict) && (
                <div className="hud-settings-presets">
                  <span className="hud-settings-presets-lbl">
                    {t("추천 키:", "Presets:", "候補キー:")}
                  </span>
                  {PRICE_HOTKEY_PRESETS.filter(
                    (p) => p !== toggleAppHotkey && p !== passiveHudHotkey && p !== craftHotkey,
                  ).map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      className={`hud-preset-chip ${priceHotkey === preset ? "is-active" : ""}`}
                      disabled={savingTarget !== null}
                      onClick={() => void applyHotkey("price", preset)}
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* POB AGENT 앱 창 열기/닫기 단축키 */}
            <div
              className={`hud-settings-hotkey-card ${
                recordingTarget === "toggleApp" ? "is-recording" : ""
              } ${toggleAppHotkeyConflict ? "is-conflict" : ""}`}
            >
              <div className="hud-settings-hotkey-top">
                <div className="hud-settings-item-info">
                  <strong>
                    {t(
                      "POB AGENT 창 열기 / 닫기",
                      "Toggle POB AGENT Window",
                      "POB AGENT ウィンドウ切替",
                    )}
                  </strong>
                  <span>
                    {t(
                      "패시브 트리·빌드 편집 창을 게임 중 언제든 빠르게 열거나 트레이로 숨깁니다.",
                      "Show or hide the main POB AGENT build planner window anytime.",
                      "パッシブツリーやビルド編集ウィンドウをゲーム中いつでも素早く表示/非表示にします。",
                    )}
                  </span>
                </div>
                <div className="hud-settings-hotkey-ctrl">
                  <kbd className="hud-settings-kbd">
                    {recordingTarget === "toggleApp"
                      ? t("키 조합 입력 중…", "Press keys…", "キー入力中…")
                      : toggleAppHotkey}
                  </kbd>
                  <button
                    type="button"
                    className={`hud-btn ${recordingTarget === "toggleApp" ? "hud-btn-gold" : ""}`}
                    disabled={savingTarget !== null}
                    onClick={() => void startRecording("toggleApp")}
                  >
                    {savingTarget === "toggleApp" ? (
                      <Loader2 size={11} className="spin" />
                    ) : recordingTarget === "toggleApp" ? (
                      t("취소", "Cancel", "キャンセル")
                    ) : (
                      t("변경", "Change", "変更")
                    )}
                  </button>
                  {toggleAppHotkey !== DEFAULT_TOGGLE_APP_HOTKEY && (
                    <button
                      type="button"
                      className="hud-btn hud-btn-icon"
                      disabled={savingTarget !== null}
                      onClick={() => void applyHotkey("toggleApp", DEFAULT_TOGGLE_APP_HOTKEY)}
                      title={t(
                        `기본값(${DEFAULT_TOGGLE_APP_HOTKEY}) 복원`,
                        `Reset to ${DEFAULT_TOGGLE_APP_HOTKEY}`,
                        `既定値(${DEFAULT_TOGGLE_APP_HOTKEY})に戻す`,
                      )}
                    >
                      <RotateCcw size={11} />
                    </button>
                  )}
                </div>
              </div>
              {toggleAppHotkeyConflict && (
                <div className="hud-settings-conflict">
                  <AlertTriangle size={12} />
                  <span>{toggleAppHotkeyConflict}</span>
                </div>
              )}
              {toggleHint && <div className="hud-settings-hint">{toggleHint}</div>}
              {(recordingTarget === "toggleApp" || toggleAppHotkeyConflict) && (
                <div className="hud-settings-presets">
                  <span className="hud-settings-presets-lbl">
                    {t("추천 키:", "Presets:", "候補キー:")}
                  </span>
                  {TOGGLE_APP_HOTKEY_PRESETS.filter(
                    (p) => p !== priceHotkey && p !== passiveHudHotkey && p !== craftHotkey,
                  ).map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      className={`hud-preset-chip ${toggleAppHotkey === preset ? "is-active" : ""}`}
                      disabled={savingTarget !== null}
                      onClick={() => void applyHotkey("toggleApp", preset)}
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* 패시브 가이드 HUD 토글 / 클릭 통과 해제 단축키 */}
            {onSavePassiveHudHotkey && (
              <div
                className={`hud-settings-hotkey-card ${
                  recordingTarget === "passiveHud" ? "is-recording" : ""
                } ${passiveHudHotkeyConflict ? "is-conflict" : ""}`}
              >
                <div className="hud-settings-hotkey-top">
                  <div className="hud-settings-item-info">
                    <strong>
                      {t(
                        "패시브 가이드 HUD 열기 / 잠금 해제",
                        "Toggle / Unlock Passive Guide HUD",
                        "パッシブガイド HUD 開閉・ロック解除",
                      )}
                    </strong>
                    <span>
                      {t(
                        "게임 화면 구석에 반투명 패시브 미니 트리를 띄우거나, 클릭 통과 잠금 상태일 때 잠금을 해제합니다.",
                        "Shows or hides the translucent passive mini-tree HUD, or unlocks click-through mode.",
                        "画面端に半透明パッシブミニツリーを表示・非表示し、クリックスルー固定中はロックを解除します。",
                      )}
                    </span>
                  </div>
                  <div className="hud-settings-hotkey-ctrl">
                    <kbd className="hud-settings-kbd">
                      {recordingTarget === "passiveHud"
                        ? t("키 조합 입력 중…", "Press keys…", "キー入力中…")
                        : passiveHudHotkey}
                    </kbd>
                    <button
                      type="button"
                      className={`hud-btn ${recordingTarget === "passiveHud" ? "hud-btn-gold" : ""}`}
                      disabled={savingTarget !== null}
                      onClick={() => void startRecording("passiveHud")}
                    >
                      {savingTarget === "passiveHud" ? (
                        <Loader2 size={11} className="spin" />
                      ) : recordingTarget === "passiveHud" ? (
                        t("취소", "Cancel", "キャンセル")
                      ) : (
                        t("변경", "Change", "変更")
                      )}
                    </button>
                    {passiveHudHotkey !== DEFAULT_PASSIVE_HUD_HOTKEY && (
                      <button
                        type="button"
                        className="hud-btn hud-btn-icon"
                        disabled={savingTarget !== null}
                        onClick={() => void applyHotkey("passiveHud", DEFAULT_PASSIVE_HUD_HOTKEY)}
                        title={t(
                          `기본값(${DEFAULT_PASSIVE_HUD_HOTKEY}) 복원`,
                          `Reset to ${DEFAULT_PASSIVE_HUD_HOTKEY}`,
                          `既定値(${DEFAULT_PASSIVE_HUD_HOTKEY})に戻す`,
                        )}
                      >
                        <RotateCcw size={11} />
                      </button>
                    )}
                  </div>
                </div>
                {passiveHudHotkeyConflict && (
                  <div className="hud-settings-conflict">
                    <AlertTriangle size={12} />
                    <span>{passiveHudHotkeyConflict}</span>
                  </div>
                )}
                {passiveHudHint && <div className="hud-settings-hint">{passiveHudHint}</div>}
                {(recordingTarget === "passiveHud" || passiveHudHotkeyConflict) && (
                  <div className="hud-settings-presets">
                    <span className="hud-settings-presets-lbl">
                      {t("추천 키:", "Presets:", "候補キー:")}
                    </span>
                    {PASSIVE_HUD_HOTKEY_PRESETS.filter(
                      (p) => p !== priceHotkey && p !== toggleAppHotkey && p !== craftHotkey,
                    ).map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        className={`hud-preset-chip ${passiveHudHotkey === preset ? "is-active" : ""}`}
                        disabled={savingTarget !== null}
                        onClick={() => void applyHotkey("passiveHud", preset)}
                      >
                        {preset}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* 인게임 크래프팅 바로 열기 단축키 */}
            {onSaveCraftHotkey && (
              <div
                className={`hud-settings-hotkey-card ${
                  recordingTarget === "craft" ? "is-recording" : ""
                } ${craftHotkeyConflict ? "is-conflict" : ""}`}
              >
                <div className="hud-settings-hotkey-top">
                  <div className="hud-settings-item-info">
                    <strong>
                      {t(
                        "인게임 크래프팅 바로 열기",
                        "Instant Craft Hotkey",
                        "インゲームクラフト即時起動",
                      )}
                    </strong>
                    <span>
                      {t(
                        "게임에서 PoE 2 장비에 마우스를 올린 채 누르면 자동 복사 후 크래프팅 매니저(/craft)로 바로 엽니다.",
                        "Hover a PoE 2 item in game and press to auto-copy and open directly in Crafting Manager (/craft).",
                        "ゲーム内でPoE 2装備にカーソルを合わせて押すと自動コピーし、クラフトマネージャー(/craft)を直接開きます。",
                      )}
                    </span>
                  </div>
                  <div className="hud-settings-hotkey-ctrl">
                    <kbd className="hud-settings-kbd">
                      {recordingTarget === "craft"
                        ? t("키 조합 입력 중…", "Press keys…", "キー入力中…")
                        : craftHotkey}
                    </kbd>
                    <button
                      type="button"
                      className={`hud-btn ${recordingTarget === "craft" ? "hud-btn-gold" : ""}`}
                      disabled={savingTarget !== null}
                      onClick={() => void startRecording("craft")}
                    >
                      {savingTarget === "craft" ? (
                        <Loader2 size={11} className="spin" />
                      ) : recordingTarget === "craft" ? (
                        t("취소", "Cancel", "キャンセル")
                      ) : (
                        t("변경", "Change", "変更")
                      )}
                    </button>
                    {craftHotkey !== DEFAULT_CRAFT_HOTKEY && (
                      <button
                        type="button"
                        className="hud-btn hud-btn-icon"
                        disabled={savingTarget !== null}
                        onClick={() => void applyHotkey("craft", DEFAULT_CRAFT_HOTKEY)}
                        title={t(
                          `기본값(${DEFAULT_CRAFT_HOTKEY}) 복원`,
                          `Reset to ${DEFAULT_CRAFT_HOTKEY}`,
                          `既定値(${DEFAULT_CRAFT_HOTKEY})に戻す`,
                        )}
                      >
                        <RotateCcw size={11} />
                      </button>
                    )}
                  </div>
                </div>
                {craftHotkeyConflict && (
                  <div className="hud-settings-conflict">
                    <AlertTriangle size={12} />
                    <span>{craftHotkeyConflict}</span>
                  </div>
                )}
                {craftHint && <div className="hud-settings-hint">{craftHint}</div>}
                {(recordingTarget === "craft" || craftHotkeyConflict) && (
                  <div className="hud-settings-presets">
                    <span className="hud-settings-presets-lbl">
                      {t("추천 키:", "Presets:", "候補キー:")}
                    </span>
                    {CRAFT_HOTKEY_PRESETS.filter(
                      (p) => p !== priceHotkey && p !== toggleAppHotkey && p !== passiveHudHotkey,
                    ).map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        className={`hud-preset-chip ${craftHotkey === preset ? "is-active" : ""}`}
                        disabled={savingTarget !== null}
                        onClick={() => void applyHotkey("craft", preset)}
                      >
                        {preset}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {hotkeyError && <div className="hud-notice">{hotkeyError}</div>}
          </section>

          {/* 2. 일반 · 동작 설정 */}
          <section className="hud-settings-section">
            <div className="hud-settings-sec-head">
              <span className="hud-settings-sec-title">
                {t("일반 · 동작", "General & Behavior", "一般・動作")}
              </span>
            </div>

            <div className="hud-settings-list">
              <label className="hud-settings-toggle-row">
                <div className="hud-settings-item-info">
                  <strong>
                    {t(
                      "Windows 시작 시 자동 실행",
                      "Launch at Windows startup",
                      "Windows 起動時に自動実行",
                    )}
                  </strong>
                  <span>
                    {t(
                      "PC를 켜면 시스템 트레이에 자동으로 대기합니다. (관리자 권한 UAC 빌드는 Windows 보안 정책상 수동 실행이 필요할 수 있습니다)",
                      "Start minimized to tray on Windows sign-in. (Elevated UAC builds may be blocked by Windows startup policy.)",
                      "PC起動時にシステムトレイへ自動常駐します。(管理者権限UACビルドはWindowsの仕様上手動起動が必要な場合があります)",
                    )}
                  </span>
                </div>
                <input
                  type="checkbox"
                  checked={settings.launchAtLogin}
                  disabled={savingSettingKey === "launchAtLogin"}
                  onChange={(e) => void handleToggleSetting("launchAtLogin", e.target.checked)}
                />
              </label>

              <label className="hud-settings-toggle-row">
                <div className="hud-settings-item-info">
                  <strong>
                    {t(
                      "시세 복사 후 기존 클립보드 복원",
                      "Restore previous clipboard",
                      "相場スキャン後にクリップボードを復元",
                    )}
                  </strong>
                  <span>
                    {t(
                      "아이템 스캔 직후 거래 귓속말이나 URL 등 기존 클립보드 내용을 원복합니다.",
                      "Restores your prior clipboard text right after scanning an item.",
                      "アイテム取得直後にトレードメッセージやURLなど元のクリップボード内容を復元します。",
                    )}
                  </span>
                </div>
                <input
                  type="checkbox"
                  checked={settings.restoreClipboard}
                  disabled={savingSettingKey === "restoreClipboard"}
                  onChange={(e) => void handleToggleSetting("restoreClipboard", e.target.checked)}
                />
              </label>

              <label className="hud-settings-toggle-row">
                <div className="hud-settings-item-info">
                  <strong>
                    {t(
                      "바깥 클릭 시 오버레이 자동 숨김",
                      "Hide overlay when clicking outside",
                      "外側クリックでオーバーレイを自動非表示",
                    )}
                  </strong>
                  <span>
                    {t(
                      "게임 화면으로 돌아가 클릭하면 Esc를 누르지 않아도 오버레이가 닫힙니다.",
                      "Automatically hides the overlay when focus returns to the game.",
                      "ゲーム画面に戻ってクリックするとEscを押さずにオーバーレイを閉じます。",
                    )}
                  </span>
                </div>
                <input
                  type="checkbox"
                  checked={settings.hideOnBlur}
                  disabled={savingSettingKey === "hideOnBlur"}
                  onChange={(e) => void handleToggleSetting("hideOnBlur", e.target.checked)}
                />
              </label>

              <div className="hud-settings-toggle-row">
                <div className="hud-settings-item-info">
                  <strong>{t("표시 언어", "Display Language", "表示言語")}</strong>
                  <span>
                    {t(
                      "오버레이·트레이 UI 언어를 저장합니다.",
                      "Persists overlay & tray UI language.",
                      "オーバーレイおよびトレイの表示言語を保存します。",
                    )}
                  </span>
                </div>
                <div className="hud-seg" role="group" aria-label={t("표시 언어", "Display Language", "表示言語")}>
                  <button
                    type="button"
                    className={`hud-seg-btn ${settings.lang === "ko" ? "is-active" : ""}`}
                    disabled={savingSettingKey === "lang"}
                    onClick={() => void handleToggleSetting("lang", "ko")}
                  >
                    한국어
                  </button>
                  <button
                    type="button"
                    className={`hud-seg-btn ${settings.lang === "en" ? "is-active" : ""}`}
                    disabled={savingSettingKey === "lang"}
                    onClick={() => void handleToggleSetting("lang", "en")}
                  >
                    English
                  </button>
                  <button
                    type="button"
                    className={`hud-seg-btn ${settings.lang === "ja" ? "is-active" : ""}`}
                    disabled={savingSettingKey === "lang"}
                    onClick={() => void handleToggleSetting("lang", "ja")}
                  >
                    日本語
                  </button>
                </div>
              </div>
            </div>

            {settingsError && <div className="hud-notice">{settingsError}</div>}
          </section>

          {/* 3. 자동 업데이트 */}
          {updateStatus && (
            <section className="hud-settings-section">
              <div className="hud-settings-sec-head">
                <span className="hud-settings-sec-title">
                  <Download size={13} />
                  {t("앱 자동 업데이트", "App Auto-Update", "自動アップデート")}
                </span>
                <span className="hud-settings-version">
                  {updateStatus.lastCheck?.available && updateStatus.lastCheck.version
                    ? `v${appVersion} → v${updateStatus.lastCheck.version}`
                    : `v${appVersion}`}
                </span>
              </div>

              <div className="hud-settings-update-card">
                <div className="hud-settings-update-info">
                  <strong>
                    {updateStatus.busy
                      ? t("업데이트 진행 중...", "Update in progress...", "アップデート進行中...")
                      : updateStatus.lastCheck?.available && updateStatus.lastCheck.version
                        ? t(
                            `새 버전 v${updateStatus.lastCheck.version} 설치 가능`,
                            `New version v${updateStatus.lastCheck.version} available`,
                            `新バージョン v${updateStatus.lastCheck.version} が利用可能`,
                          )
                        : updateStatus.lastCheck?.error
                          ? t("업데이트 확인 실패", "Update check failed", "アップデート確認に失敗")
                          : updateStatus.lastCheck
                            ? t(
                                "최신 버전을 사용 중입니다",
                                "You are on the latest version",
                                "最新バージョンを使用中です",
                              )
                            : t(
                                "Ed25519 서명 검증 자동 업데이트 지원",
                                "Ed25519 signed auto-updates enabled",
                                "Ed25519 署名検証付き自動アップデート対応",
                              )}
                  </strong>
                  <span>
                    {updateStatus.lastCheck?.error
                      ? updateStatus.lastCheck.error
                      : updateStatus.lastCheck?.notes
                        ? updateStatus.lastCheck.notes
                        : t(
                            "pobagent.com 릴리즈 서버에서 서명된 패키지만 안전하게 적용합니다.",
                            "Only Ed25519-verified releases from pobagent.com are installed.",
                            "pobagent.com の署名検証済みパッケージのみを安全に適用します。",
                          )}
                  </span>
                </div>
                <div className="hud-settings-update-actions">
                  {onCheckUpdate && (
                    <button
                      type="button"
                      className="hud-btn"
                      disabled={updateStatus.busy}
                      onClick={() => void onCheckUpdate()}
                    >
                      {updateStatus.busy ? (
                        <Loader2 size={12} className="spin" />
                      ) : (
                        <RefreshCw size={12} />
                      )}
                      <span>{t("업데이트 확인", "Check Now", "更新確認")}</span>
                    </button>
                  )}
                  {onOpenUpdateModal && (
                    <button
                      type="button"
                      className={`hud-btn ${updateStatus.lastCheck?.available ? "hud-btn-gold" : ""}`}
                      onClick={onOpenUpdateModal}
                    >
                      <Download size={12} />
                      <span>
                        {updateStatus.lastCheck?.available
                          ? t("지금 업데이트", "Update Now", "今すぐ更新")
                          : t("업데이트 창", "Open Updater", "更新画面")}
                      </span>
                    </button>
                  )}
                </div>
              </div>
            </section>
          )}

          {/* 4. 권한 · 진단 · 앱 정보 */}
          <section className="hud-settings-section">
            <div className="hud-settings-sec-head">
              <span className="hud-settings-sec-title">
                {t("진단 · 앱 정보", "Diagnostics & Info", "診断・アプリ情報")}
              </span>
            </div>

            <div className="hud-settings-meta-grid">
              <div className="hud-settings-meta-cell">
                <span>{t("실행 권한", "Privilege", "実行権限")}</span>
                <strong className={isElevated ? "is-good" : needsAdminForGame ? "is-warn" : ""}>
                  {isElevated ? (
                    <>
                      <ShieldCheck size={12} /> {t("관리자 권한", "Elevated", "管理者権限")}
                    </>
                  ) : (
                    <>
                      <ShieldAlert size={12} /> {t("일반 권한", "Standard", "標準権限")}
                    </>
                  )}
                </strong>
              </div>
              <div className="hud-settings-meta-cell">
                <span>{t("실행 감지 게임", "Detected Game", "検出ゲーム")}</span>
                <strong>
                  {runningGame
                    ? runningGame.toUpperCase()
                    : t("미실행 / 대기", "Not detected", "未検出 / 待機")}
                </strong>
              </div>
              <div className="hud-settings-meta-cell">
                <span>{t("연결 서버", "Server", "接続サーバー")}</span>
                <strong>{apiOrigin.replace(/^https?:\/\//, "")}</strong>
              </div>
            </div>

            <div className="hud-settings-actions-row">
              <button
                type="button"
                className="hud-btn hud-btn-gold"
                onClick={() => void onOpenMainApp()}
              >
                <AppWindow size={12} />
                <span>{t("POB AGENT 창 열기", "Open POB AGENT", "POB AGENT を開く")}</span>
              </button>
              {!isElevated && (
                <button
                  type="button"
                  className="hud-btn"
                  disabled={restartingAdmin}
                  onClick={() => void onRestartAsAdmin()}
                >
                  {restartingAdmin ? <Loader2 size={12} className="spin" /> : <ShieldAlert size={12} />}
                  <span>
                    {t("관리자 권한 재실행", "Restart as Admin", "管理者権限で再起動")}
                  </span>
                </button>
              )}
              <button
                type="button"
                className="hud-btn"
                onClick={() => void onOpenLogsDir()}
              >
                <FolderOpen size={12} />
                <span>{t("로그 폴더 열기", "Open Logs", "ログフォルダ")}</span>
              </button>
              <button
                type="button"
                className="hud-btn"
                onClick={() => void handleCopyDiagClick()}
              >
                {copiedDiag ? <Check size={12} /> : <Copy size={12} />}
                <span>
                  {copiedDiag
                    ? t("진단 요약 복사됨", "Summary Copied", "診断情報をコピー済")
                    : t("진단 요약 복사", "Copy Diagnostics", "診断情報をコピー")}
                </span>
              </button>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
};
