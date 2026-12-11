import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, BookOpen, ChevronLeft, ChevronRight, Gem, Layers, Network, Search, Shield, X } from "lucide-react";
import { BRAND_NAME, BRAND_STAGE } from "../brand";
import { useI18n, LangToggle } from "../i18n";
import { useGameI18n } from "../gameI18n";
import { PoeBrandEmblem } from "../components/PoeIcons";
import { usePoeKeywords } from "../components/PoeKeywords";
import type { GameId } from "../types";
import type { DbBuildBridge } from "./buildBridge";
import { dbCategories, dbPath, parseDbRoute } from "./route";
import { indexPath, readIndex, useDbResource, useDbTree } from "./data";
import { buildRows, facetLabel, type DbListRow } from "./rows";
import { DbInspector, ResourceError } from "./DbInspector";
import { useCompactWorkspace } from "../components/TabDetailSurface";
import "./db.css";

const PAGE = 50;
const titles = {items: ["장비", "Items"], gems: ["스킬 젬", "Skill gems"], passives: ["패시브", "Passives"], socketables: ["룬·주얼", "Socketables"]} as const;
const icons = { items: Shield, gems: Gem, passives: Network, socketables: Layers };
const facetValues = (row: DbListRow, key: string): readonly string[] => {
  if (key === "kind") return [row.kind];
  if (key === "slot") return row.slots;
  if (key === "color") return row.color ? [row.color] : [];
  if (key === "material") return row.materials;
  return row.tags;
};
const withoutOptions = (p: URLSearchParams) => {
  const clean = new URLSearchParams(p);
  for (const k of ["variant", "lv", "qual", "slot", "sid", "pob", "build"]) clean.delete(k);
  return clean;
};
interface Props {
  address: string; defaultGame: GameId; navigate: (url: string, replace?: boolean) => void;
  onExit: () => void; hasReturn: boolean; bridge: DbBuildBridge;
}
export default function DbWorkspace({ address, defaultGame, navigate, onExit, hasReturn, bridge }: Props) {
  const { isKo, t } = useI18n();
  const { ensurePack, packs, translateNode } = useGameI18n();
  const { ensureKeywords, closeAll } = usePoeKeywords();
  const route = useMemo(() => parseDbRoute(address, defaultGame), [address, defaultGame]);
  const { game, category, id, params } = route;
  const compact = useCompactWorkspace();
  const idx = useDbResource(route.invalid ? null : indexPath(game), signal => readIndex(game, signal));
  const passiveKey = category === "passives" ? id?.match(/^([^:]+):(\d+)$/) : null;
  const version = passiveKey?.[1] ?? (category === "passives" ? params.get("v") ?? undefined : undefined);
  const tree = useDbTree(game, version, category === "passives" && !route.invalid);
  const resource = category === "passives" ? tree : idx;
  useEffect(() => { if (!route.invalid) { void ensurePack(game); if (game === "poe2") ensureKeywords(game); } }, [game, route.invalid, ensurePack, ensureKeywords]);
  useEffect(() => { closeAll(); }, [game, category, id, closeAll]);
  const rows = useMemo(() => buildRows(category, idx.data, tree.data, packs[game], translateNode),
    [category, idx.data, tree.data, packs, game, translateNode]);
  const facetDefs = useMemo(() => {
    const names = category === "items" ? ["kind", "slot", "tag"] : category === "gems" ? ["kind", "color", "tag"] :
      category === "passives" ? ["kind", "tag", "material"] : ["kind", "slot"];
    return names.map(key => ({ key, param: key === "slot" ? "slotGroup" : key,
      values: [...new Set(rows.flatMap(row => [...facetValues(row, key)]))].filter(Boolean).sort((a,b) => a.localeCompare(b)) }));
  }, [category, rows]);
  const labels: Record<string, string> = { kind: t("종류", "Type"), slot: t("부위", "Slot"), color: t("색상", "Color"), tag: t("태그", "Tag"), material: t("주입 재료", "Anoint material") };
  const query = params.get("q") ?? "";
  const [draft, setDraft] = useState(query);
  const composing = useRef(false);
  useEffect(() => { if (!composing.current) setDraft(query); }, [query]);
  const [hovered, setHovered] = useState<string>();
  const timer = useRef<number | undefined>(undefined);
  const list = useRef<HTMLDivElement>(null);
  const returnFocus = useRef<{ id: string; category: string; scroll: number } | null>(null);
  const cancelPreview = () => { window.clearTimeout(timer.current); setHovered(undefined); };
  useEffect(() => {
    cancelPreview();
    return () => window.clearTimeout(timer.current);
  }, [address]);
  useLayoutEffect(() => {
    const pending = returnFocus.current;
    if (id || !pending || pending.category !== category || !list.current) return;
    const row = list.current.querySelector<HTMLElement>('[data-id="' + CSS.escape(pending.id) + '"]');
    if (!row) return;
    list.current.scrollTop = pending.scroll;
    row.focus({ preventScroll: true });
    returnFocus.current = null;
  }, [id, category, rows]);
  const preview = (key: string) => {
    window.clearTimeout(timer.current);
    if (!compact && !id) timer.current = window.setTimeout(() => setHovered(key), 150);
  };
  const filter = (key: string, value: string) => {
    const p = withoutOptions(params);
    if (value) p.set(key, value); else p.delete(key);
    if (key !== "page") p.delete("page");
    returnFocus.current = null;
    list.current?.scrollTo(0, 0);
    navigate(dbPath(game, category, undefined, p), key !== "page");
  };
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const filtered = useMemo(() => rows.filter(row => words.every(s => row.text.includes(s)) &&
    facetDefs.every(f => !params.get(f.param) || facetValues(row, f.key).includes(params.get(f.param)!))), [rows, query, facetDefs, params]);
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE));
  const page = Math.max(1, Math.min(pages, Number.parseInt(params.get("page") ?? "1",10) || 1));
  const visible = filtered.slice((page - 1) * PAGE, page * PAGE);
  const chosen = id ?? (!compact ? hovered : undefined);
  const chosenRow = useMemo(() => chosen ? rows.find(r => r.id === chosen) : undefined, [rows, chosen]);
  const select = (row: DbListRow) => {
    returnFocus.current = { id: row.id, category, scroll: list.current?.scrollTop ?? 0 };
    navigate(dbPath(game, category, row.id, withoutOptions(params)));
  };
  const showList = () => navigate(dbPath(game, category, undefined, withoutOptions(params)), true);
  const setOption = (key: string, value: string) => {
    const p = new URLSearchParams(params);
    if (value) p.set(key, value); else p.delete(key);
    navigate(dbPath(game, category, id, p), true);
  };
  const label = (row: DbListRow) => (isKo && row.ko) || row.name;
  const tabTitle = t(titles[category][0], titles[category][1]);
  const CatIcon = icons[category];
  return <main className={"db-workspace" + (id ? " has-selection" : "")} aria-label="POB AGENT DB">
    <header className="db-header">
      <button
        type="button"
        className="db-brand"
        onClick={onExit}
        title={hasReturn ? t("빌드로 돌아가기", "Return to build") : t("홈으로", "Home")}
      >
        <PoeBrandEmblem size={18} className="index-brand-emblem" />
        <span className="index-brand-wordmark">{BRAND_NAME}</span>
        <span className="brand-beta-badge is-compact">{BRAND_STAGE}</span>
        <span className="db-brand-sep" aria-hidden="true" />
        <span className="db-brand-tag">DB</span>
      </button>
      <div className="db-head-actions">
        <LangToggle />
        <button type="button" className="db-exit-btn" onClick={onExit}>
          <ArrowLeft size={14} />
          <span>{hasReturn ? t("빌드로", "Build") : t("홈으로", "Home")}</span>
        </button>
      </div>
    </header>
    {route.invalid ? <div className="db-notice" role="alert">{t("존재하지 않는 DB 주소입니다.", "Unknown DB address.")} <button onClick={() => navigate(dbPath(defaultGame, "items"), true)}>{t("DB 목록", "Browse DB")}</button></div> :
    <div className="db-body"><section className="db-list-pane" aria-label={t("DB 목록", "DB list")}>
      <div className="db-controls"><div className="db-game"><span>{t("게임", "Game")}</span>
        {(["poe2","poe1"] as const).map(g => <button key={g} aria-pressed={g === game} onClick={() => { if (g !== game) navigate(dbPath(g, category)); }}>{g === "poe1" ? "PoE 1" : "PoE 2"}</button>)}</div>
        <nav className="db-cats" aria-label={t("DB 분류", "DB categories")}>{dbCategories.map(c => {
          const Icon = icons[c]; return <a key={c} href={dbPath(game,c)} aria-current={category === c ? "page" : undefined}
            onClick={e => { if (!e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey) { e.preventDefault(); navigate(dbPath(game,c)); } }}>
            <Icon size={16}/>{t(titles[c][0], titles[c][1])}</a>;
        })}</nav>
        <div className="db-search"><Search size={16}/><input type="search" aria-label={t("한글·영문 검색", "Search Korean or English")}
          placeholder={t("한글·영문으로 검색", "Search in Korean or English")} value={draft}
          onCompositionStart={() => { composing.current = true; }} onCompositionEnd={e => { composing.current = false; const v = e.currentTarget.value; setDraft(v); if (v !== query) filter("q",v); }}
          onChange={e => { const v = e.target.value; setDraft(v); if (!composing.current && v !== query) filter("q",v); }}/></div>
        <div className="db-filters">{facetDefs.map(f => <label key={f.key}>{labels[f.key]}<select aria-label={labels[f.key]}
          value={params.get(f.param) ?? ""} onChange={e => filter(f.param,e.target.value)}>
          <option value="">{t("전체", "All")}</option>{f.values.map(v => <option key={v} value={v}>{facetLabel(f.key,v,game,isKo)}</option>)}</select></label>)}</div>
      </div>
      <div className="db-results-head"><strong>{tabTitle}</strong>{!resource.loading && resource.error == null && <span>{filtered.length.toLocaleString()} {t("개", "results")}</span>}</div>
      <div className="db-results" ref={list} onMouseLeave={cancelPreview}>
        {resource.loading ? <p className="db-notice" role="status">{t("목록 로딩 중…", "Loading entries…")}</p> : resource.error != null ?
          <ResourceError cause={resource.error} retry={resource.retry}/> : visible.length === 0 ?
          <p className="db-notice">{t("조건에 맞는 항목이 없습니다.", "No entries match these filters.")}</p> :
          visible.map(row => <a className="db-row" key={row.id} data-id={row.id} aria-current={row.id === id ? "true" : undefined}
            href={dbPath(game,category,row.id,withoutOptions(params))} onFocus={() => preview(row.id)} onMouseEnter={() => preview(row.id)}
            onBlur={cancelPreview} onClick={e => { if (!(e.ctrlKey || e.metaKey || e.shiftKey || e.altKey)) { e.preventDefault(); select(row); } }}>
            <span className="db-row-art">{row.icon ? <img loading="lazy" src={row.icon} alt=""/> : <CatIcon size={15}/>}</span>
            <span className="db-row-copy"><strong>{label(row)}</strong><small>{[isKo && row.ko && row.name !== row.ko ? row.name : "", (isKo && row.subKo) || row.sub].filter(Boolean).join(" · ")}</small></span>
            <span className="db-row-kind">{facetLabel("kind", row.kind, game, isKo)}</span></a>)}
      </div>
      <div className="db-pager"><small>{idx.data?.pobVersion ? "PoB " + idx.data.pobVersion : "PoB"}{(tree.data?.treeVersion ?? idx.data?.treeVersion) && " · " + (tree.data?.treeVersion ?? idx.data?.treeVersion)}</small>
        <button aria-label={t("이전 페이지", "Previous page")} disabled={page === 1} onClick={() => filter("page",String(page-1))}><ChevronLeft size={16}/></button>
        <span>{page} / {pages}</span><button aria-label={t("다음 페이지", "Next page")} disabled={page === pages} onClick={() => filter("page",String(page+1))}><ChevronRight size={16}/></button></div>
    </section>
    <section className="db-detail-pane" aria-label={t("상세 정보", "Entry details")} key={game + "/" + category + "/" + (chosen ?? "")}>
      {chosen ? <><header className="db-detail-head"><div><small>{game === "poe1" ? "PoE 1" : "PoE 2"} · {tabTitle}{!id && " · " + t("미리보기", "Preview")}</small>
        <h2>{chosenRow ? label(chosenRow) : tabTitle}</h2></div>{id && <button onClick={showList} aria-label={t("목록으로", "Back to list")}><X size={15}/>{t("목록", "List")}</button>}</header>
        {category === "passives" && resource.error != null ? <ResourceError cause={resource.error} retry={resource.retry}/> :
          category === "passives" && !tree.data ? <p className="db-notice" role="status">{t("트리 로딩 중…", "Loading tree…")}</p> :
          <DbInspector game={game} category={category} id={chosen} pinned={Boolean(id)} params={params} index={idx.data}
            tree={tree.data} bridge={bridge} setOption={setOption}/>}</> :
        <div className="db-empty"><BookOpen size={32}/><h2>{t("항목을 선택하세요", "Select an entry")}</h2><p>{t("목록에서 원본 PoB 수치와 빌드에 적용할 수 있는 옵션을 확인하세요.", "Browse source PoB stats and options for your build.")}</p></div>}
    </section></div>}
  </main>;
}
