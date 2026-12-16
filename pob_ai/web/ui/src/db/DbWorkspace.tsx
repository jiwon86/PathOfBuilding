import { useEffect, useMemo } from "react";
import { usePoeKeywords } from "../components/PoeKeywords";
import { useCompactWorkspace } from "../components/TabDetailSurface";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import { applyDocumentSeo } from "../seoMeta";
import type { GameId } from "../types";
import type { DbBuildBridge } from "./buildBridge";
import { indexPath, readIndex, useDbResource } from "./data";
import { DbAffixesView } from "./DbAffixesView";
import { DbCatalogue } from "./DbCatalogue";
import { DbClassesView } from "./DbClassesView";
import { DbTabLayout, sectionTitles } from "./DbTabLayout";
import { DbHistoryView } from "./DbHistoryView";
import { ResourceError } from "./DbNotice";
import { dbNeedsLocalePack } from "./koreanPackNeed";
import { clearActiveDbDetail, reportDbView } from "./metrics";
import { dbPath, parseDbRoute } from "./route";
import "./db.css";

interface Props {
  address: string;
  defaultGame: GameId;
  navigate: (url: string, replace?: boolean) => void;
  onExit?: () => void;
  hasReturn?: boolean;
  bridge: DbBuildBridge;
}
export default function DbWorkspace({ address, defaultGame, navigate, bridge }: Props) {
  const { tKey, isKo, lang } = useI18n();
  const { ensurePack } = useGameI18n();
  const { ensureKeywords, closeAll } = usePoeKeywords();
  const route = useMemo(() => parseDbRoute(address, defaultGame), [address, defaultGame]);
  const { game, category, id, params } = route;
  const compact = useCompactWorkspace();
  const index = useDbResource(route.invalid ? null : indexPath(game), signal => readIndex(game, signal));
  // EN/KO는 기존 사전 정책을 유지하고, JA는 PoE 2 DB에서만 공식 일본어 사전을 명시 요청한다(PoE 1 추가 요청 0건, ja.db 미활성 시 KO 폴백 차단).
  const needsLocalePack = dbNeedsLocalePack(game, category, lang);
  const packTargetLocale = lang === "ja" && game === "poe2" ? ("ja" as const) : ("ko" as const);
  useEffect(() => {
    if (route.invalid) return;
    if (needsLocalePack) void ensurePack(game, false, packTargetLocale);
    if (game === "poe2") ensureKeywords(game);
  }, [game, route.invalid, needsLocalePack, packTargetLocale, ensurePack, ensureKeywords]);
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
      // 어픽스·패치 이력은 일본어 한정 SEO 대상에서 제외한다(db_seo.py 계약과 일치).
      availableSeoLocales: ["en", "ko"],
    });
  }, [game, category, isKo, lang]);

  return <main className={"db-workspace" + (id && !route.invalid && category !== "classes" ? " has-selection" : "")} aria-label="POB AGENT DB">
    {route.invalid ? <div className="db-notice" role="alert">
      {tKey("db.unknownAddress", "Unknown DB address.")}{" "}
      <button onClick={() => navigate(dbPath(defaultGame, "items"), true)}>{tKey("db.browseDb", "Browse DB")}</button>
    </div> : <DbTabLayout game={game} category={category} langParam={params.get("lang") ?? undefined} navigate={navigate}>
      {category === "history" ? <>
        {index.error != null && <ResourceError cause={index.error} retry={index.retry}/>}
        <DbHistoryView game={game} index={index.data} params={params} compact={compact} bridge={bridge} navigate={navigate}/>
      </> : category === "affixes" ? (
        <DbAffixesView key={game + "/affixes"} game={game} version={index.data?.treeVersion} params={params} navigate={navigate}/>
      ) : category === "classes" ? (
        <DbClassesView key={game + "/classes"} game={game} id={id} params={params} compact={compact} index={index.data} navigate={navigate}/>
      ) : <DbCatalogue key={game + "/" + category} game={game} category={category} id={id} params={params}
        address={address} compact={compact} index={index.data} indexError={index.error} retryIndex={index.retry}
        bridge={bridge} navigate={navigate}/>}
    </DbTabLayout>}
  </main>;
}
