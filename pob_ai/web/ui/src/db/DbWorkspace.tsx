import { useEffect, useMemo } from "react";
import { Gem, History, Layers, Network, Shield, Wrench } from "lucide-react";
import { usePoeKeywords } from "../components/PoeKeywords";
import { useCompactWorkspace } from "../components/TabDetailSurface";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import { applyDocumentSeo } from "../seoMeta";
import type { GameId } from "../types";
import type { DbBuildBridge } from "./buildBridge";
import { indexPath, readIndex, useDbResource } from "./data";
import { DbAffixesView } from "./DbAffixesView";
import { DbCatalogue, sectionTitles } from "./DbCatalogue";
import { DbHistoryView } from "./DbHistoryView";
import { ResourceError } from "./DbNotice";
import { dbNeedsKoreanPack } from "./koreanPackNeed";
import { clearActiveDbDetail, reportDbView } from "./metrics";
import { dbCategories, dbPath, parseDbRoute } from "./route";
import "./db.css";

const icons = { items: Shield, gems: Gem, passives: Network, socketables: Layers, affixes: Wrench, history: History };
interface Props {
  address: string;
  defaultGame: GameId;
  navigate: (url: string, replace?: boolean) => void;
  onExit?: () => void;
  hasReturn?: boolean;
  bridge: DbBuildBridge;
}
export default function DbWorkspace({ address, defaultGame, navigate, bridge }: Props) {
  const { t, isKo, lang } = useI18n();
  const { ensurePack } = useGameI18n();
  const { ensureKeywords, closeAll } = usePoeKeywords();
  const route = useMemo(() => parseDbRoute(address, defaultGame), [address, defaultGame]);
  const { game, category, id, params } = route;
  const compact = useCompactWorkspace();
  const index = useDbResource(route.invalid ? null : indexPath(game), signal => readIndex(game, signal));
  // 영어 화면의 아이템·젬 등은 색인의 한국어 이름으로 검색하므로 한국어 사전을 받지 않는다.
  const needsKoreanPack = dbNeedsKoreanPack(category, isKo);
  useEffect(() => {
    if (route.invalid) return;
    if (needsKoreanPack) void ensurePack(game);
    if (game === "poe2") ensureKeywords(game);
  }, [game, route.invalid, needsKoreanPack, ensurePack, ensureKeywords]);
  // 유효한 DB 탭(게임·분류) 진입 시 1회 보고한다. 검색·필터·정렬·페이지·언어 변경은 재보고하지 않는다.
  useEffect(() => {
    if (route.invalid) return;
    reportDbView({ game, section: category, event: "list" });
  }, [game, category, route.invalid]);
  useEffect(() => {
    if (!id) clearActiveDbDetail();
  }, [id]);
  useEffect(() => { closeAll(); }, [game, category, id, closeAll]);
  useEffect(() => {
    if (category !== "affixes" && category !== "history") return;
    const gKo = game === "poe2" ? "패스 오브 엑자일 2" : "패스 오브 엑자일 1";
    const gEn = game === "poe2" ? "Path of Exile 2" : "Path of Exile 1";
    const secLabel = sectionTitles[category][isKo ? 0 : 1];
    applyDocumentSeo({
      title: isKo ? `${gKo} ${secLabel} DB | POB AGENT` : `${gEn} ${secLabel} Database | POB AGENT`,
      description: isKo
        ? `${gKo} ${secLabel} — POB AGENT 한글·영문 통합 DB.`
        : `${gEn} ${secLabel} — POB AGENT Database.`,
      canonicalPath: `/db/${game}/${category}`,
      lang,
    });
  }, [game, category, isKo, lang]);

  return <main className={"db-workspace" + (id && !route.invalid ? " has-selection" : "")} aria-label="POB AGENT DB">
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
