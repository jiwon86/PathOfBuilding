// 고유 주얼·아이템 변형(Variant / AltVariants / VariantGroups) 한·영 검색 선택기
// 과대망상(Megalomaniac 874×3) · 무로부터(From Nothing) · 우물의 심장 · 어둠에 맞서 · 믿음의 프리즘 등 전 변형 지원

import React, { useMemo, useState } from "react";
import { Check, Loader2, Search, Sparkles, X } from "lucide-react";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import type { GameId, ItemSummary } from "../types";

const QOL_TEST_VARIANT = "Everything (QoL Test Variant)";

const VARIANT_LABEL_KO: Record<string, string> = {
  "Very Small Ring": "매우 작은 고리",
  "Small Ring": "작은 고리",
  "Medium-Small Ring": "중소 고리",
  "Medium Ring": "중간 고리",
  "Medium-Large Ring": "중대 고리",
  "Large Ring": "큰 고리",
  "Very Large Ring": "매우 큰 고리",
  "Massive Ring": "거대한 고리",
  Current: "현재 버전",
  "Pre 0.4.0": "0.4.0 이전",
  "2 Sinister Sockets": "불길한 소켓 2개",
  "3 Sinister Sockets": "불길한 소켓 3개",
  "4 Sinister Sockets": "불길한 소켓 4개",
  "Chaos Resistance": "카오스 저항",
  "Cold Resistance": "냉기 저항",
  "Fire Resistance": "화염 저항",
  "Lightning Resistance": "번개 저항",
  "All Elemental Resistances": "모든 원소 저항",
};

export interface UniqueVariantSelection {
  variant?: string;
  altVariants?: string[];
  variantGroups?: Record<string, number>;
}

interface Props {
  game: GameId;
  item: ItemSummary;
  mode: "new" | "edit";
  busy: boolean;
  onApply: (selection: UniqueVariantSelection) => void;
  onCancel?: () => void;
}

export function hasConfigurableVariants(item: ItemSummary | null | undefined): boolean {
  if (!item) return false;
  const groups = item.choices?.groups;
  if (groups && Object.keys(groups).length > 0) {
    return Object.values(groups).some((ids) => ids.length > 1);
  }
  const variants = item.variants ?? [];
  const altSlots = item.altVariantSlots ?? 0;
  return variants.length > 1 || altSlots > 0;
}

function pickInitialVariant(
  variants: string[],
  current: string | null | undefined,
  mode: "new" | "edit",
): string {
  if (mode === "edit" && current && variants.includes(current)) {
    return current;
  }
  if (mode === "new") {
    if (current && current !== QOL_TEST_VARIANT && variants.includes(current)) {
      return current;
    }
    const real = variants.find((v) => v !== QOL_TEST_VARIANT);
    return real ?? variants[0] ?? "";
  }
  return current ?? variants[0] ?? "";
}

// 변형 1개 선택기 (옵션이 16개를 넘으면 한·영 실시간 검색 박스 자동 노출)
const VariantSlotSelector: React.FC<{
  label: string;
  options: Array<{ value: string; displayKo: string; displayEn: string }>;
  selectedValue: string;
  isKo: boolean;
  disabled: boolean;
  onChange: (next: string) => void;
}> = ({ label, options, selectedValue, isKo, disabled, onChange }) => {
  const { t } = useI18n();
  const [search, setSearch] = useState("");
  const showSearch = options.length > 16;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return options;
    const matched = options.filter(
      (o) =>
        o.displayKo.toLowerCase().includes(q) ||
        o.displayEn.toLowerCase().includes(q) ||
        o.value.toLowerCase().includes(q),
    );
    // 현재 선택값이 검색 결과에 없어도 드롭다운 선택이 깨지지 않게 유지
    if (selectedValue && !matched.some((o) => o.value === selectedValue)) {
      const cur = options.find((o) => o.value === selectedValue);
      if (cur) return [cur, ...matched];
    }
    return matched;
  }, [options, search, selectedValue]);

  return (
    <div className="uvp-slot-field">
      <div className="uvp-slot-head">
        <span className="uvp-slot-label">{label}</span>
        {showSearch && (
          <span className="uvp-slot-count">
            {search.trim() ? `${filtered.length} / ${options.length}` : `${options.length}`}
          </span>
        )}
      </div>

      {showSearch && (
        <div className="uvp-search-wrap">
          <Search size={11} className="uvp-search-icon" />
          <input
            className="uvp-search-input"
            value={search}
            disabled={disabled}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t("한·영 검색 (예: 루인, 소고기, Ruin...)", "Filter KOR / EN...")}
          />
          {search && (
            <button
              type="button"
              className="uvp-search-clear"
              onClick={() => setSearch("")}
              aria-label={t("지우기", "Clear")}
            >
              <X size={11} />
            </button>
          )}
        </div>
      )}

      <select
        className="select-field uvp-select"
        value={selectedValue}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      >
        {filtered.map((o) => (
          <option key={o.value} value={o.value}>
            {isKo && o.displayKo !== o.displayEn
              ? `${o.displayKo} (${o.displayEn})`
              : isKo
                ? o.displayKo
                : o.displayEn}
          </option>
        ))}
      </select>
    </div>
  );
};

export const UniqueVariantPicker: React.FC<Props> = ({
  game,
  item,
  mode,
  busy,
  onApply,
  onCancel,
}) => {
  const { isKo, t } = useI18n();
  const { translateNodeName, translateGem, translateStatLine, translateItemName, translateClass } =
    useGameI18n();

  const rawVariants = item.variants ?? [];
  const altSlots = item.altVariantSlots ?? 0;
  const groupsDef = item.choices?.groups;
  const hasGroups = Boolean(groupsDef && Object.keys(groupsDef).length > 0);

  // 신규 장착 시 테스트용 QoL 변형("Everything (QoL Test Variant)") 제외 + PoE2 원본 중복 영문명(예: Puppet Master) 중복 제거
  const selectableVariants = useMemo(() => {
    const deduped = Array.from(new Set(rawVariants));
    if (mode === "new") {
      const cleaned = deduped.filter((v) => v !== QOL_TEST_VARIANT);
      return cleaned.length > 0 ? cleaned : deduped;
    }
    return deduped;
  }, [mode, rawVariants]);

  const translateVariantOption = (raw: string): string => {
    if (!isKo) return raw;
    if (VARIANT_LABEL_KO[raw]) return VARIANT_LABEL_KO[raw];
    const nodeTr = translateNodeName(game, raw);
    if (nodeTr.origin !== "en") return nodeTr.text;
    const gemTr = translateGem(game, raw);
    if (gemTr.origin !== "en") return gemTr.text;
    const clsTr = translateClass(game, raw);
    if (clsTr.origin !== "en") return clsTr.text;
    const statTr = translateStatLine(game, raw);
    if (statTr.origin !== "en") return statTr.text;
    return raw;
  };

  const formattedOptions = useMemo(
    () =>
      selectableVariants.map((v) => ({
        value: v,
        displayKo: translateVariantOption(v),
        displayEn: v,
      })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [selectableVariants, game, isKo],
  );

  // 레거시 variant + altVariants 상태
  const [primary, setPrimary] = useState<string>(() =>
    pickInitialVariant(selectableVariants, item.variant, mode),
  );
  const [alts, setAlts] = useState<string[]>(() => {
    if (altSlots <= 0) return [];
    const base = item.altVariants ?? [];
    return Array.from({ length: altSlots }, (_, i) =>
      pickInitialVariant(selectableVariants, base[i] ?? selectableVariants[i + 1], mode),
    );
  });

  // PoB variantGroups 상태 ({ [groupName]: 1-based optionId })
  const [groupSel, setGroupSel] = useState<Record<string, number>>(() => {
    if (!groupsDef) return {};
    const init: Record<string, number> = {};
    for (const [gKey, ids] of Object.entries(groupsDef)) {
      const existing = item.variantGroups?.[gKey];
      if (typeof existing === "number" && ids.includes(existing)) {
        init[gKey] = existing;
      } else {
        const firstReal =
          mode === "new"
            ? ids.find((id) => rawVariants[id - 1] !== QOL_TEST_VARIANT)
            : ids[0];
        init[gKey] = firstReal ?? ids[0] ?? 1;
      }
    }
    return init;
  });

  const titleDisplay = isKo
    ? translateItemName(game, item.title || item.name).text
    : item.title || item.name;

  const isMegalomaniac = (item.title || "").toLowerCase() === "megalomaniac";
  const isFromNothing = (item.title || "").toLowerCase() === "from nothing";

  const slotTitleFor = (idx: number): string => {
    if (isMegalomaniac) {
      // PoE1 과대망상은 클러스터 주얼(노드 직접 할당 필요), PoE2 과대망상은 인챈트 직접 부여이므로 라벨을 명확히 구분
      if (game === "poe1") {
        return isKo ? `클러스터 주요 패시브 #${idx + 1}` : `Cluster Notable #${idx + 1}`;
      }
      return isKo ? `부여 주요 노드 #${idx + 1}` : `Allocated Notable #${idx + 1}`;
    }
    if (isFromNothing) {
      return isKo ? "반경 기준 키스톤" : "Keystone Radius";
    }
    if (altSlots > 0) {
      return isKo ? `옵션 변형 #${idx + 1}` : `Variant #${idx + 1}`;
    }
    return isKo ? "아이템 변형" : "Item Variant";
  };

  const handleSubmit = () => {
    if (hasGroups) {
      onApply({ variantGroups: groupSel });
      return;
    }
    onApply({
      variant: primary || undefined,
      ...(altSlots > 0 ? { altVariants: alts } : {}),
    });
  };

  return (
    <div className="uvp-box">
      <div className="uvp-head">
        <div className="uvp-title">
          <Sparkles size={12} color="var(--gold-bright)" />
          <span>
            {mode === "new"
              ? t(`${titleDisplay} — 변형 선택 후 장착`, `${titleDisplay} — Choose Variants`)
              : t("고유 아이템 변형 · 옵션 편집", "Edit Unique Variants")}
          </span>
        </div>
        {onCancel && (
          <button
            type="button"
            className="cfg-tooltip-close"
            onClick={onCancel}
            aria-label={t("닫기", "Cancel")}
          >
            <X size={12} />
          </button>
        )}
      </div>

      <div className="uvp-fields">
        {hasGroups && groupsDef ? (
          Object.entries(groupsDef).map(([gKey, ids]) => {
            if (ids.length <= 1) return null;
            const opts = ids
              .map((id) => {
                const raw = rawVariants[id - 1] ?? `Variant ${id}`;
                return {
                  value: String(id),
                  displayKo: translateVariantOption(raw),
                  displayEn: raw,
                };
              })
              .filter((o) => mode !== "new" || o.displayEn !== QOL_TEST_VARIANT);
            return (
              <VariantSlotSelector
                key={gKey}
                label={isKo ? `변형 그룹: ${gKey}` : `Group: ${gKey}`}
                options={opts}
                selectedValue={String(groupSel[gKey] ?? ids[0] ?? 1)}
                isKo={isKo}
                disabled={busy}
                onChange={(val) =>
                  setGroupSel((prev) => ({ ...prev, [gKey]: Number(val) }))
                }
              />
            );
          })
        ) : (
          <>
            {formattedOptions.length > 1 && (
              <VariantSlotSelector
                label={slotTitleFor(0)}
                options={formattedOptions}
                selectedValue={primary}
                isKo={isKo}
                disabled={busy}
                onChange={setPrimary}
              />
            )}
            {Array.from({ length: altSlots }).map((_, idx) => (
              <VariantSlotSelector
                key={idx}
                label={slotTitleFor(idx + 1)}
                options={formattedOptions}
                selectedValue={alts[idx] ?? ""}
                isKo={isKo}
                disabled={busy}
                onChange={(val) =>
                  setAlts((prev) => prev.map((cur, i) => (i === idx ? val : cur)))
                }
              />
            ))}
          </>
        )}
      </div>

      <div className="uvp-foot">
        <span className="uvp-hint">
          {mode === "edit"
            ? t(
                "변경하지 않은 옵션·레벨·타락은 보존하며, 교체한 옵션에는 기존 상대 롤이 반영됩니다.",
                "Preserves untouched mods, item level & corruption; replaced mods keep relative roll.",
              )
            : t(
                "선택한 변형을 즉시 PoB 실측 계산에 반영합니다.",
                "Equips with selected variants and recalculates in PoB.",
              )}
        </span>
        <button
          type="button"
          className="btn btn-gold btn-sm"
          disabled={busy}
          onClick={handleSubmit}
        >
          {busy ? <Loader2 size={12} className="spin" /> : <Check size={12} />}
          <span>{mode === "new" ? t("선택 변형으로 장착", "Equip Selected") : t("변형 적용", "Apply Variants")}</span>
        </button>
      </div>
    </div>
  );
};
