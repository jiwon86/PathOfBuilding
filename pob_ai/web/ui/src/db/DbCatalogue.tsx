import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Filter, Gem, Grid2X2, Layers, Network, Search, Shield, Table2, X } from "lucide-react";
import { api } from "../api";
import { PobLoadMask } from "../components/PobLoadMask";
import { useI18n } from "../i18n";
import { useGameI18n } from "../gameI18n";
import { applyDocumentSeo } from "../seoMeta";
import type { GameId, TreeAssetManifest } from "../types";
import type { DbBuildBridge } from "./buildBridge";
import { useDbResource, useDbTree } from "./data";
import { DbInspector } from "./DbInspector";
import { ResourceError } from "./DbNotice";
import { DbHoverTooltip, useDbHover } from "./DbHoverTooltip";
import { ChangeBadge } from "./DbChanges";
import { DbTabHeader, sectionTitles } from "./DbTabLayout";
import { catalogueFacets, filterCatalogue, sortCatalogue, type FacetKey } from "./filters";
import { buildRows, facetLabel, type DbListRow } from "./rows";
import { dbPath } from "./route";
import type { DbCategory, DbIndex } from "./types";

const PAGE=48;
const icons={items:Shield,gems:Gem,passives:Network,socketables:Layers};
const viewParams=(params:URLSearchParams)=>{
  const copy=new URLSearchParams(params);
  for(const k of ["variant","ver","lv","qual","slot"])copy.delete(k);
  return copy;
};
function Art({row,category,assets}:{row:DbListRow;category:DbCategory;assets?:TreeAssetManifest}) {
  const Icon=icons[category];
  const key=row.node?.iconKey ?? row.node?.icon;
  const icon=key?assets?.icons[key]:undefined, rect=icon?.active ?? icon?.inactive ?? icon?.connected;
  const sheet=assets && rect ? api.treeAssetSheetUrl(assets,rect.sheet):null;
  return <span className={"db-art art-"+(row.color ?? row.kind).toLowerCase()}>{row.icon?<img loading="lazy" alt="" src={row.icon}/>:
    rect && sheet?<svg aria-hidden="true" width="40" height="40" viewBox={[rect.x,rect.y,rect.w,rect.h].join(" ")}><image href={sheet}/></svg>:<Icon size={21} aria-hidden="true"/>}</span>;
}
interface Props {game:GameId;category:DbCategory;id?:string;params:URLSearchParams;address:string;compact:boolean;
  index?:DbIndex;indexError?:unknown;retryIndex:()=>void;bridge:DbBuildBridge;navigate:(url:string,replace?:boolean)=>void}
export function DbCatalogue({game,category,id,params,address,compact,index,indexError,retryIndex,bridge,navigate}:Props) {
  const {isKo,t}=useI18n(),{packs,translateNode,translateStatLine}=useGameI18n();
  const version=category==="passives" ? id?.match(/^([^:]+):\d+$/)?.[1] ?? params.get("v") ?? undefined : undefined;
  const tree=useDbTree(game,version,category==="passives");
  const atlas=useDbResource<TreeAssetManifest>(tree.data && category==="passives"?[game,tree.data.treeVersion].join("/"):null,()=>api.treeAssetsManifest(game,tree.data!.treeVersion));
  const rows=useMemo(()=>buildRows(category,index,tree.data,packs[game],translateNode),[category,index,tree.data,packs,game,translateNode]);
  const facets=useMemo(()=>catalogueFacets(category,game,rows,params),[category,game,rows,params]);
  const {filtered,counts}=useMemo(()=>filterCatalogue(rows,params),[rows,params]);
  const sort=params.get("sort")??"", table=params.get("view")==="table";
  const sorted=useMemo(()=>sortCatalogue(filtered,sort,isKo),[filtered,sort,isKo]);
  const pages=Math.max(1,Math.ceil(sorted.length/PAGE));
  const page=Math.max(1,Math.min(pages,Number.parseInt(params.get("page")??"1",10)||1));
  const visible=sorted.slice((page-1)*PAGE,page*PAGE);
  const q=params.get("q")??"";
  const [draft,setDraft]=useState(q),[filtersOpen,setFiltersOpen]=useState(false);
  const composing=useRef(false);
  useEffect(()=>{if(!composing.current)setDraft(q);},[q]);
  const hover=useDbHover(game,category,compact,address);
  const list=useRef<HTMLDivElement>(null), last=useRef<{id:string;scroll:number} | null>(null);
  useLayoutEffect(()=>{
    if(id || !last.current || !list.current) return;
    const anchor=list.current.querySelector<HTMLElement>('a[data-id="'+CSS.escape(last.current.id)+'"]');
    if(anchor){list.current.scrollTop=last.current.scroll;anchor.focus({preventScroll:true});last.current=null;}
  },[id,rows]);
  const update=(key:string,value:string)=>{
    const p=new URLSearchParams(params);if(value)p.set(key,value);else p.delete(key);
    if(key!=="page")p.delete("page");if(key==="slotGroup"){p.delete("type");p.delete("defence");}
    hover.clear();last.current=null;list.current?.scrollTo(0,0);
    navigate(dbPath(game,category,id,p),key!=="page");
  };
  const clearFilters=()=>{
    const p=new URLSearchParams(params);
    for(const key of ["q","kind","slotGroup","type","defence","color","tag","ascendancy","material","changed","page"])p.delete(key);
    last.current=null;list.current?.scrollTo(0,0);navigate(dbPath(game,category,id,p),true);
  };
  const activeFilterCount=["kind","slotGroup","type","defence","tag","color","ascendancy","material","changed"].filter(k=>params.has(k)).length;
  const select=(row:DbListRow)=>{
    hover.clear();
    last.current={id:row.id,scroll:list.current?.scrollTop??0};
    if(id!==row.id)navigate(dbPath(game,category,row.id,viewParams(params)));
  };
  const linkProps=(row:DbListRow)=>({
    href:dbPath(game,category,row.id,viewParams(params)),"data-id":row.id,"aria-current":row.id===id?"true" as const:undefined,
    onClick:(e:React.MouseEvent<HTMLAnchorElement>)=>{if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey){hover.clear();return;}e.preventDefault();select(row);},
    onFocus:(e:React.FocusEvent<HTMLAnchorElement>)=>{if(e.currentTarget.matches(":focus-visible")){const r=e.currentTarget.getBoundingClientRect();hover.start(row,{x:r.right,y:r.top});}},onBlur:()=>hover.clearRow(row),
  });
  const pointerProps=(row:DbListRow)=>({
    onPointerEnter:(e:React.PointerEvent)=>{if(e.pointerType!=="touch")hover.start(row,{x:e.clientX,y:e.clientY});},
    onPointerMove:(e:React.PointerEvent)=>hover.move(e.clientX,e.clientY),onPointerLeave:()=>hover.clearRow(row),
  });
  const setOption=(key:string,value:string)=>{
    const p=new URLSearchParams(params);if(value)p.set(key,value);else p.delete(key);navigate(dbPath(game,category,id,p),true);
  };
  const close=()=>{hover.clear();navigate(dbPath(game,category,undefined,viewParams(params)),true);};
  const name=(r:DbListRow)=>(isKo&&r.ko)||r.name;
  const subtype=(r:DbListRow)=>(isKo&&r.subKo)||r.sub||"";
  const secondary=(r:DbListRow)=>isKo&&r.ko&&r.ko!==r.name?r.name:subtype(r);
  const selected=useMemo(()=>id?rows.find(r=>r.id===id || (category==="passives" && r.node && String(r.node.id)===id)):undefined,[rows,id,category]);
  const { lang } = useI18n();
  useEffect(()=>{
    // 상세 URL(id 존재)인데 색인/트리가 아직 로딩 전이거나 미존재(404)인 경우
    // 서버 SSR이 내려준 상세 canonical·title·noindex를 카테고리 목록 메타로 덮어쓰지 않는다.
    if (id && !selected) return;
    const gKo = game === "poe2" ? "패스 오브 엑자일 2" : "패스 오브 엑자일 1";
    const gEn = game === "poe2" ? "Path of Exile 2" : "Path of Exile 1";
    const secLabel = sectionTitles[category][isKo ? 0 : 1];
    if (selected) {
      const dispKo = selected.ko && selected.ko !== selected.name ? `${selected.ko} (${selected.name})` : selected.name;
      const dispEn = selected.ko && selected.ko !== selected.name ? `${selected.name} (${selected.ko})` : selected.name;
      const seoId = category === "passives" && selected.node ? String(selected.node.id) : selected.id;
      applyDocumentSeo({
        title: isKo ? `${dispKo} — ${gKo} ${secLabel} DB | POB AGENT` : `${dispEn} — ${gEn} ${secLabel} | POB AGENT DB`,
        description: selected.lines.slice(0, 3).join(" · ") || `${dispEn} (${gEn})`,
        canonicalPath: `/db/${game}/${category}/${encodeURIComponent(seoId)}`,
        lang,
      });
    } else {
      applyDocumentSeo({
        title: isKo ? `${gKo} ${secLabel} DB | POB AGENT` : `${gEn} ${secLabel} Database | POB AGENT`,
        description: isKo
          ? `${gKo} ${secLabel} 한글·영문 통합 도감 — 능력치, 요구 조건, 패치 변경 이력 검색.`
          : `${gEn} ${secLabel} database with stats, requirements, Korean/English names, and patch history.`,
        canonicalPath: `/db/${game}/${category}`,
        lang,
      });
    }
  },[game,category,id,selected,isKo,lang]);
  const count=(key:FacetKey,v:string)=>counts.get(key)?.get(v)??0;
  const sourceError=category==="passives"?tree.error:indexError, loaded=category==="passives"?!!tree.data:!!index;
  const title=sectionTitles[category][isKo?0:1];
  const cardBadges=(r:DbListRow)=><>{r.latest&&<ChangeBadge direction={r.latest}/>}
    {r.legacy&&<span className="db-badge change-legacy">{t("변경 이력","Change history")}</span>}</>;
  const visibleTags=useMemo(()=>category==="gems"?[...new Set(rows.flatMap(r=>r.tags))].sort():[],[category,rows]);
  return <div className="db-body"><section className="db-list-pane" aria-label={t("DB 목록","DB catalogue")}>
    <DbTabHeader game={game} category={category} version={category==="passives"?tree.data?.treeVersion:index?.treeVersion}>
      <div className="db-search-bar"><label className="db-search"><Search size={16}/><input type="search" value={draft} aria-label={t("한글·영문 검색","Search Korean or English")}
        placeholder={t("이름·유형·효과로 검색","Search names, types and effects")} onCompositionStart={()=>{composing.current=true;}}
        onCompositionEnd={e=>{composing.current=false;setDraft(e.currentTarget.value);if(e.currentTarget.value!==q)update("q",e.currentTarget.value);}}
        onChange={e=>{setDraft(e.target.value);if(!composing.current&&e.target.value!==q)update("q",e.target.value);}}/></label>
        <button className="db-filter-toggle" aria-expanded={filtersOpen} onClick={()=>setFiltersOpen(!filtersOpen)}><Filter size={15}/>{t("필터","Filters")}{activeFilterCount? " "+activeFilterCount:""}</button></div>
      <div className={"db-facet-panel"+(filtersOpen?" expanded":"")}>
        {facets.map(f=>f.select?<label className="db-facet-select" key={f.key}>{isKo?f.ko:f.en}
          <select value={params.get(f.key)??""} onChange={e=>update(f.key,e.target.value)}><option value="">{t("전체","All")} ({count(f.key,"")})</option>
            {f.options.map(v=><option key={v} value={v}>{facetLabel(f.key,v,game,isKo,packs[game]?.classes)} ({count(f.key,v)})</option>)}</select></label>:
          <div className="db-facet" key={f.key} role="group" aria-label={isKo?f.ko:f.en}><strong>{isKo?f.ko:f.en}</strong><div className="db-chips">
            {["",...f.options].map(v=><button key={v} className={"db-chip"+(f.key==="color"?" color-"+v:"")} aria-pressed={(params.get(f.key)??"")===v}
              disabled={!!v && loaded && count(f.key,v)===0 && params.get(f.key)!==v} onClick={()=>update(f.key,params.get(f.key)===v?"":v)}>
              {v?facetLabel(f.key,v,game,isKo,packs[game]?.classes):t("전체","All")} <b>{count(f.key,v).toLocaleString()}</b></button>)}
            {f.key==="tag"&&<select aria-label={t("전체 태그","All tags")} value={params.get("tag")??""} onChange={e=>update("tag",e.target.value)}>
              <option value="">{t("태그 더 보기","More tags")}</option>{visibleTags.map(v=><option key={v} value={v}>{facetLabel("tag",v,game,isKo)} ({count("tag",v)})</option>)}</select>}
          </div></div>)}
      </div>
    </DbTabHeader>
    <div className="db-results-head"><span aria-live="polite">{loaded?filtered.length.toLocaleString()+" "+t("개","results"):"…"}</span>
      {(category==="items"||count("changed","1")>0)&&<button className="db-history-toggle" aria-pressed={params.get("changed")==="1"} onClick={()=>update("changed",params.has("changed")?"":"1")}>{t("변경 이력 있음","Has history")} <b>{count("changed","1")}</b></button>}
      {(activeFilterCount>0||q)&&<button className="db-reset" onClick={clearFilters}>{t("초기화","Reset")}</button>}
      <div className="db-view-tools"><select aria-label={t("정렬","Sort")} value={sort} onChange={e=>update("sort",e.target.value)}>
        <option value="">{t("기본순","Default order")}</option>{category!=="passives"&&<><option value="level-asc">{t("요구 레벨 ↑","Required level ↑")}</option><option value="level-desc">{t("요구 레벨 ↓","Required level ↓")}</option></>}
        <option value="name">{t("이름순","Name")}</option>{category!=="passives"&&<option value="change">{t("변경됨 우선","Changed first")}</option>}</select>
        <button aria-label={t("그리드","Grid")} aria-pressed={!table} onClick={()=>update("view","")}><Grid2X2 size={16}/></button>
        <button aria-label={t("표","Table")} aria-pressed={table} onClick={()=>update("view","table")}><Table2 size={16}/></button></div>
    </div>
    <div className="db-results" ref={list} onScroll={hover.clear}>
      {sourceError!=null?<ResourceError cause={sourceError} retry={category==="passives"?tree.retry:retryIndex}/>:!loaded?<PobLoadMask variant="section" label={t("DB 목록을 불러오는 중…","Loading DB entries…")}/>:
       !visible.length?<div className="db-notice">{t("조건에 맞는 항목이 없습니다.","No entries match these filters.")} <button onClick={clearFilters}>{t("필터 초기화","Reset filters")}</button></div>:
       table ? <table className="db-catalog-table"><thead><tr><th>{t("이름","Name")}</th><th>{t("유형","Type")}</th><th>{t("요구 Lv","Req. Lv")}</th><th>{t("이력","History")}</th></tr></thead>
        <tbody>{visible.map(r=><tr key={r.id} {...pointerProps(r)} className={id===r.id?"selected":""} onClick={e=>{if(!(e.target as Element).closest("a")&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey)select(r);}}>
          <td><a className="db-table-entry" {...linkProps(r)}><Art row={r} category={category} assets={atlas.data}/><span><strong>{name(r)}</strong><small>{secondary(r)}</small></span></a></td>
          <td>{facetLabel("kind",r.type??r.kind,game,isKo)}</td><td>{r.level??"—"}</td><td>{cardBadges(r)}</td></tr>)}</tbody></table>:
       <div className="db-grid">{visible.map(r=><a key={r.id} className={"db-card kind-"+r.kind.toLowerCase()} {...linkProps(r)} {...pointerProps(r)}>
          <div className="db-card-head"><Art row={r} category={category} assets={atlas.data}/><span className="db-card-names"><strong>{name(r)}</strong>{secondary(r)&&<small>{secondary(r)}</small>}</span></div>
          <div className="db-card-meta"><span>{(category==="items" && subtype(r)) || facetLabel("kind",r.kind,game,isKo)}</span>{r.level!=null&&<span>Lv. {r.level}</span>}</div>
          {r.lines.length>0&&<div className="db-card-summary">{r.lines.slice(0,2).map((s,i)=><p key={i}>{isKo?translateStatLine(game,s).text:s}</p>)}</div>}
          {(r.latest||r.legacy)&&<div className="db-card-badges">{cardBadges(r)}</div>}</a>)}</div>}
    </div>
    <div className="db-pager"><small>{loaded&&sorted.length>0?(page-1)*PAGE+1+"–"+Math.min(page*PAGE,sorted.length)+" / "+sorted.length.toLocaleString():""}</small>
      <button disabled={page<=1} aria-label={t("이전 페이지","Previous page")} onClick={()=>update("page",String(page-1))}><ChevronLeft size={16}/></button>
      <label><select aria-label={t("페이지","Page")} value={page} onChange={e=>update("page",e.target.value)}>{Array.from({length:pages},(_,i)=><option key={i+1} value={i+1}>{i+1} / {pages}</option>)}</select></label>
      <button disabled={page>=pages} aria-label={t("다음 페이지","Next page")} onClick={()=>update("page",String(page+1))}><ChevronRight size={16}/></button></div>
  </section>
  {id && <section className="db-detail-pane" aria-label={t("상세 정보","Entry details")} key={id}>
    <header className="db-detail-head"><div><small>{game==="poe1"?"PoE 1":"PoE 2"} · {title}</small><h2>{selected?name(selected):title}</h2></div>
      <button aria-label={t("목록으로","Back to list")} onClick={close}><X size={16}/><span>{t("닫기","Close")}</span></button></header>
    {category==="passives" && tree.error!=null ? <ResourceError cause={tree.error} retry={tree.retry}/> :
      category==="passives" && !tree.data?<PobLoadMask variant="compact" label={t("패시브 트리를 불러오는 중…","Loading passive tree…")}/>:
      <DbInspector game={game} category={category} id={id} pinned params={params} index={index} tree={tree.data} assets={atlas.data}
        assetError={atlas.error} retryAssets={atlas.retry} bridge={bridge} setOption={setOption}/>}
  </section>}
  {hover.preview && !compact && <DbHoverTooltip key={hover.preview.row.id} preview={hover.preview} game={game} category={category} assets={atlas.data} state={bridge.state} treeVersion={tree.data?.treeVersion}/>}
  </div>;
}
