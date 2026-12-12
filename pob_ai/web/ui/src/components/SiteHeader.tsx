// 전역 공용 사이트 헤더 — 홈(/) · 빌드 가이드(/guides) · DB(/db/*) 간 전환 시 언마운트 없이 동일 골조·좌표를 유지한다.

import React, { useEffect, useState } from "react";
import { Menu, X } from "lucide-react";
import { BRAND_NAME } from "../brand";
import { dbPath } from "../db/route";
import { guideListPath } from "../guides/route";
import { LangToggle, useI18n } from "../i18n";
import type { AuthStatus, FeedbackKind, GameId } from "../types";
import { AccountControl } from "./AccountMenu";
import { BetaBadge, FeedbackIconButton } from "./BrandPrimitives";
import { PoeBrandEmblem } from "./PoeIcons";

export type SiteHeaderSection = "home" | "guides" | "db";

export interface SiteHeaderProps {
  activeSection: SiteHeaderSection;
  activeGame: GameId;
  gamesAvailable: { poe1: boolean; poe2: boolean };
  hasReturn: boolean;
  auth: AuthStatus | null;
  accountBuildCount: number;
  onGoHome?: () => void;
  onGoPlanner: () => void;
  onNavigate: (path: string, replace?: boolean) => void;
  onOpenMyBuilds: () => void;
  onOpenFeedback: (kind?: FeedbackKind) => void;
}

export const SiteHeader: React.FC<SiteHeaderProps> = ({
  activeSection,
  activeGame,
  gamesAvailable,
  hasReturn,
  auth,
  accountBuildCount,
  onGoHome,
  onGoPlanner,
  onNavigate,
  onOpenMyBuilds,
  onOpenFeedback,
}) => {
  const { t } = useI18n();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  // 탭 전환 시 열려 있던 모바일 드로어를 자동으로 닫는다.
  useEffect(() => {
    setMobileMenuOpen(false);
  }, [activeSection]);

  const guidesHref = guideListPath(
    activeGame === "poe1" ? new URLSearchParams({ game: "poe1" }) : undefined,
  );
  const dbHref = dbPath(activeGame, "items");
  const plannerLabel = "POB";

  const handleLinkClick = (href: string, e: React.MouseEvent) => {
    if (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    setMobileMenuOpen(false);
    onNavigate(href);
  };

  return (
    <header className="site-header" role="banner">
      <div className="site-header-inner">
        <div className="site-header-left">
          <button
            type="button"
            className="site-brand"
            onClick={() => {
              setMobileMenuOpen(false);
              if (onGoHome) {
                onGoHome();
              } else {
                onGoPlanner();
              }
            }}
            title={t("메인 검색 화면으로 돌아가기", "Back to home")}
          >
            <PoeBrandEmblem size={19} className="index-brand-emblem" />
            <span className="index-brand-wordmark">{BRAND_NAME}</span>
            <BetaBadge compact />
          </button>

          <nav className="site-primary-nav" aria-label={t("주 메뉴", "Primary navigation")}>
            <button
              type="button"
              className={`site-nav-item ${activeSection === "home" ? "is-active" : ""}`}
              aria-current={activeSection === "home" ? "page" : undefined}
              title={
                hasReturn
                  ? t("열려 있는 PoB 빌드로 돌아가기", "Return to active PoB build")
                  : t("PoB 빌드 플래너", "PoB Build Planner")
              }
              onClick={() => {
                setMobileMenuOpen(false);
                onGoPlanner();
              }}
            >
              <span>{plannerLabel}</span>
            </button>
            <a
              href={guidesHref}
              className={`site-nav-item ${activeSection === "guides" ? "is-active" : ""}`}
              aria-current={activeSection === "guides" ? "page" : undefined}
              onClick={(e) => handleLinkClick(guidesHref, e)}
            >
              <span>{t("빌드 가이드", "Build Guides")}</span>
            </a>
            <a
              href={dbHref}
              className={`site-nav-item is-db ${activeSection === "db" ? "is-active" : ""}`}
              aria-current={activeSection === "db" ? "page" : undefined}
              onClick={(e) => handleLinkClick(dbHref, e)}
            >
              <span>DB</span>
            </a>
          </nav>
        </div>

        <div className="site-header-right">
          <div
            className="index-engine-group site-engine-status"
            title={t("PoB 엔진 연결 상태", "PoB engine status")}
          >
            <span className={`index-engine-pill ${gamesAvailable.poe1 ? "on" : ""}`}>
              <i /> PoE 1
            </span>
            <span className={`index-engine-pill ${gamesAvailable.poe2 ? "on" : ""}`}>
              <i /> PoE 2
            </span>
          </div>

          <FeedbackIconButton className="site-feedback-btn" onClick={() => onOpenFeedback("bug")} />

          <AccountControl
            auth={auth}
            buildCount={accountBuildCount}
            compact
            onOpenBuilds={onOpenMyBuilds}
          />

          <LangToggle />

          <button
            type="button"
            className="site-mobile-menu-btn"
            aria-expanded={mobileMenuOpen}
            aria-label={mobileMenuOpen ? t("메뉴 닫기", "Close menu") : t("메뉴 열기", "Open menu")}
            onClick={() => setMobileMenuOpen((open) => !open)}
          >
            {mobileMenuOpen ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </div>

      {mobileMenuOpen && (
        <div className="site-mobile-drawer" role="region" aria-label={t("모바일 메뉴", "Mobile menu")}>
          <button
            type="button"
            className={`site-mobile-link ${activeSection === "home" ? "is-active" : ""}`}
            aria-current={activeSection === "home" ? "page" : undefined}
            onClick={() => {
              setMobileMenuOpen(false);
              onGoPlanner();
            }}
          >
            {plannerLabel}
          </button>
          <a
            href={guidesHref}
            className={`site-mobile-link ${activeSection === "guides" ? "is-active" : ""}`}
            aria-current={activeSection === "guides" ? "page" : undefined}
            onClick={(e) => handleLinkClick(guidesHref, e)}
          >
            {t("빌드 가이드", "Build Guides")}
          </a>
          <a
            href={dbHref}
            className={`site-mobile-link ${activeSection === "db" ? "is-active" : ""}`}
            aria-current={activeSection === "db" ? "page" : undefined}
            onClick={(e) => handleLinkClick(dbHref, e)}
          >
            DB
          </a>
          <button
            type="button"
            className="site-mobile-link"
            onClick={() => {
              setMobileMenuOpen(false);
              onOpenFeedback("bug");
            }}
          >
            {t("버그 제보 · 기능 건의", "Report Bug & Feedback")}
          </button>
        </div>
      )}
    </header>
  );
};
