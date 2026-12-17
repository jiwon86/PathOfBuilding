// 패시브 트리 위에서 프로스페로의 동전 1·2 소켓을 즉시 제작·붙여넣기·장착·해제하는 인게임 스타일 팝오버 + 제작 작업대 모달

import React, { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import {
  Check,
  ClipboardPaste,
  Coins,
  ExternalLink,
  Hammer,
  Loader2,
  Lock,
  Trash2,
  X,
} from "lucide-react";
import { api, formatApiError } from "../api";
import poe2AssassinCoinSocketsUrl from "../assets/sprites/poe2-assassin-coin-sockets.webp";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import type { BuildState, SlotBaseEntry, SlotEntry } from "../types";
import { ItemCraftWorkbench } from "./ItemCraftWorkbench";
import { resolveInitialRarity } from "./craftWorkbenchHelpers";
import { PoeDivider, PoeItemTooltip, type PlayerRequirementContext } from "./PoeTooltip";
import {
  COIN_SOCKET_SHEET_SIZE,
  COIN_SOCKET_SPRITES,
  resolveCoinSocketVisualState,
  type AssassinCoinSocketPlacement,
} from "./poe2AssassinCoinSockets";

interface Props {
  placement: AssassinCoinSocketPlacement;
  slot?: SlotEntry;
  prosperoAllocated: boolean;
  canEdit: boolean;
  busy?: boolean;
  buildState?: BuildState;
  left: number;
  top: number;
  onAllocateProsperoBlade?: () => void;
  onRefreshState?: (next: BuildState) => void;
  onOpenItemSlot?: (slotName: string) => void;
  onError?: (msg: string) => void;
  onClose: () => void;
}

export const AssassinCoinSocketPopover: React.FC<Props> = ({
  placement,
  slot,
  prosperoAllocated,
  canEdit,
  busy = false,
  buildState,
  left,
  top,
  onAllocateProsperoBlade,
  onRefreshState,
  onOpenItemSlot,
  onError,
  onClose,
}) => {
  const { t, lang } = useI18n();
  const isKo = lang === "ko";
  const { translateItemName } = useGameI18n();

  const [rawPaste, setRawPaste] = useState("");
  const [actionBusy, setActionBusy] = useState(false);
  const [loadingBases, setLoadingBases] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [craftBase, setCraftBase] = useState<SlotBaseEntry | null>(null);

  const visual = resolveCoinSocketVisualState(placement.slotIndex, prosperoAllocated, slot);
  const unlocked = visual.unlocked;
  const equippedItem = slot?.item ?? null;
  const working = Boolean(busy || actionBusy || loadingBases);

  // 소켓이 전환되면 입력창·오류 상태를 초기화한다.
  useEffect(() => {
    setRawPaste("");
    setLocalError(null);
    setCraftBase(null);
  }, [placement.slotName]);

  // 제작 작업대 모달이 열려 있을 때 Esc로 모달만 먼저 닫는다.
  useEffect(() => {
    if (!craftBase) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.stopPropagation();
        setCraftBase(null);
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [craftBase]);

  const playerContext: PlayerRequirementContext = useMemo(
    () => ({
      level: buildState?.summary.level,
      str: typeof buildState?.stats.Str === "number" ? buildState.stats.Str : undefined,
      dex: typeof buildState?.stats.Dex === "number" ? buildState.stats.Dex : undefined,
      int: typeof buildState?.stats.Int === "number" ? buildState.stats.Int : undefined,
    }),
    [buildState?.summary.level, buildState?.stats.Str, buildState?.stats.Dex, buildState?.stats.Int],
  );

  const titleText =
    lang === "ko"
      ? `프로스페로의 동전 ${placement.slotIndex}`
      : lang === "ja"
        ? `プロスペロのコイン ${placement.slotIndex}`
        : placement.slotName;

  const reportFailure = (err: unknown) => {
    const msg = formatApiError(err, isKo);
    setLocalError(msg);
    onError?.(msg);
  };

  const handleOpenCraftModal = async () => {
    if (!buildState?.sessionId || !canEdit || working) return;
    setLocalError(null);
    setLoadingBases(true);
    try {
      const { bases } = await api.slotBases(buildState.sessionId, placement.slotName);
      const base =
        bases.find((b) => b.name === "Prospero's Coin" || b.type === "Prospero's Coin") ??
        bases[0] ??
        null;
      if (!base) {
        setLocalError(
          t(
            "프로스페로의 동전 제작 베이스를 찾을 수 없습니다.",
            "No Prospero's Coin crafting base found.",
          ),
        );
        return;
      }
      setCraftBase(base);
    } catch (err) {
      reportFailure(err);
    } finally {
      setLoadingBases(false);
    }
  };

  const handleEquipPaste = async () => {
    const raw = rawPaste.trim();
    if (!raw || !buildState?.sessionId || !canEdit || working) return;
    setLocalError(null);
    setActionBusy(true);
    try {
      const next = await api.equipItem(buildState.sessionId, {
        slot: placement.slotName,
        raw,
        ...(buildState.history?.revision !== undefined
          ? { expectedRevision: buildState.history.revision }
          : {}),
      });
      setRawPaste("");
      onRefreshState?.(next);
    } catch (err) {
      reportFailure(err);
    } finally {
      setActionBusy(false);
    }
  };

  const handleUnequip = async () => {
    if (!buildState?.sessionId || !canEdit || working || !equippedItem) return;
    setLocalError(null);
    setActionBusy(true);
    try {
      const next = await api.unequipItem(buildState.sessionId, placement.slotName);
      onRefreshState?.(next);
    } catch (err) {
      reportFailure(err);
    } finally {
      setActionBusy(false);
    }
  };

  // 스프라이트 시트에서 소켓/동전 미리보기 배경 위치를 계산한다(64px 썸네일).
  const thumbSize = 46;
  const spriteRatio = thumbSize / COIN_SOCKET_SPRITES.active.w;
  const sheetBgSize = `${Math.round(COIN_SOCKET_SHEET_SIZE.w * spriteRatio)}px ${Math.round(COIN_SOCKET_SHEET_SIZE.h * spriteRatio)}px`;
  const frameRect = COIN_SOCKET_SPRITES[visual.frameKey];
  const coinRect = visual.coinKey ? COIN_SOCKET_SPRITES[visual.coinKey] : null;

  return (
    <>
      <div
        className={`poe-quest-picker poe-coin-picker ${unlocked ? "is-active" : "is-inactive"}`}
        style={{ left, top }}
        role="dialog"
        aria-label={titleText}
        onPointerDown={(e) => e.stopPropagation()}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="poe-quest-plaque-wrap">
          <div className="poe-quest-plaque is-closable">
            <span className="poe-quest-title">{titleText}</span>
            <button
              type="button"
              className="poe-quest-close-btn"
              onClick={onClose}
              aria-label={t("닫기", "Close")}
            >
              <X size={13} />
            </button>
          </div>
        </div>

        <div className="poe-coin-picker-body">
          <div className="poe-coin-picker-status-row">
            <div className="poe-coin-picker-thumb" aria-hidden="true">
              <span
                className="poe-coin-picker-sprite"
                style={{
                  backgroundImage: `url(${poe2AssassinCoinSocketsUrl})`,
                  backgroundSize: sheetBgSize,
                  backgroundPosition: `-${Math.round(frameRect.x * spriteRatio)}px -${Math.round(frameRect.y * spriteRatio)}px`,
                }}
              />
              {coinRect && (
                <span
                  className={`poe-coin-picker-sprite ${visual.dimmed ? "is-dimmed" : ""}`}
                  style={{
                    backgroundImage: `url(${poe2AssassinCoinSocketsUrl})`,
                    backgroundSize: sheetBgSize,
                    backgroundPosition: `-${Math.round(coinRect.x * spriteRatio)}px -${Math.round(coinRect.y * spriteRatio)}px`,
                  }}
                />
              )}
            </div>
            <div className="poe-coin-picker-meta">
              <span className={`poe-coin-status-pill ${unlocked ? "is-open" : "is-locked"}`}>
                {unlocked ? (
                  <>
                    <Check size={11} aria-hidden="true" />
                    {equippedItem
                      ? t("장착 활성", "Socketed · Active")
                      : t("해금됨 · 비어 있음", "Unlocked · Empty")}
                  </>
                ) : (
                  <>
                    <Lock size={11} aria-hidden="true" />
                    {t("프로스페로의 칼날 필요", "Requires Prospero's Blade")}
                  </>
                )}
              </span>
              <span className="poe-coin-slot-sub">
                {equippedItem
                  ? translateItemName("poe2", equippedItem.name || equippedItem.title || "Prospero's Coin").text
                  : t(
                      "어쌔신 전직 소켓에 동전을 직접 장착합니다.",
                      "Equip a Prospero's Coin directly into this Ascendancy socket.",
                    )}
              </span>
            </div>
          </div>

          {equippedItem && (
            <div className="poe-coin-equipped-preview">
              <PoeItemTooltip
                game="poe2"
                item={equippedItem}
                slotName={placement.slotName}
                playerContext={playerContext}
                slotInactive={!unlocked}
              />
            </div>
          )}

          {localError && (
            <div className="poe-coin-error" role="alert">
              {localError}
            </div>
          )}

          {canEdit ? (
            !unlocked ? (
              <div className="poe-coin-actions">
                <p className="poe-coin-locked-hint">
                  {t(
                    "「프로스페로의 칼날」 전직 노드를 할당하면 동전 소켓 2칸이 즉시 해금됩니다.",
                    "Allocate Prospero's Blade on the Assassin tree to unlock both coin sockets.",
                  )}
                </p>
                {onAllocateProsperoBlade && (
                  <button
                    type="button"
                    className="btn btn-gold poe-coin-primary-btn"
                    disabled={working}
                    onClick={() => {
                      onAllocateProsperoBlade();
                    }}
                  >
                    <Coins size={14} aria-hidden="true" />
                    {t("프로스페로의 칼날 할당하기", "Allocate Prospero's Blade")}
                  </button>
                )}
                {equippedItem && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={working}
                    onClick={() => void handleUnequip()}
                  >
                    <Trash2 size={13} aria-hidden="true" />
                    {t("동전 해제", "Unequip Coin")}
                  </button>
                )}
              </div>
            ) : (
              <div className="poe-coin-actions">
                <div className="poe-coin-btn-row">
                  <button
                    type="button"
                    className="btn btn-gold poe-coin-primary-btn"
                    disabled={working || !buildState?.sessionId}
                    onClick={() => void handleOpenCraftModal()}
                  >
                    {loadingBases ? (
                      <Loader2 size={14} className="spin" aria-hidden="true" />
                    ) : (
                      <Hammer size={14} aria-hidden="true" />
                    )}
                    {equippedItem
                      ? t("어픽스 선택 교체", "Craft Replacement")
                      : t("어픽스 선택 제작", "Craft Coin Affixes")}
                  </button>
                  {equippedItem && (
                    <button
                      type="button"
                      className="btn btn-sm poe-coin-unequip-btn"
                      disabled={working}
                      onClick={() => void handleUnequip()}
                    >
                      <Trash2 size={13} aria-hidden="true" />
                      {t("동전 해제", "Unequip")}
                    </button>
                  )}
                </div>

                <div className="poe-coin-paste-box">
                  <label className="poe-coin-paste-label" htmlFor={`coin-paste-${placement.slotIndex}`}>
                    <ClipboardPaste size={12} aria-hidden="true" />
                    <span>{t("인게임 동전 붙여넣기 (Ctrl+C)", "Paste In-Game Coin (Ctrl+C)")}</span>
                  </label>
                  <textarea
                    id={`coin-paste-${placement.slotIndex}`}
                    className="poe-coin-paste-textarea"
                    rows={3}
                    value={rawPaste}
                    disabled={working}
                    placeholder={t(
                      "게임에서 프로스페로의 동전 위에 마우스를 올리고 Ctrl+C 복사한 텍스트를 붙여넣으세요…",
                      "Copy a Prospero's Coin in-game with Ctrl+C and paste it here…",
                    )}
                    onChange={(e) => setRawPaste(e.target.value)}
                  />
                  <div className="poe-coin-paste-foot">
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={working || !rawPaste.trim() || !buildState?.sessionId}
                      onClick={() => void handleEquipPaste()}
                    >
                      {actionBusy ? (
                        <Loader2 size={12} className="spin" aria-hidden="true" />
                      ) : (
                        <Check size={12} aria-hidden="true" />
                      )}
                      {t("붙여넣기 장착", "Equip Pasted")}
                    </button>
                    {onOpenItemSlot && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => {
                          onClose();
                          onOpenItemSlot(placement.slotName);
                        }}
                      >
                        <ExternalLink size={12} aria-hidden="true" />
                        {t("장비 탭에서 열기", "Open in Items")}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )
          ) : (
            <div className="poe-coin-actions">
              {!equippedItem && (
                <p className="poe-coin-locked-hint">
                  {unlocked
                    ? t("비어 있는 프로스페로의 동전 소켓입니다.", "Empty Prospero's Coin socket.")
                    : t("프로스페로의 칼날 할당 시 해금되는 소켓입니다.", "Unlocked by Prospero's Blade.")}
                </p>
              )}
            </div>
          )}

          <div className="poe-quest-unlock">
            <PoeDivider tone="gold" />
            <div className="poe-quest-unlock-meta">
              <span className="poe-quest-unlock-label">{t("전직 소켓", "Ascendancy Socket")}</span>
              <span className="poe-quest-unlock-sep" aria-hidden="true">·</span>
              <span className="poe-quest-act">{t("어쌔신 — 프로스페로의 칼날", "Assassin — Prospero's Blade")}</span>
            </div>
          </div>
        </div>
      </div>

      {craftBase && buildState && canEdit &&
        createPortal(
          <div
            className="poe-coin-workbench-backdrop"
            role="presentation"
            onPointerDown={(e) => e.stopPropagation()}
            onClick={(e) => {
              if (e.target === e.currentTarget && !actionBusy) setCraftBase(null);
            }}
          >
            <div
              className="poe-coin-workbench-modal"
              role="dialog"
              aria-modal="true"
              aria-label={t(`프로스페로의 동전 ${placement.slotIndex} 제작`, `Craft ${placement.slotName}`)}
              onClick={(e) => e.stopPropagation()}
            >
              <ItemCraftWorkbench
                key={`${buildState.sessionId}:${placement.slotName}:${craftBase.name}`}
                state={buildState}
                slotName={placement.slotName}
                slotLabel={titleText}
                base={craftBase}
                initialRarity={resolveInitialRarity(craftBase, "MAGIC")}
                playerContext={playerContext}
                busy={busy || actionBusy}
                onBack={() => setCraftBase(null)}
                onEquip={async (craft, expectedRevision) => {
                  setLocalError(null);
                  setActionBusy(true);
                  try {
                    const next = await api.equipItem(buildState.sessionId, {
                      slot: placement.slotName,
                      craft,
                      ...(expectedRevision !== undefined ? { expectedRevision } : {}),
                    });
                    setCraftBase(null);
                    onRefreshState?.(next);
                  } catch (err) {
                    reportFailure(err);
                  } finally {
                    setActionBusy(false);
                  }
                }}
              />
            </div>
          </div>,
          document.body,
        )}
    </>
  );
};
