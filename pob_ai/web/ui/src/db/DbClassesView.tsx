// DB '클래스' 탭: PoE 1 / PoE 2 기본 직업 · 어센던시(전직 · 블러드라인) 정보 및 인게임 스타일 어센던시 패시브 트리 뷰

import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  ArrowDown,
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Network,
  Search,
  Shield,
  X,
} from "lucide-react";
import { api } from "../api";
import { getClassAccentRgb, getClassFallbackKo } from "../classEmblems";
import { AscendancyPortraitBackdrop, ClassPortraitBadge } from "../components/AscendancyPortraitBackdrop";
import { useGrantedSkillsMap } from "../components/GrantedSkillChip";
import {
  GrantedSkillChipModeProvider,
  GrantedSkillDetailCard,
  type SkillInspectPayload,
} from "../components/GrantedSkillTooltipContext";
import { PobLoadMask } from "../components/PobLoadMask";
import { PoePassiveTooltip } from "../components/PoeTooltip";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import { applyDocumentSeo, isValidJaSeoText } from "../seoMeta";
import type { GameId, TreeAssetManifest, TreeLayoutNode } from "../types";
import {
  buildClassDbCatalog,
  getVisibleAscendancyView,
  resolveSelectedAscendancy,
  type AscendancyEntry,
  type ClassAttribute,
} from "./classTreeData";
import { useDbResource, useDbTree } from "./data";
import { DbAscendancyTreeCanvas } from "./DbAscendancyTreeCanvas";
import { ResourceError } from "./DbNotice";
import { DbTabHeader } from "./DbTabLayout";
import { reportDbView } from "./metrics";
import { dbPath } from "./route";
import type { DbIndex } from "./types";

interface Props {
  game: GameId;
  id?: string;
  params: URLSearchParams;
  compact?: boolean;
  index?: DbIndex;
  navigate: (url: string, replace?: boolean) => void;
}

type NodeListFilter = "major" | "all";

const ATTR_LABELS: Record<ClassAttribute, { ko: string; en: string; ja: string }> = {
  str: { ko: "힘", en: "STR", ja: "筋力" },
  dex: { ko: "민첩", en: "DEX", ja: "器用さ" },
  int: { ko: "지능", en: "INT", ja: "知性" },
};

function getAttrLabel(attr: ClassAttribute, lang: string): string {
  const entry = ATTR_LABELS[attr];
  if (lang === "ko") return entry.ko;
  if (lang === "ja") return entry.ja;
  return entry.en;
}

function NodeSpriteIcon({
  node,
  assets,
}: {
  node: TreeLayoutNode;
  assets?: TreeAssetManifest;
}) {
  const key = node.iconKey || node.activeIcon || node.icon || node.inactiveIcon;
  const entry = key ? assets?.icons[key] ?? (node.icon ? assets?.icons[node.icon] : undefined) : undefined;
  const rect = entry?.active ?? entry?.inactive ?? entry?.connected;
  const sheet = assets && rect ? api.treeAssetSheetUrl(assets, rect.sheet) : null;
  if (rect && sheet) {
    return (
      <span className="db-class-node-icon">
        <svg aria-hidden="true" width="32" height="32" viewBox={`${rect.x} ${rect.y} ${rect.w} ${rect.h}`}>
          <image href={sheet} />
        </svg>
      </span>
    );
  }
  return (
    <span className="db-class-node-icon is-fallback" aria-hidden="true">
      <Network size={16} />
    </span>
  );
}

export const DbClassesView: React.FC<Props> = ({ game, id, params, compact = false, index, navigate }) => {
  const { isKo, lang } = useI18n();
  const { translateClass, translateNode, translateNodeById, translateStatLine } = useGameI18n();
  const isJaPoe2 = lang === "ja" && game === "poe2";
  const useLocalized = isKo || isJaPoe2;

  const classRailRef = useRef<HTMLDivElement>(null);
  const ascStripRef = useRef<HTMLDivElement>(null);
  const dirSectionRef = useRef<HTMLElement>(null);

  const tree = useDbTree(game, index?.treeVersion ?? undefined, true);
  const atlas = useDbResource<TreeAssetManifest>(
    tree.data ? [game, tree.data.treeVersion].join("/") : null,
    () => api.treeAssetsManifest(game, tree.data!.treeVersion),
  );

  // 어센던시 노드 호버·클릭 및 부여 스킬 개수 집계에 사용할 스킬 룩업을 미리 구독한다.
  const grantedSkills = useGrantedSkillsMap(game);

  const catalog = useMemo(
    () => (tree.data ? buildClassDbCatalog(tree.data, grantedSkills) : null),
    [tree.data, grantedSkills],
  );

  const resolved = useMemo(
    () => (catalog ? resolveSelectedAscendancy(catalog, id) : { ascendancy: null, notFound: false, resolvedFromClass: false }),
    [catalog, id],
  );
  const activeAsc = resolved.ascendancy;

  const [query, setQuery] = useState("");
  const [nodeFilter, setNodeFilter] = useState<NodeListFilter>("major");
  const [variantSelections, setVariantSelections] = useState<Record<number, number | null>>({});
  const [hoveredNodeId, setHoveredNodeId] = useState<number | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<number | null>(null);
  const [inlineSkill, setInlineSkill] = useState<SkillInspectPayload | null>(null);
  const [focusSignal, setFocusSignal] = useState<{ nodeId: number; seq: number } | null>(null);

  // 어센던시 전환 시 선택 노드·분기 선택·리스트 호버 상태를 초기화한다.
  useEffect(() => {
    setVariantSelections({});
    setSelectedNodeId(null);
    setInlineSkill(null);
    setHoveredNodeId(null);
    setFocusSignal(null);
  }, [game, activeAsc?.slug]);

  useEffect(() => {
    setInlineSkill(null);
  }, [selectedNodeId]);

  // 모바일 가로 스크롤 레일에서 선택된 직업·전직(예: 듀얼리스트, 혈통 13)이 화면 밖으로 숨지 않도록 자동 중앙 정렬한다.
  useEffect(() => {
    if (!activeAsc) return;
    const raf = window.requestAnimationFrame(() => {
      const activeClassBtn = classRailRef.current?.querySelector<HTMLElement>(".db-class-pill.is-active");
      activeClassBtn?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
      const activeAscBtn = ascStripRef.current?.querySelector<HTMLElement>(".db-asc-card.is-active");
      activeAscBtn?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [game, activeAsc?.slug]);

  // 모바일 하단 시트가 열려 있을 때 ESC 키로 닫는다.
  useEffect(() => {
    if (!compact || selectedNodeId === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSelectedNodeId(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [compact, selectedNodeId]);

  const langParam = params.get("lang") ?? undefined;
  const navParams = useMemo(
    () => (langParam && lang !== "en" ? new URLSearchParams({ lang }) : undefined),
    [langParam, lang],
  );

  const getLocalizedClassName = useMemo(
    () => (name: string) => {
      if (isKo) {
        const tr = translateClass(game, name);
        if (tr.text && tr.text !== name) return tr.text;
        return getClassFallbackKo(name);
      }
      if (isJaPoe2) {
        const tr = translateClass(game, name);
        return tr.text || name;
      }
      return name;
    },
    [game, isKo, isJaPoe2, translateClass],
  );

  const getLocalizedAscName = useMemo(
    () => (asc: AscendancyEntry) => {
      if (!useLocalized) return asc.name;
      const byName = translateClass(game, asc.name);
      if (byName.text && byName.text !== asc.name) return byName.text;
      if (asc.internalName !== asc.name) {
        const byInternal = translateClass(game, asc.internalName);
        if (byInternal.text && byInternal.text !== asc.internalName) return byInternal.text;
      }
      return asc.name;
    },
    [game, useLocalized, translateClass],
  );

  // 상세 조회 비컨 보고 (딥링크로 특정 어센던시를 열었을 때 1회)
  useEffect(() => {
    if (!id || !activeAsc || resolved.notFound) return;
    reportDbView({ game, section: "classes", event: "detail", id: activeAsc.slug });
  }, [game, id, activeAsc, resolved.notFound]);

  // 문서 SEO 메타데이터 동기화 (목록 / 전직 상세)
  useEffect(() => {
    if (!catalog || resolved.notFound) return;
    const gKo = game === "poe2" ? "패스 오브 엑자일 2" : "패스 오브 엑자일 1";
    const gEn = game === "poe2" ? "Path of Exile 2" : "Path of Exile 1";
    const gJa = "Path of Exile 2";

    if (id && activeAsc) {
      const ascDisp = getLocalizedAscName(activeAsc);
      const clsDisp = activeAsc.className ? getLocalizedClassName(activeAsc.className) : null;
      const jaValid = isJaPoe2 && isValidJaSeoText(ascDisp);
      const title = isKo
        ? `${ascDisp}${clsDisp ? ` (${clsDisp})` : ""} 전직 패시브 트리 — ${gKo} 클래스 DB | POB AGENT`
        : jaValid
          ? `${ascDisp} アセンダンシーパッシブツリー — ${gJa} クラスDB | POB AGENT`
          : `${activeAsc.name}${activeAsc.className ? ` (${activeAsc.className})` : ""} Ascendancy Passive Tree — ${gEn} Classes | POB AGENT`;
      const description = isKo
        ? `${gKo} ${ascDisp} 어센던시 패시브 트리, 주요 노드 ${activeAsc.notables.length}개·소형 노드 ${activeAsc.smallNodes.length}개 효과를 인게임 형태로 확인하세요.`
        : jaValid
          ? `${gJa} ${ascDisp}のアセンダンシーパッシブツリーと主要ノード(${activeAsc.notables.length}個)の効果を確認できます。`
          : `Inspect the ${gEn} ${activeAsc.name} ascendancy passive skill tree with ${activeAsc.notables.length} notables and full hover tooltips.`;
      applyDocumentSeo({
        title,
        description,
        canonicalPath: `/db/${game}/classes/${activeAsc.slug}`,
        lang,
        availableSeoLocales: game === "poe2" ? ["en", "ko", "ja"] : ["en", "ko"],
      });
    } else {
      applyDocumentSeo({
        title: isKo
          ? `${gKo} 클래스·전직 DB | POB AGENT`
          : isJaPoe2
            ? `${gJa} クラス・アセンダンシー DB | POB AGENT`
            : `${gEn} Classes & Ascendancies Database | POB AGENT`,
        description: isKo
          ? `${gKo} 전체 직업과 어센던시(전직) 정보, 인게임 형태 전직 패시브 트리와 노드 툴팁을 확인하세요.`
          : isJaPoe2
            ? `${gJa}の全クラス・アセンダンシー情報とパッシブツリーを日本語で確認できます。`
            : `Explore all ${gEn} classes, ascendancies, and interactive in-game ascendancy passive skill trees.`,
        canonicalPath: `/db/${game}/classes`,
        lang,
        availableSeoLocales: game === "poe2" ? ["en", "ko", "ja"] : ["en", "ko"],
      });
    }
  }, [
    catalog,
    resolved.notFound,
    game,
    id,
    activeAsc,
    isKo,
    isJaPoe2,
    lang,
    getLocalizedAscName,
    getLocalizedClassName,
  ]);

  // 전체 어센던시·노드 통합 검색 (한글·영문·일본어 이름 및 스탯 동시 매칭)
  const trimmedQuery = query.trim().toLowerCase();

  const searchMatches = useMemo(() => {
    if (!catalog || !trimmedQuery) {
      return { ascHits: [] as Array<{ asc: AscendancyEntry; matchedNodes: Set<number> }>, activeMatchedIds: new Set<number>() };
    }
    const tokens = trimmedQuery.split(/\s+/).filter(Boolean);
    const matchesAll = (haystack: string) => tokens.every((tok) => haystack.includes(tok));

    const ascHits: Array<{ asc: AscendancyEntry; matchedNodes: Set<number> }> = [];
    let activeMatchedIds = new Set<number>();

    for (const asc of catalog.allAscendancies) {
      const ascNameLoc = getLocalizedAscName(asc).toLowerCase();
      const clsNameLoc = asc.className ? getLocalizedClassName(asc.className).toLowerCase() : "";
      const headerHay = `${asc.name} ${asc.internalName} ${ascNameLoc} ${asc.className ?? ""} ${clsNameLoc}`.toLowerCase();
      const headerMatch = matchesAll(headerHay);

      const nodeHits = new Set<number>();
      for (const node of asc.nodes) {
        if (node.isAscendancyStart || node.type === "AscendClassStart") continue;
        const tr = useLocalized ? translateNode(game, node) : null;
        const variantStats = node.variantOptions?.flatMap((v) => [
          v.name,
          ...v.stats,
          ...(useLocalized ? v.stats.map((s) => translateStatLine(game, s).text) : []),
        ]) ?? [];
        const hay = [
          node.name,
          tr?.name.text ?? "",
          ...(node.stats ?? []),
          ...(tr?.stats.map((s) => s.text) ?? []),
          ...variantStats,
        ]
          .join(" ")
          .toLowerCase();
        if (matchesAll(hay)) nodeHits.add(node.id);
      }

      if (headerMatch || nodeHits.size > 0) {
        ascHits.push({ asc, matchedNodes: nodeHits });
      }
      if (activeAsc && asc.slug === activeAsc.slug) {
        activeMatchedIds = nodeHits;
      }
    }

    ascHits.sort((a, b) => b.matchedNodes.size - a.matchedNodes.size);
    return { ascHits, activeMatchedIds };
  }, [
    catalog,
    trimmedQuery,
    activeAsc,
    game,
    useLocalized,
    getLocalizedAscName,
    getLocalizedClassName,
    translateNode,
    translateStatLine,
  ]);

  const activeBaseClass = useMemo(() => {
    if (!catalog || !activeAsc || activeAsc.isSecondary) return null;
    return catalog.classes.find((c) => c.name === activeAsc.className) ?? null;
  }, [catalog, activeAsc]);

  const isBloodlineGroup = Boolean(activeAsc?.isSecondary);

  const visibleAscendancies = useMemo(() => {
    if (!catalog) return [];
    if (isBloodlineGroup) return catalog.secondaryAscendancies;
    return activeBaseClass?.ascendancies ?? [];
  }, [catalog, isBloodlineGroup, activeBaseClass]);

  const visibleView = useMemo(
    () => (activeAsc ? getVisibleAscendancyView(activeAsc, variantSelections) : null),
    [activeAsc, variantSelections],
  );

  const selectedNode = useMemo(() => {
    if (!activeAsc || !visibleView || selectedNodeId === null) return null;
    return visibleView.nodes.find((n) => n.id === selectedNodeId) ?? null;
  }, [activeAsc, visibleView, selectedNodeId]);

  const selectedTooltipNode = useMemo(
    () => (selectedNode && activeAsc ? { ...selectedNode, ascendancy: activeAsc.name } : null),
    [selectedNode, activeAsc],
  );

  const detachedIdSet = useMemo(
    () => new Set(activeAsc?.detachedNodes.map((n) => n.id) ?? []),
    [activeAsc?.detachedNodes],
  );

  // 우측 디렉터리에 노출할 노드 목록 (현재 분기 가시 노드만 표시해 중복 겹침 방지)
  const directoryNodes = useMemo(() => {
    if (!visibleView) return [];
    const base =
      nodeFilter === "major"
        ? visibleView.notables
        : [...visibleView.notables, ...visibleView.smallNodes];
    if (!trimmedQuery || searchMatches.activeMatchedIds.size === 0) return base;
    return base.filter((n) => searchMatches.activeMatchedIds.has(n.id));
  }, [visibleView, nodeFilter, trimmedQuery, searchMatches.activeMatchedIds]);

  // 모바일 하단 시트에서 시트를 닫지 않고 이전/다음 노드로 연속 탐색할 목록
  const sheetNavNodes = useMemo(() => {
    if (!visibleView) return [];
    if (selectedNodeId !== null && directoryNodes.some((n) => n.id === selectedNodeId)) {
      return directoryNodes;
    }
    return [...visibleView.notables, ...visibleView.smallNodes];
  }, [visibleView, directoryNodes, selectedNodeId]);

  const sheetNavIndex = selectedNode
    ? sheetNavNodes.findIndex((n) => n.id === selectedNode.id)
    : -1;

  const openAscendancy = (slug: string) => {
    navigate(dbPath(game, "classes", slug, navParams));
  };

  const selectClass = (classSlug: string) => {
    if (!catalog) return;
    const cls = catalog.classBySlug.get(classSlug);
    const first = cls?.ascendancies[0];
    if (first) openAscendancy(first.slug);
  };

  const selectBloodlines = () => {
    const first = catalog?.secondaryAscendancies[0];
    if (first) openAscendancy(first.slug);
  };

  const headerHint = useMemo(() => {
    if (!catalog) {
      return isKo
        ? "직업별 전직(어센던시) 정보와 인게임 패시브 트리를 확인하세요."
        : lang === "ja"
          ? "クラス・アセンダンシー情報とパッシブツリーを確認できます。"
          : "Explore base classes, ascendancies, and in-game passive skill trees.";
    }
    const clsCount = catalog.classes.length;
    const primaryCount = catalog.classes.reduce((sum, c) => sum + c.ascendancies.length, 0);
    const secCount = catalog.secondaryAscendancies.length;
    if (isKo) {
      const actionHint = compact
        ? "노드를 탭해 상세 효과를 확인하세요."
        : "트리 노드에 마우스를 올리면 상세 효과가 표시됩니다.";
      return secCount > 0
        ? `기본 직업 ${clsCount}종 · 전직 ${primaryCount}종 · 혈통 ${secCount}종 — ${actionHint}`
        : `기본 직업 ${clsCount}종 · 전직 ${primaryCount}종 — ${actionHint}`;
    }
    if (lang === "ja") {
      const actionHint = compact
        ? "ノードをタップすると効果を表示します。"
        : "ノードにカーソルを合わせると効果を表示します。";
      return secCount > 0
        ? `基本クラス ${clsCount}種 · アセンダンシー ${primaryCount}種 · ブラッドライン ${secCount}種`
        : `基本クラス ${clsCount}種 · アセンダンシー ${primaryCount}種 — ${actionHint}`;
    }
    const actionHint = compact ? "tap any node to inspect stats." : "hover any node to inspect stats.";
    return secCount > 0
      ? `${clsCount} base classes · ${primaryCount} ascendancies · ${secCount} bloodlines — ${actionHint}`
      : `${clsCount} base classes · ${primaryCount} ascendancies — ${actionHint}`;
  }, [catalog, compact, isKo, lang]);

  if (tree.error != null) {
    return (
      <section className="db-classes-page">
        <DbTabHeader game={game} category="classes" version={index?.treeVersion} hint={headerHint} />
        <ResourceError cause={tree.error} retry={tree.retry} />
      </section>
    );
  }

  if (tree.loading || !catalog) {
    return (
      <section className="db-classes-page">
        <DbTabHeader game={game} category="classes" version={index?.treeVersion} hint={headerHint} />
        <div className="db-classes-loading">
          <PobLoadMask
            variant="section"
            label={
              isKo
                ? "클래스·어센던시 트리를 불러오는 중…"
                : lang === "ja"
                  ? "クラス・アセンダンシーツリーを読み込み中…"
                  : "Loading classes & ascendancy trees…"
            }
          />
        </div>
      </section>
    );
  }

  if (resolved.notFound || !activeAsc) {
    return (
      <section className="db-classes-page">
        <DbTabHeader game={game} category="classes" version={catalog.treeVersion} hint={headerHint} />
        <div className="db-notice" role="alert">
          {isKo
            ? "요청한 클래스 또는 전직을 이 트리 버전에서 찾을 수 없습니다."
            : lang === "ja"
              ? "指定されたクラスまたはアセンダンシーが見つかりません。"
              : "The requested class or ascendancy was not found in this tree version."}{" "}
          <button type="button" onClick={() => navigate(dbPath(game, "classes", undefined, navParams), true)}>
            {isKo ? "전체 클래스 보기" : lang === "ja" ? "クラス一覧へ" : "Browse all classes"}
          </button>
        </div>
      </section>
    );
  }

  const activeAccentRgb = activeAsc.className
    ? getClassAccentRgb(activeAsc.className)
    : "194, 114, 148";
  const activeAscDisplayName = getLocalizedAscName(activeAsc);
  const activeClassDisplayName = activeAsc.className
    ? getLocalizedClassName(activeAsc.className)
    : isKo
      ? "혈통 (보조 전직)"
      : lang === "ja"
        ? "ブラッドライン"
        : "Bloodline";
  const activeAttributes = activeBaseClass?.attributes ?? [];
  const activeTreeSearchFilter = trimmedQuery.length > 0 && searchMatches.activeMatchedIds.size > 0;
  const searchPlaceholder = isKo
    ? "직업·전직·노드 이름·효과 검색 (예: 폭풍, 저주, 출혈)"
    : lang === "ja"
      ? "クラス・アセンダンシー・ノード効果を検索"
      : "Search classes, ascendancies, or passive effects…";

  return (
    <section
      className="db-classes-page"
      style={{ "--class-accent-rgb": activeAccentRgb } as React.CSSProperties}
    >
      <DbTabHeader game={game} category="classes" version={catalog.treeVersion} hint={headerHint}>
        <div className="db-classes-search-row">
          <label className="db-classes-search-box">
            <Search size={15} aria-hidden="true" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={searchPlaceholder}
              aria-label={searchPlaceholder}
            />
            {query && (
              <button
                type="button"
                className="db-classes-search-clear"
                onClick={() => setQuery("")}
                aria-label={isKo ? "검색 지우기" : lang === "ja" ? "検索をクリア" : "Clear search"}
              >
                <X size={14} aria-hidden="true" />
              </button>
            )}
          </label>
        </div>

        {trimmedQuery && (
          <div className="db-classes-search-hits" role="region" aria-label="Search matches">
            {searchMatches.ascHits.length === 0 ? (
              <span className="db-classes-search-empty">
                {isKo
                  ? "일치하는 전직이나 패시브 노드가 없습니다."
                  : lang === "ja"
                    ? "一致するアセンダンシーまたはノードがありません。"
                    : "No matching ascendancies or passive nodes."}
              </span>
            ) : (
              <>
                <span className="db-classes-search-label">
                  {isKo
                    ? `일치 전직 ${searchMatches.ascHits.length}종:`
                    : lang === "ja"
                      ? `一致 ${searchMatches.ascHits.length}件:`
                      : `${searchMatches.ascHits.length} matches:`}
                </span>
                {searchMatches.ascHits.slice(0, 12).map(({ asc, matchedNodes }) => {
                  const active = asc.slug === activeAsc.slug;
                  return (
                    <button
                      key={asc.slug}
                      type="button"
                      className={"db-classes-hit-pill" + (active ? " is-active" : "")}
                      onClick={() => openAscendancy(asc.slug)}
                    >
                      <span>{getLocalizedAscName(asc)}</span>
                      {matchedNodes.size > 0 && <em>{matchedNodes.size}</em>}
                    </button>
                  );
                })}
              </>
            )}
          </div>
        )}
      </DbTabHeader>

      <div className="db-classes-shell">
        {/* 1. 기본 직업(클래스) 선택 바 (+ PoE 1 혈통 탭) */}
        <div
          ref={classRailRef}
          className="db-class-rail"
          role="tablist"
          aria-label={isKo ? "기본 직업" : lang === "ja" ? "基本クラス" : "Base classes"}
        >
          {catalog.classes.map((cls) => {
            const isSelected = !isBloodlineGroup && activeBaseClass?.slug === cls.slug;
            const clsLabel = getLocalizedClassName(cls.name);
            return (
              <button
                key={cls.slug}
                type="button"
                role="tab"
                aria-selected={isSelected}
                className={"db-class-pill" + (isSelected ? " is-active" : "")}
                style={{ "--pill-accent-rgb": cls.accentRgb } as React.CSSProperties}
                onClick={() => selectClass(cls.slug)}
              >
                <ClassPortraitBadge
                  game={game}
                  className={cls.name}
                  size={32}
                  extraClassName="db-class-pill-avatar"
                />
                <span className="db-class-pill-meta">
                  <span className="db-class-pill-name">{clsLabel}</span>
                  <span className="db-class-pill-sub">
                    <span className="db-class-pill-asc-stack">
                      {cls.ascendancies.map((asc) => (
                        <ClassPortraitBadge
                          key={asc.slug}
                          game={game}
                          className={cls.name}
                          ascendancy={asc.name}
                          size={18}
                          title={getLocalizedAscName(asc)}
                          extraClassName="db-class-pill-asc-mini"
                        />
                      ))}
                    </span>
                  </span>
                </span>
              </button>
            );
          })}

          {catalog.secondaryAscendancies.length > 0 && (
            <button
              type="button"
              role="tab"
              aria-selected={isBloodlineGroup}
              className={"db-class-pill is-bloodline" + (isBloodlineGroup ? " is-active" : "")}
              style={{ "--pill-accent-rgb": "194, 114, 148" } as React.CSSProperties}
              onClick={selectBloodlines}
            >
              <span className="db-class-pill-emblem is-icon" aria-hidden="true">
                <Shield size={16} />
              </span>
              <span className="db-class-pill-meta">
                <span className="db-class-pill-name">
                  {isKo ? "혈통" : lang === "ja" ? "ブラッドライン" : "Bloodlines"}
                </span>
                <span className="db-class-pill-sub">
                  <span>{catalog.secondaryAscendancies.length}</span>
                </span>
              </span>
            </button>
          )}
        </div>

        {/* 2. 선택된 직업의 어센던시(전직) 카드 스트립 */}
        <div
          ref={ascStripRef}
          className={"db-asc-strip" + (isBloodlineGroup ? " is-bloodline-grid" : "")}
          role="tablist"
          aria-label={isKo ? "어센던시 선택" : lang === "ja" ? "アセンダンシー選択" : "Select ascendancy"}
        >
          {visibleAscendancies.map((asc) => {
            const isSelected = asc.slug === activeAsc.slug;
            const ascLabel = getLocalizedAscName(asc);
            return (
              <button
                key={asc.slug}
                type="button"
                role="tab"
                aria-selected={isSelected}
                className={"db-asc-card" + (isSelected ? " is-active" : "")}
                onClick={() => openAscendancy(asc.slug)}
              >
                <AscendancyPortraitBackdrop
                  game={game}
                  className={asc.className}
                  ascendancy={asc.name}
                  variant="compact"
                  extraClassName="db-asc-card-portrait"
                />
                <div className="db-asc-card-body">
                  <div className="db-asc-card-head">
                    <strong>{ascLabel}</strong>
                    {asc.replacedAscendancy && (
                      <span className="db-asc-tag is-alt">
                        {isKo ? "대체 전직" : lang === "ja" ? "代替" : "Alternate"}
                      </span>
                    )}
                    {asc.isSecondary && (
                      <span className="db-asc-tag is-bloodline">
                        {isKo ? "혈통" : lang === "ja" ? "血統" : "Bloodline"}
                      </span>
                    )}
                  </div>
                  {useLocalized && ascLabel !== asc.name && (
                    <span className="db-asc-card-en">{asc.name}</span>
                  )}
                  <span className="db-asc-card-counts">
                    {isKo
                      ? `주요 ${asc.notables.length} · 소형 ${asc.smallNodes.length}`
                      : lang === "ja"
                        ? `主要 ${asc.notables.length} · 小型 ${asc.smallNodes.length}`
                        : `${asc.notables.length} Notables · ${asc.smallNodes.length} Small`}
                  </span>
                </div>
              </button>
            );
          })}
        </div>

        {/* 3. 메인 스테이지: 좌측 인게임 전직 패시브 트리 + 우측 전직 정보 및 노드 목록 */}
        <div className="db-asc-stage">
          <div className="db-asc-tree-panel">
            <header className="db-asc-banner">
              <AscendancyPortraitBackdrop
                game={game}
                className={activeAsc.className}
                ascendancy={activeAsc.name}
                variant="card"
                extraClassName="db-asc-banner-portrait"
              />
              <div className="db-asc-banner-content">
                <div className="db-asc-banner-top">
                  {activeBaseClass && (
                    <ClassPortraitBadge
                      game={game}
                      className={activeBaseClass.name}
                      size={24}
                      extraClassName="db-asc-banner-avatar"
                    />
                  )}
                  <span className="db-asc-banner-class">{activeClassDisplayName}</span>
                  {activeAttributes.map((attr) => (
                    <span key={attr} className={`db-attr-badge is-${attr}`}>
                      {getAttrLabel(attr, lang)}
                    </span>
                  ))}
                  {activeAsc.replacedAscendancy && (
                    <span className="db-asc-tag is-alt">
                      {isKo
                        ? `${getLocalizedAscName(catalog.bySlug.get(activeAsc.replacedAscendancy.toLowerCase()) ?? activeAsc)} 대체`
                        : `Replaces ${activeAsc.replacedAscendancy}`}
                    </span>
                  )}
                </div>

                <div className="db-asc-banner-title">
                  <h2>{activeAscDisplayName}</h2>
                  {useLocalized && activeAscDisplayName !== activeAsc.name && (
                    <span className="db-asc-banner-en">{activeAsc.name}</span>
                  )}
                </div>

                <div className="db-asc-stat-chips">
                  <span className="db-asc-chip is-gold">
                    {isKo
                      ? `주요 패시브 ${activeAsc.notables.length}개`
                      : lang === "ja"
                        ? `主要ノード ${activeAsc.notables.length}`
                        : `${activeAsc.notables.length} Notables`}
                  </span>
                  <span className="db-asc-chip">
                    {isKo
                      ? `소형 패시브 ${activeAsc.smallNodes.length}개`
                      : lang === "ja"
                        ? `小型ノード ${activeAsc.smallNodes.length}`
                        : `${activeAsc.smallNodes.length} Small`}
                  </span>
                  {activeAsc.variantNodeCount > 0 && (
                    <span className="db-asc-chip is-choice">
                      {isKo
                        ? `선택형 ${activeAsc.variantNodeCount}개`
                        : lang === "ja"
                          ? `選択型 ${activeAsc.variantNodeCount}`
                          : `${activeAsc.variantNodeCount} Choice`}
                    </span>
                  )}
                  {activeAsc.freeNodeCount > 0 && (
                    <span className="db-asc-chip is-free">
                      {isKo
                        ? `무료 할당 ${activeAsc.freeNodeCount}개`
                        : lang === "ja"
                          ? `無料割当 ${activeAsc.freeNodeCount}`
                          : `${activeAsc.freeNodeCount} Free`}
                    </span>
                  )}
                  {activeAsc.grantedSkills.length > 0 && (
                    <span className="db-asc-chip is-skill">
                      {isKo
                        ? `부여 스킬 ${activeAsc.grantedSkills.length}개`
                        : lang === "ja"
                          ? `付与スキル ${activeAsc.grantedSkills.length}`
                          : `${activeAsc.grantedSkills.length} Granted Skills`}
                    </span>
                  )}
                </div>

                {compact && (
                  <button
                    type="button"
                    className="db-asc-jump-list-btn"
                    onClick={() =>
                      dirSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
                    }
                  >
                    <ArrowDown size={13} aria-hidden="true" />
                    {isKo
                      ? `패시브 목록 바로 보기 (${(visibleView?.notables.length ?? activeAsc.notables.length) + (visibleView?.smallNodes.length ?? activeAsc.smallNodes.length)})`
                      : lang === "ja"
                        ? `パッシブ一覧を見る (${(visibleView?.notables.length ?? activeAsc.notables.length) + (visibleView?.smallNodes.length ?? activeAsc.smallNodes.length)})`
                        : `View Passive List (${(visibleView?.notables.length ?? activeAsc.notables.length) + (visibleView?.smallNodes.length ?? activeAsc.smallNodes.length)})`}
                  </button>
                )}
              </div>
            </header>

            {activeAsc.variantSelectors.length > 0 && (
              <div className="db-asc-branch-bar">
                {activeAsc.variantSelectors.map((sel) => {
                  const parentNode = activeAsc.nodeById.get(sel.nodeId);
                  const parentLabel =
                    useLocalized && parentNode ? translateNode(game, parentNode).name.text : sel.nodeName;
                  const currentEffect = variantSelections[sel.nodeId] ?? null;
                  return (
                    <div key={sel.nodeId} className="db-asc-branch-group" role="group" aria-label={parentLabel}>
                      <span className="db-asc-branch-label">{parentLabel}:</span>
                      <button
                        type="button"
                        aria-pressed={currentEffect === null}
                        onClick={() => setVariantSelections((prev) => ({ ...prev, [sel.nodeId]: null }))}
                      >
                        {isKo ? "기본" : lang === "ja" ? "初期" : "Default"}
                      </button>
                      {sel.options.map((opt) => {
                        // effectId(노드 ID)로 공식 한·일 분기명을 우선 조회하고, 없으면 일반 번역으로 폴백한다.
                        const optLabel = useLocalized
                          ? translateNodeById(game, opt.effectId, opt.name).text
                          : opt.name;
                        return (
                          <button
                            key={opt.effectId}
                            type="button"
                            aria-pressed={currentEffect === opt.effectId}
                            onClick={() => setVariantSelections((prev) => ({ ...prev, [sel.nodeId]: opt.effectId }))}
                          >
                            {optLabel}
                          </button>
                        );
                      })}
                    </div>
                  );
                })}
              </div>
            )}

            <DbAscendancyTreeCanvas
              game={game}
              ascendancy={activeAsc}
              visibleNodes={visibleView?.nodes}
              visibleEdges={visibleView?.edges}
              manifest={atlas.data}
              accentRgb={activeAccentRgb}
              compact={compact}
              externalHighlightNodeId={hoveredNodeId}
              selectedNodeId={selectedNodeId}
              matchedNodeIds={searchMatches.activeMatchedIds}
              hasSearchFilter={activeTreeSearchFilter}
              onSelectNode={(node) => setSelectedNodeId(node ? node.id : null)}
              focusSignal={focusSignal}
            />
          </div>

          {/* 우측 전직 패시브 디렉터리 + 데스크톱 고정 노드 툴팁 (모바일은 하단 시트로 즉시 표시) */}
          <aside
            ref={dirSectionRef}
            className="db-asc-sidebar"
            aria-label={isKo ? "어센던시 패시브 목록" : lang === "ja" ? "アセンダンシーパッシブ一覧" : "Ascendancy passives"}
          >
            {!compact && selectedNode && (
              <div className="db-asc-pinned-card">
                <div className="db-asc-pinned-head">
                  <span>{isKo ? "선택된 노드" : lang === "ja" ? "選択中のノード" : "Pinned node"}</span>
                  <div className="db-asc-pinned-actions">
                    <button
                      type="button"
                      className="db-asc-pinned-link"
                      onClick={() =>
                        navigate(
                          dbPath(game, "passives", `${catalog.treeVersion}:${selectedNode.id}`, navParams),
                        )
                      }
                    >
                      <ExternalLink size={12} aria-hidden="true" />
                      {isKo ? "패시브 DB" : lang === "ja" ? "パッシブDB" : "Passive DB"}
                    </button>
                    <button
                      type="button"
                      className="db-asc-pinned-close"
                      onClick={() => setSelectedNodeId(null)}
                      aria-label={isKo ? "선택 닫기" : lang === "ja" ? "選択を閉じる" : "Close pinned node"}
                    >
                      <X size={14} aria-hidden="true" />
                    </button>
                  </div>
                </div>
                <PoePassiveTooltip
                  game={game}
                  node={selectedTooltipNode ?? selectedNode}
                  assets={atlas.data}
                  unlocksHiddenNodes={activeAsc.unlocksHiddenByNodeId.get(selectedNode.id)}
                />
              </div>
            )}

            <div className="db-asc-dir-head">
              <h3>{isKo ? "어센던시 패시브" : lang === "ja" ? "アセンダンシーパッシブ" : "Ascendancy Passives"}</h3>
              <div className="db-asc-dir-tabs" role="group">
                <button
                  type="button"
                  aria-pressed={nodeFilter === "major"}
                  onClick={() => setNodeFilter("major")}
                >
                  {isKo
                    ? `주요 (${visibleView?.notables.length ?? activeAsc.notables.length})`
                    : lang === "ja"
                      ? `主要 (${visibleView?.notables.length ?? activeAsc.notables.length})`
                      : `Notables (${visibleView?.notables.length ?? activeAsc.notables.length})`}
                </button>
                <button
                  type="button"
                  aria-pressed={nodeFilter === "all"}
                  onClick={() => setNodeFilter("all")}
                >
                  {isKo
                    ? `전체 (${(visibleView?.notables.length ?? activeAsc.notables.length) + (visibleView?.smallNodes.length ?? activeAsc.smallNodes.length)})`
                    : lang === "ja"
                      ? `すべて (${(visibleView?.notables.length ?? activeAsc.notables.length) + (visibleView?.smallNodes.length ?? activeAsc.smallNodes.length)})`
                      : `All (${(visibleView?.notables.length ?? activeAsc.notables.length) + (visibleView?.smallNodes.length ?? activeAsc.smallNodes.length)})`}
                </button>
              </div>
            </div>

            <div className="db-asc-dir-list">
              {directoryNodes.length === 0 ? (
                <p className="db-asc-dir-empty">
                  {isKo
                    ? "표시할 어센던시 노드가 없습니다."
                    : lang === "ja"
                      ? "表示するノードがありません。"
                      : "No matching ascendancy nodes."}
                </p>
              ) : (
                directoryNodes.map((node) => {
                  const tr = useLocalized ? translateNode(game, node) : null;
                  const title = tr ? tr.name.text : node.name;
                  const statLines = tr
                    ? tr.stats.map((s) => s.text)
                    : (node.stats ?? []);
                  const isMajor = node.type === "Notable" || node.type === "Keystone";
                  const isSelected = selectedNodeId === node.id;
                  const isMatched = activeTreeSearchFilter && searchMatches.activeMatchedIds.has(node.id);
                  const hiddenCount = activeAsc.unlocksHiddenByNodeId.get(node.id)?.length ?? 0;
                  const isDetached = detachedIdSet.has(node.id);

                  return (
                    <button
                      key={node.id}
                      type="button"
                      className={
                        "db-asc-node-row" +
                        (isMajor ? " is-major" : " is-small") +
                        (isSelected ? " is-selected" : "") +
                        (isMatched ? " is-matched" : "")
                      }
                      onMouseEnter={() => { if (!isDetached) setHoveredNodeId(node.id); }}
                      onMouseLeave={() => setHoveredNodeId((prev) => (prev === node.id ? null : prev))}
                      onFocus={() => { if (!isDetached) setHoveredNodeId(node.id); }}
                      onBlur={() => setHoveredNodeId((prev) => (prev === node.id ? null : prev))}
                      onClick={() => {
                        setSelectedNodeId((prev) => (prev === node.id ? null : node.id));
                        if (!isDetached && !compact) {
                          setFocusSignal((prev) => ({ nodeId: node.id, seq: (prev?.seq ?? 0) + 1 }));
                        }
                      }}
                    >
                      <NodeSpriteIcon node={node} assets={atlas.data} />
                      <div className="db-asc-node-body">
                        <div className="db-asc-node-title-row">
                          <strong>{title}</strong>
                          {isDetached ? (
                            <span className="db-asc-node-badge is-jewel">
                              {isKo ? "금지된 주얼 전용" : lang === "ja" ? "禁断ジュエル専用" : "Forbidden Jewel"}
                            </span>
                          ) : null}
                          {node.variantOptions?.length ? (
                            <span className="db-asc-node-badge is-choice">
                              {isKo ? `선택 ${node.variantOptions.length}` : lang === "ja" ? `選択 ${node.variantOptions.length}` : `${node.variantOptions.length} choices`}
                            </span>
                          ) : null}
                          {node.isFreeAllocate ? (
                            <span className="db-asc-node-badge is-free">
                              {isKo ? "무료" : lang === "ja" ? "無料" : "Free"}
                            </span>
                          ) : null}
                          {hiddenCount > 0 ? (
                            <span className="db-asc-node-badge is-oracle">
                              {isKo ? `히든 +${hiddenCount}` : lang === "ja" ? `隠し +${hiddenCount}` : `+${hiddenCount} hidden`}
                            </span>
                          ) : null}
                        </div>
                        {useLocalized && title !== node.name && (
                          <span className="db-asc-node-en">{node.name}</span>
                        )}
                        {statLines.length > 0 ? (
                          <ul className="db-asc-node-stats">
                            {statLines.slice(0, compact ? 6 : 2).map((line, i) => (
                              <li key={i}>{line}</li>
                            ))}
                            {statLines.length > (compact ? 6 : 2) && (
                              <li className="is-more">
                                {isKo
                                  ? `외 ${statLines.length - (compact ? 6 : 2)}개 효과`
                                  : lang === "ja"
                                    ? `ほか ${statLines.length - (compact ? 6 : 2)}件`
                                    : `+${statLines.length - (compact ? 6 : 2)} more`}
                              </li>
                            )}
                          </ul>
                        ) : node.variantOptions?.length ? (
                          <p className="db-asc-node-sub">
                            {isKo
                              ? compact
                                ? `${node.variantOptions.length}가지 전직 효과 중 선택 (탭하여 전체 확인)`
                                : `${node.variantOptions.length}가지 전직 효과 중 선택 (호버 시 전체 확인)`
                              : lang === "ja"
                                ? compact
                                  ? `${node.variantOptions.length}種類の効果から選択（タップで詳細表示）`
                                  : `${node.variantOptions.length}種類の効果から選択（ホバーで詳細表示）`
                                : compact
                                  ? `Choose 1 of ${node.variantOptions.length} options (tap for details)`
                                  : `Choose 1 of ${node.variantOptions.length} options (hover for details)`}
                          </p>
                        ) : node.isMultipleChoice ? (
                          <p className="db-asc-node-sub">
                            {isKo
                              ? "연결된 하위 선택지 중 1개 선택"
                              : lang === "ja"
                                ? "接続された選択肢から1つを選択"
                                : "Choose 1 of the connected sub-options"}
                          </p>
                        ) : null}
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </aside>
        </div>
      </div>

      {/* 모바일/태블릿(<=860px): 트리 노드나 목록 행을 탭하면 화면 하단 시트로 툴팁과 부여 스킬 상세를 즉시 표시한다. */}
      {compact &&
        selectedNode &&
        createPortal(
          <div
            className="db-asc-sheet-backdrop"
            role="presentation"
            onClick={() => setSelectedNodeId(null)}
          >
            <div
              className="db-asc-sheet"
              role="dialog"
              aria-modal="true"
              aria-label={
                inlineSkill
                  ? inlineSkill.skillNameEn
                  : useLocalized
                    ? translateNode(game, selectedNode).name.text
                    : selectedNode.name
              }
              onClick={(e) => e.stopPropagation()}
            >
              <div className="db-asc-sheet-handle" aria-hidden="true" />
              <div className="db-asc-pinned-head">
                {inlineSkill ? (
                  <button
                    type="button"
                    className="db-asc-sheet-back"
                    onClick={() => setInlineSkill(null)}
                  >
                    <ArrowLeft size={14} aria-hidden="true" />
                    {isKo ? "노드로 돌아가기" : lang === "ja" ? "ノードに戻る" : "Back to passive"}
                  </button>
                ) : (
                  <span>{isKo ? "선택된 노드" : lang === "ja" ? "選択中のノード" : "Selected passive"}</span>
                )}
                <div className="db-asc-pinned-actions">
                  {!inlineSkill && (
                    <button
                      type="button"
                      className="db-asc-pinned-link"
                      onClick={() =>
                        navigate(
                          dbPath(game, "passives", `${catalog.treeVersion}:${selectedNode.id}`, navParams),
                        )
                      }
                    >
                      <ExternalLink size={12} aria-hidden="true" />
                      {isKo ? "패시브 DB" : lang === "ja" ? "パッシブDB" : "Passive DB"}
                    </button>
                  )}
                  <button
                    type="button"
                    className="db-asc-pinned-close"
                    onClick={() => setSelectedNodeId(null)}
                    aria-label={isKo ? "선택 닫기" : lang === "ja" ? "閉じる" : "Close"}
                  >
                    <X size={15} aria-hidden="true" />
                  </button>
                </div>
              </div>
              <div className="db-asc-sheet-body">
                {inlineSkill ? (
                  <GrantedSkillDetailCard
                    game={inlineSkill.game}
                    skillId={inlineSkill.skillId}
                    skillNameEn={inlineSkill.skillNameEn}
                    iconUrl={inlineSkill.iconUrl}
                    compact
                  />
                ) : (
                  <GrantedSkillChipModeProvider mode="inline" onInspect={setInlineSkill}>
                    <PoePassiveTooltip
                      game={game}
                      node={selectedTooltipNode ?? selectedNode}
                      assets={atlas.data}
                      unlocksHiddenNodes={activeAsc.unlocksHiddenByNodeId.get(selectedNode.id)}
                    />
                  </GrantedSkillChipModeProvider>
                )}
              </div>
              {!inlineSkill && sheetNavNodes.length > 1 && sheetNavIndex >= 0 && (
                <div className="db-asc-sheet-nav">
                  <button
                    type="button"
                    className="db-asc-sheet-nav-btn"
                    onClick={() => {
                      const prevIdx =
                        (sheetNavIndex - 1 + sheetNavNodes.length) % sheetNavNodes.length;
                      setSelectedNodeId(sheetNavNodes[prevIdx].id);
                    }}
                  >
                    <ChevronLeft size={14} aria-hidden="true" />
                    {isKo ? "이전" : lang === "ja" ? "前へ" : "Prev"}
                  </button>
                  <span className="db-asc-sheet-nav-pos">
                    {sheetNavIndex + 1} / {sheetNavNodes.length}
                  </span>
                  <button
                    type="button"
                    className="db-asc-sheet-nav-btn"
                    onClick={() => {
                      const nextIdx = (sheetNavIndex + 1) % sheetNavNodes.length;
                      setSelectedNodeId(sheetNavNodes[nextIdx].id);
                    }}
                  >
                    {isKo ? "다음" : lang === "ja" ? "次へ" : "Next"}
                    <ChevronRight size={14} aria-hidden="true" />
                  </button>
                </div>
              )}
            </div>
          </div>,
          document.body,
        )}
    </section>
  );
};
