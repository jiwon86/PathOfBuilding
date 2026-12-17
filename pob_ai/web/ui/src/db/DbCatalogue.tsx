import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Filter, Gem, Grid2X2, Layers, Network, Search, Shield, Table2, X } from "lucide-react";
import { api } from "../api";
import { PobLoadMask } from "../components/PobLoadMask";
import { useI18n } from "../i18n";
import { useGameI18n } from "../gameI18n";
import { applyDocumentSeo, isValidJaSeoText } from "../seoMeta";
import type { GameId, TreeAssetManifest } from "../types";
import type { DbBuildBridge } from "./buildBridge";
import { useDbResource, useDbTree } from "./data";
import { DbInspector } from "./DbInspector";
import { ResourceError } from "./DbNotice";
import { DbHoverTooltip, useDbHover } from "./DbHoverTooltip";
import { ChangeBadge } from "./DbChanges";
import { DbTabHeader, sectionTitleKeys, sectionTitles } from "./DbTabLayout";
import { catalogueFacets, facetTitle, filterCatalogue, sortCatalogue, type FacetKey } from "./filters";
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
  const {isKo,lang,tKey}=useI18n(),{packs,translateNode,translateStatLine}=useGameI18n();
  const isJaPoe2 = lang === "ja" && game === "poe2";
  const useLocalizedStats = isKo || isJaPoe2;
  const version=category==="passives" ? id?.match(/^([^:]+):\d+$/)?.[1] ?? params.get("v") ?? undefined : undefined;
  const tree=useDbTree(game,version,category==="passives");
  const atlas=useDbResource<TreeAssetManifest>(tree.data && category==="passives"?[game,tree.data.treeVersion].join("/"):null,()=>api.treeAssetsManifest(game,tree.data!.treeVersion));
  const rows=useMemo(()=>buildRows(category,index,tree.data,packs[game],translateNode,lang),[category,index,tree.data,packs,game,translateNode,lang]);
  const facets=useMemo(()=>catalogueFacets(category,game,rows,params),[category,game,rows,params]);
  const {filtered,counts}=useMemo(()=>filterCatalogue(rows,params,lang),[rows,params,lang]);
  const sort=params.get("sort")??"", table=params.get("view")==="table";
  const sorted=useMemo(()=>sortCatalogue(filtered,sort,isJaPoe2 ? "ja" : isKo),[filtered,sort,isJaPoe2,isKo]);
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
  const name=(r:DbListRow)=>(isJaPoe2&&r.localized)||(isKo&&r.ko)||r.name;
  const subtype=(r:DbListRow)=>(isJaPoe2&&r.subLocalized)||(isKo&&r.subKo)||r.sub||"";
  const secondary=(r:DbListRow)=>isJaPoe2&&r.localized&&r.localized!==r.name?r.name:isKo&&r.ko&&r.ko!==r.name?r.name:subtype(r);
  const selected=useMemo(()=>id?rows.find(r=>r.id===id || (category==="passives" && r.node && String(r.node.id)===id)):undefined,[rows,id,category]);
  const jaPackReady = packs[game]?.lang === "ja";
  useEffect(()=>{
    // 상세 URL(id 존재)인데 색인/트리가 아직 로딩 전이거나 미존재(404)인 경우,
    // 또는 PoE 2 일본어 사전 로딩 전에는 서버 SSR이 내려준 상세 canonical·title·hreflang을 덮어쓰지 않는다.
    if (id && (!selected || (isJaPoe2 && !jaPackReady))) return;
    const gKo = game === "poe2" ? "패스 오브 엑자일 2" : "패스 오브 엑자일 1";
    const gEn = game === "poe2" ? "Path of Exile 2" : "Path of Exile 1";
    const secLabel = tKey(sectionTitleKeys[category], sectionTitles[category][1]);
    const rawPath = address.split("?")[0].replace(/\/+$/, "") || "/";
    if (selected) {
      const dispKo = selected.ko && selected.ko !== selected.name ? `${selected.ko} (${selected.name})` : selected.name;
      const dispJa = selected.localized && selected.localized !== selected.name ? `${selected.localized} (${selected.name})` : selected.name;
      const dispEn = lang === "en" && selected.ko && selected.ko !== selected.name ? `${selected.name} (${selected.ko})` : selected.name;
      const seoId = category === "passives" && selected.node ? String(selected.node.id) : selected.id;
      // PoE 2에서 실제 일본어 번역명(일본어 문자 포함·영문과 상이·미치환 토큰 없음)이 존재하는 상세 항목에만 한정 SEO 대상에 ja를 포함한다.
      const hasJaDetail = game === "poe2" && isJaPoe2 && isValidJaSeoText(selected.localized, selected.name);
      const availableSeoLocales = hasJaDetail ? (["en", "ko", "ja"] as const) : (["en", "ko"] as const);
      // EN/KO 뷰에서는 일본어 사전을 추가 요청하지 않으므로 동일 경로 초기 SSR이 내려준 hreflang="ja"를 유지한다.
      const preserveExistingLocales = game === "poe2" && !isJaPoe2 ? (["ja"] as const) : undefined;
      const jaDescLines = isJaPoe2 && hasJaDetail
        ? selected.lines
            .slice(0, 3)
            .map((line) => translateStatLine(game, line))
            .filter((tr) => tr.origin === "official" && isValidJaSeoText(tr.text, tr.original))
            .map((tr) => tr.text)
        : [];
      const jaDetailDesc =
        jaDescLines.length > 0
          ? `${gEn}の${secLabel}「${dispJa}」— ${jaDescLines.join(" · ")}`
          : `${gEn}の${secLabel}「${dispJa}」の性能と効果を確認できます。`;
      applyDocumentSeo({
        title: isKo
          ? `${dispKo} — ${gKo} ${secLabel} DB | POB AGENT`
          : isJaPoe2
            ? hasJaDetail
              ? `${dispJa} — ${gEn} ${secLabel} DB | POB AGENT`
              : `${selected.name} — ${gEn} ${secLabel} | POB AGENT DB`
            : `${dispEn} — ${gEn} ${secLabel} | POB AGENT DB`,
        description: isJaPoe2
          ? hasJaDetail
            ? jaDetailDesc
            : `${selected.name} (${gEn})`
          : selected.lines.slice(0, 3).join(" · ") || `${dispEn} (${gEn})`,
        canonicalPath: `/db/${game}/${category}/${encodeURIComponent(seoId)}`,
        lang,
        availableSeoLocales,
        preserveExistingLocales,
      });
    } else {
      // /db 및 /db/poe2 단축 경로는 SSR(db_seo.py)과 동일하게 EN/KO 기본만 유지하고, 명시적 PoE 2 카테고리 경로만 JA 한정 SEO를 허용한다.
      const isRootDb = rawPath === "/db";
      const isExplicitPoe2Category = rawPath === `/db/poe2/${category}`;
      const availableSeoLocales = isExplicitPoe2Category ? (["en", "ko", "ja"] as const) : (["en", "ko"] as const);
      applyDocumentSeo({
        title: isKo
          ? `${gKo} ${secLabel} DB | POB AGENT`
          : isJaPoe2 && isExplicitPoe2Category
            ? `${gEn} ${secLabel} DB | POB AGENT`
            : `${gEn} ${secLabel} Database | POB AGENT`,
        description: isKo
          ? `${gKo} ${secLabel} 한글·영문 통합 DB — 능력치, 요구 조건, 패치 변경 이력 검색.`
          : isJaPoe2 && isExplicitPoe2Category
            ? `${gEn} ${secLabel} データベース — ステータス・装備条件・パッチ履歴を検索。`
            : `${gEn} ${secLabel} database with stats, requirements, Korean/English names, and patch history.`,
        canonicalPath: isRootDb ? "/db" : `/db/${game}/${category}`,
        lang,
        availableSeoLocales,
      });
    }
  },[address,game,category,id,selected,isKo,isJaPoe2,jaPackReady,lang,tKey,translateStatLine]);
  const count=(key:FacetKey,v:string)=>counts.get(key)?.get(v)??0;
  const sourceError=category==="passives"?tree.error:indexError, loaded=category==="passives"?!!tree.data:!!index;
  const title=tKey(sectionTitleKeys[category], sectionTitles[category][1]);
  const facetLang = isJaPoe2 ? "ja" : isKo ? "ko" : "en";
  // ja.ui ON · ja.db OFF 조합에서 한국어 팩의 classes가 일본어 패싯으로 새지 않도록 팩 언어를 일치시킨다.
  const activePackClasses =
    packs[game]?.lang === (isJaPoe2 ? "ja" : "ko") ? packs[game]?.classes : undefined;
  const cardBadges=(r:DbListRow)=><>{r.latest&&<ChangeBadge direction={r.latest}/>}
    {r.legacy&&<span className="db-badge change-legacy">{tKey("db.badge.changeHistory","Change history")}</span>}
    {(r.modPoolCount??0)>0&&<span className="db-badge mod-pool-badge">{tKey("db.badge.randomMods","Random mods")} {r.modPoolCount!.toLocaleString()}</span>}</>;
  const visibleTags=useMemo(()=>category==="gems"?[...new Set(rows.flatMap(r=>r.tags))].sort():[],[category,rows]);
  return <div className="db-body"><section className="db-list-pane" aria-label={tKey("db.catalogue.aria","DB catalogue")}>
    <DbTabHeader game={game} category={category} version={category==="passives"?tree.data?.treeVersion:index?.treeVersion}>
      <div className="db-search-bar"><label className="db-search"><Search size={16}/><input type="search" value={draft} aria-label={tKey("db.search.aria","Search database")}
        placeholder={tKey("db.search.placeholder","Search names, types and effects")} onCompositionStart={()=>{composing.current=true;}}
        onCompositionEnd={e=>{composing.current=false;setDraft(e.currentTarget.value);if(e.currentTarget.value!==q)update("q",e.currentTarget.value);}}
        onChange={e=>{setDraft(e.target.value);if(!composing.current&&e.target.value!==q)update("q",e.target.value);}}/></label>
        <button className="db-filter-toggle" aria-expanded={filtersOpen} onClick={()=>setFiltersOpen(!filtersOpen)}><Filter size={15}/>{tKey("db.filters","Filters")}{activeFilterCount? " "+activeFilterCount:""}</button></div>
      <div className={"db-facet-panel"+(filtersOpen?" expanded":"")}>
        {facets.map(f=>f.select?<label className="db-facet-select" key={f.key}>{facetTitle(f,facetLang)}
          <select value={params.get(f.key)??""} onChange={e=>update(f.key,e.target.value)}><option value="">{tKey("common.all","All")} ({count(f.key,"")})</option>
            {f.options.map(v=><option key={v} value={v}>{facetLabel(f.key,v,game,facetLang,activePackClasses)} ({count(f.key,v)})</option>)}</select></label>:
          <div className="db-facet" key={f.key} role="group" aria-label={facetTitle(f,facetLang)}><strong>{facetTitle(f,facetLang)}</strong><div className="db-chips">
            {["",...f.options].map(v=><button key={v} className={"db-chip"+(f.key==="color"?" color-"+v:"")} aria-pressed={(params.get(f.key)??"")===v}
              disabled={!!v && loaded && count(f.key,v)===0 && params.get(f.key)!==v} onClick={()=>update(f.key,params.get(f.key)===v?"":v)}>
              {v?facetLabel(f.key,v,game,facetLang,activePackClasses):tKey("common.all","All")} <b>{count(f.key,v).toLocaleString()}</b></button>)}
            {f.key==="tag"&&<select aria-label={tKey("db.allTags","All tags")} value={params.get("tag")??""} onChange={e=>update("tag",e.target.value)}>
              <option value="">{tKey("db.moreTags","More tags")}</option>{visibleTags.map(v=><option key={v} value={v}>{facetLabel("tag",v,game,facetLang)} ({count("tag",v)})</option>)}</select>}
          </div></div>)}
      </div>
    </DbTabHeader>
    <div className="db-results-head"><span aria-live="polite">{loaded?filtered.length.toLocaleString()+" "+tKey("db.results.unit","results"):"…"}</span>
      {(category==="items"||count("changed","1")>0)&&<button className="db-history-toggle" aria-pressed={params.get("changed")==="1"} onClick={()=>update("changed",params.has("changed")?"":"1")}>{tKey("db.hasHistory","Has history")} <b>{count("changed","1")}</b></button>}
      {(activeFilterCount>0||q)&&<button className="db-reset" onClick={clearFilters}>{tKey("common.reset","Reset")}</button>}
      <div className="db-view-tools"><select aria-label={tKey("db.sort.aria","Sort")} value={sort} onChange={e=>update("sort",e.target.value)}>
        <option value="">{tKey("db.sort.default","Default order")}</option>{category!=="passives"&&<><option value="level-asc">{tKey("db.sort.levelAsc","Required level ↑")}</option><option value="level-desc">{tKey("db.sort.levelDesc","Required level ↓")}</option></>}
        <option value="name">{tKey("db.sort.name","Name")}</option>{category!=="passives"&&<option value="change">{tKey("db.sort.change","Changed first")}</option>}</select>
        <button aria-label={tKey("db.view.grid","Grid")} aria-pressed={!table} onClick={()=>update("view","")}><Grid2X2 size={16}/></button>
        <button aria-label={tKey("db.view.table","Table")} aria-pressed={table} onClick={()=>update("view","table")}><Table2 size={16}/></button></div>
    </div>
    <div className="db-results" ref={list} onScroll={hover.clear}>
      {sourceError!=null?<ResourceError cause={sourceError} retry={category==="passives"?tree.retry:retryIndex}/>:!loaded?<PobLoadMask variant="section" label={tKey("db.loadingList","Loading DB entries…")}/>:
       !visible.length?<div className="db-notice">{tKey("db.empty","No entries match these filters.")} <button onClick={clearFilters}>{tKey("db.resetFilters","Reset filters")}</button></div>:
       table ? <table className="db-catalog-table"><thead><tr><th>{tKey("db.table.name","Name")}</th><th>{tKey("db.table.type","Type")}</th><th>{tKey("db.table.reqLv","Req. Lv")}</th><th>{tKey("db.table.history","History")}</th></tr></thead>
        <tbody>{visible.map(r=><tr key={r.id} {...pointerProps(r)} className={id===r.id?"selected":""} onClick={e=>{if(!(e.target as Element).closest("a")&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey)select(r);}}>
          <td><a className="db-table-entry" {...linkProps(r)}><Art row={r} category={category} assets={atlas.data}/><span><strong>{name(r)}</strong><small>{secondary(r)}</small></span></a></td>
          <td>{facetLabel("kind",r.type??r.kind,game,facetLang)}</td><td>{r.level??"—"}</td><td>{cardBadges(r)}</td></tr>)}</tbody></table>:
       <div className="db-grid">{visible.map(r=><a key={r.id} className={"db-card kind-"+r.kind.toLowerCase()} {...linkProps(r)} {...pointerProps(r)}>
          <div className="db-card-head"><Art row={r} category={category} assets={atlas.data}/><span className="db-card-names"><strong>{name(r)}</strong>{secondary(r)&&<small>{secondary(r)}</small>}</span></div>
          <div className="db-card-meta"><span>{(category==="items" && subtype(r)) || facetLabel("kind",r.kind,game,facetLang)}</span>{r.level!=null&&<span>Lv. {r.level}</span>}</div>
          {r.lines.length>0&&<div className="db-card-summary">{r.lines.slice(0,2).map((s,i)=><p key={i}>{useLocalizedStats?translateStatLine(game,s).text:s}</p>)}</div>}
          {(r.latest||r.legacy||(r.modPoolCount??0)>0)&&<div className="db-card-badges">{cardBadges(r)}</div>}</a>)}</div>}
    </div>
    <div className="db-pager"><small>{loaded&&sorted.length>0?(page-1)*PAGE+1+"–"+Math.min(page*PAGE,sorted.length)+" / "+sorted.length.toLocaleString():""}</small>
      <button disabled={page<=1} aria-label={tKey("db.pager.prev","Previous page")} onClick={()=>update("page",String(page-1))}><ChevronLeft size={16}/></button>
      <label><select aria-label={tKey("db.pager.page","Page")} value={page} onChange={e=>update("page",e.target.value)}>{Array.from({length:pages},(_,i)=><option key={i+1} value={i+1}>{i+1} / {pages}</option>)}</select></label>
      <button disabled={page>=pages} aria-label={tKey("db.pager.next","Next page")} onClick={()=>update("page",String(page+1))}><ChevronRight size={16}/></button></div>
  </section>
  {id && <section className="db-detail-pane" aria-label={tKey("db.detail.aria","Entry details")} key={id}>
    <header className="db-detail-head"><div><small>{game==="poe1"?"PoE 1":"PoE 2"} · {title}</small><h2>{selected?name(selected):title}</h2></div>
      <button aria-label={tKey("db.detail.back","Back to list")} onClick={close}><X size={16}/><span>{tKey("common.close","Close")}</span></button></header>
    {category==="passives" && tree.error!=null ? <ResourceError cause={tree.error} retry={tree.retry}/> :
      category==="passives" && !tree.data?<PobLoadMask variant="compact" label={tKey("db.loadingTree","Loading passive tree…")}/>:
      <DbInspector game={game} category={category} id={id} pinned params={params} index={index} tree={tree.data} assets={atlas.data}
        assetError={atlas.error} retryAssets={atlas.retry} bridge={bridge} setOption={setOption}/>}
  </section>}
  {hover.preview && !compact && <DbHoverTooltip key={hover.preview.row.id} preview={hover.preview} game={game} category={category} assets={atlas.data} state={bridge.state} treeVersion={tree.data?.treeVersion}/>}
  </div>;
}
