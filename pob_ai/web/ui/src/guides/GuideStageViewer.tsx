import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ChartNoAxesColumn, Gem, GitCompareArrows, Network, Shield } from "lucide-react";
import { PassiveTreeCanvas } from "../components/PassiveTreeCanvas";
import { PoeRuneTooltip } from "../components/PoeTooltip";
import { ResourceError } from "../db/DbNotice";
import { equipmentSlotLabel } from "../equipmentSlots";
import { useI18n } from "../i18n";
import type { SinTreeOverlay, TreeLayout } from "../types";
import {
  GuideEntityButton, GuideGemTooltip, GuideIcon, GuideSlotTooltip,
  stageNode, useGuideLanguage, useGuideTree,
} from "./GuideEntity";
import type { GuideFocusTarget, GuideStageSnapshot } from "./types";

interface GuideStageViewerProps {
  guideId: string;
  stageId?: string;
  snapshot: GuideStageSnapshot;
  previousSnapshot?: GuideStageSnapshot | null;
  focusTarget?: GuideFocusTarget | null;
}

const tabs = [
  ["tree", Network, "패시브 트리", "Tree"],
  ["skills", Gem, "스킬", "Skills"],
  ["gear", Shield, "장비", "Gear"],
  ["stats", ChartNoAxesColumn, "핵심 스탯", "Stats"],
] as const;
type ViewerTab = typeof tabs[number][0];

export function compareStages(current: GuideStageSnapshot, previous?: GuideStageSnapshot | null): SinTreeOverlay | null {
  if (!previous || previous.game !== current.game || !current.layoutKey ||
    previous.treeVersion !== current.treeVersion || previous.layoutKey !== current.layoutKey) return null;
  const before = new Set(previous.tree.allocatedIds);
  const after = new Set(current.tree.allocatedIds);
  const addIds = [...after].filter(id => !before.has(id));
  const refundIds = [...before].filter(id => !after.has(id));
  return { addIds, refundIds, visible: true };
}

// 정적 레이아웃은 여러 단계가 공유하므로 수정하지 않는다. 회수된 클러스터도 비교 중에는 원래 좌표에 표시한다.
export function stageLayout(base: TreeLayout, current: GuideStageSnapshot, previous?: GuideStageSnapshot | null): TreeLayout {
  const nodes = new Map(base.nodes.map(node => [node.id, stageNode(node, current)]));
  for (const node of Object.values(current.tree.dynamicNodes ?? {})) nodes.set(node.id, node);
  if (previous?.tree.dynamicNodes) {
    for (const id of previous.tree.allocatedIds) {
      const removed = previous.tree.dynamicNodes[id];
      if (removed && !nodes.has(id)) nodes.set(id, removed);
    }
  }
  return { ...base, nodes: [...nodes.values()] };
}

export function GuideStageViewer({ guideId, stageId, snapshot, previousSnapshot, focusTarget }: GuideStageViewerProps) {
  const { t } = useI18n();
  const { translateClass, translateGem } = useGuideLanguage(snapshot.game);
  const [tab, setTab] = useState<ViewerTab>("tree");
  const [compare, setCompare] = useState(false);
  const [highlight, setHighlight] = useState<{ ids: number[]; seq: number } | null>(null);
  const { game, tree, treeVersion, className, ascendancy } = snapshot;
  const resource = useGuideTree(game, guideId, treeVersion);
  const diff = useMemo(() => compareStages(snapshot, previousSnapshot), [snapshot, previousSnapshot]);
  const overlay = compare ? diff : null;
  const showPrevious = overlay ? previousSnapshot : null;
  const layout = useMemo(() => resource.data && stageLayout(resource.data, snapshot, showPrevious),
    [resource.data, snapshot, showPrevious]);

  const target = focusTarget?.kind === "passive"
    ? (!focusTarget.treeVersion || focusTarget.treeVersion === treeVersion ? focusTarget : null)
    : (!stageId || focusTarget?.stageId === stageId ? focusTarget : null);
  useEffect(() => {
    if (target?.kind === "passive") {
      setTab("tree");
      setHighlight(last => ({ ids: [target.nodeId], seq: (last?.seq ?? 0) + 1 }));
    } else {
      setHighlight(null);
      if (target) setTab(target.kind === "slot" ? "gear" : "skills");
    }
  }, [target, snapshot.snapshotId]);
  const missing = useMemo(() => {
    if (!layout) return [];
    const ids = new Set(layout.nodes.map(node => node.id));
    return tree.allocatedIds.filter(id => !ids.has(id));
  }, [layout, tree.allocatedIds]);
  const focusMissing = layout && highlight && !layout.nodes.some(node => node.id === highlight.ids[0]);

  return (
    <section className="guide-stage-view" aria-label={t("단계별 빌드", "Stage build")}>
      <header className="guide-view-heading">
        <strong>{translateClass(game, ascendancy && ascendancy !== "None" ? ascendancy : className).text}</strong>
        <span>Lv. {snapshot.level}</span>
        {snapshot.mainSkill && <span>{translateGem(game, snapshot.mainSkill).text}</span>}
        {snapshot.presetLabel && <span>{snapshot.presetLabel}</span>}
      </header>
      <div className="guide-view-tools">
        <div className="guide-view-tabs" role="group" aria-label={t("빌드 보기", "Build views")}>
          {tabs.map(([key, Icon, ko, en]) => (
            <button type="button" key={key} aria-pressed={tab === key} onClick={() => setTab(key)}>
              <Icon size={15} aria-hidden />{t(ko, en)}
            </button>
          ))}
        </div>
        {tab === "tree" && diff && (
          <button type="button" className="guide-view-diff" aria-pressed={compare} onClick={() => setCompare(!compare)}>
            <GitCompareArrows size={15} aria-hidden />
            {t("이전 단계 비교", "Compare previous")}
            <span className="guide-add">+{diff.addIds.length}</span>
            <span className="guide-refund">−{diff.refundIds.length}</span>
          </button>
        )}
      </div>
      {tab === "tree" && (
        <>
          {resource.error != null && <ResourceError cause={resource.error} retry={resource.retry} />}
          {resource.loading && <p role="status">{t("패시브 트리 불러오는 중…", "Loading passive tree…")}</p>}
          {missing.length > 0 && <p role="alert">{t("레이아웃에서 찾을 수 없는 할당 노드", "Allocated nodes missing from layout")} · {missing.join(", ")}</p>}
          {(focusMissing || (focusTarget?.kind === "passive" && !target)) && (
            <p role="status">{t("이 단계의 트리에서 해당 노드를 찾을 수 없습니다.", "This node is unavailable in this stage.")}</p>
          )}
        </>
      )}
      {layout && (
        <div className="guide-tree" hidden={tab !== "tree"}>
          <PassiveTreeCanvas key={snapshot.snapshotId} readOnly visible={tab === "tree"}
            layout={layout} allocatedIds={tree.allocatedIds} slots={snapshot.slots}
            selectedClass={className} selectedAscendancy={ascendancy} secondaryAscendancy={snapshot.bloodline}
            level={snapshot.level} treePoints={tree.points} weaponSets={tree.weaponSets}
            dormantWeaponSets={tree.dormantWeaponSets} activeWeaponSet={tree.activeWeaponSet}
            weaponSetCount={tree.weaponSetCount} attributeChoices={tree.attributeChoices}
            variantChoices={tree.variantChoices} masterySelections={tree.masterySelections}
            modifiedNodeOverrides={tree.modifiedNodes} sinOverlay={overlay} sinHighlight={highlight} />
        </div>
      )}
      {tab === "skills" && <StageSkills key={snapshot.snapshotId} snapshot={snapshot} target={target} />}
      {tab === "gear" && <StageGear key={snapshot.snapshotId} snapshot={snapshot} target={target} />}
      {tab === "stats" && <StageStats key={snapshot.snapshotId} snapshot={snapshot} />}
    </section>
  );
}

interface ViewProps {
  snapshot: GuideStageSnapshot;
  target?: GuideFocusTarget | null;
}

function useTargetScroll(target: ViewProps["target"]) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (target) ref.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [target]);
  return ref;
}

export function StageSkills({ snapshot, target }: ViewProps) {
  const { game, skills } = snapshot;
  const { t, isKo } = useI18n();
  const { translateGem } = useGuideLanguage(game);
  const focusRef = useTargetScroll(target);
  return (
    <div className="guide-view-scroll">
      {!skills.groups.length && <p>{t("저장된 스킬이 없습니다.", "No skills captured.")}</p>}
      {skills.groups.map(group => {
        const selected = target?.kind === "skill" && group.index === target.groupIndex;
        return (
          <div key={group.index} ref={selected ? focusRef : undefined} className="guide-skill-group" data-target={selected}>
            <header>
              <strong>{group.label || (group.slot && equipmentSlotLabel(group.slot, isKo)) || t("스킬 그룹", "Skill group") + " " + group.index}</strong>
              {group.index === skills.mainSocketGroup && <span>{t("주 스킬", "Main")}</span>}
              {!group.enabled && <span>{t("비활성", "Disabled")}</span>}
            </header>
            {group.gems.map((gem, i) => (
              <GuideEntityButton key={i} className={"guide-gem-row tone-" + gem.color}
                preview={<GuideGemTooltip game={game} gem={gem} />}>
                <GuideIcon icon={gem.iconUrl} size={28} />
                <span>{translateGem(game, gem.name).text}</span>
                <small>
                  {!gem.enabled ? t("비활성", "Disabled") : gem.support ? t("보조", "Support") : ""}
                  {" "}Lv. {gem.level} · {gem.quality}%
                </small>
              </GuideEntityButton>
            ))}
          </div>
        );
      })}
    </div>
  );
}

export function StageGear({ snapshot, target }: ViewProps) {
  const { game, slots, characterRunes } = snapshot;
  const { t, isKo } = useI18n();
  const { translateItemName } = useGuideLanguage(game);
  const focusRef = useTargetScroll(target);
  const runes = characterRunes?.slots.filter(slot => slot.rune) ?? [];
  return (
    <div className="guide-view-scroll">
      {!slots.some(slot => slot.item) && <p>{t("저장된 장비가 없습니다.", "No equipment captured.")}</p>}
      <div className="guide-gear-grid">
        {slots.map(slot => {
          const item = slot.item;
          if (!item) return null;
          const selected = target?.kind === "slot" && slot.name === target.slotName;
          return (
            <div key={slot.name} ref={selected ? focusRef : undefined} data-target={selected}>
              <GuideEntityButton className={"guide-gear-item tone-" + item.rarity.toLowerCase()}
                preview={<GuideSlotTooltip game={game} slot={slot} />}>
                <GuideIcon icon={item.iconUrl} size={44} />
                <span>
                  <small>{equipmentSlotLabel(slot.name, isKo)}{!slot.active && t(" · 비활성", " · Inactive")}</small>
                  {translateItemName(game, item.title || item.name).text}
                </span>
              </GuideEntityButton>
            </div>
          );
        })}
      </div>
      {runes.length > 0 && (
        <>
          <h3>{t("캐릭터 룬", "Character runes")}{!characterRunes?.active && t(" · 비활성", " · Inactive")}</h3>
          {runes.map(slot => (
            <GuideEntityButton key={slot.name} className="guide-gem-row"
              preview={<PoeRuneTooltip game={game} name={slot.rune} iconUrl={slot.iconUrl}
                fallbackLines={slot.lines} slotLabel={slot.name} playerLevel={snapshot.level} />}>
              <GuideIcon icon={slot.iconUrl} size={28} />
              <span>{translateItemName(game, slot.rune!).text}</span>
              <small>{slot.name}</small>
            </GuideEntityButton>
          ))}
        </>
      )}
    </div>
  );
}

// 원본 키가 있는 값만 표시한다. 계산 조건과 미지원 문구도 같은 화면에서 확인할 수 있다.
const keyStats = [
  ["FullDPS", "전체 DPS", "Full DPS"],
  ["CombinedDPS", "합산 DPS", "Combined DPS"],
  ["TotalDPS", "총 DPS", "Total DPS"],
  ["TotalEHP", "유효 생명력", "Total EHP"],
  ["Life", "생명력", "Life"],
  ["EnergyShield", "에너지 보호막", "Energy shield"],
  ["Mana", "마나", "Mana"],
  ["Spirit", "정신력", "Spirit"],
  ["Armour", "방어도", "Armour"],
  ["Evasion", "회피", "Evasion"],
  ["FireResist", "화염 저항", "Fire resistance"],
  ["ColdResist", "냉기 저항", "Cold resistance"],
  ["LightningResist", "번개 저항", "Lightning resistance"],
  ["ChaosResist", "카오스 저항", "Chaos resistance"],
] as const;

export function StageStats({ snapshot }: { snapshot: GuideStageSnapshot }) {
  const { t, isKo } = useI18n();
  const { stats, configSummary, warnings, unsupportedLines } = snapshot;
  const locale = isKo ? "ko-KR" : "en-US";
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
  const others = Object.keys(stats).filter(name => !keyStats.some(([id]) => id === name));
  const row = (name: string, label: string) => {
    const value = stats[name];
    if (value == null) return null;
    const display = typeof value === "number" ? format.format(value)
      : typeof value === "object" ? JSON.stringify(value) : String(value);
    return (
      <div key={name}>
        <dt>{label}</dt>
        <dd>{display}{typeof value === "number" && name.endsWith("Resist") && "%"}</dd>
      </div>
    );
  };
  return (
    <div className="guide-view-scroll guide-stats">
      <dl>
        {keyStats.map(([key, ko, en]) => row(key, t(ko, en)))}
      </dl>
      {others.length > 0 && (
        <details>
          <summary>{t("기타 스탯", "Other stats")}</summary>
          <dl>{others.map(name => row(name, name))}</dl>
        </details>
      )}
      {[
        { title: t("계산 조건", "Configuration"), lines: configSummary },
        { title: t("주의 사항", "Warnings"), lines: warnings, warning: true },
        { title: t("계산 미지원", "Unsupported lines"), lines: unsupportedLines, warning: true },
      ].map(({ title, lines, warning }) => lines.length > 0 && (
        <section key={title}>
          <h3>{warning && <AlertTriangle size={14} aria-hidden />}{title}</h3>
          <ul>{lines.map((line, i) => <li key={i}>{line}</li>)}</ul>
        </section>
      ))}
      <footer>
        <span>Lv. {snapshot.level}</span>
        {snapshot.pobVersion && <span>PoB {snapshot.pobVersion}</span>}
        <span>{t("트리", "Tree")} {snapshot.treeVersion}</span>
        <span>{t("저장", "Captured")} {new Date(snapshot.capturedAt).toLocaleString(locale)}</span>
      </footer>
    </div>
  );
}
