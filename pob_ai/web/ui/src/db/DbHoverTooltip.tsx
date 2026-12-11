import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { formatApiError } from "../api";
import { useI18n } from "../i18n";
import { PoeGemTooltip, PoeItemTooltip, PoePassiveTooltip, PoeRuneTooltip } from "../components/PoeTooltip";
import type { BuildState, GameId, TreeAssetManifest } from "../types";
import { requirementContext } from "./DbActions";
import { isDetailCached, useDbDetail } from "./data";
import { facetLabel, type DbListRow } from "./rows";
import type { DbCategory } from "./types";

interface Cursor { x: number; y: number }
interface Preview extends Cursor { row: DbListRow }
export function useDbHover(game:GameId,category:DbCategory,compact:boolean,address:string) {
  const [preview,setPreview] = useState<Preview>();
  const timer = useRef<number | undefined>(undefined);
  const anchor = useRef<Cursor>({x:0,y:0});
  const shownPassives = useRef(new WeakSet<NonNullable<DbListRow["node"]>>());
  const activeId = useRef<string | undefined>(undefined);
  const clear = useCallback(()=>{ window.clearTimeout(timer.current); activeId.current=undefined; setPreview(undefined); },[]);
  const clearRow = (row:DbListRow)=>{ if(activeId.current===row.id) clear(); };
  useEffect(()=>{
    clear();
    const escape=(e:KeyboardEvent)=>{if(e.key==="Escape") clear();};
    window.addEventListener("wheel",clear,{capture:true,passive:true});
    window.addEventListener("scroll",clear,true); window.addEventListener("resize",clear); window.addEventListener("blur",clear);
    window.addEventListener("keydown",escape);
    return ()=>{window.clearTimeout(timer.current);window.removeEventListener("wheel",clear,true);window.removeEventListener("scroll",clear,true);
      window.removeEventListener("resize",clear);window.removeEventListener("blur",clear);window.removeEventListener("keydown",escape);};
  },[address,compact,clear]);
  const start=(row:DbListRow,point:Cursor)=>{
    if(compact || !window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    clear();activeId.current=row.id;anchor.current=point;
    const show=()=>{ if(row.node) shownPassives.current.add(row.node); setPreview({row,...anchor.current}); };
    if(row.node ? shownPassives.current.has(row.node) : isDetailCached(game,category,row.id)) show();
    else timer.current=window.setTimeout(show,120);
  };
  return {preview,start,clear,clearRow,move:(x:number,y:number)=>{anchor.current={x,y};}};
}
interface Props { preview:Preview;game:GameId;category:DbCategory;assets?:TreeAssetManifest;state:BuildState|null;treeVersion?:string }
export function DbHoverTooltip({preview,game,category,assets,state,treeVersion}:Props) {
  const {t,isKo}=useI18n();
  const ref=useRef<HTMLDivElement>(null);
  const {row,x,y}=preview;
  const detail=useDbDetail(game,category,row.id);
  const player=state?.game===game ? requirementContext(state):undefined;
  useLayoutEffect(()=>{
    const el=ref.current;if(!el)return;
    const position=()=>{
      const {width,height}=el.getBoundingClientRect(),pad=8,gap=16;
      const left=x+gap+width<=innerWidth-pad?x+gap:x-gap-width;
      el.style.left=Math.max(pad,Math.min(left,innerWidth-width-pad))+"px";
      el.style.top=Math.max(pad,Math.min(y+8,innerHeight-height-pad))+"px";
      el.style.visibility="visible";
    };
    position();const obs=new ResizeObserver(position);obs.observe(el);return()=>obs.disconnect();
  },[x,y,row.id]);
  let body;
  if(category==="passives" && row.node) {
    const active=state?.game===game && state.summary.treeVersion===treeVersion ? state.tree.allocatedIds.includes(row.node.id):null;
    body=<PoePassiveTooltip game={game} node={row.node} assets={assets} statusKind={active===null?undefined:active?"allocated":"unallocated"}
      statusText={active===null?undefined:active?t("할당됨","Allocated"):t("미할당","Unallocated")}/>;
  } else if(detail.error!=null) body=<p className="db-hover-note">{formatApiError(detail.error,isKo)}</p>;
  else if(!detail.data) body=<div className="db-hover-note" role="status"><strong>{(isKo && row.ko)||row.name}</strong><span>{t("상세 정보 로딩 중…","Loading entry…")}</span></div>;
  else {
    const d=detail.data;
    if(d.category==="items") body=<PoeItemTooltip floating game={game} item={d.value.item} playerContext={player}/>;
    else if(d.category==="gems") body=<PoeGemTooltip floating game={game} tooltip={d.value.tooltip} iconUrl={d.value.iconUrl} playerContext={player}/>;
    else if(d.value.item) body=<PoeItemTooltip floating game={game} item={d.value.item} playerContext={player}/>;
    else {
      const slot=d.value.slotOrder?.[0] ?? Object.keys(d.value.runeBySlot ?? {})[0], meta=d.value.runeBySlot?.[slot];
      body=meta?<PoeRuneTooltip floating game={game} name={d.value.name} meta={meta} iconUrl={d.value.iconUrl} playerLevel={player?.level}
        slotLabel={facetLabel("slot",slot,game,isKo)}/>:<p className="db-hover-note">{t("이 항목의 적용 부위 데이터가 없습니다.","No slot data is available for this entry.")}</p>;
    }
  }
  return createPortal(<div ref={ref} className="db-hover-box" data-preview={row.id} inert>{body}</div>,document.body);
}
