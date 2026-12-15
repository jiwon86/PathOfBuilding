import { useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  ChevronsDownUp,
  ChevronsUpDown,
  Gem,
  GitCompareArrows,
  Layers,
  Network,
  Search,
  Shield,
} from "lucide-react";
import { api } from "../api";
import { PobLoadMask } from "../components/PobLoadMask";
import { translateCostStringKo, useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import type { GameId, TreeAssetManifest, TreeLayoutNode } from "../types";
import type { DbBuildBridge } from "./buildBridge";
import { diffPath, historyPath, readHistory, readPatchDiff, useDbResource, useDbTree } from "./data";
import { ChangeBadge, changeName, DiffFields, formatFieldLabel } from "./DbChanges";
import { DbTabHeader, sectionTitles } from "./DbTabLayout";
import { DbPatchHoverTooltip, usePatchHover } from "./DbHoverTooltip";
import { ResourceError } from "./DbNotice";
import { reportDbView } from "./metrics";
import {
  extractGameVersion,
  formatCleanSnapshotLabel,
  formatCleanTransitionText,
  selectDistinctGameSnapshots,
} from "./patchVersionLabels";
import { splitInlineNumericDiff } from "./patchTooltipDiff";
import { dbPath } from "./route";
import { facetLabel } from "./rows";
import type {
  ChangeDirection,
  DbCategory,
  DbDiffChange,
  DbDiffEntry,
  DbIndex,
  DbSnapshotChangeSummary,
  DbSnapshotMeta,
} from "./types";

const order: ChangeDirection[] = ["buff", "nerf", "adjusted", "added", "removed"];
const categories: DbCategory[] = ["gems", "items", "passives", "socketables"];
const PAGE_SIZE = 36;

function stamp(value: number, ko: boolean) {
  const d = new Date(value < 1e12 ? value * 1000 : value);
  return new Intl.DateTimeFormat(ko ? "ko-KR" : "en", { year: "numeric", month: "short", day: "numeric" }).format(d);
}

function SnapshotCard({
  s,
  game,
  deduped,
  summary,
  active,
  onSelectCompare,
}: {
  s: DbSnapshotMeta;
  game: GameId;
  deduped: boolean;
  summary?: DbSnapshotChangeSummary | null;
  active?: boolean;
  onSelectCompare?: (fromId: string, toId: string) => void;
}) {
  const { t, isKo } = useI18n();
  const title = formatCleanSnapshotLabel(s, game, isKo, deduped);
  const clickable = Boolean(summary && onSelectCompare);
  const counts = summary ? summary.byCategory : s.counts;
  const dirOrder: ChangeDirection[] = ["buff", "nerf", "adjusted", "added", "removed"];
  const activeDirs = summary
    ? dirOrder.filter((dir) => (summary.byDirection[dir] ?? 0) > 0)
    : [];

  return (
    <article
      className={`db-snapshot${clickable ? " is-clickable" : ""}${active ? " is-active" : ""}`}
      onClick={clickable ? () => onSelectCompare!(summary!.fromSnapshotId, s.snapshotId) : undefined}
      onKeyDown={
        clickable
          ? (ev) => {
              if (ev.key === "Enter" || ev.key === " ") {
                ev.preventDefault();
                onSelectCompare!(summary!.fromSnapshotId, s.snapshotId);
              }
            }
          : undefined
      }
      role={clickable ? "button" : undefined}
      tabIndex={clickable ? 0 : undefined}
      aria-pressed={clickable ? active : undefined}
    >
      <div className="db-snapshot-head">
        <div>
          <span>{stamp(s.capturedAt, isKo)}</span>
          <strong>{title}</strong>
        </div>
        {summary ? (
          <span className="db-snapshot-delta-pill">
            {isKo
              ? `${summary.total.toLocaleString()}건 변경`
              : `${summary.total.toLocaleString()} changed`}
          </span>
        ) : (
          <span className="db-snapshot-base-pill">{t("기준 버전", "Baseline")}</span>
        )}
      </div>
      <p className="db-snapshot-sub">
        {summary
          ? t(
              `이전 ${summary.fromGameVersion} 대비 변경 건수`,
              `Changed entries vs ${summary.fromGameVersion}`,
            )
          : t("최초 기준 스냅샷 (전체 등록 수량)", "Initial baseline (total indexed entries)")}
      </p>
      {activeDirs.length > 0 && (
        <div className="db-snapshot-dirs" aria-label={t("변경 유형 요약", "Change breakdown")}>
          {activeDirs.map((dir) => (
            <span key={dir} className={`db-snapshot-dir dir-${dir}`}>
              {changeName(dir, isKo)} <b>{summary!.byDirection[dir].toLocaleString()}</b>
            </span>
          ))}
        </div>
      )}
      <dl>
        {(["items", "gems", "passives", "socketables"] as const).map((c, i) => (
          <div key={c}>
            <dt>{(isKo ? ["장비", "젬", "패시브", "룬·주얼"] : ["Items", "Gems", "Passives", "Socketables"])[i]}</dt>
            <dd>{(counts[c] ?? 0).toLocaleString()}</dd>
          </div>
        ))}
      </dl>
    </article>
  );
}

// 패치 이력 카드의 44x44 아트워크 썸네일 (장비/젬/룬 이미지 · 패시브 스프라이트 · 폴백 아이콘 표시)
function PatchEntryIcon({
  entry,
  iconUrl,
  gemColor,
  itemKind,
  node,
  assets,
}: {
  entry: DbDiffEntry;
  iconUrl?: string | null;
  gemColor?: string | null;
  itemKind?: string | null;
  node?: TreeLayoutNode;
  assets?: TreeAssetManifest;
}) {
  const [broken, setBroken] = useState(false);
  const tone =
    entry.category === "gems"
      ? `tone-gem-${gemColor ?? entry.color ?? "white"}`
      : entry.category === "items"
        ? `tone-item-${itemKind ?? entry.kind ?? "base"}`
        : entry.category === "passives"
          ? "tone-passive"
          : "tone-socketable";

  const passiveKey = node?.iconKey ?? node?.icon;
  const passiveIcon = passiveKey ? assets?.icons[passiveKey] : undefined;
  const passiveRect = passiveIcon?.active ?? passiveIcon?.inactive ?? passiveIcon?.connected;
  const passiveSheet = assets && passiveRect ? api.treeAssetSheetUrl(assets, passiveRect.sheet) : null;

  return (
    <span className={`db-patch-thumb ${tone}`} aria-hidden="true">
      {iconUrl && !broken ? (
        <img src={iconUrl} loading="lazy" alt="" onError={() => setBroken(true)} />
      ) : passiveRect && passiveSheet ? (
        <svg
          width="34"
          height="34"
          viewBox={[passiveRect.x, passiveRect.y, passiveRect.w, passiveRect.h].join(" ")}
        >
          <image href={passiveSheet} />
        </svg>
      ) : entry.category === "gems" ? (
        <Gem size={20} />
      ) : entry.category === "items" ? (
        <Shield size={20} />
      ) : entry.category === "passives" ? (
        <Network size={20} />
      ) : (
        <Layers size={20} />
      )}
    </span>
  );
}

const hasKo = (s: string) => /[가-힣]/.test(s);
const isEn = (s: string) => /[A-Za-z]{2}/.test(s) && !hasKo(s);

function splitPreviewSentences(text: string): string[] {
  return text.trim().split(/\r?\n|(?<=[.!?])[^\S\r\n]+/).map((p) => p.trim()).filter(Boolean);
}

// 카드가 접혀 있을 때도 핵심 변경 1~2건을 한눈에 스캔할 수 있는 간결한 인라인 요약 (한글화 및 EN→KO 불일치 방지 포함)
function PatchPreviewLines({
  changes,
  game,
  isKo,
}: {
  changes: DbDiffChange[];
  game: GameId;
  isKo: boolean;
}) {
  const { translateStatLine } = useGameI18n();
  const preview = changes.slice(0, 2);
  if (!preview.length) return null;

  const localizeVal = (
    raw: string | number | null | undefined,
    field: string,
    preKo?: string,
  ): { text: string; translated: boolean } => {
    if (isKo && preKo && preKo.trim()) return { text: preKo.trim(), translated: true };
    if (raw == null) return { text: "", translated: true };
    if (typeof raw === "number") return { text: String(raw), translated: true };
    const trimmed = raw.trim();
    if (!trimmed) return { text: "", translated: true };
    if (!isKo) return { text: trimmed, translated: true };
    if (/\.(?:cost|reservation)$/.test(field)) {
      return { text: translateCostStringKo(trimmed), translated: true };
    }
    const tr = translateStatLine(game, trimmed);
    if (tr.origin === "official" || (tr.origin === "mt" && hasKo(tr.text))) {
      return { text: tr.text, translated: true };
    }
    return { text: trimmed, translated: !isEn(trimmed) };
  };

  return (
    <div className="db-patch-preview-lines">
      {preview.map((ch, idx) => {
        const label = (isKo && ch.ko?.field) || formatFieldLabel(ch.field, isKo);
        let beforeRes = localizeVal(ch.before, ch.field, ch.ko?.before);
        let afterRes = localizeVal(ch.after, ch.field, ch.ko?.after);
        let addedOnly = ch.kind === "added";
        let removedOnly = ch.kind === "removed";

        // 문장 단위 순수 추가/삭제는 추가·삭제된 문장만 노출해 EN→KO 혼용을 막는다.
        if (
          ch.kind === "modified" &&
          typeof ch.before === "string" &&
          typeof ch.after === "string" &&
          !(isKo && (ch.ko?.before || ch.ko?.after))
        ) {
          const oldP = splitPreviewSentences(ch.before);
          const newP = splitPreviewSentences(ch.after);
          if (oldP.length !== newP.length && Math.min(oldP.length, newP.length) > 0) {
            const added = oldP.length < newP.length;
            const shorter = added ? oldP : newP;
            const longer = added ? newP : oldP;
            let start = 0;
            while (start < shorter.length && shorter[start] === longer[start]) start += 1;
            const end = start + longer.length - shorter.length;
            if (!longer.slice(end).some((part, k) => part !== shorter[start + k])) {
              const deltaEn = longer.slice(start, end).join(" ");
              let deltaRes = localizeVal(deltaEn, ch.field);
              if (isKo && !deltaRes.translated) {
                const wholeTr = translateStatLine(game, added ? ch.after : ch.before);
                const wholeKoParts = splitPreviewSentences(wholeTr.text);
                if (wholeTr.origin === "official" && wholeKoParts.length === longer.length) {
                  deltaRes = { text: wholeKoParts.slice(start, end).join(" "), translated: true };
                }
              }
              if (added) {
                beforeRes = { text: "", translated: true };
                afterRes = deltaRes;
                addedOnly = true;
              } else {
                beforeRes = deltaRes;
                afterRes = { text: "", translated: true };
                removedOnly = true;
              }
            }
          }
        }

        // 언어 불일치(영문 → 한글) 방지: 한쪽만 번역되면 동일 언어(영문 원문)로 통일
        if (
          isKo &&
          !addedOnly &&
          !removedOnly &&
          ch.kind === "modified" &&
          typeof ch.before === "string" &&
          typeof ch.after === "string" &&
          ((isEn(beforeRes.text) && hasKo(afterRes.text)) || (hasKo(beforeRes.text) && isEn(afterRes.text)))
        ) {
          beforeRes = { text: ch.before.trim(), translated: false };
          afterRes = { text: ch.after.trim(), translated: false };
        }

        const beforeVal = beforeRes.text;
        const afterVal = afterRes.text;
        const trim = (s: string) => (s.length > 52 ? s.slice(0, 51) + "…" : s);
        const isShortScalar = beforeVal.length <= 28 && afterVal.length <= 28;
        const inlineNum =
          !addedOnly && !removedOnly && ch.kind === "modified" && beforeVal && afterVal
            ? splitInlineNumericDiff(beforeVal, afterVal)
            : null;
        const firstNumChange = inlineNum?.find((seg): seg is { type: "num"; before: string; after: string } => seg.type === "num");
        return (
          <span key={idx} className={`db-patch-preview-chip dir-${ch.direction}`}>
            <span className="db-patch-preview-label">{label}</span>
            {removedOnly && beforeVal ? (
              <del>{trim(beforeVal)}</del>
            ) : addedOnly && afterVal ? (
              <b>+{trim(afterVal)}</b>
            ) : isShortScalar && beforeVal && afterVal ? (
              <>
                <del>{beforeVal}</del>
                <span aria-hidden="true">→</span>
                <b>{afterVal}</b>
              </>
            ) : firstNumChange ? (
              <>
                <del>{firstNumChange.before}</del>
                <span aria-hidden="true">→</span>
                <b>{firstNumChange.after}</b>
              </>
            ) : afterVal ? (
              <b>{trim(afterVal)}</b>
            ) : null}
          </span>
        );
      })}
      {changes.length > 2 && (
        <span className="db-patch-preview-more">+{changes.length - 2}</span>
      )}
    </div>
  );
}

interface Props {
  game: GameId;
  index?: DbIndex;
  params: URLSearchParams;
  compact: boolean;
  bridge: DbBuildBridge;
  navigate: (url: string, replace?: boolean) => void;
}

export function DbHistoryView({ game, index, params, compact, bridge, navigate }: Props) {
  const { t, isKo } = useI18n();
  const { packs, translateNode } = useGameI18n();
  const archive = useDbResource(historyPath(game), (signal) => readHistory(game, signal));
  const rawSnapshots = useMemo(
    () => [...(archive.data?.snapshots ?? [])].sort((a, b) => b.capturedAt - a.capturedAt),
    [archive.data],
  );
  // 동일 게임 버전의 내부 PoB 스냅샷 중복을 합쳐 최신 대표 버전만 노출한다.
  const distinctSnaps = useMemo(
    () => selectDistinctGameSnapshots(archive.data?.snapshots ?? []),
    [archive.data],
  );
  const chronologicalSnaps = distinctSnaps.list;
  const snapshots = useMemo(
    () => [...chronologicalSnaps].reverse(),
    [chronologicalSnaps],
  );
  const summaries = archive.data?.snapshotChangeSummaries ?? null;
  const precomputed = archive.data?.latestDiff;
  const defaultComparison = archive.data?.defaultComparison;
  const defaultFrom =
    defaultComparison?.fromSnapshotId ??
    (chronologicalSnaps.length >= 2 ? chronologicalSnaps[chronologicalSnaps.length - 2]?.snapshotId : undefined) ??
    precomputed?.fromSnapshotId ??
    rawSnapshots[1]?.snapshotId;
  const defaultTo =
    defaultComparison?.toSnapshotId ??
    (chronologicalSnaps.length >= 2 ? chronologicalSnaps[chronologicalSnaps.length - 1]?.snapshotId : undefined) ??
    precomputed?.toSnapshotId ??
    rawSnapshots[0]?.snapshotId;
  const from = params.get("from") ?? defaultFrom;
  const to = params.get("to") ?? defaultTo;
  const a = rawSnapshots.find((s) => s.snapshotId === from);
  const b = rawSnapshots.find((s) => s.snapshotId === to);
  const comparable = !!(a && b && a.snapshotId !== b.snapshotId && a.capturedAt <= b.capturedAt);
  const ready = comparable && from === precomputed?.fromSnapshotId && to === precomputed?.toSnapshotId ? precomputed : null;
  const requestPath = comparable && !ready ? diffPath(game, from!, to!) : null;
  const diffReq = useDbResource(requestPath, (signal) => readPatchDiff(game, from!, to!, signal));
  const diff = ready ?? diffReq.data;
  const latestSummary = snapshots[0] ? summaries?.[snapshots[0].snapshotId] ?? null : null;

  // 사용자가 직접 과거 버전 쌍을 선택해 비교 결과를 불러온 경우 1회 기록한다.
  useEffect(() => {
    if (!comparable || ready || !diffReq.data || diffReq.error != null || !from || !to) return;
    reportDbView({ game, section: "history", event: "detail", id: `${from}..${to}` });
  }, [game, comparable, ready, diffReq.data, diffReq.error, from, to]);

  // 패시브 항목 아이콘·호버 툴팁을 위해 정적 트리 레이아웃과 스프라이트 아틀라스를 워커 0으로 로드한다.
  const treeReq = useDbTree(game, index?.treeVersion ?? undefined, true);
  const atlasReq = useDbResource<TreeAssetManifest>(
    treeReq.data ? `atlas:${game}:${treeReq.data.treeVersion}` : null,
    () => api.treeAssetsManifest(game, treeReq.data!.treeVersion),
  );
  const nodeById = useMemo(() => {
    const map = new Map<string, TreeLayoutNode>();
    for (const node of treeReq.data?.nodes ?? []) {
      map.set(String(node.id), node);
      if (treeReq.data?.treeVersion) {
        map.set(`${treeReq.data.treeVersion}:${node.id}`, node);
      }
    }
    return map;
  }, [treeReq.data]);

  // 현재 인덱스에서 아이콘·속성색·유형 정보를 O(1)로 조회할 수 있게 맵 구성
  const indexLookup = useMemo(() => {
    const items = new Map(index?.items.map((r) => [r.id, r]) ?? []);
    const gems = new Map(index?.gems.map((r) => [r.id, r]) ?? []);
    const socketables = new Map(index?.socketables.map((r) => [r.id, r]) ?? []);
    return { items, gems, socketables };
  }, [index]);

  const direction = params.get("direction") ?? "";
  const catFilter = params.get("cat") ?? "";
  const [query, setQuery] = useState("");
  const [expandAllDiff, setExpandAllDiff] = useState(false);
  const [snapshotsOpen, setSnapshotsOpen] = useState(false);
  const needle = query.trim().toLowerCase();

  const catCounts = useMemo(() => {
    const map = new Map<string, number>();
    for (const e of diff?.entries ?? []) {
      if (direction && e.direction !== direction) continue;
      map.set(e.category, (map.get(e.category) ?? 0) + 1);
    }
    return map;
  }, [diff, direction]);

  const dirCounts = useMemo(() => {
    const map = new Map<string, number>();
    for (const e of diff?.entries ?? []) {
      if (catFilter && e.category !== catFilter) continue;
      map.set(e.direction, (map.get(e.direction) ?? 0) + 1);
    }
    return map;
  }, [diff, catFilter]);

  const entries = useMemo(
    () =>
      diff?.entries.filter((e) => {
        if (direction && e.direction !== direction) return false;
        if (catFilter && e.category !== catFilter) return false;
        if (needle) {
          const ascKo = e.ascendancy
            ? facetLabel("ascendancy", e.ascendancy, game, true, packs[game]?.classes)
            : "";
          if (!`${e.name} ${e.nameKo ?? ""} ${e.ascendancy ?? ""} ${ascKo}`.toLowerCase().includes(needle)) {
            return false;
          }
        }
        return true;
      }) ?? [],
    [diff, direction, catFilter, needle, game, packs],
  );
  const pages = Math.max(1, Math.ceil(entries.length / PAGE_SIZE));
  const page = Math.min(pages, Math.max(1, Number.parseInt(params.get("page") ?? "1", 10) || 1));

  const clientGemDiff = archive.data?.clientGemDiff;
  const [clientDir, setClientDir] = useState<string>("");
  const [clientQuery, setClientQuery] = useState("");
  const [clientPage, setClientPage] = useState(1);
  const [expandAllClient, setExpandAllClient] = useState(false);
  const clientNeedle = clientQuery.trim().toLowerCase();
  const clientEntries = useMemo(
    () =>
      clientGemDiff?.entries.filter((e) => {
        if (clientDir && e.direction !== clientDir) return false;
        if (clientNeedle && !`${e.name} ${e.nameKo ?? ""}`.toLowerCase().includes(clientNeedle)) return false;
        return true;
      }) ?? [],
    [clientGemDiff, clientDir, clientNeedle],
  );
  const clientPages = Math.max(1, Math.ceil(clientEntries.length / PAGE_SIZE));
  const safeClientPage = Math.min(clientPages, Math.max(1, clientPage));

  const legacy = index?.items.filter((r) => r.kind === "unique" && r.hasLegacyHistory) ?? [];

  const hover = usePatchHover(game, compact, [game, from, to, page, safeClientPage].join("/"));

  const update = (key: string, value: string) => {
    const p = new URLSearchParams(params);
    if (value) p.set(key, value);
    else p.delete(key);
    if (key !== "page") p.delete("page");
    navigate(dbPath(game, "history", undefined, p), true);
  };

  // 이전/이후 버전 쌍을 한 번에 갱신해 시간 역전·동일 버전 선택 상태를 방지한다.
  const updatePair = (nextFrom: string, nextTo: string) => {
    const p = new URLSearchParams(params);
    if (nextFrom) p.set("from", nextFrom);
    else p.delete("from");
    if (nextTo) p.set("to", nextTo);
    else p.delete("to");
    p.delete("page");
    navigate(dbPath(game, "history", undefined, p), true);
  };

  const handleVersionChange = (key: "from" | "to", nextVal: string) => {
    const list = chronologicalSnaps;
    if (key === "from") {
      const fromIdx = list.findIndex((s) => s.snapshotId === nextVal);
      const toIdx = list.findIndex((s) => s.snapshotId === to);
      let nextTo = to ?? "";
      if (fromIdx >= 0 && (toIdx <= fromIdx || !nextTo)) {
        const candidate = list[Math.min(list.length - 1, fromIdx + 1)];
        if (candidate && candidate.snapshotId !== nextVal) {
          nextTo = candidate.snapshotId;
        }
      }
      updatePair(nextVal, nextTo);
      return;
    }
    const toIdx = list.findIndex((s) => s.snapshotId === nextVal);
    const fromIdx = list.findIndex((s) => s.snapshotId === from);
    let nextFrom = from ?? "";
    if (toIdx >= 0 && (fromIdx < 0 || fromIdx >= toIdx || !nextFrom)) {
      const candidate = list[Math.max(0, toIdx - 1)];
      if (candidate && candidate.snapshotId !== nextVal) {
        nextFrom = candidate.snapshotId;
      }
    }
    updatePair(nextFrom, nextVal);
  };

  const link = (e: React.MouseEvent<HTMLAnchorElement>, url: string) => {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(url);
  };

  const isInIndex = (e: DbDiffEntry): boolean => {
    if (e.category === "items") return indexLookup.items.has(e.id);
    if (e.category === "gems") return indexLookup.gems.has(e.id);
    if (e.category === "socketables") return indexLookup.socketables.has(e.id);
    return nodeById.has(e.id) || Boolean(index?.treeVersion && nodeById.has(`${index.treeVersion}:${e.id}`));
  };

  const currentPath = (e: DbDiffEntry) => {
    if (e.category === "passives") {
      if (e.direction === "removed" || !index?.treeVersion || b?.treeVersion !== index.treeVersion) return null;
      return dbPath(game, e.category, e.id.includes(":") ? e.id : index.treeVersion + ":" + e.id);
    }
    return isInIndex(e) ? dbPath(game, e.category, e.id) : null;
  };

  const resolveIcon = (e: DbDiffEntry): string | null | undefined => {
    if (e.iconUrl) return e.iconUrl;
    if (e.category === "items") return indexLookup.items.get(e.id)?.iconUrl;
    if (e.category === "gems") return indexLookup.gems.get(e.id)?.iconUrl;
    if (e.category === "socketables") return indexLookup.socketables.get(e.id)?.iconUrl;
    return undefined;
  };

  const resolveSubMeta = (e: DbDiffEntry): { label?: string; gemColor?: string | null; itemKind?: string | null } => {
    if (e.category === "gems") {
      const row = indexLookup.gems.get(e.id);
      const isSup = row?.support ?? e.support;
      const tier = row?.tier ?? e.tier;
      const parts = [
        isSup === true ? t("보조 젬", "Support") : isSup === false ? t("스킬 젬", "Skill") : undefined,
        tier ? `T${tier}` : undefined,
      ].filter(Boolean);
      return { label: parts.join(" · ") || e.subLabel || undefined, gemColor: row?.color ?? e.color };
    }
    if (e.category === "items") {
      const row = indexLookup.items.get(e.id);
      const kind = row?.kind ?? e.kind;
      const type = row?.itemType ?? e.itemType;
      const typeLabel = type ? facetLabel("type", type, game, isKo) : undefined;
      const label = [kind === "unique" ? t("유니크", "Unique") : kind === "base" ? t("베이스", "Base") : undefined, typeLabel]
        .filter(Boolean)
        .join(" · ");
      return { label: label || e.subLabel || undefined, itemKind: kind };
    }
    if (e.category === "socketables") {
      const row = indexLookup.socketables.get(e.id);
      const k = row?.kind ?? e.kind;
      const label =
        k === "soul_core"
          ? t("영혼 핵", "Soul Core")
          : k === "rune"
            ? t("룬", "Rune")
            : k === "idol"
              ? t("우상", "Idol")
              : k === "jewel"
                ? t("주얼", "Jewel")
                : (e.subLabel ?? undefined);
      return { label };
    }
    if (e.category === "passives") {
      const kindMap: Record<string, [string, string]> = {
        Keystone: ["키스톤", "Keystone"],
        Notable: ["주요 패시브", "Notable"],
        Socket: ["주얼 소켓", "Jewel Socket"],
        Normal: ["소형 패시브", "Small Passive"],
        Mastery: ["숙련", "Mastery"],
      };
      const kindLabel = e.kind ? (kindMap[e.kind]?.[isKo ? 0 : 1] ?? e.kind) : undefined;
      const ascLabel = e.ascendancy
        ? facetLabel("ascendancy", e.ascendancy, game, isKo, packs[game]?.classes)
        : undefined;
      return { label: [ascLabel, kindLabel].filter(Boolean).join(" · ") || e.subLabel || undefined };
    }
    return { label: e.subLabel ?? undefined };
  };

  const resolveNameKo = (e: DbDiffEntry, node?: TreeLayoutNode): string | undefined => {
    if (e.nameKo) return e.nameKo;
    if (e.category === "items") return indexLookup.items.get(e.id)?.nameKo ?? undefined;
    if (e.category === "gems") return indexLookup.gems.get(e.id)?.nameKo ?? undefined;
    if (e.category === "socketables") return indexLookup.socketables.get(e.id)?.nameKo ?? undefined;
    if (e.category === "passives" && node) {
      const tr = translateNode(game, node);
      if (tr.name.origin !== "en") return tr.name.text;
    }
    return undefined;
  };

  const renderPatchCard = (
    e: DbDiffEntry,
    key: string,
    versionLabel: string,
    catBadge: string,
    forceOpen: boolean,
  ) => {
    const path = currentPath(e);
    const passiveNode = e.category === "passives"
      ? (nodeById.get(e.id) ?? (index?.treeVersion ? nodeById.get(`${index.treeVersion}:${e.id}`) : undefined))
      : undefined;
    const nameKo = resolveNameKo(e, passiveNode);
    const name = (isKo && nameKo) || e.name;
    const subEn = isKo && nameKo && nameKo !== e.name ? e.name : null;
    const iconUrl = resolveIcon(e);
    const meta = resolveSubMeta(e);

    return (
      <article
        className={`db-patch-card dir-${e.direction}`}
        key={key}
        onMouseEnter={(ev) =>
          hover.start(key, e, versionLabel, { x: ev.clientX, y: ev.clientY }, { node: passiveNode, fallbackIconUrl: iconUrl })
        }
        onMouseMove={(ev) => hover.move(ev.clientX, ev.clientY)}
        onMouseLeave={() => hover.clearEntry(key)}
      >
        <div className="db-patch-card-top">
          <PatchEntryIcon
            entry={e}
            iconUrl={iconUrl}
            gemColor={meta.gemColor}
            itemKind={meta.itemKind}
            node={passiveNode}
            assets={atlasReq.data}
          />
          <div className="db-patch-card-head">
            <div className="db-patch-card-badges">
              <ChangeBadge direction={e.direction} />
              <span className="db-patch-cat">{meta.label || catBadge}</span>
            </div>
            <div className="db-patch-card-title-row">
              {path ? (
                <a href={path} onClick={(event) => link(event, path)}>
                  <span>{name}</span>
                  <ArrowRight size={14} />
                </a>
              ) : (
                <strong>{name}</strong>
              )}
              {subEn && <small className="db-patch-sub-en">{subEn}</small>}
            </div>
            {!forceOpen && <PatchPreviewLines changes={e.changes} game={game} isKo={isKo} />}
          </div>
        </div>
        {e.changes.length > 0 && (
          <details open={forceOpen || undefined} key={key + (forceOpen ? ":open" : ":closed")}>
            <summary>
              {t("상세 변경 내용", "Detailed changes")} ({e.changes.length})
            </summary>
            <DiffFields changes={e.changes} game={game} />
          </details>
        )}
      </article>
    );
  };

  const latestVer = snapshots[0] ? extractGameVersion(snapshots[0]) : "";

  return (
    <section className="db-history-page" aria-label={t("패치 이력", "Patch history")}>
      <DbTabHeader
        game={game}
        category="history"
        version={latestVer || index?.treeVersion}
        hint={compact ? undefined : t(
          "아이콘 카드에 마우스를 올리면 툴팁 안에서 제거(빗금)·상향·하향 내역을 바로 확인할 수 있습니다.",
          "Hover any card to inspect removed (strikethrough), buffed, and nerfed stats directly inside the PoE tooltip.",
        )}
      />

      <div className="db-history-scroll">
      {archive.error != null ? (
        <ResourceError cause={archive.error} retry={archive.retry} />
      ) : !archive.data ? (
        <PobLoadMask variant="section" label={t("패치 변경 이력을 불러오는 중…", "Loading patch history…")} />
      ) : (
        <>
          <section className="db-history-block db-snapshots-block">
            {!snapshots.length ? (
              <>
                <h2>
                  {t("저장된 스냅샷", "Recorded snapshots")} <small>0</small>
                </h2>
                <p>{t("아직 기록된 스냅샷이 없습니다.", "No snapshots have been recorded yet.")}</p>
              </>
            ) : (
              <>
                <button
                  type="button"
                  className={`db-snapshots-summary-bar${snapshotsOpen ? " is-open" : ""}`}
                  aria-expanded={snapshotsOpen}
                  onClick={() => setSnapshotsOpen((v) => !v)}
                >
                  <div className="db-snapshots-summary-main">
                    <span className="db-snapshots-summary-title">
                      {snapshots.length === 1 ? t("기준 스냅샷", "Baseline snapshot") : t("저장된 스냅샷", "Recorded snapshots")}
                      <small>{snapshots.length}</small>
                    </span>
                    <strong className="db-snapshots-latest">
                      {t("최신", "Latest")}: {formatCleanSnapshotLabel(snapshots[0], game, isKo, distinctSnaps.dedupedByGameVersion)}
                    </strong>
                    <span className="db-snapshots-date">{stamp(snapshots[0].capturedAt, isKo)}</span>
                    <span className="db-snapshots-pills" aria-hidden="true">
                      {snapshots.map((s) => (
                        <span key={s.snapshotId} className="db-snapshots-pill">
                          {extractGameVersion(s) || s.treeVersion.replaceAll("_", ".")}
                        </span>
                      ))}
                    </span>
                  </div>
                  <div className="db-snapshots-summary-right">
                    <span className="db-snapshots-counts">
                      {latestSummary ? (
                        <>
                          {t("변경", "Changed")} {latestSummary.total.toLocaleString()}
                          {isKo ? "건" : ""} · {t("장비", "Items")} {latestSummary.byCategory.items.toLocaleString()} ·{" "}
                          {t("젬", "Gems")} {latestSummary.byCategory.gems.toLocaleString()} · {t("패시브", "Passives")}{" "}
                          {latestSummary.byCategory.passives.toLocaleString()} · {t("룬·주얼", "Socketables")}{" "}
                          {latestSummary.byCategory.socketables.toLocaleString()}
                        </>
                      ) : (
                        <>
                          {t("장비", "Items")} {snapshots[0].counts.items.toLocaleString()} · {t("젬", "Gems")}{" "}
                          {snapshots[0].counts.gems.toLocaleString()} · {t("패시브", "Passives")}{" "}
                          {snapshots[0].counts.passives.toLocaleString()} · {t("룬·주얼", "Socketables")}{" "}
                          {snapshots[0].counts.socketables.toLocaleString()}
                        </>
                      )}
                    </span>
                    <span className="db-snapshots-toggle-label">
                      {snapshotsOpen ? t("접기", "Collapse") : t("자세히", "Expand")}
                      {snapshotsOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
                    </span>
                  </div>
                </button>
                {snapshotsOpen && (
                  <div className="db-timeline">
                    {snapshots.map((s) => {
                      const summary = summaries?.[s.snapshotId] ?? null;
                      const isActive = Boolean(
                        summary && from === summary.fromSnapshotId && to === s.snapshotId,
                      );
                      return (
                        <SnapshotCard
                          key={s.snapshotId}
                          s={s}
                          game={game}
                          deduped={distinctSnaps.dedupedByGameVersion}
                          summary={summary}
                          active={isActive}
                          onSelectCompare={updatePair}
                        />
                      );
                    })}
                  </div>
                )}
                {snapshots.length === 1 && (
                  <p>
                    {t(
                      "첫 버전이 기록되었습니다. 두 번째 스냅샷부터 실제 패치 변경 사항을 비교할 수 있습니다.",
                      "The baseline is recorded. Patch comparisons become available with the second snapshot.",
                    )}
                  </p>
                )}
              </>
            )}
          </section>

          {clientGemDiff && clientGemDiff.entries.length > 0 && (
            <section className="db-history-block">
              <h2>
                {formatCleanTransitionText(clientGemDiff.fromLabel, clientGemDiff.toLabel, isKo)}{" "}
                <small>{clientGemDiff.entries.length}</small>
              </h2>
              <p>
                {t(
                  "로컬 PoE 2 1.0.0 클라이언트 GGPK에서 직접 추출해 이전 0.5 버전과 1:1 대조한 스킬·보조 젬 실측 수치 변경입니다.",
                  "Observed skill & support gem numeric changes measured directly from local PoE 2 1.0.0 client GGPK against 0.5.",
                )}
              </p>
              <div className="db-history-filters">
                <div className="db-chips" aria-label={t("1.0 젬 변경 분류", "1.0 gem change filter")}>
                  <button
                    aria-pressed={!clientDir}
                    onClick={() => { setClientDir(""); setClientPage(1); }}
                  >
                    {t("전체", "All")} <b>{clientGemDiff.entries.length.toLocaleString()}</b>
                  </button>
                  {(["buff", "nerf", "adjusted", "added", "removed"] as const)
                    .filter((o) => (clientGemDiff.counts[o] ?? 0) > 0 || clientDir === o)
                    .map((o) => (
                    <button
                      key={o}
                      className={`db-dir-chip dir-${o}`}
                      aria-pressed={clientDir === o}
                      onClick={() => { setClientDir(clientDir === o ? "" : o); setClientPage(1); }}
                    >
                      {changeName(o, isKo)} <b>{(clientGemDiff.counts[o] ?? 0).toLocaleString()}</b>
                    </button>
                  ))}
                </div>
                <div className="db-history-toolbar">
                  <label className="db-search db-history-search">
                    <Search size={14} />
                    <input
                      type="search"
                      value={clientQuery}
                      onChange={(e) => { setClientQuery(e.target.value); setClientPage(1); }}
                      placeholder={t("1.0 변경 젬 검색 (회오리, 전기불꽃)", "Search 1.0 gems (Spark, Twister)")}
                      aria-label={t("1.0 변경 젬 검색", "Search 1.0 changed gems")}
                    />
                  </label>
                  <button
                    type="button"
                    className="db-expand-toggle"
                    aria-pressed={expandAllClient}
                    onClick={() => setExpandAllClient((v) => !v)}
                  >
                    {expandAllClient ? <ChevronsDownUp size={14} /> : <ChevronsUpDown size={14} />}
                    <span>{expandAllClient ? t("모두 접기", "Collapse all") : t("모두 펼치기", "Expand all")}</span>
                  </button>
                </div>
              </div>
              {!clientEntries.length && <p>{t("이 조건에 해당하는 변경이 없습니다.", "No changes match this filter.")}</p>}
              <div className="db-patch-grid">
                {clientEntries
                  .slice((safeClientPage - 1) * PAGE_SIZE, safeClientPage * PAGE_SIZE)
                  .map((e) =>
                    renderPatchCard(
                      e,
                      "client/" + e.id,
                      formatCleanTransitionText(clientGemDiff.fromLabel, clientGemDiff.toLabel, isKo),
                      t("클라이언트 1.0 실측", "1.0 client GGPK"),
                      expandAllClient,
                    ),
                  )}
              </div>
              {clientPages > 1 && (
                <div className="db-pager">
                  <small>
                    {(safeClientPage - 1) * PAGE_SIZE + 1}–{Math.min(safeClientPage * PAGE_SIZE, clientEntries.length)} /{" "}
                    {clientEntries.length.toLocaleString()}
                  </small>
                  <button
                    disabled={safeClientPage <= 1}
                    aria-label={t("이전 페이지", "Previous page")}
                    onClick={() => setClientPage((p) => Math.max(1, p - 1))}
                  >
                    <ChevronLeft size={16} />
                  </button>
                  <span>
                    {safeClientPage} / {clientPages}
                  </span>
                  <button
                    disabled={safeClientPage >= clientPages}
                    aria-label={t("다음 페이지", "Next page")}
                    onClick={() => setClientPage((p) => Math.min(clientPages, p + 1))}
                  >
                    <ChevronRight size={16} />
                  </button>
                </div>
              )}
            </section>
          )}

          {snapshots.length >= 2 && (
            <section className="db-history-block">
              <h2>
                <GitCompareArrows size={18} />
                {t("버전 비교", "Compare versions")}
              </h2>
              <div className="db-pair">
                {([
                  ["from", t("이전 버전", "From version"), from],
                  ["to", t("이후 버전", "To version"), to],
                ] as const).map(([key, label, val]) => {
                  const selectedRaw = rawSnapshots.find((s) => s.snapshotId === val);
                  const inDistinct = snapshots.some((s) => s.snapshotId === val);
                  const oldestId = chronologicalSnaps[0]?.snapshotId;
                  const newestId = chronologicalSnaps[chronologicalSnaps.length - 1]?.snapshotId;
                  return (
                    <label key={key}>
                      {label}
                      <select
                        value={val ?? ""}
                        onChange={(e) => handleVersionChange(key, e.target.value)}
                      >
                        {!inDistinct && (
                          <option value={val ?? ""}>
                            {selectedRaw
                              ? `${formatCleanSnapshotLabel(selectedRaw, game, isKo, false)} · ${stamp(selectedRaw.capturedAt, isKo)}`
                              : t("버전 선택", "Select version")}
                          </option>
                        )}
                        {snapshots.map((s) => (
                          <option
                            key={s.snapshotId}
                            value={s.snapshotId}
                            disabled={
                              (key === "from" && s.snapshotId === newestId) ||
                              (key === "to" && s.snapshotId === oldestId)
                            }
                          >
                            {formatCleanSnapshotLabel(s, game, isKo, distinctSnaps.dedupedByGameVersion)} ·{" "}
                            {stamp(s.capturedAt, isKo)}
                          </option>
                        ))}
                      </select>
                    </label>
                  );
                })}
              </div>
              {!comparable ? (
                <p role="status">
                  {t("기록된 서로 다른 두 버전을 시간 순서대로 선택하세요.", "Choose two recorded versions in chronological order.")}
                </p>
              ) : diffReq.error != null ? (
                <ResourceError cause={diffReq.error} retry={diffReq.retry} />
              ) : !diff ? (
                <p role="status">{t("변경 사항 비교 중…", "Comparing snapshots…")}</p>
              ) : (
                <>
                  <div className="db-history-filters">
                    <div className="db-chips" aria-label={t("카테고리 분류", "Category filter")}>
                      <button aria-pressed={!catFilter} onClick={() => update("cat", "")}>
                        {t("전체 카테고리", "All categories")}{" "}
                        <b>{Array.from(catCounts.values()).reduce((s, n) => s + n, 0).toLocaleString()}</b>
                      </button>
                      {categories.map((c) => (
                        <button key={c} aria-pressed={catFilter === c} onClick={() => update("cat", catFilter === c ? "" : c)}>
                          {sectionTitles[c][isKo ? 0 : 1]} <b>{(catCounts.get(c) ?? 0).toLocaleString()}</b>
                        </button>
                      ))}
                    </div>
                    <div className="db-chips" aria-label={t("변경 분류", "Change filter")}>
                      <button aria-pressed={!direction} onClick={() => update("direction", "")}>
                        {t("전체", "All")} <b>{Array.from(dirCounts.values()).reduce((s, n) => s + n, 0).toLocaleString()}</b>
                      </button>
                      {order.map((o) => (
                        <button
                          key={o}
                          className={`db-dir-chip dir-${o}`}
                          aria-pressed={direction === o}
                          onClick={() => update("direction", direction === o ? "" : o)}
                        >
                          {changeName(o, isKo)} <b>{(dirCounts.get(o) ?? 0).toLocaleString()}</b>
                        </button>
                      ))}
                    </div>
                    <div className="db-history-toolbar">
                      <label className="db-search db-history-search">
                        <Search size={14} />
                        <input
                          type="search"
                          value={query}
                          onChange={(e) => setQuery(e.target.value)}
                          placeholder={t("변경된 젬·장비·패시브 이름 검색", "Filter changed gems, items, passives")}
                          aria-label={t("변경 항목 검색", "Filter changed entries")}
                        />
                      </label>
                      <button
                        type="button"
                        className="db-expand-toggle"
                        aria-pressed={expandAllDiff}
                        onClick={() => setExpandAllDiff((v) => !v)}
                      >
                        {expandAllDiff ? <ChevronsDownUp size={14} /> : <ChevronsUpDown size={14} />}
                        <span>{expandAllDiff ? t("모두 접기", "Collapse all") : t("모두 펼치기", "Expand all")}</span>
                      </button>
                    </div>
                  </div>
                  {!entries.length && <p>{t("이 조건에 해당하는 변경이 없습니다.", "No changes match this filter.")}</p>}
                  <div className="db-patch-grid">
                    {entries.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE).map((e) =>
                      renderPatchCard(
                        e,
                        e.category + "/" + e.id,
                        formatCleanTransitionText(diff.fromLabel, diff.toLabel, isKo, b?.capturedAt),
                        sectionTitles[e.category][isKo ? 0 : 1],
                        expandAllDiff,
                      ),
                    )}
                  </div>
                  {pages > 1 && (
                    <div className="db-pager">
                      <small>
                        {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, entries.length)} /{" "}
                        {entries.length.toLocaleString()}
                      </small>
                      <button
                        disabled={page <= 1}
                        aria-label={t("이전 페이지", "Previous page")}
                        onClick={() => update("page", String(page - 1))}
                      >
                        <ChevronLeft size={16} />
                      </button>
                      <span>
                        {page} / {pages}
                      </span>
                      <button
                        disabled={page >= pages}
                        aria-label={t("다음 페이지", "Next page")}
                        onClick={() => update("page", String(page + 1))}
                      >
                        <ChevronRight size={16} />
                      </button>
                    </div>
                  )}
                </>
              )}
            </section>
          )}

          {legacy.length > 0 && (
            <section className="db-history-block">
              <h2>
                {t("장비 변경 이력 (레거시)", "Item change history (Legacy)")} <small>{legacy.length}</small>
              </h2>
              <p>
                {t(
                  "PoB에 보존된 유니크 장비의 과거 옵션을 살펴보세요.",
                  "Explore earlier versions of unique items preserved by PoB.",
                )}
              </p>
              <div className="db-legacy-links">
                {legacy.slice(0, 12).map((r) => {
                  const href = dbPath(game, "items", r.id);
                  return (
                    <a key={r.id} href={href} onClick={(e) => link(e, href)}>
                      {r.iconUrl && <img src={r.iconUrl} loading="lazy" alt="" />}
                      {(isKo && r.nameKo) || r.name}
                    </a>
                  );
                })}
              </div>
              <a
                className="db-text-link"
                href={dbPath(game, "items", undefined, new URLSearchParams({ kind: "unique", changed: "1" }))}
                onClick={(e) => link(e, e.currentTarget.pathname + e.currentTarget.search)}
              >
                {t("이력 있는 유니크 전체 보기", "Browse uniques with history")} →
              </a>
            </section>
          )}
        </>
      )}
      </div>

      {hover.preview && (
        <DbPatchHoverTooltip
          preview={hover.preview}
          game={game}
          assets={atlasReq.data}
          state={bridge.state}
          inCurrentIndex={isInIndex(hover.preview.entry)}
        />
      )}
    </section>
  );
}
