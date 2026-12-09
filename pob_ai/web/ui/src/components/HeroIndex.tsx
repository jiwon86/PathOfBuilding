// PoE 다크 스톤 & 브론즈 미학의 메인 INDEX 검색 화면 ("Is Your Build Good?")

import React, { useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  FileCode2,
  Link2,
  Loader2,
  Paperclip,
  Plus,
  Search,
  Wrench,
  X,
} from "lucide-react";
import { api } from "../api";
import { BRAND_NAME, BRAND_STAGE, BRAND_SUBTITLE } from "../brand";
import { LangToggle, useI18n } from "../i18n";
import type { BuildState, GameId } from "../types";
import { PoeAstrolabeSvg } from "./PoeAstrolabeSvg";

interface Props {
  gamesAvailable: { poe1: boolean; poe2: boolean };
  onLoaded: (state: BuildState, autoRecommend?: boolean) => void;
}

type DetectedKind = "empty" | "url" | "xml" | "code";
type LoadingMode = "recommend" | "open" | "blank-poe1" | "blank-poe2" | null;

function detectInputKind(raw: string): DetectedKind {
  const trimmed = raw.trim();
  if (!trimmed) return "empty";
  if (/^https?:\/\/(www\.)?pobb\.in\//i.test(trimmed)) return "url";
  if (trimmed.startsWith("<")) return "xml";
  return "code";
}

export const HeroIndex: React.FC<Props> = ({ gamesAvailable, onLoaded }) => {
  const { isKo, t } = useI18n();
  const [query, setQuery] = useState("");
  const [dragging, setDragging] = useState(false);
  const [loadingMode, setLoadingMode] = useState<LoadingMode>(null);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const detected = useMemo(() => detectInputKind(query), [query]);
  const busy = loadingMode !== null;

  const submitQuery = async (autoRecommend: boolean) => {
    const trimmed = query.trim();
    if (!trimmed) {
      setError(
        t(
          "PoB 공유코드, pobb.in 링크 또는 XML을 입력하거나 파일을 첨부해 주세요.",
          "Paste a PoB share code, pobb.in URL, or XML — or attach a .xml / .txt file.",
        ),
      );
      inputRef.current?.focus();
      return;
    }
    setLoadingMode(autoRecommend ? "recommend" : "open");
    setError(null);
    try {
      const kind = detectInputKind(trimmed);
      const payload =
        kind === "url"
          ? { url: trimmed, game: "auto" as const }
          : kind === "xml"
            ? { xml: trimmed, game: "auto" as const }
            : { code: trimmed, game: "auto" as const };
      const next = await api.importBuild(payload);
      onLoaded(next, autoRecommend);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingMode(null);
    }
  };

  const submitFile = async (file: File, autoRecommend = true) => {
    setLoadingMode(autoRecommend ? "recommend" : "open");
    setError(null);
    try {
      const next = await api.importFile(file, "auto");
      onLoaded(next, autoRecommend);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingMode(null);
    }
  };

  // 팝업 없이 1클릭으로 빈 빌드 즉시 시작 (직업·전직은 패시브 트리 내에서 바로 선택 가능)
  const startBlankBuild = async (game: GameId) => {
    setLoadingMode(game === "poe2" ? "blank-poe2" : "blank-poe1");
    setError(null);
    try {
      const next = await api.newBuild({
        game,
        className: game === "poe2" ? "Sorceress" : "Scion",
        ascendancy: "None",
        level: 90,
        name: isKo ? "새 빌드" : "New Build",
      });
      onLoaded(next, false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingMode(null);
    }
  };

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void submitQuery(true);
  };

  return (
    <div
      className={`index-portal ${dragging ? "index-dragging" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragging(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        const file = e.dataTransfer.files?.[0];
        if (file) void submitFile(file, true);
      }}
    >
      {/* PoE 아틀라스 지도 장치 · 패시브 별자리 회전 아스트롤라베 배경 */}
      <PoeAstrolabeSvg />

      {/* 상단 미니멀 헤더 (우측 상단 ENG / KOR 토글 포함) */}
      <header className="index-nav">
        <div className="index-brand">
          <span className="index-brand-wordmark">{BRAND_NAME}</span>
          <span
            className="brand-beta-badge"
            title={t("현재 베타 버전으로 제공 중입니다", "Currently in Beta")}
          >
            {BRAND_STAGE}
          </span>
          <span className="index-brand-sep" aria-hidden="true" />
          <span className="index-brand-tag">{BRAND_SUBTITLE}</span>
        </div>

        <div className="index-nav-right">
          <div
            className="index-engine-group"
            title={t("로컬 PoB 엔진 연결 상태", "Local PoB engine status")}
          >
            <span className={`index-engine-pill ${gamesAvailable.poe1 ? "on" : ""}`}>
              <i /> PoE 1
            </span>
            <span className={`index-engine-pill ${gamesAvailable.poe2 ? "on" : ""}`}>
              <i /> PoE 2
            </span>
          </div>
          <span className="topbar-sep" aria-hidden="true" />
          <LangToggle />
        </div>
      </header>

      {/* 중앙 검색 포털 (장식 없는 정통 PoE 스톤/브론즈 타이포그래피) */}
      <main className="index-center">
        <h1 className="index-title">
          Is Your <span className="index-title-accent">Build</span> Good?
        </h1>

        <div className="poe-ornament-rule" aria-hidden="true">
          <span className="poe-ornament-diamond" />
        </div>

        <p className="index-subtitle">
          {isKo ? (
            <>
              PoB 공유코드, <code>pobb.in</code> 링크, <code>.xml</code> 파일을 넣으면 PoE 1 · PoE
              2를 자동 판별해 실제 PoB 엔진으로 <strong>핵심 1안 업그레이드</strong>와{" "}
              <strong>다각도 빌드 방향성</strong>을 패시브 트리와 함께 바로 제시합니다.
            </>
          ) : (
            <>
              Paste a PoB share code, <code>pobb.in</code> URL, or <code>.xml</code> file — PoE 1
              and PoE 2 are detected automatically for a fast <strong>primary upgrade</strong> plus{" "}
              <strong>tailored build directions</strong> right on your passive tree.
            </>
          )}
        </p>

        {/* 메인 검색창(Omnibox) */}
        <form className="omnibox-wrap" onSubmit={handleFormSubmit}>
          <div className={`omnibox ${busy ? "is-busy" : ""}`}>
            <div className="omnibox-icon" aria-hidden="true">
              {detected === "url" ? (
                <Link2 size={17} color="#8888ff" />
              ) : detected === "xml" ? (
                <FileCode2 size={17} color="#c8a567" />
              ) : (
                <Search size={17} color="#9c8356" />
              )}
            </div>

            <input
              ref={inputRef}
              type="text"
              className="omnibox-input"
              value={query}
              disabled={busy}
              autoFocus
              spellCheck={false}
              autoComplete="off"
              onChange={(e) => {
                setQuery(e.target.value);
                if (error) setError(null);
              }}
              placeholder={t(
                "피오비 입력창 (PoB 공유코드 · pobb.in 링크 · XML — PoE1 OR PoE2 지원)",
                "Paste PoB code, pobb.in URL, or XML (PoE1 OR PoE2 supported)",
              )}
              aria-label={t(
                "PoB 공유코드, pobb.in 링크 또는 XML 입력 (PoE1 OR PoE2 지원)",
                "Paste PoB code, pobb.in URL, or XML (PoE1 OR PoE2 supported)",
              )}
            />

            {detected !== "empty" && (
              <span className={`omnibox-kind kind-${detected}`}>
                {detected === "url"
                  ? "pobb.in"
                  : detected === "xml"
                    ? "XML"
                    : t("PoB 코드", "PoB Code")}
              </span>
            )}

            {query && !busy && (
              <button
                type="button"
                className="omnibox-icon-btn"
                title={t("입력 지우기", "Clear input")}
                onClick={() => {
                  setQuery("");
                  setError(null);
                  inputRef.current?.focus();
                }}
              >
                <X size={15} />
              </button>
            )}

            <input
              ref={fileRef}
              type="file"
              accept=".xml,.txt"
              style={{ display: "none" }}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void submitFile(file, true);
                e.currentTarget.value = "";
              }}
            />

            <button
              type="button"
              className="omnibox-icon-btn"
              disabled={busy}
              title={t(".xml / .txt 파일 첨부", "Attach .xml / .txt file")}
              onClick={() => fileRef.current?.click()}
            >
              <Paperclip size={16} />
            </button>

            <button type="submit" className="omnibox-submit" disabled={busy}>
              {loadingMode === "recommend" ? (
                <>
                  <Loader2 size={14} className="spin" /> {t("분석 중...", "Analyzing...")}
                </>
              ) : (
                <>
                  <span>{t("빌드 검증 · 핵심 추천", "Analyze & Recommend")}</span>
                  <ArrowRight size={14} />
                </>
              )}
            </button>
          </div>

          {/* 검색창 하단 원클릭 액션 (불필요한 Auto/PoE1/PoE2 라디오 제거 · 빈 빌드 팝업 없이 즉시 시작) */}
          <div className="omnibox-actions omnibox-actions-centered">
            <button
              type="button"
              className="ghost-action"
              disabled={busy}
              onClick={() => void submitQuery(false)}
            >
              {loadingMode === "open" ? (
                <Loader2 size={13} className="spin" />
              ) : (
                <Wrench size={13} />
              )}
              <span>{t("웹 PoB로만 열기", "Open in Web PoB")}</span>
            </button>

            <button
              type="button"
              className="ghost-action"
              disabled={busy}
              onClick={() => fileRef.current?.click()}
            >
              <Paperclip size={13} />
              <span>{t(".xml / .txt 파일 첨부", "Attach .xml / .txt")}</span>
            </button>

            <button
              type="button"
              className="ghost-action"
              disabled={busy || !gamesAvailable.poe1}
              onClick={() => void startBlankBuild("poe1")}
            >
              {loadingMode === "blank-poe1" ? (
                <Loader2 size={13} className="spin" />
              ) : (
                <Plus size={13} />
              )}
              <span>{t("PoE 1 빈 빌드", "Blank PoE 1")}</span>
            </button>

            {gamesAvailable.poe2 && (
              <button
                type="button"
                className="ghost-action"
                disabled={busy}
                onClick={() => void startBlankBuild("poe2")}
              >
                {loadingMode === "blank-poe2" ? (
                  <Loader2 size={13} className="spin" />
                ) : (
                  <Plus size={13} />
                )}
                <span>{t("PoE 2 빈 빌드", "Blank PoE 2")}</span>
              </button>
            )}
          </div>

          {error && <div className="error-banner" style={{ marginTop: 12 }}>{error}</div>}
        </form>
      </main>

      <footer className="index-footer">
        <span>
          {t(
            "로컬 Path of Building 1 & 2 실측 계산 엔진 기반 · 공유코드 / XML / pobb.in 자동 판별",
            "Powered by native Path of Building 1 & 2 calculation engines · Auto-detects Share Code / XML / pobb.in",
          )}
        </span>
      </footer>

      {dragging && (
        <div className="index-drop-overlay">
          <div className="index-drop-box">
            <FileCode2 size={32} color="#c8a567" />
            <strong>
              {t("여기에 PoB .xml / .txt 파일을 놓으세요", "Drop your PoB .xml / .txt file here")}
            </strong>
            <span>
              {t(
                "PoE 1 / PoE 2 자동 판별 후 즉시 분석을 시작합니다",
                "Automatically detects PoE 1 / PoE 2 and opens the build",
              )}
            </span>
          </div>
        </div>
      )}
    </div>
  );
};
