import { Fragment, useEffect } from "react";
import { EntryHistory, formatVariantLabel } from "./DbChanges";
import { stripPobVersion } from "./patchVersionLabels";
import { ResourceError } from "./DbNotice";
import { reportDbView } from "./metrics";
import { useI18n } from "../i18n";
import { PobLoadMask } from "../components/PobLoadMask";
import { PoeGemTooltip, PoeItemTooltip, PoePassiveTooltip, PoeRuneTooltip } from "../components/PoeTooltip";
import { passivePrerequisites } from "../passiveNodeUnlock";
import type { GameId, ItemSummary, TreeAssetManifest, TreeLayout } from "../types";
import { DbActions, requirementContext, type ActionTarget } from "./DbActions";
import { DbItemModPools } from "./DbItemModPools";
import { craftPath } from "../craft/route";
import type { DbBuildBridge } from "./buildBridge";
import { useDbDetail } from "./data";
import { facetLabel } from "./rows";
import type { DbCategory, DbGemLevel, DbIndex, DbItemDetail } from "./types";

// 기본 표시 아이템과 일치하는 변형 항목을 찾아 중복 "기본 변형" 선택지 없이 초기값으로 사용한다.
function defaultVariantOf(item: ItemSummary, variants: NonNullable<DbItemDetail["variants"]>) {
  const baseJson = JSON.stringify(item);
  return variants.find(v => JSON.stringify(v.item) === baseJson) ?? variants[variants.length - 1];
}

function ScalingTable({ rows, level }: { rows: DbGemLevel[]; level: number }) {
  const { tKey } = useI18n();
  const columns: [keyof DbGemLevel, string, string?][] = [
    ["level", tKey("db.scaling.gemLevel", "Gem level")],
    ["reqLevel", tKey("db.scaling.reqLevel", "Required level")],
    ["reqStr", tKey("db.scaling.str", "Str")],
    ["reqDex", tKey("db.scaling.dex", "Dex")],
    ["reqInt", tKey("db.scaling.int", "Int")],
    ["cost", tKey("db.scaling.cost", "Cost")],
    ["reservation", tKey("db.scaling.reservation", "Reservation")],
    ["attackDamagePct", tKey("db.scaling.attackDamage", "Attack damage"), "%"],
    ["damageEffectiveness", tKey("db.scaling.damageEffectiveness", "Damage effectiveness"), "%"],
    ["attackSpeedPct", tKey("db.scaling.attackSpeed", "Attack speed"), "%"],
    ["castTime", tKey("db.scaling.castTime", "Cast time"), "s"],
    ["costMultiplier", tKey("db.scaling.costMultiplier", "Cost multiplier"), "%"],
    ["reservationMultiplier", tKey("db.scaling.reservationMultiplier", "Reservation multiplier"), "%"],
    ["additionalReservation", tKey("db.scaling.additionalSpiritReservation", "Additional spirit reservation")],
    ["critChance", tKey("db.scaling.critChance", "Critical chance"), "%"],
    ["cooldown", tKey("db.scaling.cooldown", "Cooldown"), "s"],
    ["primaryStats", tKey("db.scaling.effects", "Effects")],
  ];
  const visible = columns.filter(([key]) => rows.some(row => Array.isArray(row[key]) ? (row[key] as string[]).length > 0 : row[key] != null));
  return <details className="db-scaling"><summary>{tKey("db.scalingByLevel", "Stats by level")} <small>{rows.length}</small></summary>
    <div className="db-table-scroll" tabIndex={0}><table><thead><tr>{visible.map(([key, label]) => <th key={key}>{label}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.level} className={row.level === level ? "current" : ""}>{visible.map(([key, ,unit]) => {
        const value = row[key];
        return <td key={key}>{Array.isArray(value) ? value.map((s, i) => <Fragment key={i}>{i > 0 && <br />}{s}</Fragment>) :
          value == null ? "—" : String(value) + (unit ?? "")}</td>;
      })}</tr>)}</tbody></table></div></details>;
}

interface Props {
  game: GameId; category: DbCategory; id: string; pinned: boolean; params: URLSearchParams; index?: DbIndex;
  assets?: TreeAssetManifest; assetError?: unknown; retryAssets: () => void;
  tree?: TreeLayout; bridge: DbBuildBridge; setOption: (key: string, value: string) => void;
}
export function DbInspector({ game, category, id, pinned, params, index, tree, assets, assetError, retryAssets, bridge, setOption }: Props) {
  const { tKey, isKo, lang } = useI18n();
  const request = useDbDetail(game, category, id);
  const passiveNode =
    category === "passives" && tree
      ? tree.nodes.find((n) => tree.treeVersion + ":" + n.id === id || String(n.id) === id)
      : undefined;
  const loadedForReport =
    pinned &&
    (category === "passives"
      ? Boolean(passiveNode)
      : request.error == null && Boolean(request.data));
  // 고정 상세 화면이 오류 없이 로드 완료된 경우에만 1회 보고한다(호버·미로딩·404 제외).
  useEffect(() => {
    if (!loadedForReport) return;
    reportDbView({ game, section: category, event: "detail", id });
  }, [loadedForReport, game, category, id]);
  const opts = pinned ? params : new URLSearchParams();
  const player = bridge.state?.game === game ? requirementContext(bridge.state) : undefined;
  const pick = (
    label: string,
    key: string,
    value: string | number,
    options: [string | number, string][],
    onSelect?: (nextValue: string) => void,
  ) =>
    <label>{label}<select aria-label={label} value={String(value)} disabled={!pinned}
      onChange={e => (onSelect ? onSelect(e.target.value) : setOption(key, e.target.value))}>
      {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}</select></label>;
  const invalid = (key: string) => <div className="db-notice" role="alert">{tKey("db.inspector.invalidOption", "This option is not available for this entry.")} <button onClick={() => setOption(key, "")}>{tKey("db.inspector.showDefault", "Show default")}</button></div>;
  const actions = (target: ActionTarget, selection: string) => pinned ? <DbActions key={[game, category, id, selection].join("/")}
    game={game} version={category === "passives" ? tree?.treeVersion : index?.treeVersion ?? undefined} target={target} bridge={bridge} index={index} /> :
    <p className="db-muted">{tKey("db.selectToUse", "Select this entry to use it with a build.")}</p>;
  if (category === "passives") {
    if (!tree) return null;
    const node = passiveNode;
    if (!node) return <p className="db-notice" role="alert">{tKey("db.nodeNotFound", "Node not found in this tree version.")}</p>;
    const allocated = bridge.state?.game === game && bridge.state.summary.treeVersion === tree.treeVersion ? new Set(bridge.state.tree.allocatedIds) : null;
    const prerequisites = passivePrerequisites(node);
    const unlocks = tree.nodes.filter(n => passivePrerequisites(n).includes(node.id));
    const isAllocated = Boolean(allocated?.has(node.id));
    return <>
      <div className="db-tooltip"><PoePassiveTooltip game={game} node={node} assets={assets}
        statusKind={allocated ? (isAllocated ? "allocated" : "unallocated") : undefined}
        statusText={allocated ? (isAllocated ? tKey("db.inspector.allocated", "Allocated") : tKey("db.inspector.unallocated", "Unallocated")) : undefined}
        unlockPrereqs={tree.nodes.filter(n => prerequisites.includes(n.id)).map(n => ({ node: n, allocated: Boolean(allocated?.has(n.id)) }))}
        unlocksHiddenNodes={unlocks} /></div>
      {assetError != null && <ResourceError cause={assetError} retry={retryAssets} />}
      {actions({ type: "passive", node }, "")}<EntryHistory meta={index?.historyMeta} game={game} treeVersion={tree.treeVersion} />
    </>;
  }
  if (request.error != null) return <ResourceError cause={request.error} retry={request.retry} />;
  if (!request.data) return <PobLoadMask variant="compact" label={tKey("db.loadingEntry", "Loading entry…")} />;
  const detail = request.data;
  if (detail.category === "items") {
    const d = detail.value;
    const variants = d.variants ?? [];
    const param = opts.get("variant");
    const variant = param == null ? undefined : variants.find(v => String(v.index) === param);
    if (param != null && !variant) return invalid("variant");
    const defaultVariant = variants.length > 0 ? defaultVariantOf(d.item, variants) : undefined;
    const activeVariant = variant ?? defaultVariant;
    const item = activeVariant?.item ?? d.item;
    const variantIds = new Set(variants.map(v => v.index));
    const handleSelectVariant = pinned && variants.length > 0
      ? (nextIndex: number) => {
          if (!variantIds.has(nextIndex)) return;
          setOption("variant", defaultVariant && nextIndex === defaultVariant.index ? "" : String(nextIndex));
        }
      : undefined;
    return <>{variants.length > 0 && activeVariant && <div className="db-options">{pick(
      tKey("db.variant", "Variant"),
      "variant",
      activeVariant.index,
      variants.map(v => [v.index, formatVariantLabel(v.label, index?.treeVersion, lang)] as [number, string]),
      next => setOption("variant", defaultVariant && next === String(defaultVariant.index) ? "" : next),
    )}</div>}
      <div className="db-tooltip"><PoeItemTooltip game={game} item={item} playerContext={player} floating={false} /></div>
      {d.modPools && d.modPools.length > 0 && (
        <DbItemModPools
          key={game + "/" + id}
          game={game}
          modPools={d.modPools}
          activeVariantIndex={activeVariant?.index}
          onSelectVariant={handleSelectVariant}
        />
      )}
      {pinned && game === "poe2" && d.kind === "base" && (
        <div className="db-actions" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
          <a
            href={craftPath({ game, base: d.item.baseName || d.item.name })}
            className="btn btn-sm btn-gold"
            style={{ textDecoration: "none" }}
          >
            {tKey("db.actions.openCraftSim", "In-Game Crafting Simulator")}
          </a>
        </div>
      )}
      {actions({ type: "item", item }, String(activeVariant?.index ?? ""))}<EntryHistory entries={d.history} meta={index?.historyMeta} game={game} treeVersion={index?.treeVersion} /></>;
  }
  if (detail.category === "gems") {
    const d = detail.value;
    const versions = d.versions ?? [];
    const verParam = opts.get("ver");
    const selectedVersion = verParam ? versions.find(v => v.versionId === verParam) : undefined;
    if (verParam && !selectedVersion) return invalid("ver");
    const hasClientVersion = versions.some(v => v.source === "client_ggpk");
    const currentVersionLabel = hasClientVersion
      ? "PoE 2 0.5"
      : formatVariantLabel("Current", index?.treeVersion, lang);
    const versionOptions: [string, string][] = [
      ...versions.filter(v => v.source === "snapshot").map(v => [v.versionId, stripPobVersion(v.label) || v.label] as [string, string]),
      ["", currentVersionLabel],
      ...versions.filter(v => v.source === "client_ggpk").map(v => [v.versionId, stripPobVersion(v.label) || v.label] as [string, string]),
    ];

    const availableLevels = selectedVersion ? selectedVersion.availableLevels : d.availableLevels;
    const rawLevel = opts.has("lv") ? Number(opts.get("lv")) : (selectedVersion ? selectedVersion.defaultLevel : d.defaultLevel);
    const level = selectedVersion
      ? (availableLevels.includes(rawLevel) ? rawLevel : selectedVersion.defaultLevel)
      : rawLevel;
    if (!selectedVersion && !d.availableLevels.includes(level)) return invalid("lv");

    const qualities = selectedVersion ? [0] : (d.availableQualities ?? [d.defaultQuality ?? 0]);
    const rawQuality = opts.has("qual") ? Number(opts.get("qual")) : (selectedVersion ? 0 : d.defaultQuality ?? 0);
    const quality = selectedVersion ? 0 : rawQuality;
    if (!selectedVersion && !qualities.includes(quality)) return invalid("qual");

    const tooltip = selectedVersion
      ? selectedVersion.levelTooltips[level] ?? selectedVersion.levelTooltips[selectedVersion.defaultLevel]
      : d.qualityTooltips?.[quality]?.[level] ?? (quality === (d.defaultQuality ?? 0)
        ? d.levelTooltips[level] ?? (level === d.defaultLevel ? d.tooltip : undefined) : undefined);
    const row = index?.gems.find(r => r.id === id);
    const isClientOnlyGem = Boolean(
      d.clientOnly || row?.clientOnly || (d.datamined && d.datamined.isNewInClient === true),
    );
    return <><div className="db-options">
      {versions.length > 0 && pick(tKey("db.inspector.version", "Version"), "ver", selectedVersion?.versionId ?? "", versionOptions)}
      {pick(tKey("db.scaling.gemLevel", "Gem level"), "lv", level, availableLevels.map(l => [l, String(l)]))}
      {!selectedVersion && qualities.length > 1 && pick(tKey("db.inspector.quality", "Quality"), "qual", quality, qualities.map(q => [q, q + "%"]))}
    </div>
      {isClientOnlyGem && !selectedVersion && <p className="db-version-note">
        {tKey(
          "db.inspector.clientOnlyGemNote",
          "New gem extracted directly from PoE 2 1.0.0 client GGPK. Available in DB reference view until PoB calculation engine support lands.",
        )}
      </p>}
      {selectedVersion && <p className="db-version-note">{selectedVersion.source === "client_ggpk"
        ? (selectedVersion.partialClientNote
          ? tKey(
              "db.inspector.clientPartialNote",
              "Tooltip reflects measured PoE 2 1.0.0 client properties & requirements; see Version history below for detailed stat changes.",
            )
          : tKey(
              "db.inspector.clientFullNote",
              "Tooltip reflects measured PoE 2 1.0.0 client GGPK values.",
            ))
        : tKey(
            "db.inspector.snapshotNote",
            "Historical patch snapshot (recorded at Lv.1, Lv.20 & max level).",
          )}</p>}
      {tooltip ? <div className="db-tooltip"><PoeGemTooltip game={game} tooltip={tooltip} iconUrl={d.iconUrl} playerContext={player} floating={false} /></div> :
        <p role="alert">{tKey("db.inspector.noSourceTooltip", "No source tooltip is available for this combination.")}</p>}
      {!selectedVersion && d.levelTable.length > 0 && <ScalingTable rows={d.levelTable} level={level} />}
      {!selectedVersion && tooltip && actions({ type: "gem", name: d.name, support: d.support, level, quality, restricted: Boolean(d.fromItem || d.fromTree || row?.fromItem || row?.fromTree), clientOnly: isClientOnlyGem }, level + "/" + quality)}
      <EntryHistory entries={d.history} meta={index?.historyMeta} game={game} treeVersion={index?.treeVersion} />
    </>;
  }
  const d = detail.value;
  if (d.item) return <><div className="db-tooltip"><PoeItemTooltip game={game} item={d.item} floating={false} playerContext={player} /></div>
    {d.modPools && d.modPools.length > 0 && (
      <DbItemModPools key={game + "/" + id} game={game} modPools={d.modPools} />
    )}
    {actions({ type: "item", item: d.item }, "")}<EntryHistory entries={d.history} meta={index?.historyMeta} game={game} treeVersion={index?.treeVersion} /></>;
  const slots = d.slotOrder?.length ? d.slotOrder : Object.keys(d.runeBySlot ?? {});
  const slot = opts.get("slot") ?? slots[0];
  if (opts.has("slot") && !slots.includes(slot)) return invalid("slot");
  const meta = d.runeBySlot?.[slot];
  if (!meta) return <p role="alert">{tKey("db.inspector.noSlotData", "No source data is available for this slot.")}</p>;
  const facetLang = lang === "ja" && game === "poe2" ? "ja" : isKo ? "ko" : "en";
  return <><div className="db-options">{pick(tKey("db.inspector.appliesTo", "Applies to"), "slot", slot, slots.map(s => [s, facetLabel("slot", s, game, facetLang)]))}</div>
    <div className="db-tooltip"><PoeRuneTooltip floating={false} game={game} name={d.name} meta={meta} iconUrl={d.iconUrl}
      slotLabel={facetLabel("slot", slot, game, facetLang)} playerLevel={player?.level} /></div>
    {actions({ type: "rune", slot }, slot)}<EntryHistory entries={d.history} meta={index?.historyMeta} game={game} treeVersion={index?.treeVersion} /></>;
}
