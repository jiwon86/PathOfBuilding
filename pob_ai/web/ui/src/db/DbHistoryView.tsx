import { useMemo, useState } from "react";
import { ArrowRight, ChevronLeft, ChevronRight, GitCompareArrows, History, Search } from "lucide-react";
import { useI18n } from "../i18n";
import type { GameId } from "../types";
import { diffPath, historyPath, readHistory, readPatchDiff, useDbResource } from "./data";
import { ChangeBadge, changeName, DiffFields } from "./DbChanges";
import { sectionTitles } from "./DbCatalogue";
import { ResourceError } from "./DbNotice";
import { dbPath } from "./route";
import type { ChangeDirection, DbCategory, DbDiffEntry, DbIndex, DbSnapshotMeta } from "./types";

const order: ChangeDirection[]=["buff","nerf","adjusted","added","removed"];
const categories: DbCategory[]=["gems","items","passives","socketables"];
function stamp(value:number,ko:boolean) {
  const d=new Date(value<1e12?value*1000:value);
  return new Intl.DateTimeFormat(ko?"ko-KR":"en",{year:"numeric",month:"short",day:"numeric"}).format(d);
}
function SnapshotCard({s}:{s:DbSnapshotMeta}) {
  const {t,isKo}=useI18n();
  return <article className="db-snapshot"><div><span>{stamp(s.capturedAt,isKo)}</span><strong>{s.label}</strong></div>
    <p>PoB {s.pobVersion} · {t("트리","Tree")} {s.treeVersion}</p>
    <dl>{(["items","gems","passives","socketables"] as const).map((c,i)=><div key={c}><dt>{(isKo?["장비","젬","패시브","룬·주얼"]:["Items","Gems","Passives","Socketables"])[i]}</dt><dd>{s.counts[c].toLocaleString()}</dd></div>)}</dl>
  </article>;
}
interface Props {game:GameId; index?:DbIndex; params:URLSearchParams; navigate:(url:string,replace?:boolean)=>void}
export function DbHistoryView({game,index,params,navigate}:Props) {
  const {t,isKo}=useI18n();
  const archive=useDbResource(historyPath(game),signal=>readHistory(game,signal));
  const snapshots=useMemo(()=>[...(archive.data?.snapshots??[])].sort((a,b)=>b.capturedAt-a.capturedAt),[archive.data]);
  const precomputed=archive.data?.latestDiff;
  const from=params.get("from") ?? precomputed?.fromSnapshotId ?? snapshots[1]?.snapshotId;
  const to=params.get("to") ?? precomputed?.toSnapshotId ?? snapshots[0]?.snapshotId;
  const a=snapshots.find(s=>s.snapshotId===from),b=snapshots.find(s=>s.snapshotId===to);
  const comparable=!!(a && b && a.snapshotId!==b.snapshotId && a.capturedAt<=b.capturedAt);
  const ready=comparable && from===precomputed?.fromSnapshotId && to===precomputed?.toSnapshotId ? precomputed:null;
  const requestPath=comparable && !ready ? diffPath(game,from!,to!):null;
  const diffReq=useDbResource(requestPath,signal=>readPatchDiff(game,from!,to!,signal));
  const diff=ready ?? diffReq.data;
  const direction=params.get("direction") ?? "";
  const catFilter=params.get("cat") ?? "";
  const [query,setQuery]=useState("");
  const needle=query.trim().toLowerCase();
  const catCounts=useMemo(()=>{
    const map=new Map<string,number>();
    for(const e of diff?.entries??[]) {
      if(direction && e.direction!==direction) continue;
      map.set(e.category,(map.get(e.category)??0)+1);
    }
    return map;
  },[diff,direction]);
  const dirCounts=useMemo(()=>{
    const map=new Map<string,number>();
    for(const e of diff?.entries??[]) {
      if(catFilter && e.category!==catFilter) continue;
      map.set(e.direction,(map.get(e.direction)??0)+1);
    }
    return map;
  },[diff,catFilter]);
  const entries=useMemo(()=>diff?.entries.filter(e=>{
    if(direction && e.direction!==direction) return false;
    if(catFilter && e.category!==catFilter) return false;
    if(needle && !`${e.name} ${e.nameKo ?? ""}`.toLowerCase().includes(needle)) return false;
    return true;
  }) ?? [],[diff,direction,catFilter,needle]);
  const pages=Math.max(1,Math.ceil(entries.length/48));
  const page=Math.min(pages,Math.max(1,Number.parseInt(params.get("page")??"1",10)||1));
  const clientGemDiff=archive.data?.clientGemDiff;
  const [clientDir,setClientDir]=useState<string>("");
  const [clientQuery,setClientQuery]=useState("");
  const clientNeedle=clientQuery.trim().toLowerCase();
  const clientEntries=useMemo(()=>clientGemDiff?.entries.filter(e=>{
    if(clientDir && e.direction!==clientDir) return false;
    if(clientNeedle && !`${e.name} ${e.nameKo ?? ""}`.toLowerCase().includes(clientNeedle)) return false;
    return true;
  }) ?? [],[clientGemDiff,clientDir,clientNeedle]);
  const legacy=index?.items.filter(r=>r.kind==="unique" && r.hasLegacyHistory) ?? [];
  const update=(key:string,value:string)=>{
    const p=new URLSearchParams(params);if(value)p.set(key,value);else p.delete(key);if(key!=="page")p.delete("page");
    navigate(dbPath(game,"history",undefined,p),true);
  };
  const link=(e:React.MouseEvent<HTMLAnchorElement>,url:string)=>{
    if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;e.preventDefault();navigate(url);
  };
  const inIndex=useMemo(()=>({items:new Set(index?.items.map(r=>r.id)),gems:new Set(index?.gems.map(r=>r.id)),socketables:new Set(index?.socketables.map(r=>r.id))}),[index]);
  const currentPath=(e:DbDiffEntry)=>{
    if(e.category==="passives") {
      if(e.direction==="removed" || !index?.treeVersion || b?.treeVersion!==index.treeVersion)return null;
      return dbPath(game,e.category,e.id.includes(":")?e.id:index.treeVersion+":"+e.id);
    }
    return inIndex[e.category].has(e.id)?dbPath(game,e.category,e.id):null;
  };
  return <section className="db-history-page" aria-label={t("패치 이력","Patch history")}>
    <header className="db-page-title"><div><small>POB DATABASE</small><h1>{t("패치 이력","Patch history")}</h1><p>{t("저장된 버전 사이에서 무엇이 바뀌었는지 확인하세요.","See what changed between recorded versions.")}</p></div><History aria-hidden="true" size={31}/></header>
    {archive.error!=null ? <ResourceError cause={archive.error} retry={archive.retry}/> : !archive.data ? <p role="status">{t("버전 기록 로딩 중…","Loading version history…")}</p> :
    <>
      <section className="db-history-block"><h2>{snapshots.length===1?t("기준 스냅샷","Baseline snapshot"):t("저장된 스냅샷","Recorded snapshots")} <small>{snapshots.length}</small></h2>
        {!snapshots.length?<p>{t("아직 기록된 스냅샷이 없습니다.","No snapshots have been recorded yet.")}</p>:
          <div className="db-timeline">{snapshots.map(s=><SnapshotCard key={s.snapshotId} s={s}/>)}</div>}
        {snapshots.length===1&&<p>{t("첫 버전이 기록되었습니다. 두 번째 스냅샷부터 실제 패치 변경 사항을 비교할 수 있습니다.","The baseline is recorded. Patch comparisons become available with the second snapshot.")}</p>}
      </section>
      {clientGemDiff && clientGemDiff.entries.length>0 && <section className="db-history-block">
        <h2>{clientGemDiff.fromLabel} → {clientGemDiff.toLabel} <small>{clientGemDiff.entries.length}</small></h2>
        <p>{t("로컬 PoE 2 1.0.0 클라이언트 GGPK에서 직접 추출해 0.5 기준(PoB 0.24.0)과 1:1 대조한 스킬·보조 젬 실측 수치 변경입니다.",
          "Observed skill & support gem numeric changes measured directly from local PoE 2 1.0.0 client GGPK against 0.5-era PoB 0.24.0.")}</p>
        <div className="db-history-filters">
          <div className="db-chips" aria-label={t("1.0 젬 변경 분류","1.0 gem change filter")}>
            <button aria-pressed={!clientDir} onClick={()=>setClientDir("")}>{t("전체","All")} <b>{clientGemDiff.entries.length}</b></button>
            {(["buff","nerf","adjusted"] as const).map(o=><button key={o} aria-pressed={clientDir===o} onClick={()=>setClientDir(clientDir===o?"":o)}>
              {changeName(o,isKo)} <b>{clientGemDiff.counts[o]}</b></button>)}
          </div>
          <label className="db-search db-history-search"><Search size={14}/><input type="search" value={clientQuery} onChange={e=>setClientQuery(e.target.value)}
            placeholder={t("1.0 변경 젬 이름 검색 (예: 회오리, 부식, Twister)","Search 1.0 changed gems (e.g. Twister, Corrosion)")} aria-label={t("1.0 변경 젬 검색","Search 1.0 changed gems")}/></label>
        </div>
        {!clientEntries.length && <p>{t("이 조건에 해당하는 변경이 없습니다.","No changes match this filter.")}</p>}
        {clientEntries.slice(0,48).map(e=>{
          const path=currentPath(e),name=(isKo&&e.nameKo)||e.name;
          return <article className="db-patch-entry" key={"client/"+e.id}><div><ChangeBadge direction={e.direction}/><span className="db-patch-cat">{t("클라이언트 1.0 실측","1.0 client GGPK")}</span>
            {path?<a href={path} onClick={event=>link(event,path)}>{name}<ArrowRight size={14}/></a>:<strong>{name}</strong>}</div>
            <details><summary>{t("변경 내용","Changes")} ({e.changes.length})</summary><DiffFields changes={e.changes} game={game}/></details></article>;
        })}
        {clientEntries.length>48&&<p>{t(`상위 48건 표시 중 (총 ${clientEntries.length}건) — 이름 검색으로 원하는 젬을 빠르게 찾을 수 있습니다.`,
          `Showing first 48 of ${clientEntries.length} — use search to filter specific gems.`)}</p>}
      </section>}
      {snapshots.length>=2 && <section className="db-history-block"><h2><GitCompareArrows size={18}/>{t("버전 비교","Compare versions")}</h2>
        <div className="db-pair">{([["from",t("이전 버전","From version"),from],["to",t("이후 버전","To version"),to]] as const).map(([key,label,val])=><label key={key}>{label}
          <select value={val??""} onChange={e=>update(key,e.target.value)}>{!snapshots.some(s=>s.snapshotId===val)&&<option value={val??""}>{t("버전 선택","Select version")}</option>}
            {snapshots.map(s=><option key={s.snapshotId} value={s.snapshotId}>{s.label} · {stamp(s.capturedAt,isKo)}</option>)}</select></label>)}</div>
        {!comparable ? <p role="status">{t("기록된 서로 다른 두 버전을 시간 순서대로 선택하세요.","Choose two recorded versions in chronological order.")}</p> :
          diffReq.error!=null ? <ResourceError cause={diffReq.error} retry={diffReq.retry}/> : !diff ?
            <p role="status">{t("변경 사항 비교 중…","Comparing snapshots…")}</p> : <>
            <div className="db-history-filters">
              <div className="db-chips" aria-label={t("카테고리 분류","Category filter")}>
                <button aria-pressed={!catFilter} onClick={()=>update("cat","")}>{t("전체 카테고리","All categories")} <b>{Array.from(catCounts.values()).reduce((s,n)=>s+n,0)}</b></button>
                {categories.map(c=><button key={c} aria-pressed={catFilter===c} onClick={()=>update("cat",catFilter===c?"":c)}>{sectionTitles[c][isKo?0:1]} <b>{catCounts.get(c)??0}</b></button>)}
              </div>
              <div className="db-chips" aria-label={t("변경 분류","Change filter")}>
                <button aria-pressed={!direction} onClick={()=>update("direction","")}>{t("전체","All")} <b>{Array.from(dirCounts.values()).reduce((s,n)=>s+n,0)}</b></button>
                {order.map(o=><button key={o} aria-pressed={direction===o} onClick={()=>update("direction",direction===o?"":o)}>{changeName(o,isKo)} <b>{dirCounts.get(o)??0}</b></button>)}
              </div>
              <label className="db-search db-history-search"><Search size={14}/><input type="search" value={query} onChange={e=>setQuery(e.target.value)}
                placeholder={t("변경된 젬·장비·패시브 이름 검색","Filter changed gems, items, passives")} aria-label={t("변경 항목 검색","Filter changed entries")}/></label>
            </div>
            {!entries.length && <p>{t("이 조건에 해당하는 변경이 없습니다.","No changes match this filter.")}</p>}
            {entries.slice((page-1)*48,page*48).map(e=>{
              const path=currentPath(e),name=(isKo&&e.nameKo)||e.name;
              return <article className="db-patch-entry" key={e.category+"/"+e.id}><div><ChangeBadge direction={e.direction}/><span className="db-patch-cat">{sectionTitles[e.category][isKo?0:1]}</span>
                {path?<a href={path} onClick={event=>link(event,path)}>{name}<ArrowRight size={14}/></a>:<strong>{name}</strong>}</div>
                <details><summary>{t("변경 내용","Changes")} ({e.changes.length})</summary><DiffFields changes={e.changes} game={game}/></details></article>;
            })}
            {pages>1&&<div className="db-pager"><small>{(page-1)*48+1}–{Math.min(page*48,entries.length)} / {entries.length.toLocaleString()}</small>
              <button disabled={page<=1} aria-label={t("이전 페이지","Previous page")} onClick={()=>update("page",String(page-1))}><ChevronLeft size={16}/></button>
              <span>{page} / {pages}</span>
              <button disabled={page>=pages} aria-label={t("다음 페이지","Next page")} onClick={()=>update("page",String(page+1))}><ChevronRight size={16}/></button></div>}
          </>}
      </section>}
      {legacy.length>0 && <section className="db-history-block"><h2>{t("장비 변경 이력 (PoB 레거시)","Item change history (PoB legacy)")} <small>{legacy.length}</small></h2>
        <p>{t("PoB에 보존된 유니크 장비의 과거 옵션을 살펴보세요.","Explore earlier versions of unique items preserved by PoB.")}</p>
        <div className="db-legacy-links">{legacy.slice(0,12).map(r=>{
          const href=dbPath(game,"items",r.id);return <a key={r.id} href={href} onClick={e=>link(e,href)}>{r.iconUrl&&<img src={r.iconUrl} loading="lazy" alt=""/>}{(isKo&&r.nameKo)||r.name}</a>;
        })}</div><a className="db-text-link" href={dbPath(game,"items",undefined,new URLSearchParams({kind:"unique",changed:"1"}))}
          onClick={e=>link(e,e.currentTarget.pathname+e.currentTarget.search)}>{t("이력 있는 유니크 전체 보기","Browse uniques with history")} →</a></section>}
    </>}
  </section>;
}
