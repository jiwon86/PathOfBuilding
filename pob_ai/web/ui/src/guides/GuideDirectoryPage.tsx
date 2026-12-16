// 빌드 가이드 허브 (/guides) — 풀블리드 글래스 내비게이션 · 오픈 에디토리얼 히어로 · 스티키 필터 레일 · 보더리스 아트워크 쇼케이스

import React, { useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  Check,
  ChevronRight,
  Copy,
  Eye,
  Heart,
  Layers,
  LayoutGrid,
  List,
  PenSquare,
  Play,
  RefreshCw,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { formatApiError } from "../api";
import guidesEmptyHeroUrl from "../assets/guides/guides-empty-hero.webp";
import {
  getClassAccentRgb,
  getClassEmblem,
  getClassFallbackKo,
  getFilterClassesForGame,
  resolveSkillElementTheme,
} from "../classEmblems";
import { ClassMenuRail } from "../components/ClassMenuRail";
import { PoeBrandEmblem } from "../components/PoeIcons";
import { dbPath } from "../db/route";
import type { DbGemRow, DbItemRow } from "../db/types";
import { useI18n } from "../i18n";
import { applyDocumentSeo } from "../seoMeta";
import { copyTextToClipboard, formatRelativeTime } from "../sessionStorage";
import type { AuthStatus, GameId } from "../types";
import {
  GuideDbTooltip,
  useGuideAssets,
  useGuideIndex,
  useGuideLanguage,
} from "./GuideEntity";
import {
  BuildVisualAnchor,
  LoadoutIconTile,
  ShowcaseArtStage,
  fmtCompactStat,
} from "./GuideVisuals";
import { guideApi, type GuideListResponse } from "./api";
import { guideDetailPath, guideListPath } from "./route";
import { GUIDE_TAGS, formatGuideTag } from "./tags";
import type { GuideSummary } from "./types";
import "./guides.css";
import "./guide-hub.css";

export interface GuideDirectoryPageProps {
  params: URLSearchParams;
  defaultGame: GameId;
  auth?: AuthStatus | null;
  accountBuildCount?: number;
  hasReturn: boolean;
  onNavigate: (url: string, replace?: boolean) => void;
  onExit: () => void;
  onOpenMyBuilds?: () => void;
  onStartWriteFromCurrentBuild?: () => void;
}

type SortKey = "latest" | "likes" | "views";
type ViewMode = "grid" | "list";

const VIEW_MODE_KEY = "pob_guides_view_mode";

function readInitialViewMode(): ViewMode {
  try {
    return window.localStorage.getItem(VIEW_MODE_KEY) === "list" ? "list" : "grid";
  } catch {
    return "grid";
  }
}

function normalizeLookupKey(raw: string | null | undefined): string {
  return (raw || "").trim().toLowerCase().replace(/\s+/g, " ");
}

/** 히어로 우측 배경에 은은하게 깔리는 패시브 트리 성좌 궤적 워터마크 */
function HeroConstellationWatermark() {
  return (
    <svg className="gd-hero-constellation" viewBox="0 0 600 180" fill="none" aria-hidden="true">
      <g stroke="rgba(214, 182, 124, 0.14)" strokeWidth="1">
        <circle cx="468" cy="88" r="74" strokeDasharray="3 6" />
        <circle cx="468" cy="88" r="118" strokeOpacity="0.65" />
        <path d="M236 144 L318 108 L394 124 L468 88 L544 46" />
        <path d="M318 108 L368 48 L468 88 L528 138" />
        <path d="M368 48 L442 22 L544 46" strokeOpacity="0.6" />
      </g>
      <g fill="rgba(236, 206, 146, 0.36)">
        <circle cx="236" cy="144" r="2.2" />
        <circle cx="318" cy="108" r="3" />
        <circle cx="368" cy="48" r="2.6" />
        <circle cx="394" cy="124" r="2.4" />
        <circle cx="468" cy="88" r="4.5" fill="rgba(242, 214, 152, 0.52)" />
        <circle cx="544" cy="46" r="2.8" />
        <circle cx="528" cy="138" r="2.4" />
      </g>
    </svg>
  );
}

export default function GuideDirectoryPage({
  params,
  defaultGame,
  hasReturn,
  onNavigate,
  onExit,
  onStartWriteFromCurrentBuild,
}: GuideDirectoryPageProps) {
  const { isKo, lang, t } = useI18n();

  const rawGame = params.get("game");
  const activeGame: GameId = rawGame === "poe1" ? "poe1" : rawGame === "poe2" ? "poe2" : defaultGame;
  const classFilter = params.get("className") ?? "";
  const ascFilter = params.get("ascendancy") ?? "";
  const tagFilter = params.get("tag") ?? "";
  const sortRaw = params.get("sort");
  const sort: SortKey = sortRaw === "likes" || sortRaw === "views" ? sortRaw : "latest";
  const pageRaw = Number(params.get("page") ?? "1");
  const page = Number.isFinite(pageRaw) && pageRaw >= 1 ? Math.floor(pageRaw) : 1;
  const urlQuery = params.get("q") ?? "";

  const { translateClass, translateGem, translateItemName } = useGuideLanguage(activeGame);
  const dbIndex = useGuideIndex(activeGame, true);
  const treeVersion = dbIndex.data?.treeVersion || (activeGame === "poe2" ? "1_0" : "3_30");
  const treeAssets = useGuideAssets(activeGame, treeVersion);

  const [searchDraft, setSearchDraft] = useState(urlQuery);
  const [viewMode, setViewMode] = useState<ViewMode>(readInitialViewMode);
  const [extraFiltersOpen, setExtraFiltersOpen] = useState(() => Boolean(ascFilter || tagFilter));
  const [data, setData] = useState<GuideListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);
  const [copiedGuideId, setCopiedGuideId] = useState<string | null>(null);

  // /guides 진입 시 canonical·hreflang을 서버 SSR(EN/KO 한정)과 동기화해 이전 DB 경로의 hreflang="ja" 잔류를 막는다.
  useEffect(() => {
    applyDocumentSeo({
      title: isKo
        ? "PoE 1 & PoE 2 빌드 가이드 — POB AGENT"
        : lang === "ja"
          ? "PoE 1 & PoE 2 ビルドガイド — POB AGENT"
          : "PoE 1 & PoE 2 Build Guides — POB AGENT",
      description: isKo
        ? "패스 오브 엑자일 1·2 실전 빌드 가이드 — 단계별 패시브 트리, 스킬 젬, 장비 구성을 브라우저에서 바로 확인하세요."
        : lang === "ja"
          ? "Path of Exile 1・2 ビルドガイド — 段階別パッシブツリー・スキルジェム・装備構成をブラウザですぐ確認できます。"
          : "Path of Exile 1 & 2 build guides with stage-by-stage passive trees, skill gems, and gear setups in the browser.",
      canonicalPath: "/guides",
      lang,
    });
  }, [isKo, lang]);

  useEffect(() => {
    setSearchDraft(urlQuery);
  }, [urlQuery]);

  // 전직·태그 필터가 URL로 직접 들어오면 세부 필터 레일을 자연스럽게 펼쳐 현재 조건을 드러낸다.
  useEffect(() => {
    if (ascFilter || tagFilter) setExtraFiltersOpen(true);
  }, [ascFilter, tagFilter]);

  const { gemByName, uniqueByName } = useMemo(() => {
    const gems = new Map<string, DbGemRow>();
    const uniques = new Map<string, DbItemRow>();
    const indexData = dbIndex.data;
    if (indexData) {
      for (const gem of indexData.gems) {
        const key = normalizeLookupKey(gem.name);
        if (!key) continue;
        const existing = gems.get(key);
        if (!existing || ((existing.fromItem || existing.fromTree) && !gem.fromItem && !gem.fromTree)) {
          gems.set(key, gem);
        }
      }
      for (const item of indexData.items) {
        if (item.kind !== "unique") continue;
        const key = normalizeLookupKey(item.name);
        if (key && !uniques.has(key)) uniques.set(key, item);
        const comboKey = normalizeLookupKey(`${item.name}|${item.baseName}`);
        if (comboKey && !uniques.has(comboKey)) uniques.set(comboKey, item);
      }
    }
    return { gemByName: gems, uniqueByName: uniques };
  }, [dbIndex.data]);

  const changeViewMode = (next: ViewMode) => {
    setViewMode(next);
    try {
      window.localStorage.setItem(VIEW_MODE_KEY, next);
    } catch {
      // 스토리지 접근 불가 환경 무시
    }
  };

  const updateParams = (patch: Record<string, string | null | undefined>, replace = false) => {
    const next = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === undefined || v === "") {
        next.delete(k);
      } else {
        next.set(k, v);
      }
    }
    if (!("page" in patch)) {
      next.delete("page");
    }
    onNavigate(guideListPath(next), replace);
  };

  useEffect(() => {
    if (searchDraft === urlQuery) return;
    const id = window.setTimeout(() => {
      updateParams({ q: searchDraft.trim() || null }, true);
    }, 280);
    return () => window.clearTimeout(id);
  }, [searchDraft, urlQuery]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    guideApi
      .list(
        {
          game: activeGame,
          className: classFilter || undefined,
          ascendancy: ascFilter || undefined,
          tag: tagFilter || undefined,
          q: urlQuery || undefined,
          sort,
          page,
          pageSize: 18,
        },
        controller.signal,
      )
      .then((res) => {
        if (!controller.signal.aborted) {
          setData(res);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError(formatApiError(err, isKo));
        setLoading(false);
      });
    return () => controller.abort();
  }, [activeGame, classFilter, ascFilter, tagFilter, urlQuery, sort, page, reloadTick, isKo]);

  const items = data?.items ?? [];
  const total = data?.total ?? 0;
  const pageSize = data?.pageSize ?? 18;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const facets = data?.facets;
  const hasFilters = Boolean(classFilter || ascFilter || tagFilter || urlQuery);
  const activeSubFilterCount = (ascFilter ? 1 : 0) + (tagFilter ? 1 : 0);

  // 1건은 와이드 시네마틱 스포트라이트, 2건은 동등한 2열, 3건 이상은 3열 그리드
  const gridLayoutClass =
    items.length === 1 && page === 1 ? "is-solo" : items.length === 2 && page === 1 ? "is-duo" : "is-multi";

  const classFilterOptions = useMemo(
    () => getFilterClassesForGame(activeGame, facets?.classes),
    [activeGame, facets?.classes],
  );

  const ascendancyOptions = useMemo(() => {
    const map = new Map<string, number>();
    if (facets?.ascendancies) {
      for (const [name, count] of Object.entries(facets.ascendancies)) {
        if (name) map.set(name, count);
      }
    } else {
      for (const item of items) {
        if (item.ascendancy) {
          map.set(item.ascendancy, (map.get(item.ascendancy) ?? 0) + 1);
        }
      }
    }
    if (ascFilter && !map.has(ascFilter)) {
      map.set(ascFilter, 0);
    }
    return Array.from(map.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [facets?.ascendancies, items, ascFilter]);

  const totalFacetClasses = useMemo(() => {
    if (!facets?.classes) return total;
    return Object.values(facets.classes).reduce((sum, count) => sum + count, 0);
  }, [facets?.classes, total]);

  const resolveClassLabel = (game: GameId, rawClass: string): string => {
    if (!rawClass) return "";
    const translated = translateClass(game, rawClass).text;
    if (isKo && translated === rawClass) {
      return getClassFallbackKo(rawClass);
    }
    return translated;
  };

  const openGuide = (guide: GuideSummary, e?: React.MouseEvent) => {
    if (e && (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)) {
      return;
    }
    e?.preventDefault();
    onNavigate(guideDetailPath(guide.guideId));
  };

  const handleCopyShareLink = async (guideId: string, e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    const url = `${window.location.origin}${guideDetailPath(guideId)}`;
    const ok = await copyTextToClipboard(url);
    if (ok) {
      setCopiedGuideId(guideId);
      window.setTimeout(() => {
        setCopiedGuideId((curr) => (curr === guideId ? null : curr));
      }, 1800);
    }
  };

  const handleResetFilters = () => {
    setSearchDraft("");
    const next = new URLSearchParams();
    if (activeGame !== defaultGame) next.set("game", activeGame);
    onNavigate(guideListPath(next));
  };

  const primaryWriteAction = hasReturn && onStartWriteFromCurrentBuild ? onStartWriteFromCurrentBuild : onExit;
  const writeBtnLabel =
    hasReturn && onStartWriteFromCurrentBuild
      ? t("가이드 쓰기", "Write Guide")
      : t("빌드 열고 작성", "Open & Write");
  const dbHref = dbPath(activeGame, "items");

  const currentPatchDot = treeVersion.replace(/_/g, ".");
  const isOutdatedPatch = (patchVersion: string | undefined) =>
    Boolean(patchVersion && currentPatchDot && patchVersion !== currentPatchDot);

  return (
    <main
      className="gd-page gd-hub-page"
      aria-label={t("POB AGENT 빌드 가이드 목록", "POB AGENT Build Guides")}
    >
      {/* 1. 풀블리드 오픈 에디토리얼 히어로 (필터 활성 시 컴팩트 모드로 접혀 결과가 바로 위로 올라옴) */}
      <section className={`gd-open-hero ${hasFilters ? "is-compact" : ""}`}>
        <HeroConstellationWatermark />
        <div className="gd-container gd-open-hero-inner">
          <div className="gd-open-hero-copy">
            <h1 className="gd-open-hero-title">{t("빌드 가이드", "Build Guides")}</h1>
            <p className="gd-open-hero-sub">
              {t(
                "단계별 패시브·장비·스킬 구성을 비교하고 내 빌드로 바로 가져오세요.",
                "Compare stage-by-stage passives, gear, and skills, then fork straight into your build.",
              )}
            </p>
          </div>

          <div className="gd-open-hero-controls">
            <div className="gd-game-switch" role="group" aria-label={t("게임 선택", "Game filter")}>
              {(
                [
                  { id: "poe2", label: "PoE 2" },
                  { id: "poe1", label: "PoE 1" },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  className={`gd-game-switch-btn ${activeGame === opt.id ? "is-active" : ""}`}
                  aria-pressed={activeGame === opt.id}
                  onClick={() =>
                    updateParams({
                      game: opt.id,
                      className: null,
                      ascendancy: null,
                    })
                  }
                >
                  {opt.label}
                </button>
              ))}
            </div>
            <button type="button" className="gd-hero-write-btn" onClick={primaryWriteAction}>
              <PenSquare size={13} aria-hidden="true" />
              <span>{writeBtnLabel}</span>
            </button>
          </div>
        </div>
      </section>

      {/* 2. 풀블리드 원형 직업 초상화 레일 (공용 ClassMenuRail 컴포넌트) */}
      <section aria-label={t("직업별 필터", "Filter by class")}>
        <ClassMenuRail
          layout="rail"
          innerClassName="gd-container"
          ariaLabel={t("직업별 필터", "Filter by class")}
          leadingItem={{
            label: t("전체", "All"),
            icon: <PoeBrandEmblem size={14} />,
            active: !classFilter,
            count: !loading && totalFacetClasses > 0 ? totalFacetClasses : undefined,
            onClick: () => updateParams({ className: null, ascendancy: null }),
          }}
          items={classFilterOptions.map((cls) => {
            const active = classFilter.toLowerCase() === cls.id.toLowerCase();
            const count = facets?.classes?.[cls.id] ?? 0;
            return {
              id: cls.id,
              label: resolveClassLabel(activeGame, cls.id),
              iconUrl: getClassEmblem(activeGame, cls.id),
              accentRgb: cls.accentRgb,
              active,
              muted: Boolean(facets?.classes) && count === 0 && !active,
              count: count > 0 ? count : undefined,
              onClick: () =>
                updateParams({
                  className: active ? null : cls.id,
                  ascendancy: null,
                }),
            };
          })}
        />
      </section>

      {/* 4. 풀블리드 스티키 글래스 툴바 (스크롤 시 헤더 아래 고정: 검색 · 세부 필터 · 결과 수 · 정렬 · 보기 전환) */}
      <div className="gd-sticky-toolbar">
        <div className="gd-container gd-toolbar-row">
          <div className="gd-toolbar-search">
            <Search size={14} className="gd-search-icon" aria-hidden="true" />
            <input
              type="search"
              className="gd-toolbar-input"
              value={searchDraft}
              onChange={(e) => setSearchDraft(e.target.value)}
              placeholder={t(
                "제목, 주력 스킬, 어센던시, 태그 검색...",
                "Search title, main skill, ascendancy, tags...",
              )}
              aria-label={t("가이드 검색", "Search guides")}
            />
            {searchDraft && (
              <button
                type="button"
                className="gd-search-clear"
                onClick={() => {
                  setSearchDraft("");
                  updateParams({ q: null }, true);
                }}
                aria-label={t("검색어 지우기", "Clear search")}
              >
                <X size={13} />
              </button>
            )}
          </div>

          <button
            type="button"
            className={`gd-filter-toggle-btn ${extraFiltersOpen || activeSubFilterCount > 0 ? "is-active" : ""}`}
            aria-expanded={extraFiltersOpen}
            onClick={() => setExtraFiltersOpen((open) => !open)}
          >
            <SlidersHorizontal size={13} aria-hidden="true" />
            <span>{t("전직 · 태그", "Filters")}</span>
            {activeSubFilterCount > 0 && (
              <span className="gd-filter-badge">{activeSubFilterCount}</span>
            )}
          </button>

          {/* 활성 전직/태그 칩을 툴바에서 바로 1클릭 해제 */}
          {ascFilter && (
            <button
              type="button"
              className="gd-active-pill"
              onClick={() => updateParams({ ascendancy: null })}
              title={t("전직 필터 해제", "Clear ascendancy filter")}
            >
              <span>{translateClass(activeGame, ascFilter).text}</span>
              <X size={11} aria-hidden="true" />
            </button>
          )}
          {tagFilter && (
            <button
              type="button"
              className="gd-active-pill"
              onClick={() => updateParams({ tag: null })}
              title={t("태그 필터 해제", "Clear tag filter")}
            >
              <span>{formatGuideTag(tagFilter, isKo)}</span>
              <X size={11} aria-hidden="true" />
            </button>
          )}
          {hasFilters && (
            <button type="button" className="gd-toolbar-reset" onClick={handleResetFilters}>
              {t("초기화", "Reset")}
            </button>
          )}

          <div className="gd-toolbar-right">
            <span className="gd-toolbar-count" aria-live="polite">
              {loading
                ? t("불러오는 중", "Loading")
                : t(`${total.toLocaleString()}개`, `${total.toLocaleString()}`)}
            </span>

            <div className="gd-sort-tabs" role="group" aria-label={t("정렬 순서", "Sort guides")}>
              {(
                [
                  { id: "latest", label: t("최신순", "Latest") },
                  { id: "likes", label: t("추천순", "Likes") },
                  { id: "views", label: t("조회순", "Views") },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  className={`gd-sort-tab ${sort === opt.id ? "is-active" : ""}`}
                  aria-pressed={sort === opt.id}
                  onClick={() => updateParams({ sort: opt.id === "latest" ? null : opt.id })}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="gd-view-tabs" role="group" aria-label={t("보기 방식", "View mode")}>
              <button
                type="button"
                className={`gd-view-tab ${viewMode === "grid" ? "is-active" : ""}`}
                aria-pressed={viewMode === "grid"}
                onClick={() => changeViewMode("grid")}
                title={t("쇼케이스 보기", "Showcase view")}
              >
                <LayoutGrid size={14} aria-hidden="true" />
              </button>
              <button
                type="button"
                className={`gd-view-tab ${viewMode === "list" ? "is-active" : ""}`}
                aria-pressed={viewMode === "list"}
                onClick={() => changeViewMode("list")}
                title={t("컴팩트 리스트 보기", "Compact list view")}
              >
                <List size={14} aria-hidden="true" />
              </button>
            </div>

            <button
              type="button"
              className="gd-view-tab"
              onClick={() => setReloadTick((n) => n + 1)}
              disabled={loading}
              title={t("새로고침", "Refresh")}
              aria-label={t("새로고침", "Refresh")}
            >
              <RefreshCw size={13} className={loading ? "spin" : ""} aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* 펼침형 전직·태그 세부 레일 (기본 접힘으로 첫 빌드 y≈300px 유지, 필요 시 즉시 확장) */}
        {extraFiltersOpen && (
          <div className="gd-subfilter-drawer">
            <div className="gd-container gd-subfilter-inner">
              {ascendancyOptions.length > 0 && (
                <div className="gd-subfilter-group" role="group" aria-label={t("어센던시 필터", "Filter by ascendancy")}>
                  <span className="gd-filter-label">{t("전직", "Ascendancy")}</span>
                  <button
                    type="button"
                    className={`gd-hairline-chip ${!ascFilter ? "is-active" : ""}`}
                    aria-pressed={!ascFilter}
                    onClick={() => updateParams({ ascendancy: null })}
                  >
                    {t("전체", "All")}
                  </button>
                  {ascendancyOptions.map(([asc, count]) => {
                    const active = ascFilter.toLowerCase() === asc.toLowerCase();
                    return (
                      <button
                        key={asc}
                        type="button"
                        className={`gd-hairline-chip ${active ? "is-active" : ""}`}
                        aria-pressed={active}
                        onClick={() => updateParams({ ascendancy: active ? null : asc })}
                      >
                        <span>{translateClass(activeGame, asc).text}</span>
                        {count > 0 && <span className="gd-tab-count">{count}</span>}
                      </button>
                    );
                  })}
                </div>
              )}

              <div className="gd-subfilter-group" role="group" aria-label={t("태그 필터", "Tag filters")}>
                <span className="gd-filter-label">{t("태그", "Tags")}</span>
                <button
                  type="button"
                  className={`gd-hairline-chip ${!tagFilter ? "is-active" : ""}`}
                  aria-pressed={!tagFilter}
                  onClick={() => updateParams({ tag: null })}
                >
                  {t("전체", "All")}
                </button>
                {GUIDE_TAGS.map((tag) => {
                  const active = tagFilter.toLowerCase() === tag.key;
                  const count = facets?.tags?.[tag.key] ?? 0;
                  return (
                    <button
                      key={tag.key}
                      type="button"
                      className={`gd-hairline-chip ${active ? "is-active" : ""} ${
                        facets?.tags && count === 0 && !active ? "is-muted" : ""
                      }`}
                      aria-pressed={active}
                      onClick={() => updateParams({ tag: active ? null : tag.key })}
                    >
                      <span>{isKo ? tag.ko : tag.en}</span>
                      {count > 0 && <span className="gd-tab-count">{count}</span>}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* 5. 메인 빌드 쇼케이스 스테이지 (유일한 풍부한 비주얼 서피스 · 카드 내부 중첩 박스 제거) */}
      <div className="gd-container gd-content-stage">
        {error && (
          <div className="gd-notice is-error" role="alert">
            <span>{error}</span>
            <button type="button" className="gd-ghost-btn" onClick={() => setReloadTick((n) => n + 1)}>
              {t("다시 시도", "Retry")}
            </button>
          </div>
        )}

        {loading && !data ? (
          <div
            className={`gd-skeleton-stage ${viewMode === "list" ? "is-list" : "is-grid"}`}
            role="status"
            aria-label={t("가이드를 불러오는 중입니다...", "Loading build guides...")}
          >
            {Array.from({ length: 6 }, (_, idx) =>
              viewMode === "list" ? (
                <div key={idx} className="gd-skeleton-list-row">
                  <div className="gd-skeleton-box is-icon-sm" />
                  <div className="gd-skeleton-col">
                    <div className="gd-skeleton-line is-sm" />
                    <div className="gd-skeleton-line is-md" />
                  </div>
                  <div className="gd-skeleton-line is-stat" />
                </div>
              ) : (
                <div key={idx} className="gd-skeleton-card">
                  <div className="gd-skeleton-row">
                    <div className="gd-skeleton-box is-icon" />
                    <div className="gd-skeleton-col">
                      <div className="gd-skeleton-line is-sm" />
                      <div className="gd-skeleton-line is-lg" />
                      <div className="gd-skeleton-line is-md" />
                    </div>
                  </div>
                  <div className="gd-skeleton-stats">
                    <div className="gd-skeleton-line is-stat" />
                    <div className="gd-skeleton-line is-stat" />
                    <div className="gd-skeleton-line is-stat" />
                  </div>
                  <div className="gd-skeleton-foot">
                    <div className="gd-skeleton-line is-chip" />
                    <div className="gd-skeleton-line is-chip" />
                  </div>
                </div>
              ),
            )}
          </div>
        ) : items.length === 0 ? (
          <section className="gd-empty-open" aria-label={t("발행된 가이드 안내", "Empty build guides notice")}>
            <div className="gd-empty-art-stage" aria-hidden="true">
              <img src={guidesEmptyHeroUrl} alt="" decoding="async" />
              <div className="gd-empty-art-scrim" />
            </div>
            <div className="gd-empty-content">
              <span className="gd-empty-eyebrow">
                {activeGame === "poe2" ? "PATH OF EXILE 2 · BUILD CHRONICLE" : "PATH OF EXILE 1 · BUILD CHRONICLE"}
              </span>
              <h2>
                {hasFilters
                  ? t("조건에 맞는 빌드 가이드가 아직 없습니다.", "No build guides match your filters yet.")
                  : t(
                      `아직 발행된 ${activeGame === "poe2" ? "PoE 2" : "PoE 1"} 가이드가 없습니다.`,
                      `No published ${activeGame === "poe2" ? "PoE 2" : "PoE 1"} build guides yet.`,
                    )}
              </h2>
              <p>
                {hasFilters
                  ? t(
                      "필터를 초기화하거나, 이 직업·태그의 첫 번째 빌드 가이드를 직접 작성해 공유해 보세요.",
                      "Clear your filters, or be the first exile to publish a guide for this archetype.",
                    )
                  : t(
                      "내 PoB 빌드에서 액트·맵핑·엔드게임 스냅샷과 아이템·젬 툴팁을 연결해 첫 번째 빌드 가이드를 발행해 보세요.",
                      "Open a PoB build, capture stage snapshots with live item & gem tooltips, and publish the very first guide.",
                    )}
              </p>
              <div className="gd-empty-actions">
                {hasFilters && (
                  <button type="button" className="gd-btn-secondary" onClick={handleResetFilters}>
                    {t("필터 초기화", "Clear Filters")}
                  </button>
                )}
                <button type="button" className="gd-btn-primary" onClick={primaryWriteAction}>
                  <PenSquare size={14} />
                  <span>{t("첫 가이드 작성하러 가기", "Write the First Guide")}</span>
                </button>
                <button
                  type="button"
                  className="gd-btn-secondary"
                  onClick={() => onNavigate(dbHref)}
                >
                  {t("DB 둘러보기", "Browse DB")}
                </button>
              </div>
            </div>
          </section>
        ) : viewMode === "list" ? (
          <section className="gd-editorial-list" aria-label={t("빌드 가이드 리스트", "Build guide list")}>
            {items.map((guide) => {
              const dpsText = fmtCompactStat(guide.keyStats?.dps);
              const ehpText = fmtCompactStat(guide.keyStats?.ehp);
              const lifeText = fmtCompactStat(guide.keyStats?.life);
              const esText = fmtCompactStat(guide.keyStats?.es);
              const baseClassLabel = resolveClassLabel(guide.game, guide.className);
              const ascLabel = guide.ascendancy
                ? translateClass(guide.game, guide.ascendancy).text
                : baseClassLabel;
              const mainSkillLabel = guide.mainSkill
                ? translateGem(guide.game, guide.mainSkill).text
                : "";
              const mainGemRow = gemByName.get(normalizeLookupKey(guide.mainSkill));
              const elementTheme = resolveSkillElementTheme(mainGemRow?.tags, guide.mainSkill);
              const accentRgb = getClassAccentRgb(guide.className);
              const uniqueIcons = (guide.coreUniques ?? []).filter((u) => Boolean(u.iconUrl)).slice(0, 4);
              const supportIcons = (guide.coreSupports ?? []).filter((s) => Boolean(s.iconUrl)).slice(0, 4);
              const ts = guide.publishedAt ?? guide.updatedAt;
              const isCopied = copiedGuideId === guide.guideId;

              return (
                <article
                  key={guide.guideId}
                  className="gd-editorial-row"
                  style={
                    {
                      "--card-accent": accentRgb,
                      "--fx-primary": elementTheme.primaryRgb,
                      "--fx-secondary": elementTheme.secondaryRgb,
                    } as React.CSSProperties
                  }
                >
                  <BuildVisualAnchor
                    game={guide.game}
                    className={guide.className}
                    classLabel={ascLabel || baseClassLabel}
                    skillName={guide.mainSkill}
                    skillLabel={mainSkillLabel}
                    skillIcon={guide.mainSkillIcon}
                    tooltipPreview={
                      mainGemRow ? (
                        <GuideDbTooltip game={guide.game} category="gems" id={mainGemRow.id} />
                      ) : undefined
                    }
                    compact
                  />

                  <a
                    href={guideDetailPath(guide.guideId)}
                    className="gd-list-main-link"
                    onClick={(e) => openGuide(guide, e)}
                  >
                    <div className="gd-eyebrow-meta">
                      <span className="gd-eyebrow-accent">{ascLabel}</span>
                      {ascLabel && mainSkillLabel && <span className="gd-eyebrow-sep">·</span>}
                      {mainSkillLabel && <span className="gd-eyebrow-skill">{mainSkillLabel}</span>}
                      {guide.patchVersion && (
                        <>
                          <span className="gd-eyebrow-sep">·</span>
                          <span>{guide.patchVersion}</span>
                        </>
                      )}
                      <span className="gd-eyebrow-sep">·</span>
                      <span>{t(`${guide.stageCount}단계`, `${guide.stageCount} stages`)}</span>
                      {guide.hasVideo && (
                        <span className="gd-eyebrow-video">
                          <Play size={10} aria-hidden="true" />
                          {t("영상", "Video")}
                        </span>
                      )}
                    </div>
                    <h2 className="gd-list-title">{guide.title}</h2>
                    <div className="gd-list-subline">
                      <span>{guide.authorName}</span>
                      {guide.sourceAuthor?.trim() && (
                        <span
                          className="gd-source-credit-pill"
                          title={
                            guide.sourceUrl?.trim()
                              ? `${guide.sourceAuthor.trim()} (${guide.sourceUrl.trim()})`
                              : guide.sourceAuthor.trim()
                          }
                        >
                          {t(`원작 · ${guide.sourceAuthor.trim()}`, `Credit · ${guide.sourceAuthor.trim()}`)}
                        </span>
                      )}
                      {ts > 0 && (
                        <>
                          <span>·</span>
                          <span>{formatRelativeTime(ts, isKo)}</span>
                        </>
                      )}
                    </div>
                  </a>

                  {(supportIcons.length > 0 || uniqueIcons.length > 0) && (
                    <div className="gd-list-icons" aria-label={t("핵심 보조 젬 및 고유 장비", "Core supports and uniques")}>
                      {supportIcons.slice(0, 3).map((sup, idx) => {
                        const supLabel = translateGem(guide.game, sup.name).text;
                        const supRow = gemByName.get(normalizeLookupKey(sup.name));
                        return (
                          <LoadoutIconTile
                            key={`s-${idx}-${sup.name}`}
                            iconUrl={sup.iconUrl!}
                            label={supLabel}
                            fallbackTitle={supLabel}
                            variant="gem"
                            compact
                            tooltipPreview={
                              supRow ? (
                                <GuideDbTooltip game={guide.game} category="gems" id={supRow.id} />
                              ) : undefined
                            }
                          />
                        );
                      })}
                      {uniqueIcons.slice(0, 3).map((uniq, idx) => {
                        const uniqLabel = translateItemName(guide.game, uniq.name).text;
                        const uniqRow =
                          uniqueByName.get(normalizeLookupKey(`${uniq.name}|${uniq.baseName}`)) ??
                          uniqueByName.get(normalizeLookupKey(uniq.name));
                        return (
                          <LoadoutIconTile
                            key={`u-${idx}-${uniq.name}`}
                            iconUrl={uniq.iconUrl!}
                            label={uniqLabel}
                            fallbackTitle={uniq.baseName ? `${uniqLabel} (${uniq.baseName})` : uniqLabel}
                            variant="unique"
                            compact
                            tooltipPreview={
                              uniqRow ? (
                                <GuideDbTooltip game={guide.game} category="items" id={uniqRow.id} />
                              ) : undefined
                            }
                          />
                        );
                      })}
                    </div>
                  )}

                  {(dpsText || ehpText || lifeText || esText) && (
                    <div className="gd-inline-stats is-compact">
                      {dpsText && (
                        <div className="gd-inline-stat is-dps">
                          <span>DPS</span>
                          <strong>{dpsText}</strong>
                        </div>
                      )}
                      {ehpText && (
                        <div className="gd-inline-stat is-ehp">
                          <span>EHP</span>
                          <strong>{ehpText}</strong>
                        </div>
                      )}
                      {lifeText && (
                        <div className="gd-inline-stat is-life">
                          <span>{t("생명", "Life")}</span>
                          <strong>{lifeText}</strong>
                        </div>
                      )}
                      {esText && (
                        <div className="gd-inline-stat is-es">
                          <span>ES</span>
                          <strong>{esText}</strong>
                        </div>
                      )}
                    </div>
                  )}

                  <div className="gd-list-metrics">
                    <span title={t("추천", "Likes")}>
                      <Heart size={12} aria-hidden="true" />
                      {guide.likes.toLocaleString()}
                    </span>
                    <span title={t("조회", "Views")}>
                      <Eye size={12} aria-hidden="true" />
                      {guide.views.toLocaleString()}
                    </span>
                  </div>

                  <div className="gd-list-actions">
                    <button
                      type="button"
                      className={`gd-action-icon-btn ${isCopied ? "is-copied" : ""}`}
                      onClick={(e) => void handleCopyShareLink(guide.guideId, e)}
                      title={t("가이드 링크 복사", "Copy guide link")}
                      aria-label={t("가이드 링크 복사", "Copy guide link")}
                    >
                      {isCopied ? <Check size={13} /> : <Copy size={13} />}
                    </button>
                    <a
                      href={guideDetailPath(guide.guideId)}
                      className="gd-open-link"
                      onClick={(e) => openGuide(guide, e)}
                    >
                      <span>{t("열기", "Open")}</span>
                      <ArrowRight size={13} aria-hidden="true" />
                    </a>
                  </div>
                </article>
              );
            })}
          </section>
        ) : (
          <section
            className={`gd-showcase-grid ${gridLayoutClass}`}
            aria-label={t("빌드 가이드 쇼케이스", "Build guide showcase")}
          >
            {items.map((guide) => {
              const dpsText = fmtCompactStat(guide.keyStats?.dps);
              const ehpText = fmtCompactStat(guide.keyStats?.ehp);
              const lifeText = fmtCompactStat(guide.keyStats?.life);
              const esText = fmtCompactStat(guide.keyStats?.es);
              const baseClassLabel = resolveClassLabel(guide.game, guide.className);
              const ascLabel = guide.ascendancy
                ? translateClass(guide.game, guide.ascendancy).text
                : baseClassLabel;
              const mainSkillLabel = guide.mainSkill
                ? translateGem(guide.game, guide.mainSkill).text
                : "";
              const mainGemRow = gemByName.get(normalizeLookupKey(guide.mainSkill));
              const elementTheme = resolveSkillElementTheme(mainGemRow?.tags, guide.mainSkill);
              const accentRgb = getClassAccentRgb(guide.className);
              const authorInitial = (guide.authorName || "U").trim().charAt(0).toUpperCase();
              const ts = guide.publishedAt ?? guide.updatedAt;
              const supportIcons = (guide.coreSupports ?? []).filter((s) => Boolean(s.iconUrl)).slice(0, 4);
              const uniqueIcons = (guide.coreUniques ?? []).filter((u) => Boolean(u.iconUrl)).slice(0, 4);
              const stageLabels = guide.stageLabels ?? [];
              const omittedStages = Math.max(0, guide.stageCount - stageLabels.length);
              const isCopied = copiedGuideId === guide.guideId;

              return (
                <article
                  key={guide.guideId}
                  className={`gd-showcase-card is-el-${elementTheme.kind} ${gridLayoutClass}`}
                  style={
                    {
                      "--card-accent": accentRgb,
                      "--fx-primary": elementTheme.primaryRgb,
                      "--fx-secondary": elementTheme.secondaryRgb,
                    } as React.CSSProperties
                  }
                >
                  {/* 어센던시 인물(우측 42%) + 인물 뒤편 메인 스킬 속성 FX 합성 */}
                  <ShowcaseArtStage
                    game={guide.game}
                    className={guide.className}
                    ascendancy={guide.ascendancy}
                    assets={treeAssets.data}
                    elementTheme={elementTheme}
                  />

                  <div className="gd-showcase-content">
                    {/* 상단: 주력 젬 소켓(PoE 호버 툴팁) + 아이브로우 메타 + 제목·서브 */}
                    <div className="gd-showcase-header">
                      <BuildVisualAnchor
                        game={guide.game}
                        className={guide.className}
                        classLabel={ascLabel || baseClassLabel}
                        skillName={guide.mainSkill}
                        skillLabel={mainSkillLabel}
                        skillIcon={guide.mainSkillIcon}
                        tooltipPreview={
                          mainGemRow ? (
                            <GuideDbTooltip game={guide.game} category="gems" id={mainGemRow.id} />
                          ) : undefined
                        }
                      />
                      <a
                        href={guideDetailPath(guide.guideId)}
                        className="gd-showcase-title-link"
                        onClick={(e) => openGuide(guide, e)}
                      >
                        <div className="gd-eyebrow-meta">
                          <span className="gd-eyebrow-accent">{ascLabel}</span>
                          {ascLabel && mainSkillLabel && <span className="gd-eyebrow-sep">·</span>}
                          {mainSkillLabel && <span className="gd-eyebrow-skill">{mainSkillLabel}</span>}
                          {guide.patchVersion && (
                            <>
                              <span className="gd-eyebrow-sep">·</span>
                              <span className={`gd-eyebrow-patch ${isOutdatedPatch(guide.patchVersion) ? "is-outdated" : ""}`}>
                                {guide.patchVersion}
                                {isOutdatedPatch(guide.patchVersion) ? ` (${t("이전 패치", "Older")})` : ""}
                              </span>
                            </>
                          )}
                          {ts > 0 && (
                            <>
                              <span className="gd-eyebrow-sep">·</span>
                              <span className="gd-eyebrow-time">{formatRelativeTime(ts, isKo)}</span>
                            </>
                          )}
                          <span className="gd-eyebrow-sep">·</span>
                          <span className="gd-eyebrow-stage">
                            <Layers size={11} aria-hidden="true" />
                            {t(`${guide.stageCount}단계`, `${guide.stageCount} stages`)}
                          </span>
                          {guide.hasVideo && (
                            <span className="gd-eyebrow-video">
                              <Play size={10} aria-hidden="true" />
                              {t("영상", "Video")}
                            </span>
                          )}
                        </div>
                        <h2 className="gd-showcase-title">{guide.title}</h2>
                        {guide.subtitle && <p className="gd-showcase-sub">{guide.subtitle}</p>}
                      </a>
                    </div>

                    {/* 보더리스 인라인 핵심 전투 수치 (사각 박스 대신 헤어라인 구분 타이포그래피) */}
                    {(dpsText || ehpText || lifeText || esText) && (
                      <div className="gd-inline-stats">
                        {dpsText && (
                          <div className="gd-inline-stat is-dps">
                            <span>DPS</span>
                            <strong>{dpsText}</strong>
                          </div>
                        )}
                        {ehpText && (
                          <div className="gd-inline-stat is-ehp">
                            <span>EHP</span>
                            <strong>{ehpText}</strong>
                          </div>
                        )}
                        {lifeText && (
                          <div className="gd-inline-stat is-life">
                            <span>{t("생명", "Life")}</span>
                            <strong>{lifeText}</strong>
                          </div>
                        )}
                        {esText && (
                          <div className="gd-inline-stat is-es">
                            <span>ES</span>
                            <strong>{esText}</strong>
                          </div>
                        )}
                      </div>
                    )}

                    {/* 보더리스 인라인 주력 보조젬 · 핵심 고유 장비 아이콘 (호버 시 정통 PoE 툴팁) */}
                    {(supportIcons.length > 0 || uniqueIcons.length > 0) && (
                      <div className="gd-inline-loadout">
                        {supportIcons.length > 0 && (
                          <div className="gd-loadout-group">
                            <span className="gd-loadout-label">{t("주력 보조", "Supports")}</span>
                            <div className="gd-loadout-icons">
                              {supportIcons.map((sup, idx) => {
                                const supLabel = translateGem(guide.game, sup.name).text;
                                const supRow = gemByName.get(normalizeLookupKey(sup.name));
                                return (
                                  <LoadoutIconTile
                                    key={`sup-${idx}-${sup.name}`}
                                    iconUrl={sup.iconUrl!}
                                    label={supLabel}
                                    fallbackTitle={supLabel}
                                    variant="gem"
                                    tooltipPreview={
                                      supRow ? (
                                        <GuideDbTooltip game={guide.game} category="gems" id={supRow.id} />
                                      ) : undefined
                                    }
                                  />
                                );
                              })}
                            </div>
                          </div>
                        )}
                        {uniqueIcons.length > 0 && (
                          <div className="gd-loadout-group">
                            <span className="gd-loadout-label">{t("핵심 고유", "Core Uniques")}</span>
                            <div className="gd-loadout-icons">
                              {uniqueIcons.map((uniq, idx) => {
                                const uniqLabel = translateItemName(guide.game, uniq.name).text;
                                const uniqRow =
                                  uniqueByName.get(normalizeLookupKey(`${uniq.name}|${uniq.baseName}`)) ??
                                  uniqueByName.get(normalizeLookupKey(uniq.name));
                                return (
                                  <LoadoutIconTile
                                    key={`uniq-${idx}-${uniq.name}`}
                                    iconUrl={uniq.iconUrl!}
                                    label={uniqLabel}
                                    fallbackTitle={uniq.baseName ? `${uniqLabel} (${uniq.baseName})` : uniqLabel}
                                    variant="unique"
                                    tooltipPreview={
                                      uniqRow ? (
                                        <GuideDbTooltip game={guide.game} category="items" id={uniqRow.id} />
                                      ) : undefined
                                    }
                                  />
                                );
                              })}
                            </div>
                          </div>
                        )}
                      </div>
                    )}

                    {/* 미니멀 단계 진행 타임라인 + 태그 */}
                    <div className="gd-showcase-meta-flow">
                      {stageLabels.length > 0 && (
                        <div className="gd-inline-stages" aria-label={t("단계별 진행 구성", "Stage progression")}>
                          {stageLabels.map((st, idx) => {
                            const isLast = idx === stageLabels.length - 1;
                            const showEllipsisBefore = omittedStages > 0 && isLast && idx > 0;
                            return (
                              <React.Fragment key={`st-${idx}-${st.title}`}>
                                {showEllipsisBefore && (
                                  <>
                                    <ChevronRight size={11} className="gd-stage-arrow" aria-hidden="true" />
                                    <span className="gd-stage-more">+{omittedStages}</span>
                                  </>
                                )}
                                {idx > 0 && (
                                  <ChevronRight size={11} className="gd-stage-arrow" aria-hidden="true" />
                                )}
                                <span className="gd-inline-stage-item">
                                  <span className="gd-inline-stage-idx">
                                    {showEllipsisBefore ? guide.stageCount : idx + 1}
                                  </span>
                                  <span className="gd-inline-stage-name">{st.title}</span>
                                  {st.levelRange && (
                                    <span className="gd-inline-stage-lv">{st.levelRange}</span>
                                  )}
                                </span>
                              </React.Fragment>
                            );
                          })}
                        </div>
                      )}

                      {guide.tags.length > 0 && (
                        <div className="gd-inline-tags">
                          {guide.tags.slice(0, 4).map((tag) => (
                            <span key={tag} className="gd-inline-tag">
                              #{formatGuideTag(tag, isKo)}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>

                    {/* 하단 헤어라인 푸터 (작성자 · 지표 · 독립된 공유/열기 액션) */}
                    <div className="gd-showcase-foot">
                      <div className="gd-card-author">
                        {guide.authorAvatarUrl ? (
                          <img
                            src={guide.authorAvatarUrl}
                            alt=""
                            className="gd-author-avatar"
                            referrerPolicy="no-referrer"
                          />
                        ) : (
                          <span className="gd-author-avatar-fallback" aria-hidden="true">
                            {authorInitial}
                          </span>
                        )}
                        <span className="gd-author-name">{guide.authorName}</span>
                        {guide.sourceAuthor?.trim() && (
                          <span
                            className="gd-source-credit-pill"
                            title={
                              guide.sourceUrl?.trim()
                                ? `${guide.sourceAuthor.trim()} (${guide.sourceUrl.trim()})`
                                : guide.sourceAuthor.trim()
                            }
                          >
                            {t(`원작 · ${guide.sourceAuthor.trim()}`, `Credit · ${guide.sourceAuthor.trim()}`)}
                          </span>
                        )}
                        {ts > 0 && (
                          <span className="gd-author-time">· {formatRelativeTime(ts, isKo)}</span>
                        )}
                      </div>

                      <div className="gd-card-foot-right">
                        <div className="gd-card-counters">
                          <span title={t("추천", "Likes")}>
                            <Heart size={12} aria-hidden="true" />
                            {guide.likes.toLocaleString()}
                          </span>
                          <span title={t("조회", "Views")}>
                            <Eye size={12} aria-hidden="true" />
                            {guide.views.toLocaleString()}
                          </span>
                        </div>

                        <div className="gd-card-actions">
                          <button
                            type="button"
                            className={`gd-action-ghost-btn ${isCopied ? "is-copied" : ""}`}
                            onClick={(e) => void handleCopyShareLink(guide.guideId, e)}
                            title={t("공유 링크 복사", "Copy share link")}
                          >
                            {isCopied ? <Check size={12} /> : <Copy size={12} />}
                            <span>{isCopied ? t("복사됨", "Copied") : t("공유", "Share")}</span>
                          </button>
                          <a
                            href={guideDetailPath(guide.guideId)}
                            className="gd-open-link is-primary"
                            onClick={(e) => openGuide(guide, e)}
                          >
                            <span>{t("가이드 보기", "View Guide")}</span>
                            <ArrowRight size={13} aria-hidden="true" />
                          </a>
                        </div>
                      </div>
                    </div>
                  </div>
                </article>
              );
            })}
          </section>
        )}

        {totalPages > 1 && (
          <nav className="gd-pager" aria-label={t("페이지 이동", "Pagination")}>
            <button
              type="button"
              className="gd-btn-secondary"
              disabled={page <= 1}
              onClick={() => updateParams({ page: page > 2 ? String(page - 1) : null })}
            >
              {t("이전", "Prev")}
            </button>
            <span className="gd-pager-info">
              {page} / {totalPages}
            </span>
            <button
              type="button"
              className="gd-btn-secondary"
              disabled={page >= totalPages}
              onClick={() => updateParams({ page: String(page + 1) })}
            >
              {t("다음", "Next")}
            </button>
          </nav>
        )}
      </div>

      {/* 6. 풀블리드 오픈 에디토리얼 푸터 밴드 — 최초 로딩 중 밀림(CLS) 방지를 위해 데이터 응답 후 마운트 */}
      {(!loading || Boolean(data)) && (
        <footer className="gd-editorial-footer" aria-label={t("가이드 작성 안내", "Guide publishing workflow")}>
          <div className="gd-container gd-editorial-footer-inner">
            <div className="gd-footer-lead">
              <div>
                <h2>{t("내 PoB 빌드를 가이드로 공유해 보세요", "Share your PoB build as a live guide")}</h2>
                <p>
                  {t(
                    "현재 PoB 프리셋에서 단계별 트리·장비·스킬 스냅샷을 그대로 연결해 바로 발행할 수 있습니다.",
                    "Capture stage snapshots straight from your PoB presets and publish with live tooltips and tree diff.",
                  )}
                </p>
              </div>
              <button type="button" className="gd-footer-cta" onClick={primaryWriteAction}>
                <PenSquare size={14} aria-hidden="true" />
                <span>{t("가이드 작성하기", "Write a Guide")}</span>
                <ArrowRight size={13} aria-hidden="true" />
              </button>
            </div>

            {items.length <= 2 && (
              <div className="gd-footer-steps">
                <div className="gd-footer-step">
                  <span className="gd-footer-step-num" aria-hidden="true">01</span>
                  <strong>{t("PoB 빌드 열기", "Open a PoB Build")}</strong>
                  <p>{t("공유 코드를 불러오거나 웹 PoB에서 바로 세팅합니다.", "Import a share code or craft directly in Web PoB.")}</p>
                </div>
                <div className="gd-footer-step">
                  <span className="gd-footer-step-num" aria-hidden="true">02</span>
                  <strong>{t("단계별 스냅샷 캡처", "Capture Stage Snapshots")}</strong>
                  <p>{t("액트·맵핑·엔드게임 프리셋을 단계별로 연결해 변경점을 비교합니다.", "Link leveling-to-endgame presets with automatic tree diffs.")}</p>
                </div>
                <div className="gd-footer-step">
                  <span className="gd-footer-step-num" aria-hidden="true">03</span>
                  <strong>{t("발행 및 1클릭 공유", "Publish & Share")}</strong>
                  <p>{t("아이템·젬 실시간 툴팁과 원클릭 PoB 복사 링크가 자동 생성됩니다.", "Live gear/gem tooltips and 1-click PoB fork included.")}</p>
                </div>
              </div>
            )}
          </div>
        </footer>
      )}
    </main>
  );
}
