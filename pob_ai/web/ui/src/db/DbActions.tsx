import { useEffect, useRef, useState } from "react";
import { api, formatApiError } from "../api";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import { equipmentSlotLabel } from "../equipmentSlots";
import { newSkillGroupPatch } from "../skillGroups";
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
  const { isKo, lang, tKey } = useI18n();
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
  const label = (s: string) => equipmentSlotLabel(s, lang);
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
    {snapshot.loading && <span role="status">{tKey("db.actions.checkingSlots", "Checking equipment slots…")}</span>}
    {snapshot.error != null && <p role="alert">{formatApiError(snapshot.error, isKo)} <button onClick={snapshot.retry}>{tKey("common.retry", "Retry")}</button></p>}
    {preview && <>
      <label>{tKey("db.actions.equipSlot", "Equipment slot")} <select value={preview.result.slot} disabled={saving} onChange={e => setSlot(e.target.value)}>
        {preview.result.candidateSlots.map(s => <option key={s} value={s}>{label(s)}</option>)}</select></label>
      <p>{preview.result.currentItem ? tKey("db.actions.replace", "Replace") + " · " + preview.result.currentItem.name : tKey("db.actions.emptySlot", "This slot is empty.")}</p>
      {preview.result.displaced.length > 0 && <p>{tKey("db.actions.alsoUnequips", "Also unequips")} · {preview.result.displaced.map(label).join(", ")}</p>}
      <button disabled={saving} onClick={() => void equip()}>{preview.result.currentItem || preview.result.displaced.length
        ? tKey("db.actions.confirmReplace", "Confirm replacement") : tKey("db.actions.confirmEquip", "Confirm equip")}</button>
    </>}
    {error != null && <p role="alert">{formatApiError(error, isKo)}</p>}
  </div>;
}

function GemActions({ gem, bridge, onDone }: { gem: Extract<ActionTarget, {type: "gem"}>; bridge: Bridge; onDone: (notice: "added_to_skills") => void }) {
  const { isKo, tKey } = useI18n();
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
      const patch = asGroup
        ? newSkillGroupPatch(current.skills.groups, gem.name, gem.level, gem.quality)
        : { group: group!.index, index: group!.gems.length + 1, name: gem.name,
          support: gem.support, level: gem.level, quality: gem.quality };
      const next = await api.patchSkillGem(current.sessionId, { ...patch, expectedRevision: current.history?.revision });
      bridge.apply(next); setChoosing(false); onDone("added_to_skills");
    } catch (cause) { setError(cause); } finally { setSaving(false); }
  };
  if (gem.clientOnly) {
    return (
      <p>
        {tKey(
          "db.actions.clientOnlyGemAction",
          "This PoE 2 1.0.0 client-extracted gem cannot be added to a build until PoB calculation engine support lands.",
        )}
      </p>
    );
  }
  if (gem.restricted) return <p>{tKey("db.actions.grantedSkill", "This skill is granted by an item or passive.")}</p>;
  return <>
    {!gem.support && <button disabled={saving || (state.skills.skillSlots != null && (state.skills.usedSkillSlots ?? 0) >= state.skills.skillSlots)}
      onClick={() => void add(true)}>{tKey("db.actions.addNewSkillGroup", "Add as a new skill group")}</button>}
    <button disabled={saving} onClick={() => { setChoosing(!choosing); setGroupId(null); setError(undefined); }}>
      {gem.support ? tKey("db.actions.chooseSkillToSupport", "Choose a skill to support") : tKey("db.actions.linkExistingGroup", "Link to an existing group")}</button>
    {choosing && <div className="db-action-form">
      <label>{tKey("db.actions.skillGroup", "Skill group")} <select value={group?.index ?? ""} disabled={saving} onChange={e => void chooseGroup(Number(e.target.value) || null)}>
        <option value="">{tKey("db.actions.selectGroup", "Select a group")}</option>{groups.map(g => <option key={g.index} value={g.index}>{g.index} · {g.label || g.gems.find(m => !m.support)?.name}</option>)}</select></label>
      {!groups.length && <p>{tKey("db.actions.noOpenSockets", "There are no open sockets in an editable group.")}</p>}
      {group && !compatibility.result && <span role="status">{tKey("db.actions.checkingCompatibility", "Checking compatibility…")}</span>}
      {data && !compatible && <p>{tKey("db.actions.incompatibleGem", "This gem is incompatible with the selected group.")}</p>}
      {compatibility.result?.status === "failed" && <p role="alert">{formatApiError(compatibility.result.error, isKo)} <button onClick={compatibility.retry}>{tKey("common.retry", "Retry")}</button></p>}
      <button disabled={saving || !compatible} onClick={() => void add(false)}>{tKey("db.actions.linkToGroup", "Link to this group")}</button>
    </div>}
    {error != null && <p role="alert">{formatApiError(error, isKo)}</p>}
  </>;
}

function NewBuildForm({ game, target, index, bridge }: { game: GameId; target: ActionTarget; index?: DbIndex; bridge: DbBuildBridge }) {
  const { tKey, isKo, lang } = useI18n();
  const { packs } = useGameI18n();
  const rawPack = packs[game];
  // 언어 전환 직후 이전 언어(예: ko) 캐시 팩이 다른 언어(ja) UI에 노출되지 않도록 팩 언어를 확인한다.
  const activePack = rawPack && rawPack.lang === lang ? rawPack : undefined;
  const useLocalizedPack = isKo || (lang === "ja" && game === "poe2");
  const tree = useDbTree(game, undefined, true);
  const [className, setClassName] = useState("");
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
    <label>{tKey("db.actions.class", "Class")} <select required value={className} onChange={e => setClassName(e.target.value)} disabled={busy}>
      <option value="">{tKey("db.actions.select", "Select")}</option>{tree.data?.characterClasses.classes.map(c => <option key={c.name} value={c.name}>{(useLocalizedPack && activePack?.classes?.[c.name]) || c.name}</option>)}</select></label>
    {tree.error != null && <p role="alert">{formatApiError(tree.error, isKo)} <button type="button" onClick={tree.retry}>{tKey("common.retry", "Retry")}</button></p>}
    <label>{tKey("db.actions.characterLevel", "Character level")} <input type="number" min={1} max={100} required value={level || ""} disabled={busy} onChange={e => setLevel(Number(e.target.value))} /></label>
    {needsSkill && <><label>{tKey("db.actions.primaryActiveGem", "Primary active gem")} <select required value={primary} disabled={busy} onChange={e => setPrimary(e.target.value)}>
      <option value="">{tKey("db.actions.select", "Select")}</option>{index?.gems.filter(g => !g.support && !g.fromItem && !g.fromTree && !g.clientOnly).map(g => <option key={g.id} value={g.name}>{(isKo && g.nameKo) || (lang === "ja" && game === "poe2" && activePack?.gems?.[g.name]) || g.name}</option>)}</select></label>
      <p>{tKey("db.actions.supportAfterCreateHint", "After creation, check group compatibility and link the support gem.")}</p></>}
    <button disabled={busy || !className || (needsSkill && !primary)}>{tKey("db.actions.createBuild", "Create build")}</button>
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
  const { isKo, lang, tKey } = useI18n();
  const [mode, setMode] = useState<"new" | "compare" | "equip" | null>(null);
  const [notice, setNotice] = useState<"equipped" | "added_to_skills" | null>(null);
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
  const noticeText =
    notice === "equipped"
      ? tKey("db.actions.equipped", "Item equipped.")
      : notice === "added_to_skills"
        ? tKey("db.actions.addedToSkills", "Added to skills.")
        : "";
  return <section className="db-actions" aria-label={tKey("db.actions.title", "Build actions")}>
    <h3>{tKey("db.actions.title", "Build actions")}</h3>
    {mismatch ? <p>{tKey("db.actions.mismatch", "The game or tree version differs from your build.")}</p> :
      !state ? target.type === "gem" && target.clientOnly ? <p>{tKey("db.actions.clientOnlyGemSummary", "Client-extracted PoE 2 1.0.0 gem (DB reference only until PoB engine support lands).")}</p> : target.type === "gem" && target.restricted ? <p>{tKey("db.actions.grantedSkill", "This skill is granted by an item or passive.")}</p> : <>
        <button onClick={() => setMode("new")}>{tKey("db.actions.startBuildWithEntry", "Start a build with this entry")}</button>
        {mode === "new" && <NewBuildForm game={game} target={target} index={index} bridge={bridge} />}</> :
      <>
        <small>{state.summary.name} · {state.summary.className} · Lv. {state.summary.level}</small>
        {mode === "new" && <p role="status">{tKey("db.actions.buildCreated", "Build created.")}</p>}
        {item && (item.raw ? <>
          <button onClick={() => { setMode("compare"); setNotice(null); }}>{tKey("db.actions.compareWithBuild", "Compare with my build")}</button>
          <button onClick={() => { setMode(mode === "equip" ? null : "equip"); setNotice(null); }}>{tKey("db.actions.equipNow", "Equip to a slot")}</button>
          {mode === "equip" && <EquipPicker raw={item.raw} bridge={live!} onDone={() => { setMode(null); setNotice("equipped"); }} />}
          {mode === "compare" && <ItemCompareModal state={state} busy={false} pasted={{ seq: 1, text: item.raw }}
            slotLabel={s => equipmentSlotLabel(s, lang)} playerContext={requirementContext(state)} prepareBuild={bridge.prepare}
            onEquipped={next => { bridge.apply(next); setMode(null); setNotice("equipped"); }} onClose={() => setMode(null)} />}
        </> : <p>{tKey("db.actions.noRawText", "The source item text required for equipping is unavailable.")}</p>)}
        {target.type === "gem" && <GemActions gem={target} bridge={live!} onDone={setNotice} />}
        {target.type === "passive" && <>
          <button disabled={Boolean(locked || target.node.isAnointOnly)} onClick={() => void focus(() => bridge.focusPassive(target.node.id))}>{tKey("db.actions.locatePassive", "Locate on passive tree")}</button>
          {(locked || target.node.isAnointOnly) && <p>{target.node.isAnointOnly ? tKey("db.actions.anointOnlyPassive", "This anoint-only passive has no visible tree location.") : tKey("db.actions.lockedPassive", "Prerequisite passives are locked in this build.")}</p>}
        </>}
        {target.type === "rune" && <><button onClick={() => void focus(() => bridge.editSlot())}>{tKey("db.actions.inspectSockets", "Inspect equipment sockets")}</button><p>{tKey("db.actions.inspectSocketsHint", "Inspect the equipment socket before applying this augment.")}</p>
          {state.slots.filter(s => s.kind === "equipment" && runeSlotMatches(s.name, target.slot)).map(s => <button key={s.name}
            onClick={() => void focus(() => bridge.editSlot(s.name))}>{equipmentSlotLabel(s.name, lang)}</button>)}</>}
      </>}
    {noticeText && <p role="status">{noticeText}</p>}{error != null && <p role="alert">{formatApiError(error, isKo)}</p>}
  </section>;
}
