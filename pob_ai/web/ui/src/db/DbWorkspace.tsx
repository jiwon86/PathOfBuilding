import { useEffect, useMemo } from "react";
import { ArrowLeft, Gem, History, Layers, Network, Shield, Wrench } from "lucide-react";
import { BRAND_NAME, BRAND_STAGE } from "../brand";
import { PoeBrandEmblem } from "../components/PoeIcons";
import { usePoeKeywords } from "../components/PoeKeywords";
import { useCompactWorkspace } from "../components/TabDetailSurface";
import { useGameI18n } from "../gameI18n";
import { LangToggle, useI18n } from "../i18n";
import type { GameId } from "../types";
import type { DbBuildBridge } from "./buildBridge";
import { indexPath, readIndex, useDbResource } from "./data";
import { DbAffixesView } from "./DbAffixesView";
import { DbCatalogue, sectionTitles } from "./DbCatalogue";
import { DbHistoryView } from "./DbHistoryView";
import { ResourceError } from "./DbNotice";
import { clearActiveDbDetail, reportDbView } from "./metrics";
import { dbCategories, dbPath, parseDbRoute } from "./route";
import "./db.css";

const icons = { items: Shield, gems: Gem, passives: Network, socketables: Layers, affixes: Wrench, history: History };
interface Props {
  address: string;
  defaultGame: GameId;
  navigate: (url: string, replace?: boolean) => void;
  onExit: () => void;
  hasReturn: boolean;
  bridge: DbBuildBridge;
}
export default function DbWorkspace({ address, defaultGame, navigate, onExit, hasReturn, bridge }: Props) {
  const { t, isKo } = useI18n();
  const { ensurePack } = useGameI18n();
  const { ensureKeywords, closeAll } = usePoeKeywords();
  const route = useMemo(() => parseDbRoute(address, defaultGame), [address, defaultGame]);
  const { game, category, id, params } = route;
  const compact = useCompactWorkspace();
  const index = useDbResource(route.invalid ? null : indexPath(game), signal => readIndex(game, signal));
  useEffect(() => {
    if (route.invalid) return;
    void ensurePack(game);
    if (game === "poe2") ensureKeywords(game);
  }, [game, route.invalid, ensurePack, ensureKeywords]);
  // 유효한 DB 탭(게임·분류) 진입 시 1회 보고한다. 검색·필터·정렬·페이지·언어 변경은 재보고하지 않는다.
  useEffect(() => {
    if (route.invalid) return;
    reportDbView({ game, section: category, event: "list" });
  }, [game, category, route.invalid]);
  useEffect(() => {
    if (!id) clearActiveDbDetail();
  }, [id]);
  useEffect(() => { closeAll(); }, [game, category, id, closeAll]);

  return <main className={"db-workspace" + (id && !route.invalid ? " has-selection" : "")} aria-label="POB AGENT DB">
    <header className="db-header">
      <button
        type="button"
        className="db-brand"
        onClick={onExit}
        title={hasReturn ? t("빌드로 돌아가기", "Return to build") : t("홈으로", "Home")}
      >
        <PoeBrandEmblem size={18} className="index-brand-emblem" />
        <span className="index-brand-wordmark">{BRAND_NAME}</span>
        <span className="brand-beta-badge is-compact">{BRAND_STAGE}</span>
        <span className="db-brand-sep" aria-hidden="true" />
        <span className="db-brand-tag">DB</span>
      </button>
      <div className="db-head-actions">
        <LangToggle />
        <button type="button" className="db-exit-btn" onClick={onExit}>
          <ArrowLeft size={14} />
          <span>{hasReturn ? t("빌드로", "Build") : t("홈으로", "Home")}</span>
        </button>
      </div>
    </header>
    {route.invalid ? <div className="db-notice" role="alert">
      {t("존재하지 않는 DB 주소입니다.", "Unknown DB address.")}{" "}
      <button onClick={() => navigate(dbPath(defaultGame, "items"), true)}>{t("DB 목록", "Browse DB")}</button>
    </div> : <>
      <div className="db-navigation">
        <div className="db-game" role="group" aria-label={t("게임", "Game")}>
          {(["poe2", "poe1"] as const).map(g => <button key={g} aria-pressed={g === game}
            onClick={() => { if (g !== game) navigate(dbPath(g, category)); }}>{g === "poe1" ? "PoE 1" : "PoE 2"}</button>)}
        </div>
        <nav className="db-cats" aria-label={t("DB 분류", "DB categories")}>{dbCategories.map(c => {
          const Icon = icons[c], url = dbPath(game, c);
          return <a key={c} href={url} aria-current={c === category ? "page" : undefined} onClick={e => {
            if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
            e.preventDefault(); navigate(url);
          }}><Icon size={16} aria-hidden="true"/>{sectionTitles[c][isKo ? 0 : 1]}</a>;
        })}</nav>
      </div>
      {category === "history" ? <>
        {index.error != null && <ResourceError cause={index.error} retry={index.retry}/>}
        <DbHistoryView game={game} index={index.data} params={params} compact={compact} bridge={bridge} navigate={navigate}/>
      </> : category === "affixes" ? (
        <DbAffixesView key={game + "/affixes"} game={game} params={params} navigate={navigate}/>
      ) : <DbCatalogue key={game + "/" + category} game={game} category={category} id={id} params={params}
        address={address} compact={compact} index={index.data} indexError={index.error} retryIndex={index.retry}
        bridge={bridge} navigate={navigate}/>}
    </>}
  </main>;
}
