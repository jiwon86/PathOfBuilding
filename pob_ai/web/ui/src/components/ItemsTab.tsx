// PoE 인게임 캐릭터 페이퍼돌 장비창 · 공식 아이템 아트워크 · 마우스 호버 정통 PoE 툴팁 · 룬 소켓 편집 탭

import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ClipboardPaste, Crosshair, Loader2, Search, Trash2 } from "lucide-react";
import { api } from "../api";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import type { BuildState, ItemSocketEntry, ItemSummary, SlotEntry } from "../types";
import { usePoeKeywords } from "./PoeKeywords";
import { PoeItemTooltip, type PlayerRequirementContext } from "./PoeTooltip";
import { SlotSilhouette } from "./SlotSilhouette";
import {
  UniqueVariantPicker,
  hasConfigurableVariants,
  type UniqueVariantSelection,
} from "./UniqueVariantPicker";

interface Props {
  state: BuildState;
  busy: boolean;
  initialSlot?: string | null;
  onConsumeInitialSlot?: () => void;
  onFocusTreeNode?: (nodeId: number) => void;
  onRefreshState: (next: BuildState) => void;
  onChangeWeaponSet?: (ws: 1 | 2) => void;
  onError: (msg: string) => void;
}

const SLOT_LABELS_KO: Record<string, string> = {
  "Weapon 1": "주무기 I",
  "Weapon 2": "보조무기 I",
  "Weapon 1 Swap": "주무기 II",
  "Weapon 2 Swap": "보조무기 II",
  Helmet: "투구",
  "Body Armour": "갑옷",
  Amulet: "목걸이",
  "Ring 1": "반지 1",
  "Ring 2": "반지 2",
  "Ring 3": "반지 3",
  Gloves: "장갑",
  Belt: "허리띠",
  Boots: "장화",
};

function rarityClass(rarity?: string): string {
  const r = (rarity || "").toUpperCase();
  if (r === "UNIQUE" || r === "RELIC") return "is-unique";
  if (r === "RARE") return "is-rare";
  if (r === "MAGIC") return "is-magic";
  if (r === "NORMAL") return "is-normal";
  return "is-empty";
}

function miniSocketColor(color: string): string {
  const c = color.toUpperCase();
  if (c === "R") return "color-str";
  if (c === "G") return "color-dex";
  if (c === "B") return "color-int";
  if (c === "A") return "color-abyss";
  return "color-white";
}

// PoE1 장비 슬롯 위 미니어처 소켓·링크 오버레이
const MiniSocketOverlay: React.FC<{ sockets: ItemSocketEntry[] }> = ({ sockets }) => {
  if (!sockets.length) return null;
  return (
    <div className="doll-socket-overlay" aria-hidden="true">
      {sockets.slice(0, 6).map((s, idx) => {
        const linked = idx > 0 && sockets[idx - 1].group === s.group;
        return (
          <React.Fragment key={idx}>
            {idx > 0 && linked && <span className="doll-socket-link" />}
            <span className={`doll-socket-dot ${miniSocketColor(s.color)}`} />
          </React.Fragment>
        );
      })}
    </div>
  );
};

export const ItemsTab: React.FC<Props> = ({
  state,
  busy,
  initialSlot,
  onConsumeInitialSlot,
  onFocusTreeNode,
  onRefreshState,
  onChangeWeaponSet,
  onError,
}) => {
  const { isKo, t } = useI18n();
  const { translateItemName, translateStatLine } = useGameI18n();

  const activeWs: 1 | 2 = state.tree.activeWeaponSet === 2 ? 2 : 1;
  const [viewingWs, setViewingWs] = useState<1 | 2>(activeWs);
  const [selectedSlot, setSelectedSlot] = useState<string>(() => initialSlot || "Body Armour");
  const [equipTab, setEquipTab] = useState<"unique" | "paste">("unique");
  const [detail, setDetail] = useState<Record<string, unknown> | null>(null);
  const [availableRunes, setAvailableRunes] = useState<{
    sockets: number;
    runes: Array<{ name: string; type: string; lines: string[]; levelReq: number }>;
  }>({ sockets: 0, runes: [] });
  const [slotUniques, setSlotUniques] = useState<
    Array<{ title: string; baseName: string; iconUrl?: string | null }>
  >([]);
  const [uniqueQuery, setUniqueQuery] = useState("");
  const [pendingUnique, setPendingUnique] = useState<ItemSummary | null>(null);
  const [loadingUniqueKey, setLoadingUniqueKey] = useState<string | null>(null);
  const [rawPaste, setRawPaste] = useState("");
  const [runeSelection, setRuneSelection] = useState<string[]>([]);
  // 로드 실패한 이미지 URL 기록 (깨진 엑스박스 대신 브론즈 실루엣 폴백)
  const [brokenIcons, setBrokenIcons] = useState<Set<string>>(() => new Set());

  // 패시브 트리 주얼 소켓에서 "장비 탭에서 편집"으로 진입 시 해당 슬롯 자동 선택
  useEffect(() => {
    if (!initialSlot) return;
    setSelectedSlot(initialSlot);
    setPendingUnique(null);
    onConsumeInitialSlot?.();
  }, [initialSlot, onConsumeInitialSlot]);

  // 마우스 호버 PoE 정통 플로팅 툴팁 상태 + 호버 브리지
  const [hoverInfo, setHoverInfo] = useState<{
    slotName: string;
    item: ItemSummary;
    rect: DOMRect;
  } | null>(null);
  const [hoverPos, setHoverPos] = useState<{ left: number; top: number; visible: boolean }>({
    left: 0,
    top: 0,
    visible: false,
  });
  const hoverTooltipRef = useRef<HTMLDivElement | null>(null);
  const tooltipHoveredRef = useRef(false);
  const hideTimerRef = useRef<number | null>(null);
  const { hasOpenPopups, hasOpenPopupsRef } = usePoeKeywords();

  const clearHoverTimer = () => {
    if (hideTimerRef.current !== null) {
      window.clearTimeout(hideTimerRef.current);
      hideTimerRef.current = null;
    }
  };

  useEffect(() => {
    return () => clearHoverTimer();
  }, []);

  const scheduleHideHover = () => {
    clearHoverTimer();
    hideTimerRef.current = window.setTimeout(() => {
      if (!tooltipHoveredRef.current && !hasOpenPopupsRef.current) {
        setHoverInfo(null);
      }
    }, 180);
  };

  useEffect(() => {
    if (!hasOpenPopups && !tooltipHoveredRef.current) {
      scheduleHideHover();
    }
  }, [hasOpenPopups]);

  const triggerSlotHover = (slotName: string, item: ItemSummary | undefined, el: HTMLElement) => {
    if (hasOpenPopupsRef.current) return;
    if (!item) {
      scheduleHideHover();
      return;
    }
    clearHoverTimer();
    setHoverInfo({
      slotName,
      item,
      rect: el.getBoundingClientRect(),
    });
  };

  // 플로팅 툴팁 실제 크기를 페인트 전에 측정해 뷰포트 밖으로 잘리지 않게 우측 우선 -> 좌측 반전 배치
  useLayoutEffect(() => {
    if (!hoverInfo) {
      setHoverPos((p) => (p.visible ? { ...p, visible: false } : p));
      return;
    }
    const el = hoverTooltipRef.current;
    if (!el) return;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const ttW = el.offsetWidth;
    const ttH = el.offsetHeight;
    const gap = 12;
    const margin = 10;
    const r = hoverInfo.rect;

    let left: number;
    if (r.right + gap + ttW + margin <= vw) {
      left = r.right + gap;
    } else if (r.left - gap - ttW >= margin) {
      left = r.left - gap - ttW;
    } else {
      left = Math.max(margin, vw - ttW - margin);
    }

    const centeredTop = r.top + r.height / 2 - ttH / 2;
    const top = Math.round(
      Math.max(margin, Math.min(centeredTop, Math.max(margin, vh - ttH - margin))),
    );

    setHoverPos((prev) =>
      prev.visible && prev.left === Math.round(left) && prev.top === top
        ? prev
        : { left: Math.round(left), top, visible: true },
    );
  }, [hoverInfo]);

  useEffect(() => {
    setViewingWs(activeWs);
  }, [activeWs]);

  const slotMap = useMemo(() => {
    const m = new Map<string, SlotEntry>();
    for (const s of state.slots) m.set(s.name, s);
    return m;
  }, [state.slots]);

  const playerContext: PlayerRequirementContext = useMemo(
    () => ({
      level: state.summary.level,
      str: typeof state.stats.Str === "number" ? state.stats.Str : undefined,
      dex: typeof state.stats.Dex === "number" ? state.stats.Dex : undefined,
      int: typeof state.stats.Int === "number" ? state.stats.Int : undefined,
    }),
    [state.summary.level, state.stats.Str, state.stats.Dex, state.stats.Int],
  );

  const flaskSlots = useMemo(
    () => state.slots.filter((s) => s.kind === "flask" && (s.active || Boolean(s.item))),
    [state.slots],
  );
  const charmSlots = useMemo(
    () => state.slots.filter((s) => s.kind === "charm" && (s.active || Boolean(s.item))),
    [state.slots],
  );
  const jewelSlots = useMemo(
    () =>
      state.slots.filter(
        (s) => (s.kind === "jewel" || s.kind === "abyssal") && (s.active || Boolean(s.item)),
      ),
    [state.slots],
  );

  useEffect(() => {
    let alive = true;
    setDetail(null);
    setSlotUniques([]);
    setPendingUnique(null);
    void api
      .slotDetail(state.sessionId, selectedSlot)
      .then((res) => {
        if (!alive) return;
        setDetail(res.slot);
        setAvailableRunes(res.availableRunes);
        const curItem = (res.slot.item ?? null) as { runes?: string[]; runeSockets?: number } | null;
        const curRunes = curItem?.runes ?? [];
        const sockCount = Math.min(curItem?.runeSockets ?? 0, res.availableRunes.sockets);
        setRuneSelection(
          sockCount > 0
            ? Array.from({ length: sockCount }, (_, i) => curRunes[i] ?? "None")
            : [],
        );
      })
      .catch(() => {});
    void api
      .slotBases(state.sessionId, selectedSlot)
      .then((res) => {
        if (alive) setSlotUniques(res.uniques);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [state.sessionId, selectedSlot, state.slots]);

  const currentSlotEntry: SlotEntry | undefined = slotMap.get(selectedSlot);
  const detailItem = (detail?.item ?? null) as ItemSummary | null;
  const mergedSelectedItem: ItemSummary | null = currentSlotEntry?.item
    ? { ...currentSlotEntry.item, ...(detailItem ?? {}) }
    : detailItem;

  const filteredUniques = uniqueQuery.trim()
    ? slotUniques
        .filter((u) => {
          const q = uniqueQuery.trim().toLowerCase();
          if (u.title.toLowerCase().includes(q) || u.baseName.toLowerCase().includes(q)) {
            return true;
          }
          if (isKo) {
            return (
              translateItemName(state.game, u.title).text.toLowerCase().includes(q) ||
              translateItemName(state.game, u.baseName).text.toLowerCase().includes(q)
            );
          }
          return false;
        })
        .slice(0, 14)
    : slotUniques.slice(0, 12);

  const runAction = async (fn: () => Promise<BuildState>) => {
    try {
      const next = await fn();
      onRefreshState(next);
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    }
  };

  const slotLabel = (slotName: string) => {
    if (!isKo) return slotName;
    if (SLOT_LABELS_KO[slotName]) return SLOT_LABELS_KO[slotName];
    if (slotName.startsWith("Jewel ")) {
      const idx = jewelSlots.findIndex((s) => s.name === slotName);
      return idx >= 0 ? `주얼 소켓 #${idx + 1}` : slotName.replace(/^Jewel /, "주얼 소켓 ");
    }
    if (slotName.includes("Abyssal Socket")) {
      return slotName.replace("Abyssal Socket", "심연 소켓");
    }
    return slotName;
  };

  // 유니크 검색 목록에서 항목 클릭 시 (title+baseName 쌍으로 Grand Spectrum 3종 구분) 변형 여부 조회
  // 조회 실패 시 임의 변형 장착을 막기 위해 오류를 명시 보고하고 기존 장비·트리를 보존
  const handleSelectUniqueCandidate = async (title: string, baseName: string) => {
    const key = `${title}:${baseName}`;
    if (busy || loadingUniqueKey) return;
    setLoadingUniqueKey(key);
    let uniqueItem: ItemSummary;
    try {
      const res = await api.uniqueDetail(state.sessionId, title, baseName);
      uniqueItem = res.item;
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
      return;
    } finally {
      setLoadingUniqueKey(null);
    }
    if (hasConfigurableVariants(uniqueItem)) {
      setPendingUnique(uniqueItem);
      return;
    }
    await runAction(() =>
      api.equipItem(state.sessionId, { slot: selectedSlot, unique: title, baseName }),
    );
  };

  const handleEquipPendingUnique = (selection: UniqueVariantSelection) => {
    if (!pendingUnique) return;
    const title = pendingUnique.title || pendingUnique.name;
    const baseName = pendingUnique.baseName;
    void runAction(async () => {
      const next = await api.equipItem(state.sessionId, {
        slot: selectedSlot,
        unique: title,
        ...(baseName ? { baseName } : {}),
        ...selection,
      });
      setPendingUnique(null);
      return next;
    });
  };

  const handleEditEquippedVariant = (selection: UniqueVariantSelection) => {
    if (!mergedSelectedItem?.raw) return;
    void runAction(() =>
      api.equipItem(state.sessionId, {
        slot: selectedSlot,
        raw: mergedSelectedItem.raw,
        ...selection,
      }),
    );
  };

  const markBrokenIcon = (url: string) => {
    setBrokenIcons((prev) => {
      if (prev.has(url)) return prev;
      const next = new Set(prev);
      next.add(url);
      return next;
    });
  };

  const handleSelectWeaponSet = (ws: 1 | 2) => {
    setViewingWs(ws);
    if (selectedSlot === "Weapon 1" && ws === 2) setSelectedSlot("Weapon 1 Swap");
    if (selectedSlot === "Weapon 2" && ws === 2) setSelectedSlot("Weapon 2 Swap");
    if (selectedSlot === "Weapon 1 Swap" && ws === 1) setSelectedSlot("Weapon 1");
    if (selectedSlot === "Weapon 2 Swap" && ws === 1) setSelectedSlot("Weapon 2");
    if (state.game === "poe2" && onChangeWeaponSet && activeWs !== ws) {
      onChangeWeaponSet(ws);
    }
  };

  const weapon1Name = viewingWs === 2 ? "Weapon 1 Swap" : "Weapon 1";
  const weapon2Name = viewingWs === 2 ? "Weapon 2 Swap" : "Weapon 2";
  const ring3Slot = slotMap.get("Ring 3");
  const showRing3 = Boolean(ring3Slot && (ring3Slot.active || ring3Slot.item));

  const renderDollSlot = (slotName: string, areaClass: string, badge?: "ws1" | "ws2") => {
    const entry = slotMap.get(slotName);
    const item = entry?.item;
    const isSel = selectedSlot === slotName;
    const runeCount = item?.runes?.filter((r) => r && r !== "None").length ?? 0;
    const runeSockets = item?.runeSockets ?? 0;
    const iconUrl = item?.iconUrl && !brokenIcons.has(item.iconUrl) ? item.iconUrl : null;

    return (
      <button
        type="button"
        key={slotName}
        className={`doll-slot ${areaClass} ${rarityClass(item?.rarity)} ${isSel ? "is-selected" : ""} ${item?.corrupted ? "is-corrupted" : ""} ${iconUrl ? "has-art" : ""}`}
        onClick={() => setSelectedSlot(slotName)}
        onMouseEnter={(e) => triggerSlotHover(slotName, item, e.currentTarget)}
        onMouseLeave={scheduleHideHover}
      >
        <div className="doll-slot-top">
          <span className="doll-slot-label">{slotLabel(slotName)}</span>
          {badge && (
            <span className={`slot-ws-badge ${badge === "ws1" ? "ws-1" : "ws-2"}`}>
              {badge === "ws1" ? "I" : "II"}
            </span>
          )}
        </div>

        {/* 공식 PoE 장비 아트워크 또는 빈 슬롯 브론즈 실루엣 */}
        <div className="doll-art-stage">
          {iconUrl ? (
            <img
              src={iconUrl}
              alt={item?.name ?? slotName}
              className="doll-art-img"
              loading="lazy"
              decoding="async"
              onError={() => markBrokenIcon(iconUrl)}
            />
          ) : (
            <SlotSilhouette
              game={state.game}
              slotName={slotName}
              className={`doll-silhouette ${item ? "is-equipped-fallback" : ""}`}
            />
          )}
          {item?.sockets && item.sockets.length > 0 && (
            <MiniSocketOverlay sockets={item.sockets} />
          )}
        </div>

        {/* 하단 아이템명 캡션 & PoE2 룬 소켓 도트 */}
        <div className="doll-slot-footer">
          <div className={`doll-slot-item ${item ? `rarity-${item.rarity}` : "is-empty"}`}>
            {item ? translateItemName(state.game, item.name).text : t("비어 있음", "Empty")}
          </div>
          {state.profile.hasRunes && runeSockets > 0 && (
            <div
              className="doll-rune-pips"
              title={t(`룬 소켓 ${runeCount}/${runeSockets}`, `Runes ${runeCount}/${runeSockets}`)}
            >
              {Array.from({ length: Math.min(3, runeSockets) }).map((_, i) => (
                <span key={i} className={`doll-rune-pip ${i < runeCount ? "filled" : ""}`} />
              ))}
            </div>
          )}
        </div>
      </button>
    );
  };

  return (
    <div className="items-workbench">
      {/* 좌측: PoE 인게임 캐릭터 페이퍼돌 인벤토리 */}
      <div className="paperdoll-panel">
        <div className="paperdoll-header">
          <div>
            <h4 className="panel-heading">{t("캐릭터 장비창", "Character Equipment")}</h4>
            <span className="paperdoll-sub">
              {t(
                "마우스를 올리면 PoE 툴팁을 바로 확인하고, 클릭하면 룬·장비를 교체합니다",
                "Hover any slot for an in-game PoE tooltip; click to edit runes or swap gear",
              )}
            </span>
          </div>
          <div className="tree-ws-seg" role="group" aria-label={t("무기 세트 전환", "Weapon Set Switch")}>
            <button
              type="button"
              disabled={busy}
              className={`ws-btn ws-1 ${viewingWs === 1 ? "active" : ""}`}
              onClick={() => handleSelectWeaponSet(1)}
            >
              <span className="ws-dot ws-1" />
              {t("무기 세트 I", "Set I")}
            </button>
            <button
              type="button"
              disabled={busy}
              className={`ws-btn ws-2 ${viewingWs === 2 ? "active" : ""}`}
              onClick={() => handleSelectWeaponSet(2)}
            >
              <span className="ws-dot ws-2" />
              {t("무기 세트 II", "Set II")}
            </button>
          </div>
        </div>

        {/* 정통 PoE 페이퍼돌 그리드 */}
        <div className="paperdoll-grid">
          {renderDollSlot(
            weapon1Name,
            "area-w1",
            state.game === "poe2" ? (viewingWs === 1 ? "ws1" : "ws2") : undefined,
          )}
          {renderDollSlot("Helmet", "area-helm")}
          {renderDollSlot(
            weapon2Name,
            "area-w2",
            state.game === "poe2" ? (viewingWs === 1 ? "ws1" : "ws2") : undefined,
          )}

          {renderDollSlot("Ring 1", "area-r1")}
          {renderDollSlot("Body Armour", "area-body")}
          {renderDollSlot("Amulet", "area-amulet")}
          {renderDollSlot("Ring 2", "area-r2")}

          {renderDollSlot("Gloves", "area-gloves")}
          {renderDollSlot("Belt", "area-belt")}
          {renderDollSlot("Boots", "area-boots")}
        </div>

        {showRing3 && <div style={{ marginTop: 8 }}>{renderDollSlot("Ring 3", "area-extra")}</div>}

        {/* 플라스크 트레이 */}
        {flaskSlots.length > 0 && (
          <div className="paperdoll-tray">
            <div className="paperdoll-tray-title">
              {t(`플라스크 (${flaskSlots.length})`, `Flasks (${flaskSlots.length})`)}
            </div>
            <div
              className="tray-grid"
              style={{ gridTemplateColumns: `repeat(${flaskSlots.length}, minmax(0, 1fr))` }}
            >
              {flaskSlots.map((slot, idx) => {
                const iconUrl =
                  slot.item?.iconUrl && !brokenIcons.has(slot.item.iconUrl)
                    ? slot.item.iconUrl
                    : null;
                return (
                  <div
                    key={slot.name}
                    className={`tray-slot ${rarityClass(slot.item?.rarity)} ${selectedSlot === slot.name ? "is-selected" : ""}`}
                    onClick={() => setSelectedSlot(slot.name)}
                    onMouseEnter={(e) => triggerSlotHover(slot.name, slot.item, e.currentTarget)}
                    onMouseLeave={scheduleHideHover}
                  >
                    <div className="tray-slot-head">
                      <span>#{idx + 1}</span>
                      {slot.item && (
                        <input
                          type="checkbox"
                          checked={Boolean(slot.flaskActive)}
                          disabled={busy}
                          title={t("전투 계산에 플라스크 활성 반영", "Include flask in calculations")}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) =>
                            void runAction(() =>
                              api.setFlaskActive(state.sessionId, slot.name, e.target.checked),
                            )
                          }
                        />
                      )}
                    </div>
                    <div className="tray-art-wrap">
                      {iconUrl ? (
                        <img
                          src={iconUrl}
                          alt={slot.item?.name ?? slot.name}
                          className="tray-art-img"
                          loading="lazy"
                          onError={() => markBrokenIcon(iconUrl)}
                        />
                      ) : (
                        <SlotSilhouette
                          game={state.game}
                          slotName={slot.name}
                          className="tray-silhouette"
                        />
                      )}
                    </div>
                    <div
                      className={`tray-slot-name ${slot.item ? `rarity-${slot.item.rarity}` : "is-empty"}`}
                    >
                      {slot.item
                        ? translateItemName(state.game, slot.item.name).text
                        : t("비어 있음", "Empty")}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* PoE2 참(Charm) 트레이 */}
        {charmSlots.length > 0 && (
          <div className="paperdoll-tray">
            <div className="paperdoll-tray-title">
              {t(`참 / 부적 (${charmSlots.length})`, `Charms (${charmSlots.length})`)}
            </div>
            <div
              className="tray-grid"
              style={{ gridTemplateColumns: `repeat(${charmSlots.length}, minmax(0, 1fr))` }}
            >
              {charmSlots.map((slot, idx) => {
                const iconUrl =
                  slot.item?.iconUrl && !brokenIcons.has(slot.item.iconUrl)
                    ? slot.item.iconUrl
                    : null;
                return (
                  <div
                    key={slot.name}
                    className={`tray-slot ${rarityClass(slot.item?.rarity)} ${selectedSlot === slot.name ? "is-selected" : ""}`}
                    onClick={() => setSelectedSlot(slot.name)}
                    onMouseEnter={(e) => triggerSlotHover(slot.name, slot.item, e.currentTarget)}
                    onMouseLeave={scheduleHideHover}
                  >
                    <div className="tray-slot-head">
                      <span>{t(`참 ${idx + 1}`, `Charm ${idx + 1}`)}</span>
                      {slot.item && (
                        <input
                          type="checkbox"
                          checked={Boolean(slot.flaskActive)}
                          disabled={busy}
                          title={t("참 활성 반영", "Activate charm")}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) =>
                            void runAction(() =>
                              api.setFlaskActive(state.sessionId, slot.name, e.target.checked),
                            )
                          }
                        />
                      )}
                    </div>
                    <div className="tray-art-wrap">
                      {iconUrl ? (
                        <img
                          src={iconUrl}
                          alt={slot.item?.name ?? slot.name}
                          className="tray-art-img"
                          loading="lazy"
                          onError={() => markBrokenIcon(iconUrl)}
                        />
                      ) : (
                        <SlotSilhouette
                          game={state.game}
                          slotName={slot.name}
                          className="tray-silhouette"
                        />
                      )}
                    </div>
                    <div
                      className={`tray-slot-name ${slot.item ? `rarity-${slot.item.rarity}` : "is-empty"}`}
                    >
                      {slot.item
                        ? translateItemName(state.game, slot.item.name).text
                        : t("비어 있음", "Empty")}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* 주얼 소켓 아트워크 카드 트레이 (장착 주얼 공식 WebP + 미착용 실루엣 + 부여 노드·반경 상태) */}
        {jewelSlots.length > 0 && (
          <div className="paperdoll-tray">
            <div className="paperdoll-tray-title">
              {t(`주얼 소켓 (${jewelSlots.length})`, `Jewel Sockets (${jewelSlots.length})`)}
            </div>
            <div className="jewel-tray-grid">
              {jewelSlots.map((slot, idx) => {
                const iconUrl =
                  slot.item?.iconUrl && !brokenIcons.has(slot.item.iconUrl)
                    ? slot.item.iconUrl
                    : null;
                const grantedCount =
                  slot.active && slot.item?.grantedNodeIds?.length
                    ? slot.item.grantedNodeIds.length
                    : 0;
                const radiusLabel = slot.active ? slot.item?.jewelRadius?.label : undefined;
                return (
                  <div
                    key={slot.name}
                    role="button"
                    tabIndex={0}
                    className={`tray-slot jewel-card ${rarityClass(slot.item?.rarity)} ${selectedSlot === slot.name ? "is-selected" : ""} ${!slot.active ? "is-inactive-socket" : ""}`}
                    onClick={() => setSelectedSlot(slot.name)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelectedSlot(slot.name);
                      }
                    }}
                    onMouseEnter={(e) => triggerSlotHover(slot.name, slot.item, e.currentTarget)}
                    onMouseLeave={scheduleHideHover}
                  >
                    <div className="tray-slot-head">
                      <span>
                        {slot.kind === "abyssal"
                          ? t(`심연 #${idx + 1}`, `Abyss #${idx + 1}`)
                          : t(`주얼 #${idx + 1}`, `Jewel #${idx + 1}`)}
                      </span>
                      <span
                        className={`jewel-state-dot ${slot.active ? "is-active" : "is-inactive"}`}
                        title={
                          slot.active
                            ? t("패시브 트리에 할당된 활성 소켓", "Allocated & active socket")
                            : t("패시브 트리에 미할당된 비활성 소켓", "Unallocated / inactive socket")
                        }
                      />
                    </div>
                    <div className="tray-art-wrap jewel-art-wrap">
                      {iconUrl ? (
                        <img
                          src={iconUrl}
                          alt={slot.item?.name ?? slot.name}
                          className="tray-art-img jewel-art-img"
                          loading="lazy"
                          onError={() => markBrokenIcon(iconUrl)}
                        />
                      ) : (
                        <SlotSilhouette
                          game={state.game}
                          slotName={slot.name}
                          className="tray-silhouette"
                        />
                      )}
                    </div>
                    <div
                      className={`tray-slot-name ${slot.item ? `rarity-${slot.item.rarity}` : "is-empty"}`}
                    >
                      {slot.item
                        ? translateItemName(state.game, slot.item.title || slot.item.name).text
                        : t("비어 있음", "Empty")}
                    </div>
                    {(grantedCount > 0 || radiusLabel || !slot.active) && (
                      <div className="jewel-card-meta">
                        {!slot.active
                          ? t("미할당", "Inactive")
                          : grantedCount > 0
                            ? t(`부여 ${grantedCount}`, `Grants ${grantedCount}`)
                            : radiusLabel}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* 우측: 선택 슬롯 통합 아트워크·PoE 툴팁 · 변형 편집 · 룬 소켓 · 장비 교체 작업대 */}
      <div className="item-inspector-panel">
        <div className="item-inspector-head">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            {!mergedSelectedItem && (
              <div className="inspector-art-thumb">
                <SlotSilhouette
                  game={state.game}
                  slotName={selectedSlot}
                  className="inspector-thumb-sil"
                />
              </div>
            )}
            <div>
              <h4 className="panel-heading" style={{ margin: 0 }}>
                {slotLabel(selectedSlot)}
              </h4>
              <span style={{ fontSize: 11, color: "var(--text-muted)" }}>{selectedSlot}</span>
            </div>
          </div>
          <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            {currentSlotEntry?.nodeId !== undefined && onFocusTreeNode && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => onFocusTreeNode(currentSlotEntry.nodeId!)}
                title={t("패시브 트리에서 이 주얼 소켓 위치 보기", "View this jewel socket on the passive tree")}
              >
                <Crosshair size={12} /> {t("트리에서 보기", "Show on Tree")}
              </button>
            )}
            {currentSlotEntry?.item && (
              <button
                type="button"
                className="btn btn-sm btn-danger"
                disabled={busy}
                onClick={() =>
                  void runAction(() => api.unequipItem(state.sessionId, selectedSlot))
                }
              >
                <Trash2 size={12} /> {t("장비 해제", "Unequip")}
              </button>
            )}
          </div>
        </div>

        {/* 장착 아이템 정통 PoE 통합 아트워크 + 툴팁 */}
        {mergedSelectedItem ? (
          <PoeItemTooltip
            game={state.game}
            item={mergedSelectedItem}
            slotName={selectedSlot}
            playerContext={playerContext}
            slotInactive={currentSlotEntry?.kind === "jewel" && !currentSlotEntry.active}
            runeLabel={t("장착된 룬 / 소울코어", "Socketed Runes / Soul Cores")}
          />
        ) : (
          <div className="empty-slot-placeholder">
            <SlotSilhouette
              game={state.game}
              slotName={selectedSlot}
              className="empty-slot-art"
            />
            <div>
              {t(
                "장착된 아이템이 없습니다. 아래에서 유니크를 검색하거나 게임 내 아이템(Ctrl+C)을 붙여넣어 장착하세요.",
                "No item equipped. Search a unique below or paste in-game Ctrl+C item text to equip.",
              )}
            </div>
          </div>
        )}

        {/* 장착 중인 고유 주얼·유니크의 변형(과대망상 주요 노드·무로부터 키스톤 등) 인라인 편집 */}
        {mergedSelectedItem &&
          mergedSelectedItem.raw &&
          hasConfigurableVariants(mergedSelectedItem) && (
            <UniqueVariantPicker
              key={`edit:${selectedSlot}:${mergedSelectedItem.id ?? mergedSelectedItem.name}:${mergedSelectedItem.variant ?? ""}:${(mergedSelectedItem.altVariants ?? []).join(",")}`}
              game={state.game}
              item={mergedSelectedItem}
              mode="edit"
              busy={busy}
              onApply={handleEditEquippedVariant}
            />
          )}

        {/* PoE2 네이티브 룬 소켓 편집 */}
        {state.profile.hasRunes && mergedSelectedItem?.raw && availableRunes.sockets > 0 && (
          <div className="rune-workbench-box">
            <div className="rune-workbench-title">
              {t(
                `PoE2 룬 / 소울코어 소켓 (최대 ${availableRunes.sockets}칸)`,
                `PoE2 Rune / Soul Core Sockets (max ${availableRunes.sockets})`,
              )}
            </div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {Array.from({ length: Math.min(2, availableRunes.sockets) }).map((_, idx) => (
                <select
                  key={idx}
                  className="select-field"
                  style={{ flex: 1, minWidth: 160, padding: "5px 8px", fontSize: 12 }}
                  value={runeSelection[idx] ?? "None"}
                  onChange={(e) => {
                    const next = [...runeSelection];
                    next[idx] = e.target.value;
                    setRuneSelection(next);
                  }}
                >
                  <option value="None">{t("(룬 없음)", "(No Rune)")}</option>
                  {availableRunes.runes.map((r) => (
                    <option key={r.name} value={r.name}>
                      {translateItemName(state.game, r.name).text} —{" "}
                      {r.lines[0] ? translateStatLine(state.game, r.lines[0]).text : ""}
                    </option>
                  ))}
                </select>
              ))}
            </div>
            <button
              type="button"
              className="btn btn-sm btn-gold"
              disabled={busy}
              onClick={() =>
                void runAction(() =>
                  api.equipItem(state.sessionId, {
                    slot: selectedSlot,
                    raw: mergedSelectedItem.raw,
                    runes: Array.from(
                      { length: Math.min(2, availableRunes.sockets) },
                      (_, idx) => runeSelection[idx] || "None",
                    ),
                  }),
                )
              }
            >
              {t("룬 소켓 적용", "Apply Runes")}
            </button>
          </div>
        )}

        {/* 장비 교체 서브탭 (유니크 검색 | Ctrl+C 텍스트 붙여넣기) */}
        <div className="equip-switcher">
          <div className="equip-switcher-tabs">
            <button
              type="button"
              className={`equip-sub-tab ${equipTab === "unique" ? "active" : ""}`}
              onClick={() => setEquipTab("unique")}
            >
              <Search size={12} /> {t("유니크 검색 장착", "Search Uniques")}
            </button>
            <button
              type="button"
              className={`equip-sub-tab ${equipTab === "paste" ? "active" : ""}`}
              onClick={() => setEquipTab("paste")}
            >
              <ClipboardPaste size={12} /> {t("게임 Ctrl+C 붙여넣기", "Paste Ctrl+C Item")}
            </button>
          </div>

          {equipTab === "unique" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <input
                className="input-field"
                placeholder={t("유니크 이름 또는 베이스 검색...", "Search unique name or base...")}
                value={uniqueQuery}
                onChange={(e) => setUniqueQuery(e.target.value)}
              />
              <div className="unique-result-list">
                {filteredUniques.length === 0 ? (
                  <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "8px 4px" }}>
                    {t("이 슬롯에 일치하는 유니크가 없습니다.", "No matching uniques for this slot.")}
                  </div>
                ) : (
                  filteredUniques.map((u) => {
                    const uIcon = u.iconUrl && !brokenIcons.has(u.iconUrl) ? u.iconUrl : null;
                    const uKey = `${u.title}:${u.baseName}`;
                    const isLoadingThis = loadingUniqueKey === uKey;
                    const isPendingMatch =
                      pendingUnique?.title === u.title &&
                      (!pendingUnique?.baseName || pendingUnique.baseName === u.baseName);
                    return (
                      <button
                        type="button"
                        key={uKey}
                        className={`unique-result-row ${isPendingMatch ? "is-selected" : ""}`}
                        disabled={busy || Boolean(loadingUniqueKey)}
                        onClick={() => void handleSelectUniqueCandidate(u.title, u.baseName)}
                      >
                        <span className="unique-row-left">
                          <span className="unique-thumb-box">
                            {uIcon ? (
                              <img
                                src={uIcon}
                                alt=""
                                loading="lazy"
                                onError={() => markBrokenIcon(uIcon)}
                              />
                            ) : (
                              <SlotSilhouette
                                game={state.game}
                                slotName={selectedSlot}
                                className="unique-thumb-sil"
                              />
                            )}
                          </span>
                          <span className="rarity-UNIQUE" style={{ fontWeight: 700 }}>
                            {translateItemName(state.game, u.title).text}
                          </span>
                          {isLoadingThis && <Loader2 size={12} className="spin" />}
                        </span>
                        <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                          {translateItemName(state.game, u.baseName).text}
                        </span>
                      </button>
                    );
                  })
                )}
              </div>

              {/* 변형이 있는 고유 주얼·유니크 선택 시 인라인 변형 피커 노출 */}
              {pendingUnique && (
                <UniqueVariantPicker
                  key={`new:${selectedSlot}:${pendingUnique.title}:${pendingUnique.baseName ?? ""}`}
                  game={state.game}
                  item={pendingUnique}
                  mode="new"
                  busy={busy}
                  onApply={handleEquipPendingUnique}
                  onCancel={() => setPendingUnique(null)}
                />
              )}
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <textarea
                className="textarea-field"
                style={{ minHeight: 140 }}
                placeholder={t(
                  "인게임에서 아이템 위에 마우스를 올리고 Ctrl+C로 복사한 텍스트를 붙여넣으세요...",
                  "Paste in-game Ctrl+C item text here (Rarity: RARE ...)",
                )}
                value={rawPaste}
                onChange={(e) => setRawPaste(e.target.value)}
              />
              <button
                type="button"
                className="btn btn-gold btn-sm"
                style={{ alignSelf: "flex-end" }}
                disabled={busy || !rawPaste.trim()}
                onClick={() =>
                  void runAction(async () => {
                    const next = await api.equipItem(state.sessionId, {
                      slot: selectedSlot,
                      raw: rawPaste,
                    });
                    setRawPaste("");
                    return next;
                  })
                }
              >
                {t("이 슬롯에 장착", "Equip to Slot")}
              </button>
            </div>
          )}
        </div>
      </div>

      {/* 마우스 호버 시 띄우는 정통 PoE 통합 아트워크 + 플로팅 아이템 툴팁 */}
      {hoverInfo && (
        <PoeItemTooltip
          ref={hoverTooltipRef}
          game={state.game}
          item={hoverInfo.item}
          slotName={hoverInfo.slotName}
          playerContext={playerContext}
          slotInactive={
            slotMap.get(hoverInfo.slotName)?.kind === "jewel" &&
            !slotMap.get(hoverInfo.slotName)?.active
          }
          runeLabel={t("장착된 룬 / 소울코어", "Socketed Runes / Soul Cores")}
          floating
          onMouseEnter={() => {
            tooltipHoveredRef.current = true;
            clearHoverTimer();
          }}
          onMouseLeave={() => {
            tooltipHoveredRef.current = false;
            scheduleHideHover();
          }}
          style={{
            position: "fixed",
            zIndex: 80,
            left: hoverPos.left,
            top: hoverPos.top,
            visibility: hoverPos.visible ? "visible" : "hidden",
            pointerEvents: "auto",
          }}
        />
      )}
    </div>
  );
};
