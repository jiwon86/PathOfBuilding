import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { formatApiError } from "../api";
import { useI18n } from "../i18n";
import { PoeGemTooltip, PoeItemTooltip, PoePassiveTooltip, PoeRuneTooltip } from "../components/PoeTooltip";
import type { BuildState, GameId, TooltipPatchBanner, TreeAssetManifest, TreeLayoutNode } from "../types";
import { requirementContext } from "./DbActions";
import { ChangeBadge, DiffFields } from "./DbChanges";
import { isDetailCached, useDbDetail } from "./data";
import {
  buildGemPatchTooltip,
  buildItemPatchTooltip,
  buildPassivePatchLines,
  buildRunePatchTooltip,
} from "./patchTooltipDiff";
import { facetLabel, type DbListRow } from "./rows";
import type { DbCategory, DbDiffEntry } from "./types";

interface Cursor { x: number; y: number }
interface Preview extends Cursor { row: DbListRow }
export interface PatchPreview extends Cursor {
  entry: DbDiffEntry;
  versionLabel: string;
  node?: TreeLayoutNode;
  fallbackIconUrl?: string | null;
}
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

// 패치 이력 카드 호버 시 정통 PoE 디프 툴팁(빗금 제거·상향·하향)을 띄우는 훅
export function usePatchHover(game: GameId, compact: boolean, resetKey: string) {
  const [preview, setPreview] = useState<PatchPreview>();
  const timer = useRef<number | undefined>(undefined);
  const anchor = useRef<Cursor>({ x: 0, y: 0 });
  const activeKey = useRef<string | undefined>(undefined);
  const clear = useCallback(() => {
    window.clearTimeout(timer.current);
    activeKey.current = undefined;
    setPreview(undefined);
  }, []);
  const clearEntry = (key: string) => {
    if (activeKey.current === key) clear();
  };
  useEffect(() => {
    clear();
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") clear(); };
    window.addEventListener("wheel", clear, { capture: true, passive: true });
    window.addEventListener("scroll", clear, true);
    window.addEventListener("resize", clear);
    window.addEventListener("blur", clear);
    window.addEventListener("keydown", escape);
    return () => {
      window.clearTimeout(timer.current);
      window.removeEventListener("wheel", clear, true);
      window.removeEventListener("scroll", clear, true);
      window.removeEventListener("resize", clear);
      window.removeEventListener("blur", clear);
      window.removeEventListener("keydown", escape);
    };
  }, [game, compact, resetKey, clear]);
  const start = (
    key: string,
    entry: DbDiffEntry,
    versionLabel: string,
    point: Cursor,
    opts?: { node?: TreeLayoutNode; fallbackIconUrl?: string | null },
  ) => {
    if (compact || !window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    clear();
    activeKey.current = key;
    anchor.current = point;
    const show = () => setPreview({
      entry,
      versionLabel,
      node: opts?.node,
      fallbackIconUrl: opts?.fallbackIconUrl,
      ...anchor.current,
    });
    const cached = entry.category === "passives" || entry.direction === "removed" || isDetailCached(game, entry.category, entry.id);
    // 카드 목록을 훑고 지나갈 때 툴팁이 과도하게 깜박이지 않도록 짧은 의도 확인 지연을 둔다.
    timer.current = window.setTimeout(show, cached ? 90 : 140);
  };
  return { preview, start, clear, clearEntry, move: (x: number, y: number) => { anchor.current = { x, y }; } };
}

interface PatchTooltipProps {
  preview: PatchPreview;
  game: GameId;
  assets?: TreeAssetManifest;
  state: BuildState | null;
  inCurrentIndex: boolean;
}

export function DbPatchHoverTooltip({ preview, game, assets, state, inCurrentIndex }: PatchTooltipProps) {
  const { t, isKo } = useI18n();
  const ref = useRef<HTMLDivElement>(null);
  const { entry, versionLabel, node, fallbackIconUrl, x, y } = preview;
  const shouldFetch = entry.category !== "passives" && entry.direction !== "removed" && inCurrentIndex;
  const detail = useDbDetail(game, entry.category, shouldFetch ? entry.id : undefined);
  const player = state?.game === game ? requirementContext(state) : undefined;
  const banner: TooltipPatchBanner = useMemo(
    () => ({ label: versionLabel, direction: entry.direction }),
    [versionLabel, entry.direction],
  );

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const position = () => {
      const { width, height } = el.getBoundingClientRect();
      const pad = 8;
      const gap = 16;
      const left = x + gap + width <= innerWidth - pad ? x + gap : x - gap - width;
      el.style.left = Math.max(pad, Math.min(left, innerWidth - width - pad)) + "px";
      el.style.top = Math.max(pad, Math.min(y + 8, innerHeight - height - pad)) + "px";
      el.style.visibility = "visible";
    };
    position();
    const obs = new ResizeObserver(position);
    obs.observe(el);
    return () => obs.disconnect();
  }, [x, y, entry.id, entry.category]);

  let body: React.ReactNode;
  if (entry.category === "passives") {
    if (node) {
      const lineDiffs = buildPassivePatchLines(node, entry.changes, isKo);
      body = <PoePassiveTooltip game={game} node={node} assets={assets} patchBanner={banner} lineDiffs={lineDiffs} />;
    } else {
      body = (
        <div className="db-hover-removed-card">
          <div className="db-hover-removed-head">
            <ChangeBadge direction={entry.direction} />
            <strong>{(isKo && entry.nameKo) || entry.name}</strong>
          </div>
          <p>{entry.direction === "removed"
            ? t("이 패치에서 트리에서 제거된 패시브입니다.", "This passive was removed in this patch.")
            : t("선택한 과거 트리 버전에만 존재하는 패시브입니다.", "This passive belongs to an older tree snapshot.")}</p>
          {entry.changes.length > 0 && <DiffFields changes={entry.changes.slice(0, 6)} game={game} />}
        </div>
      );
    }
  } else if (!shouldFetch) {
    const icon = entry.iconUrl ?? fallbackIconUrl;
    body = (
      <div className="db-hover-removed-card">
        <div className="db-hover-removed-head">
          {icon && <img src={icon} alt="" />}
          <div>
            <ChangeBadge direction={entry.direction} />
            <strong>{(isKo && entry.nameKo) || entry.name}</strong>
            {isKo && entry.nameKo && entry.nameKo !== entry.name && <small>{entry.name}</small>}
          </div>
        </div>
        <p>{t("이 패치에서 제거되었거나 현재 버전에 존재하지 않는 항목입니다.", "Removed in this patch or no longer present in the current version.")}</p>
        {entry.changes.length > 0 && <DiffFields changes={entry.changes.slice(0, 6)} game={game} />}
      </div>
    );
  } else if (detail.error != null) {
    body = <p className="db-hover-note">{formatApiError(detail.error, isKo)}</p>;
  } else if (!detail.data) {
    body = (
      <div className="db-hover-note" role="status">
        <strong>{(isKo && entry.nameKo) || entry.name}</strong>
        <span>{t("상세 디프 툴팁 로딩 중…", "Loading diff tooltip…")}</span>
      </div>
    );
  } else {
    const d = detail.data;
    if (d.category === "items") {
      const built = buildItemPatchTooltip(d.value.item, entry.changes, isKo);
      body = (
        <PoeItemTooltip
          floating
          game={game}
          item={built.item}
          modDiff={built.modDiff}
          patchBanner={banner}
          propertyDiffs={built.propertyDiffs}
          playerContext={player}
        />
      );
    } else if (d.category === "gems") {
      const built = buildGemPatchTooltip(d.value, entry.changes, isKo);
      body = (
        <PoeGemTooltip
          floating
          game={game}
          tooltip={built.tooltip}
          iconUrl={d.value.iconUrl ?? entry.iconUrl ?? fallbackIconUrl}
          patchBanner={banner}
          propertyDiffs={built.propertyDiffs}
          patchStatLines={built.patchStatLines}
          playerContext={player}
        />
      );
    } else if (d.value.item) {
      const built = buildItemPatchTooltip(d.value.item, entry.changes, isKo);
      body = (
        <PoeItemTooltip
          floating
          game={game}
          item={built.item}
          modDiff={built.modDiff}
          patchBanner={banner}
          propertyDiffs={built.propertyDiffs}
          playerContext={player}
        />
      );
    } else {
      const built = buildRunePatchTooltip(d.value, entry.changes, isKo);
      body = built.meta ? (
        <PoeRuneTooltip
          floating
          game={game}
          name={d.value.name}
          meta={built.meta}
          iconUrl={d.value.iconUrl ?? entry.iconUrl ?? fallbackIconUrl}
          playerLevel={player?.level}
          slotLabel={facetLabel("slot", built.slot, game, isKo)}
          patchBanner={banner}
          propertyDiffs={built.propertyDiffs}
          lineDiffs={built.lineDiffs}
        />
      ) : (
        <p className="db-hover-note">{t("이 항목의 적용 부위 데이터가 없습니다.", "No slot data is available for this entry.")}</p>
      );
    }
  }

  return createPortal(
    <div ref={ref} className="db-hover-box db-patch-hover-box" data-preview={`patch:${entry.category}:${entry.id}`} inert>
      {body}
    </div>,
    document.body,
  );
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
