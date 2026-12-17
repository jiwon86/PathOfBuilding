// 정복전 아틀라스 우측 인텔 패널: 성채 상세 · 군주/요새 랭킹 · 점령 피드 · 공성 타겟 파인더와 관심 목록.
// 상태는 WarAtlasPage가 소유하고, 이 패널은 받은 값을 그리고 사용자의 선택을 콜백으로 올려 보낸다.

import React, { useMemo, useState } from "react";
import {
  Bell,
  BellRing,
  BookOpen,
  Castle,
  Compass,
  Crosshair,
  Crown,
  Flag,
  Flame,
  Link2,
  RotateCcw,
  ScrollText,
  Shield,
  Users,
} from "lucide-react";
import crestConquerorsUrl from "../assets/war/crest-conquerors.webp";
import iconBloodmoonUrl from "../assets/war/icon-bloodmoon.webp";
import iconFactionCastlesUrl from "../assets/war/icon-faction-castles.webp";
import iconShieldUrl from "../assets/war/icon-shield.webp";
import logoConquerorsUrl from "../assets/war/logo-conquerors.webp";
import portraitEzomyteUrl from "../assets/war/portrait-ezomyte.webp";
import portraitKaruiUrl from "../assets/war/portrait-karui.webp";
import portraitMarakethUrl from "../assets/war/portrait-maraketh.webp";
import portraitNeutralUrl from "../assets/war/portrait-neutral.webp";
import siegeBadgeUrl from "../assets/war/siege-badge.webp";
import type { LocaleId } from "../locales/registry";
import { buildWarUrl } from "./route";
import type {
  WarCastle,
  WarCastleDetailResponse,
  WarEvent,
  WarFaction,
  WarIntelTab,
  WarStateResponse,
  WarTargetFilter,
  WarWatchlist,
} from "./types";
import { DEFAULT_TARGET_FILTER, filterSiegeTargets, matchesWarQuery, watchlistAlerts } from "./warAnalytics";
import {
  fillWarText,
  formatWarRelativeTime,
  formatWarUtcShort,
  warEventLabel,
  warFactionLabel,
  warText,
  type WarTextDict,
} from "./warI18n";
import { warRules, type WarRuleIcon } from "./warRulesData";

export interface WarIntelPanelProps {
  lang: LocaleId;
  activeTab: WarIntelTab;
  onTabChange: (tab: WarIntelTab) => void;
  state: WarStateResponse | null;
  /** 지금 지도에 그려진 성채(실시간·타임랩스·연대기 중 현재 모드). */
  castles: readonly WarCastle[];
  selectedCastleIndex: number | null;
  selectedCastleDetail: WarCastleDetailResponse | null;
  loadingCastleDetail: boolean;
  highlightedAccount: string | null;
  watchlist: WarWatchlist;
  targetFilter: WarTargetFilter;
  onTargetFilterChange: (filter: WarTargetFilter) => void;
  onSelectCastle: (index: number, opts?: { focusMap?: boolean }) => void;
  onSelectAccount: (account: string | null) => void;
  onToggleWatchCastle: (index: number) => void;
  onToggleWatchAccount: (account: string) => void;
  onCopyShareLink: (url: string) => void;
}

const FINDER_RESULT_LIMIT = 30;

// 성채 상세 배너에 쓰는 세력별 공식 성채 초상화(게임 클라이언트에서 추출).
const FACTION_PORTRAITS: Record<WarFaction, string> = {
  Ezomyte: portraitEzomyteUrl,
  Maraketh: portraitMarakethUrl,
  Karui: portraitKaruiUrl,
  Neutral: portraitNeutralUrl,
};
const ALL_FACTIONS: readonly WarFaction[] = ["Ezomyte", "Maraketh", "Karui", "Neutral"];

// 한 줄 안에 선택 영역과 별도 버튼을 둘 때 쓰는 버튼 초기화(버튼 안에 버튼을 넣지 않기 위함).
const ROW_HIT_STYLE: React.CSSProperties = {
  flex: "1 1 auto",
  minWidth: 0,
  padding: 0,
  border: 0,
  background: "none",
  color: "inherit",
  font: "inherit",
  textAlign: "left",
  cursor: "pointer",
};

function numberLocale(lang: LocaleId): string {
  return lang === "ko" ? "ko-KR" : lang === "ja" ? "ja-JP" : "en-US";
}

function formatCount(value: number, lang: LocaleId): string {
  return value.toLocaleString(numberLocale(lang));
}

function formatStrength(value: number): string {
  return `${Math.round(value * 100)}%`;
}

function factionClass(faction: WarFaction): string {
  return faction.toLowerCase();
}

function FactionBadge({ faction, lang }: { faction: WarFaction; lang: LocaleId }) {
  return <span className={`war-badge war-badge-${factionClass(faction)}`}>{warFactionLabel(faction, lang)}</span>;
}

function StatusBadge({ castle, text }: { castle: WarCastle; text: WarTextDict }) {
  if (castle.isNeutral) return null;
  if (castle.underAttack) {
    return (
      <span className="war-badge war-badge-siege">
        <img className="war-badge-icon" src={siegeBadgeUrl} alt="" aria-hidden="true" width={12} height={12} />
        {text.underAttackShort}
      </span>
    );
  }
  if (castle.isFrontline) return <span className="war-badge war-badge-frontline">{text.frontline}</span>;
  return <span className="war-badge war-badge-interior">{text.interior}</span>;
}

function EventRows({
  events,
  lang,
  onSelectCastle,
  showCastle,
}: {
  events: readonly WarEvent[];
  lang: LocaleId;
  onSelectCastle: WarIntelPanelProps["onSelectCastle"];
  showCastle: boolean;
}) {
  return (
    <div className="war-list">
      {events.map((event) => (
        <button
          key={event.id}
          type="button"
          className="war-list-row"
          onClick={() => onSelectCastle(event.castleIndex, { focusMap: true })}
        >
          <span className="war-list-row-main">
            <span className="war-list-row-title">
              {showCastle ? <span>#{event.castleIndex}</span> : null}
              <span>{warEventLabel(event, lang)}</span>
            </span>
            <span className="war-list-row-sub">
              <span>{formatWarRelativeTime(event.occurredAt, lang)}</span>
              <span>{formatWarUtcShort(event.occurredAt)}</span>
            </span>
          </span>
        </button>
      ))}
    </div>
  );
}

function CastleTab(props: WarIntelPanelProps & { text: WarTextDict }) {
  const {
    lang,
    text,
    castles,
    selectedCastleIndex,
    selectedCastleDetail,
    loadingCastleDetail,
    highlightedAccount,
    watchlist,
    onSelectCastle,
    onSelectAccount,
    onToggleWatchCastle,
    onToggleWatchAccount,
    onCopyShareLink,
  } = props;
  const byIndex = useMemo(() => new Map(castles.map((castle) => [castle.index, castle])), [castles]);

  if (selectedCastleIndex === null) {
    return (
      <div className="war-empty-hint">
        <strong>{text.castleEmptyTitle}</strong>
        <div>{text.castleEmptyHint}</div>
      </div>
    );
  }
  const castle = byIndex.get(selectedCastleIndex);
  if (!castle) {
    return (
      <div className="war-empty-hint">
        <strong>{fillWarText(text.castleTitle, { index: selectedCastleIndex })}</strong>
        <div>{text.castleNotInFrame}</div>
      </div>
    );
  }

  const watchedCastle = watchlist.castles.includes(castle.index);
  const watchedAccount = castle.account !== null && watchlist.accounts.includes(castle.account);
  const highlighted = castle.account !== null && highlightedAccount === castle.account;
  const detail = selectedCastleDetail && selectedCastleDetail.castle.index === castle.index ? selectedCastleDetail : null;
  const neighbors = castle.adjacentIndices
    .map((index) => byIndex.get(index))
    .filter((neighbor): neighbor is WarCastle => neighbor !== undefined);
  const otherLordCastles = detail ? detail.lordCastles.filter((index) => index !== castle.index) : [];

  return (
    <>
      <section className={`war-card ${castle.underAttack ? "is-siege" : ""}`}>
        <div className={`war-castle-hero is-${factionClass(castle.faction)}`}>
          <img
            className="war-castle-hero-img"
            src={FACTION_PORTRAITS[castle.faction]}
            alt=""
            aria-hidden="true"
            decoding="async"
          />
          <div className="war-castle-hero-shade" aria-hidden="true" />
          <div className="war-castle-hero-content">
            <div className="war-card-head">
              <h3 className="war-card-title">
                <Castle size={14} aria-hidden="true" />
                <span>{fillWarText(text.castleTitle, { index: castle.index })}</span>
                <FactionBadge faction={castle.faction} lang={lang} />
              </h3>
              <StatusBadge castle={castle} text={text} />
            </div>
            <div className="war-list-row-sub">
              <span>{text.lord}</span>
              <strong>{castle.account ?? text.unclaimedCastle}</strong>
            </div>
          </div>
        </div>
        <div className="war-intel-stats-grid">
          <div className="war-stat-box">
            <span className="war-stat-label">{text.strength}</span>
            <span className="war-stat-value">{castle.isNeutral ? "-" : formatStrength(castle.relativeStrength)}</span>
          </div>
          <div className="war-stat-box">
            <span className="war-stat-label">{text.commanders}</span>
            <span className="war-stat-value">{castle.isNeutral ? "-" : formatCount(castle.commanders, lang)}</span>
          </div>
          <div className="war-stat-box">
            <span className="war-stat-label">{text.capturedAt}</span>
            <span className="war-stat-value" title={castle.captured ?? undefined}>
              {castle.captured ? formatWarRelativeTime(castle.captured, lang) : "-"}
            </span>
          </div>
          <div className="war-stat-box">
            <span className="war-stat-label">
              {text.coords}
              {castle.isEstimatedCoords ? ` · ${text.estimated}` : ""}
            </span>
            <span className="war-stat-value">
              {castle.blockX.toFixed(castle.isEstimatedCoords ? 1 : 0)}, {castle.blockY.toFixed(castle.isEstimatedCoords ? 1 : 0)}
            </span>
          </div>
          <div className="war-stat-box">
            <span className="war-stat-label">{text.neighbors}</span>
            <span className="war-stat-value">
              {fillWarText(text.enemyNeighbors, { count: castle.enemyNeighborCount })} ·{" "}
              {fillWarText(text.friendlyNeighbors, { count: castle.friendlyNeighborCount })}
            </span>
          </div>
          <div className="war-stat-box">
            <span className="war-stat-label">{text.adjacentCastles}</span>
            <span className="war-stat-value">{fillWarText(text.adjacentCount, { count: castle.adjacentIndices.length })}</span>
          </div>
        </div>
        <div className="war-intel-actions">
          <button
            type="button"
            className="war-btn"
            onClick={() => onCopyShareLink(buildWarUrl({ castle: castle.index }))}
          >
            <Link2 size={13} aria-hidden="true" />
            <span>{text.copyLink}</span>
          </button>
          <button
            type="button"
            className={`war-btn ${watchedCastle ? "is-active" : ""}`}
            aria-pressed={watchedCastle}
            onClick={() => onToggleWatchCastle(castle.index)}
          >
            {watchedCastle ? <BellRing size={13} aria-hidden="true" /> : <Bell size={13} aria-hidden="true" />}
            <span>{watchedCastle ? text.unwatchCastle : text.watchCastle}</span>
          </button>
          {castle.account !== null && (
            <>
              <button
                type="button"
                className={`war-btn ${highlighted ? "is-active" : ""}`}
                aria-pressed={highlighted}
                onClick={() => onSelectAccount(highlighted ? null : castle.account)}
              >
                <Crown size={13} aria-hidden="true" />
                <span>{highlighted ? text.clearHighlight : text.highlightAccount}</span>
              </button>
              <button
                type="button"
                className={`war-btn ${watchedAccount ? "is-active" : ""}`}
                aria-pressed={watchedAccount}
                onClick={() => onToggleWatchAccount(castle.account as string)}
              >
                {watchedAccount ? <BellRing size={13} aria-hidden="true" /> : <Bell size={13} aria-hidden="true" />}
                <span>{watchedAccount ? text.unwatchAccount : text.watchAccount}</span>
              </button>
            </>
          )}
        </div>
        {otherLordCastles.length > 0 && (
          <div className="war-intel-actions">
            {otherLordCastles.map((index) => (
              <button
                key={index}
                type="button"
                className="war-btn"
                onClick={() => onSelectCastle(index, { focusMap: true })}
              >
                #{index}
              </button>
            ))}
          </div>
        )}
      </section>

      <section className="war-card">
        <div className="war-card-head">
          <h3 className="war-card-title">{text.adjacentCastles}</h3>
        </div>
        {neighbors.length === 0 ? (
          <div className="war-empty-hint">{text.adjacentEmpty}</div>
        ) : (
          <div className="war-list">
            {neighbors.map((neighbor) => (
              <button
                key={neighbor.index}
                type="button"
                className="war-list-row"
                onClick={() => onSelectCastle(neighbor.index, { focusMap: true })}
              >
                <span className="war-list-row-main">
                  <span className="war-list-row-title">
                    <span>#{neighbor.index}</span>
                    <FactionBadge faction={neighbor.faction} lang={lang} />
                  </span>
                  <span className="war-list-row-sub">{neighbor.account ?? text.unclaimedCastle}</span>
                </span>
                <span className="war-list-row-meta">
                  <StatusBadge castle={neighbor} text={text} />
                  {!neighbor.isNeutral && <span>{formatStrength(neighbor.relativeStrength)}</span>}
                </span>
              </button>
            ))}
          </div>
        )}
      </section>

      <section className="war-card">
        <div className="war-card-head">
          <h3 className="war-card-title">{text.castleHistory}</h3>
        </div>
        {loadingCastleDetail && !detail ? (
          <div className="war-empty-hint">{text.castleHistoryLoading}</div>
        ) : detail && detail.events.length > 0 ? (
          <EventRows events={detail.events} lang={lang} onSelectCastle={onSelectCastle} showCastle={false} />
        ) : detail ? (
          <div className="war-empty-hint">{text.castleHistoryEmpty}</div>
        ) : null}
      </section>
    </>
  );
}

type RankingView = "lords" | "fortresses";

function RankingsTab(props: WarIntelPanelProps & { text: WarTextDict }) {
  const { lang, text, state, highlightedAccount, selectedCastleIndex, onSelectAccount, onSelectCastle } = props;
  const [view, setView] = useState<RankingView>("lords");
  const [query, setQuery] = useState("");

  const lords = useMemo(() => {
    const all = state?.lords ?? [];
    const trimmed = query.trim();
    if (!trimmed) return all;
    return all.filter(
      (lord) =>
        matchesWarQuery({ index: -1, account: lord.account }, trimmed) ||
        lord.castleIndices.some((index) => matchesWarQuery({ index, account: null }, trimmed)),
    );
  }, [state, query]);
  const fortresses = useMemo(
    () => (state?.fortresses ?? []).filter((fortress) => matchesWarQuery(fortress, query)),
    [state, query],
  );
  const total = view === "lords" ? (state?.lords.length ?? 0) : (state?.fortresses.length ?? 0);
  const shown = view === "lords" ? lords.length : fortresses.length;

  return (
    <>
      <div className="war-subtabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={view === "lords"}
          className={`war-subtab ${view === "lords" ? "is-active" : ""}`}
          onClick={() => setView("lords")}
        >
          <Crown size={13} aria-hidden="true" />
          <span>{text.rankLords}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={view === "fortresses"}
          className={`war-subtab ${view === "fortresses" ? "is-active" : ""}`}
          onClick={() => setView("fortresses")}
        >
          <Shield size={13} aria-hidden="true" />
          <span>{text.rankFortresses}</span>
        </button>
      </div>
      <input
        type="search"
        className="war-input"
        value={query}
        placeholder={text.rankSearchPlaceholder}
        aria-label={text.rankSearchPlaceholder}
        onChange={(event) => setQuery(event.target.value)}
      />
      {total === 0 ? (
        <div className="war-empty-hint">{text.rankEmpty}</div>
      ) : shown === 0 ? (
        <div className="war-empty-hint">{text.rankNoMatch}</div>
      ) : view === "lords" ? (
        <div className="war-list">
          {lords.map((lord) => {
            const active = highlightedAccount === lord.account;
            return (
              <button
                key={lord.account}
                type="button"
                className={`war-list-row ${active ? "is-selected" : ""}`}
                aria-pressed={active}
                onClick={() => onSelectAccount(active ? null : lord.account)}
              >
                <span className="war-rank-num">{lord.rank}</span>
                <span className="war-list-row-main">
                  <span className="war-list-row-title">
                    <span>{lord.account}</span>
                  </span>
                  <span className="war-list-row-sub">
                    <FactionBadge faction={lord.primaryFaction} lang={lang} />
                    <span>{fillWarText(text.rankTotalCommanders, { count: formatCount(lord.totalCommanders, lang) })}</span>
                    {lord.underAttackCount > 0 && (
                      <span className="war-badge war-badge-siege">
                        {text.underAttackShort} {lord.underAttackCount}
                      </span>
                    )}
                  </span>
                </span>
                <span className="war-list-row-meta">{fillWarText(text.rankCastlesOwned, { count: lord.castleCount })}</span>
              </button>
            );
          })}
        </div>
      ) : (
        <div className="war-list">
          {fortresses.map((fortress) => (
            <button
              key={fortress.index}
              type="button"
              className={`war-list-row ${selectedCastleIndex === fortress.index ? "is-selected" : ""}`}
              onClick={() => onSelectCastle(fortress.index, { focusMap: true })}
            >
              <span className="war-rank-num">{fortress.rank}</span>
              <span className="war-list-row-main">
                <span className="war-list-row-title">
                  <span>#{fortress.index}</span>
                  <FactionBadge faction={fortress.faction} lang={lang} />
                </span>
                <span className="war-list-row-sub">{fortress.account ?? text.unclaimedCastle}</span>
              </span>
              <span className="war-list-row-meta">
                <span>{fillWarText(text.rankTotalCommanders, { count: formatCount(fortress.commanders, lang) })}</span>
                <span>{formatStrength(fortress.relativeStrength)}</span>
              </span>
            </button>
          ))}
        </div>
      )}
    </>
  );
}

function FeedTab(props: WarIntelPanelProps & { text: WarTextDict }) {
  const { lang, text, state, onSelectCastle } = props;
  const events = state?.recentEvents ?? [];
  const captures = state?.recentCaptures ?? [];
  return (
    <>
      <section className="war-card">
        <div className="war-card-head">
          <h3 className="war-card-title">
            <Flame size={14} aria-hidden="true" />
            <span>{text.feedEventBadge}</span>
          </h3>
        </div>
        {events.length === 0 ? (
          <div className="war-empty-hint">{text.feedEventsPending}</div>
        ) : (
          <EventRows events={events} lang={lang} onSelectCastle={onSelectCastle} showCastle />
        )}
      </section>
      <section className="war-card">
        <div className="war-card-head">
          <h3 className="war-card-title">
            <Castle size={14} aria-hidden="true" />
            <span>{text.feedCaptureBadge}</span>
          </h3>
        </div>
        {captures.length === 0 ? (
          <div className="war-empty-hint">{text.feedEmpty}</div>
        ) : (
          <div className="war-list">
            {captures.map((capture) => (
              <button
                key={capture.index}
                type="button"
                className="war-list-row"
                onClick={() => onSelectCastle(capture.index, { focusMap: true })}
              >
                <span className="war-list-row-main">
                  <span className="war-list-row-title">
                    <span>#{capture.index}</span>
                    <span>{capture.account ?? text.unclaimedCastle}</span>
                  </span>
                  <span className="war-list-row-sub">
                    <FactionBadge faction={capture.faction} lang={lang} />
                    <span>{formatWarUtcShort(capture.captured)}</span>
                  </span>
                </span>
                <span className="war-list-row-meta">{formatWarRelativeTime(capture.captured, lang)}</span>
              </button>
            ))}
          </div>
        )}
      </section>
    </>
  );
}

function parseCommanderInput(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const value = Number(trimmed);
  return Number.isInteger(value) && value >= 0 ? value : null;
}

function FinderTab(props: WarIntelPanelProps & { text: WarTextDict }) {
  const {
    lang,
    text,
    state,
    castles,
    selectedCastleIndex,
    watchlist,
    targetFilter,
    onTargetFilterChange,
    onSelectCastle,
    onSelectAccount,
    onToggleWatchCastle,
    onToggleWatchAccount,
  } = props;
  const targets = useMemo(() => filterSiegeTargets(castles, targetFilter), [castles, targetFilter]);
  const byIndex = useMemo(() => new Map(castles.map((castle) => [castle.index, castle])), [castles]);
  const alerts = useMemo(() => watchlistAlerts(watchlist, state?.recentEvents ?? []), [watchlist, state]);
  const update = (patch: Partial<WarTargetFilter>) => onTargetFilterChange({ ...targetFilter, ...patch });

  return (
    <>
      <section className="war-card">
        <div className="war-card-head">
          <h3 className="war-card-title">
            <Crosshair size={14} aria-hidden="true" />
            <span>{text.finderTitle}</span>
          </h3>
          <button type="button" className="war-btn" onClick={() => onTargetFilterChange(DEFAULT_TARGET_FILTER)}>
            <RotateCcw size={12} aria-hidden="true" />
            <span>{text.finderReset}</span>
          </button>
        </div>
        <div className="war-filter-grid">
          <label className="war-filter-row">
            <span>{text.finderFaction}</span>
            <select
              className="war-select"
              value={targetFilter.faction}
              onChange={(event) => update({ faction: event.target.value as WarTargetFilter["faction"] })}
            >
              <option value="all">{text.finderAllFactions}</option>
              {ALL_FACTIONS.map((faction) => (
                <option key={faction} value={faction}>
                  {warFactionLabel(faction, lang)}
                </option>
              ))}
            </select>
          </label>
          <label className="war-filter-row">
            <span>
              {text.finderMaxStrength}: {targetFilter.maxStrength >= 1 ? text.finderNoLimit : formatStrength(targetFilter.maxStrength)}
            </span>
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={targetFilter.maxStrength}
              onChange={(event) => update({ maxStrength: Number(event.target.value) })}
            />
          </label>
          <label className="war-filter-row">
            <span>{text.finderMinCommanders}</span>
            <input
              type="number"
              min={0}
              inputMode="numeric"
              className="war-input"
              value={targetFilter.minCommanders || ""}
              placeholder="0"
              onChange={(event) => update({ minCommanders: parseCommanderInput(event.target.value) ?? 0 })}
            />
          </label>
          <label className="war-filter-row">
            <span>{text.finderMaxCommanders}</span>
            <input
              type="number"
              min={0}
              inputMode="numeric"
              className="war-input"
              value={targetFilter.maxCommanders ?? ""}
              placeholder={text.finderNoLimit}
              onChange={(event) => update({ maxCommanders: parseCommanderInput(event.target.value) })}
            />
          </label>
          <div className="war-checkbox-row">
            <label>
              <input
                type="checkbox"
                checked={targetFilter.frontlineOnly}
                onChange={(event) => update({ frontlineOnly: event.target.checked })}
              />
              <span>{text.finderFrontlineOnly}</span>
            </label>
            <label>
              <input
                type="checkbox"
                checked={targetFilter.underAttackOnly}
                onChange={(event) => update({ underAttackOnly: event.target.checked })}
              />
              <span>{text.finderUnderAttackOnly}</span>
            </label>
          </div>
          <input
            type="search"
            className="war-input"
            value={targetFilter.query}
            placeholder={text.finderQueryPlaceholder}
            aria-label={text.finderQueryPlaceholder}
            onChange={(event) => update({ query: event.target.value })}
          />
        </div>
        <div className="war-list-row-sub">{fillWarText(text.finderResults, { count: targets.length })}</div>
        {targets.length === 0 ? (
          <div className="war-empty-hint">{text.finderEmpty}</div>
        ) : (
          <div className="war-list">
            {targets.slice(0, FINDER_RESULT_LIMIT).map((castle) => (
              <button
                key={castle.index}
                type="button"
                className={`war-list-row ${selectedCastleIndex === castle.index ? "is-selected" : ""}`}
                onClick={() => onSelectCastle(castle.index, { focusMap: true })}
              >
                <span className="war-list-row-main">
                  <span className="war-list-row-title">
                    <span>#{castle.index}</span>
                    <FactionBadge faction={castle.faction} lang={lang} />
                    <StatusBadge castle={castle} text={text} />
                  </span>
                  <span className="war-list-row-sub">{castle.account ?? text.unclaimedCastle}</span>
                </span>
                <span className="war-list-row-meta">
                  <span>{formatStrength(castle.relativeStrength)}</span>
                  <span>{fillWarText(text.rankTotalCommanders, { count: formatCount(castle.commanders, lang) })}</span>
                </span>
              </button>
            ))}
          </div>
        )}
      </section>

      <section className="war-card">
        <div className="war-card-head">
          <h3 className="war-card-title">
            <Bell size={14} aria-hidden="true" />
            <span>{text.watchlistTitle}</span>
          </h3>
        </div>
        {watchlist.castles.length === 0 && watchlist.accounts.length === 0 ? (
          <div className="war-empty-hint">{text.watchlistEmpty}</div>
        ) : (
          <>
            {watchlist.castles.length > 0 && (
              <div className="war-list" aria-label={text.watchlistCastles}>
                <div className="war-stat-label">{text.watchlistCastles}</div>
                {watchlist.castles.map((index) => {
                  const castle = byIndex.get(index);
                  const alert = alerts.get(index);
                  return (
                    <div key={index} className={`war-list-row ${selectedCastleIndex === index ? "is-selected" : ""}`}>
                      <button
                        type="button"
                        style={ROW_HIT_STYLE}
                        className="war-list-row-main"
                        onClick={() => onSelectCastle(index, { focusMap: true })}
                      >
                        <span className="war-list-row-title">
                          <span>#{index}</span>
                          {castle ? <FactionBadge faction={castle.faction} lang={lang} /> : null}
                          {castle ? <StatusBadge castle={castle} text={text} /> : null}
                        </span>
                        <span className="war-list-row-sub">
                          {castle ? (castle.account ?? text.unclaimedCastle) : text.castleNotInFrame}
                          {alert ? ` · ${warEventLabel(alert, lang)}` : ""}
                        </span>
                      </button>
                      <button
                        type="button"
                        className="war-btn is-active"
                        title={text.unwatchCastle}
                        aria-label={text.unwatchCastle}
                        onClick={() => onToggleWatchCastle(index)}
                      >
                        <BellRing size={12} aria-hidden="true" />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
            {watchlist.accounts.length > 0 && (
              <div className="war-list" aria-label={text.watchlistAccounts}>
                <div className="war-stat-label">{text.watchlistAccounts}</div>
                {watchlist.accounts.map((account) => {
                  const held = castles.filter((castle) => castle.account === account).length;
                  return (
                    <div key={account} className="war-list-row">
                      <button
                        type="button"
                        style={ROW_HIT_STYLE}
                        className="war-list-row-main"
                        onClick={() => onSelectAccount(account)}
                      >
                        <span className="war-list-row-title">
                          <Users size={12} aria-hidden="true" />
                          <span>{account}</span>
                        </span>
                        <span className="war-list-row-sub">
                          {held > 0 ? fillWarText(text.watchlistAccountCastles, { count: held }) : text.watchlistAccountNone}
                        </span>
                      </button>
                      <button
                        type="button"
                        className="war-btn is-active"
                        title={text.unwatchAccount}
                        aria-label={text.unwatchAccount}
                        onClick={() => onToggleWatchAccount(account)}
                      >
                        <BellRing size={12} aria-hidden="true" />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </section>
    </>
  );
}

// 규칙 탭 공식 항목 아이콘(게임 클라이언트에서 추출한 그림).
const RULE_ICONS: Record<WarRuleIcon, string> = {
  factionCastles: iconFactionCastlesUrl,
  shield: iconShieldUrl,
  bloodmoon: iconBloodmoonUrl,
  siege: siegeBadgeUrl,
  crest: crestConquerorsUrl,
};

function RulesTab({ lang }: WarIntelPanelProps & { text: WarTextDict }) {
  const rules = useMemo(() => warRules(lang), [lang]);
  return (
    <>
      <section className="war-card war-rules-hero">
        <img className="war-rules-logo" src={logoConquerorsUrl} alt={rules.logoAlt} decoding="async" />
        <p className="war-rules-tagline">{rules.tagline}</p>
        <span className="war-rules-source-pill">{rules.sourcePill}</span>
      </section>

      <section className="war-card">
        <div className="war-card-head">
          <h3 className="war-card-title">
            <ScrollText size={14} aria-hidden="true" />
            <span>{rules.mechanicsTitle}</span>
          </h3>
          <span className="war-rules-tag is-official">{rules.officialTag}</span>
        </div>
        <div className="war-rules-list">
          {rules.mechanics.map((rule) => (
            <article key={rule.id} className="war-rules-item">
              <span className="war-rules-item-icon">
                <img src={RULE_ICONS[rule.icon]} alt="" aria-hidden="true" decoding="async" />
              </span>
              <div className="war-rules-item-body">
                <h4 className="war-rules-item-title">{rule.title}</h4>
                <p className="war-rules-item-desc">{rule.desc}</p>
                <span className="war-rules-item-note">{rule.note}</span>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="war-card">
        <div className="war-card-head">
          <h3 className="war-card-title">
            <Flag size={14} aria-hidden="true" />
            <span>{rules.factionsTitle}</span>
          </h3>
          <span className="war-rules-tag is-official">{rules.officialTag}</span>
        </div>
        <div className="war-rules-factions">
          {rules.factions.map((entry) => (
            <article key={entry.faction} className={`war-rules-faction-card is-${factionClass(entry.faction)}`}>
              <img
                className="war-rules-faction-thumb"
                src={FACTION_PORTRAITS[entry.faction]}
                alt=""
                aria-hidden="true"
                decoding="async"
              />
              <div className="war-rules-faction-info">
                <div className="war-rules-faction-head">
                  <FactionBadge faction={entry.faction} lang={lang} />
                  <span className="war-rules-stronghold">{entry.stronghold}</span>
                </div>
                <p className="war-rules-faction-desc">{entry.desc}</p>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="war-card">
        <div className="war-card-head">
          <h3 className="war-card-title">
            <Compass size={14} aria-hidden="true" />
            <span>{rules.tipsTitle}</span>
          </h3>
          <span className="war-rules-tag is-guide">{rules.guideTag}</span>
        </div>
        <div className="war-rules-tips">
          {rules.tips.map((tip) => (
            <div key={tip.id} className="war-rules-tip-row">
              <strong className="war-rules-tip-title">{tip.title}</strong>
              <p className="war-rules-tip-desc">{tip.desc}</p>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}

const TABS: readonly { id: WarIntelTab; icon: typeof Castle; label: (text: WarTextDict) => string }[] = [
  { id: "castle", icon: Castle, label: (text) => text.tabCastle },
  { id: "rankings", icon: Crown, label: (text) => text.tabRankings },
  { id: "feed", icon: Flame, label: (text) => text.tabFeed },
  { id: "finder", icon: Crosshair, label: (text) => text.tabFinder },
  { id: "rules", icon: BookOpen, label: (text) => text.tabRules },
];

export const WarIntelPanel: React.FC<WarIntelPanelProps> = (props) => {
  const { lang, activeTab, onTabChange } = props;
  const text = useMemo(() => warText(lang), [lang]);
  return (
    <section className="war-intel-panel" aria-label={text.intelAria}>
      <div className="war-intel-tabs" role="tablist">
        {TABS.map(({ id, icon: Icon, label }) => (
          <button
            key={id}
            type="button"
            role="tab"
            id={`war-intel-tab-${id}`}
            aria-selected={activeTab === id}
            aria-controls="war-intel-body"
            className={`war-intel-tab ${activeTab === id ? "is-active" : ""}`}
            onClick={() => onTabChange(id)}
          >
            <Icon size={15} aria-hidden="true" />
            <span>{label(text)}</span>
          </button>
        ))}
      </div>
      <div
        className="war-intel-body"
        id="war-intel-body"
        role="tabpanel"
        aria-labelledby={`war-intel-tab-${activeTab}`}
      >
        {activeTab === "castle" ? (
          <CastleTab {...props} text={text} />
        ) : activeTab === "rankings" ? (
          <RankingsTab {...props} text={text} />
        ) : activeTab === "feed" ? (
          <FeedTab {...props} text={text} />
        ) : activeTab === "finder" ? (
          <FinderTab {...props} text={text} />
        ) : (
          <RulesTab {...props} text={text} />
        )}
      </div>
    </section>
  );
};
