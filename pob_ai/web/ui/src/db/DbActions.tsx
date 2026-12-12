import { useEffect, useRef, useState } from "react";
import { api, formatApiError } from "../api";
import { useI18n } from "../i18n";
import { equipmentSlotLabel } from "../equipmentSlots";
import { withActiveGroup } from "../skillGroups";
import { isPassiveUnlocked } from "../passiveNodeUnlock";
import { ItemCompareModal } from "../components/ItemCompareModal";
import { useGemCompatibility } from "../components/useGemCompatibility";
import type { BuildState, GameId, ItemSummary, TreeLayoutNode } from "../types";
import type { DbBuildBridge } from "./buildBridge";
import type { DbIndex } from "./types";
import { useDbResource, useDbTree } from "./data";

export type ActionTarget =
  | { type: "item"; item: ItemSummary }
  | { type: "gem"; name: string; support: boolean; level: number; quality: number; restricted: boolean; clientOnly?: boolean }
  | { type: "passive"; node: TreeLayoutNode }
  | { type: "rune"; slot: string };

export function requirementContext(state: BuildState) {
  return { level: state.summary.level, str: typeof state.stats.Str === "number" ? state.stats.Str : undefined,
    dex: typeof state.stats.Dex === "number" ? state.stats.Dex : undefined, int: typeof state.stats.Int === "number" ? state.stats.Int : undefined };
}
type Bridge = DbBuildBridge & { state: BuildState };

function EquipPicker({ raw, bridge, onDone }: { raw: string; bridge: Bridge; onDone: () => void }) {
  const { isKo, t } = useI18n();
  const [slot, setSlot] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>();
  const snapshot = useDbResource(JSON.stringify([bridge.state.sessionId, bridge.state.history?.revision, raw, slot]), async signal => {
    const current = await bridge.prepare();
    if (signal.aborted) throw new DOMException("Aborted", "AbortError");
    const result = await api.compareItem(current.sessionId, { itemText: raw, ...(slot ? { slot } : {}) });
    return { result, revision: current.history?.revision };
  });
  const preview = snapshot.data;
  const label = (s: string) => equipmentSlotLabel(s, isKo);
  const equip = async () => {
    if (!preview || saving) return;
    setSaving(true); setError(undefined);
    try {
      const current = await bridge.prepare(preview.revision);
      const next = await api.equipItem(current.sessionId, { slot: preview.result.slot, raw: preview.result.item.rawText });
      bridge.apply(next); onDone();
    } catch (cause) { setError(cause); } finally { setSaving(false); }
  };
  return <div className="db-action-form">
    {snapshot.loading && <span role="status">{t("장착 가능 슬롯 확인 중…", "Checking equipment slots…")}</span>}
    {snapshot.error != null && <p role="alert">{formatApiError(snapshot.error, isKo)} <button onClick={snapshot.retry}>{t("재시도", "Retry")}</button></p>}
    {preview && <>
      <label>{t("장착 슬롯", "Equipment slot")} <select value={preview.result.slot} disabled={saving} onChange={e => setSlot(e.target.value)}>
        {preview.result.candidateSlots.map(s => <option key={s} value={s}>{label(s)}</option>)}</select></label>
      <p>{preview.result.currentItem ? t("교체할 장비", "Replace") + " · " + preview.result.currentItem.name : t("비어 있는 슬롯입니다.", "This slot is empty.")}</p>
      {preview.result.displaced.length > 0 && <p>{t("함께 비워지는 슬롯", "Also unequips")} · {preview.result.displaced.map(label).join(", ")}</p>}
      <button disabled={saving} onClick={() => void equip()}>{preview.result.currentItem || preview.result.displaced.length
        ? t("교체하고 장착", "Confirm replacement") : t("장착 확인", "Confirm equip")}</button>
    </>}
    {error != null && <p role="alert">{formatApiError(error, isKo)}</p>}
  </div>;
}

function GemActions({ gem, bridge, onDone }: { gem: Extract<ActionTarget, {type: "gem"}>; bridge: Bridge; onDone: (text: string) => void }) {
  const { isKo, t } = useI18n();
  const [groupId, setGroupId] = useState<number | null>(null);
  const [choosing, setChoosing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>();
  const state = bridge.state;
  const groups = state.skills.groups.filter(g => !g.noSupports && (!g.source || state.game === "poe2")
    && g.gems.length < 1 + (state.profile.maxSupports || 5));
  const selectionSeq = useRef(0);
  const chooseGroup = async (id: number | null) => {
    const seq = ++selectionSeq.current;
    setGroupId(null); setError(undefined);
    if (id == null) return;
    try {
      await bridge.prepare();
      if (seq === selectionSeq.current) setGroupId(id);
    } catch (cause) { if (seq === selectionSeq.current) setError(cause); }
  };
  const group = groups.find(g => g.index === groupId);
  const compatibility = useGemCompatibility(state.sessionId, choosing ? group?.index ?? null : null, undefined, String(state.history?.revision ?? ""));
  const data = compatibility.result?.status === "ready" ? compatibility.result.data : null;
  const candidates = gem.support ? data?.supports : data?.acceptsActiveGems ? data.compatibleActives : [];
  const compatible = candidates?.some(c => c.name === gem.name && c.compatible);
  const add = async (asGroup: boolean) => {
    if (saving || (!asGroup && (!compatible || !group))) return;
    setSaving(true); setError(undefined);
    try {
      const current = await bridge.prepare(state.history?.revision);
      const next = asGroup
        ? await api.updateSkills(current.sessionId, { groups: withActiveGroup(current.skills.groups, gem.name, gem.level, gem.quality),
          mainSocketGroup: current.skills.groups.length ? current.skills.mainSocketGroup : 1 })
        : await api.patchSkillGem(current.sessionId, { group: group!.index, index: group!.gems.length + 1, name: gem.name,
          support: gem.support, level: gem.level, quality: gem.quality });
      bridge.apply(next); setChoosing(false); onDone(t("스킬에 추가했습니다.", "Added to skills."));
    } catch (cause) { setError(cause); } finally { setSaving(false); }
  };
  if (gem.clientOnly) {
    return (
      <p>
        {t(
          "PoE 2 1.0.0 클라이언트 실측 신규 젬으로, PoB 계산 엔진 지원 전까지 빌드에 직접 장착할 수 없습니다.",
          "This PoE 2 1.0.0 client-extracted gem cannot be added to a build until PoB calculation engine support lands.",
        )}
      </p>
    );
  }
  if (gem.restricted) return <p>{t("아이템이나 패시브에서 부여되는 스킬입니다.", "This skill is granted by an item or passive.")}</p>;
  return <>
    {!gem.support && <button disabled={saving || (state.skills.skillSlots != null && (state.skills.usedSkillSlots ?? 0) >= state.skills.skillSlots)}
      onClick={() => void add(true)}>{t("새 스킬 그룹에 추가", "Add as a new skill group")}</button>}
    <button disabled={saving} onClick={() => { setChoosing(!choosing); setGroupId(null); setError(undefined); }}>
      {gem.support ? t("보조할 스킬 선택", "Choose a skill to support") : t("기존 그룹에 연결", "Link to an existing group")}</button>
    {choosing && <div className="db-action-form">
      <label>{t("스킬 그룹", "Skill group")} <select value={group?.index ?? ""} disabled={saving} onChange={e => void chooseGroup(Number(e.target.value) || null)}>
        <option value="">{t("그룹 선택", "Select a group")}</option>{groups.map(g => <option key={g.index} value={g.index}>{g.index} · {g.label || g.gems.find(m => !m.support)?.name}</option>)}</select></label>
      {!groups.length && <p>{t("연결할 수 있는 빈 소켓이 없습니다.", "There are no open sockets in an editable group.")}</p>}
      {group && !compatibility.result && <span role="status">{t("호환성 확인 중…", "Checking compatibility…")}</span>}
      {data && !compatible && <p>{t("선택한 그룹과 호환되지 않습니다.", "This gem is incompatible with the selected group.")}</p>}
      {compatibility.result?.status === "failed" && <p role="alert">{formatApiError(compatibility.result.error, isKo)} <button onClick={compatibility.retry}>{t("재시도", "Retry")}</button></p>}
      <button disabled={saving || !compatible} onClick={() => void add(false)}>{t("이 그룹에 연결", "Link to this group")}</button>
    </div>}
    {error != null && <p role="alert">{formatApiError(error, isKo)}</p>}
  </>;
}

function NewBuildForm({ game, target, index, bridge }: { game: GameId; target: ActionTarget; index?: DbIndex; bridge: DbBuildBridge }) {
  const { t, isKo } = useI18n();
  const tree = useDbTree(game, undefined, true);
  const [className, setClass] = useState("");
  const [level, setLevel] = useState(1);
  const [primary, setPrimary] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const needsSkill = target.type === "gem" && target.support;
  const create = async () => {
    if (busy || !className || (needsSkill && !primary)) return;
    setBusy(true); setError(undefined);
    try {
      const skill = target.type === "gem" && !target.support ? { name: target.name, level: target.level, quality: target.quality } :
        needsSkill ? { name: primary } : undefined;
      const next = await api.newBuild({ game, className, level, ...(skill ? { mainSkill: { gems: [skill] } } : {}) });
      bridge.created(next, mounted.current);
    } catch (cause) { setError(cause); } finally { setBusy(false); }
  };
  return <form className="db-action-form" onSubmit={e => { e.preventDefault(); void create(); }}>
    <label>{t("직업", "Class")} <select required value={className} onChange={e => setClass(e.target.value)} disabled={busy}>
      <option value="">{t("선택", "Select")}</option>{tree.data?.characterClasses.classes.map(c => <option key={c.name}>{c.name}</option>)}</select></label>
    {tree.error != null && <p role="alert">{formatApiError(tree.error, isKo)} <button type="button" onClick={tree.retry}>{t("재시도", "Retry")}</button></p>}
    <label>{t("캐릭터 레벨", "Character level")} <input type="number" min={1} max={100} required value={level || ""} disabled={busy} onChange={e => setLevel(Number(e.target.value))} /></label>
    {needsSkill && <><label>{t("주력 액티브 젬", "Primary active gem")} <select required value={primary} disabled={busy} onChange={e => setPrimary(e.target.value)}>
      <option value="">{t("선택", "Select")}</option>{index?.gems.filter(g => !g.support && !g.fromItem && !g.fromTree && !g.clientOnly).map(g => <option key={g.id} value={g.name}>{(isKo && g.nameKo) || g.name}</option>)}</select></label>
      <p>{t("생성 후 그룹 호환성을 확인하고 보조 젬을 연결하세요.", "After creation, check group compatibility and link the support gem.")}</p></>}
    <button disabled={busy || !className || (needsSkill && !primary)}>{t("빌드 생성", "Create build")}</button>
    {error != null && <p role="alert">{formatApiError(error, isKo)}</p>}
  </form>;
}

function runeSlotMatches(slot: string, category: string) {
  const name = slot.toLowerCase();
  const kind = category.toLowerCase();
  if (kind === "weapon" || kind === "martial weapon" || kind === "martial weapons") return name.startsWith("weapon ");
  if (kind === "armour" || kind === "armours") return ["helmet", "body armour", "boots", "gloves"].includes(name);
  if (kind === "shield" || kind === "shields") return name.startsWith("weapon 2");
  return name === kind || name.startsWith(kind + " ");
}

export function DbActions({ game, target, version, index, bridge }: { game: GameId; target: ActionTarget; version?: string; index?: DbIndex; bridge: DbBuildBridge }) {
  const { isKo, t } = useI18n();
  const [mode, setMode] = useState<"new" | "compare" | "equip" | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<unknown>();
  const active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const state = bridge.state;
  const live = state ? { ...bridge, state } : null;
  const item = target.type === "item" ? target.item : null;
  const mismatch = state && (state.game !== game || (version && state.summary.treeVersion !== version));
  const focus = async (action: () => void) => {
    try { await bridge.prepare(); if (active.current) action(); } catch (cause) { setError(cause); }
  };
  const locked = target.type === "passive" && state && !isPassiveUnlocked(target.node, new Set(state.tree.allocatedIds));
  return <section className="db-actions" aria-label={t("빌드 연동", "Build actions")}>
    <h3>{t("빌드 연동", "Build actions")}</h3>
    {mismatch ? <p>{t("현재 빌드와 게임 또는 트리 버전이 다릅니다.", "The game or tree version differs from your build.")}</p> :
      !state ? target.type === "gem" && target.clientOnly ? <p>{t("PoE 2 1.0.0 클라이언트 실측 신규 젬으로, PoB 계산 엔진 지원 전까지 DB 조회 전용입니다.", "Client-extracted PoE 2 1.0.0 gem (DB reference only until PoB engine support lands).")}</p> : target.type === "gem" && target.restricted ? <p>{t("아이템이나 패시브에서 부여되는 스킬입니다.", "Granted by an item or passive.")}</p> : <>
        <button onClick={() => setMode("new")}>{t("이 항목으로 새 빌드 시작", "Start a build with this entry")}</button>
        {mode === "new" && <NewBuildForm game={game} target={target} index={index} bridge={bridge} />}</> :
      <>
        <small>{state.summary.name} · {state.summary.className} · Lv. {state.summary.level}</small>
        {mode === "new" && <p role="status">{t("빌드가 생성되었습니다.", "Build created.")}</p>}
        {item && (item.raw ? <>
          <button onClick={() => { setMode("compare"); setMessage(""); }}>{t("내 빌드에 비교", "Compare with my build")}</button>
          <button onClick={() => { setMode(mode === "equip" ? null : "equip"); setMessage(""); }}>{t("바로 장착", "Equip to a slot")}</button>
          {mode === "equip" && <EquipPicker raw={item.raw} bridge={live!} onDone={() => { setMode(null); setMessage(t("장착했습니다.", "Item equipped.")); }} />}
          {mode === "compare" && <ItemCompareModal state={state} busy={false} pasted={{ seq: 1, text: item.raw }}
            slotLabel={s => equipmentSlotLabel(s, isKo)} playerContext={requirementContext(state)} prepareBuild={bridge.prepare}
            onEquipped={next => { bridge.apply(next); setMode(null); setMessage(t("장착했습니다.", "Item equipped.")); }} onClose={() => setMode(null)} />}
        </> : <p>{t("장착에 필요한 원본 아이템 텍스트가 없습니다.", "The source item text required for equipping is unavailable.")}</p>)}
        {target.type === "gem" && <GemActions gem={target} bridge={live!} onDone={setMessage} />}
        {target.type === "passive" && <>
          <button disabled={Boolean(locked || target.node.isAnointOnly)} onClick={() => void focus(() => bridge.focusPassive(target.node.id))}>{t("패시브 트리에서 위치 보기", "Locate on passive tree")}</button>
          {(locked || target.node.isAnointOnly) && <p>{target.node.isAnointOnly ? t("트리에 표시되지 않는 주입 전용 패시브입니다.", "This anoint-only passive has no visible tree location.") : t("현재 빌드에서는 선행 패시브가 잠겨 있습니다.", "Prerequisite passives are locked in this build.")}</p>}
        </>}
        {target.type === "rune" && <><button onClick={() => void focus(() => bridge.editSlot())}>{t("장비 탭에서 소켓 보기", "Inspect equipment sockets")}</button><p>{t("장비에서 소켓과 적용 효과를 확인하세요.", "Inspect the equipment socket before applying this augment.")}</p>
          {state.slots.filter(s => s.kind === "equipment" && runeSlotMatches(s.name, target.slot)).map(s => <button key={s.name}
            onClick={() => void focus(() => bridge.editSlot(s.name))}>{equipmentSlotLabel(s.name, isKo)}</button>)}</>}
      </>}
    {message && <p role="status">{message}</p>}{error != null && <p role="alert">{formatApiError(error, isKo)}</p>}
  </section>;
}
