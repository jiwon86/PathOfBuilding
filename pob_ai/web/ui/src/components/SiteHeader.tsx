// 전역 공용 사이트 헤더 — 홈(/) · 빌드 가이드(/guides) · DB(/db/*) · 정복전(/war) 간 전환 시 언마운트 없이 동일 골조·좌표를 유지한다.

import React, { useEffect, useState } from "react";
import { Download, Hammer, Menu, X } from "lucide-react";
import crestConquerorsUrl from "../assets/war/crest-conquerors.webp";
import { BRAND_NAME } from "../brand";
import { dbPath } from "../db/route";
import { DOWNLOAD_ROUTE_PATH, isRunningInDesktopApp } from "../desktopApp";
import { guideListPath } from "../guides/route";
import { LangToggle, useI18n } from "../i18n";
import { WAR_ROUTE_PATH } from "../war/route";
import { CRAFT_ROUTE_PATH } from "../craft/route";
import type { AuthStatus, FeedbackKind, GameId } from "../types";
import { AccountControl } from "./AccountMenu";
import { BetaBadge, FeedbackIconButton } from "./BrandPrimitives";
import { PoeBrandEmblem } from "./PoeIcons";

export type SiteHeaderSection = "home" | "guides" | "db" | "craft" | "war" | "download";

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
  const { tKey } = useI18n();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const inDesktopApp = isRunningInDesktopApp();

  // 탭 전환 시 열려 있던 모바일 드로어를 자동으로 닫는다.
  useEffect(() => {
    setMobileMenuOpen(false);
  }, [activeSection]);

  // 모바일 드로어가 열린 상태에서 Escape 키를 누르면 닫는다.
  useEffect(() => {
    if (!mobileMenuOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMobileMenuOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileMenuOpen]);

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
    <>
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
            title={tKey("nav.home.title", "Back to home")}
          >
            <PoeBrandEmblem size={19} className="index-brand-emblem" />
            <span className="index-brand-wordmark">{BRAND_NAME}</span>
            <BetaBadge compact />
          </button>

          <nav className="site-primary-nav" aria-label={tKey("nav.primary.aria", "Primary navigation")}>
            <button
              type="button"
              className={`site-nav-item ${activeSection === "home" ? "is-active" : ""}`}
              aria-current={activeSection === "home" ? "page" : undefined}
              title={
                hasReturn
                  ? tKey("nav.planner.returnTitle", "Return to active PoB build")
                  : tKey("nav.planner.title", "PoB Build Planner")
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
              <span>{tKey("nav.guides", "Build Guides")}</span>
            </a>
            <a
              href={dbHref}
              className={`site-nav-item is-db ${activeSection === "db" ? "is-active" : ""}`}
              aria-current={activeSection === "db" ? "page" : undefined}
              onClick={(e) => handleLinkClick(dbHref, e)}
            >
              <span>{tKey("nav.db", "DB")}</span>
            </a>
            {activeGame !== "poe1" && (
              <a
                href={CRAFT_ROUTE_PATH}
                className={`site-nav-item is-craft ${activeSection === "craft" ? "is-active" : ""}`}
                aria-current={activeSection === "craft" ? "page" : undefined}
                title={tKey("nav.craft.title", "In-Game Currency & Omen Crafting Simulator")}
                onClick={(e) => handleLinkClick(CRAFT_ROUTE_PATH, e)}
              >
                <span className="site-nav-craft-emblem" aria-hidden="true">
                  <Hammer size={14} className="site-nav-craft-icon" />
                  <span className="site-nav-craft-sparks">
                    <i />
                    <i />
                    <i />
                  </span>
                </span>
                <span>{tKey("nav.craft", "Craft")}</span>
              </a>
            )}
            <a
              href={WAR_ROUTE_PATH}
              className={`site-nav-item is-war ${activeSection === "war" ? "is-active" : ""}`}
              aria-current={activeSection === "war" ? "page" : undefined}
              title={tKey("nav.war.title", "PoE 2 Conquerors of Wraeclast Live War Map")}
              onClick={(e) => handleLinkClick(WAR_ROUTE_PATH, e)}
            >
              <span className="site-nav-war-embers" aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
              <span className="site-nav-war-emblem" aria-hidden="true">
                <img
                  src={crestConquerorsUrl}
                  alt=""
                  width={21}
                  height={21}
                  className="site-nav-war-icon"
                />
              </span>
              <span>{tKey("nav.war", "War Map")}</span>
            </a>
          </nav>
        </div>

        <div className="site-header-right">
          <div
            className="index-engine-group site-engine-status"
            title={tKey("nav.engineStatus.title", "PoB engine status")}
          >
            <span className={`index-engine-pill ${gamesAvailable.poe1 ? "on" : ""}`}>
              <i /> PoE 1
            </span>
            <span className={`index-engine-pill ${gamesAvailable.poe2 ? "on" : ""}`}>
              <i /> PoE 2
            </span>
          </div>

          {(!inDesktopApp || activeSection === "download") && (
            <a
              href={DOWNLOAD_ROUTE_PATH}
              className={`site-download-btn ${activeSection === "download" ? "is-active" : ""}`}
              aria-current={activeSection === "download" ? "page" : undefined}
              title={tKey(
                "nav.desktopApp.title",
                "Download POB AGENT Windows App & In-Game Overlay",
              )}
              onClick={(e) => handleLinkClick(DOWNLOAD_ROUTE_PATH, e)}
            >
              <Download size={13} aria-hidden="true" />
              <span className="site-download-label">
                {tKey("nav.desktopApp", "Windows App")}
              </span>
            </a>
          )}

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
            aria-label={
              mobileMenuOpen
                ? tKey("nav.mobileMenu.close", "Close menu")
                : tKey("nav.mobileMenu.open", "Open menu")
            }
            onClick={() => setMobileMenuOpen((open) => !open)}
          >
            {mobileMenuOpen ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </div>
    </header>

    {mobileMenuOpen && (
      <>
        <div
          className="site-mobile-backdrop"
          aria-hidden="true"
          onClick={() => setMobileMenuOpen(false)}
        />
        <div className="site-mobile-drawer" role="region" aria-label={tKey("nav.mobileMenu.aria", "Mobile menu")}>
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
            {tKey("nav.guides", "Build Guides")}
          </a>
          <a
            href={dbHref}
            className={`site-mobile-link ${activeSection === "db" ? "is-active" : ""}`}
            aria-current={activeSection === "db" ? "page" : undefined}
            onClick={(e) => handleLinkClick(dbHref, e)}
          >
            {tKey("nav.db", "DB")}
          </a>
          {activeGame !== "poe1" && (
            <a
              href={CRAFT_ROUTE_PATH}
              className={`site-mobile-link ${activeSection === "craft" ? "is-active" : ""}`}
              aria-current={activeSection === "craft" ? "page" : undefined}
              onClick={(e) => handleLinkClick(CRAFT_ROUTE_PATH, e)}
            >
              <Hammer size={14} className="site-nav-craft-icon" aria-hidden="true" />
              <span>{tKey("nav.craft", "Craft")}</span>
            </a>
          )}
          <a
            href={WAR_ROUTE_PATH}
            className={`site-mobile-link ${activeSection === "war" ? "is-active" : ""}`}
            aria-current={activeSection === "war" ? "page" : undefined}
            onClick={(e) => handleLinkClick(WAR_ROUTE_PATH, e)}
          >
            {tKey("nav.war", "War Map")}
          </a>
          {(!inDesktopApp || activeSection === "download") && (
            <a
              href={DOWNLOAD_ROUTE_PATH}
              className={`site-mobile-link ${activeSection === "download" ? "is-active" : ""}`}
              aria-current={activeSection === "download" ? "page" : undefined}
              onClick={(e) => handleLinkClick(DOWNLOAD_ROUTE_PATH, e)}
            >
              {tKey("nav.desktopApp", "Windows App")}
            </a>
          )}
          <button
            type="button"
            className="site-mobile-link"
            onClick={() => {
              setMobileMenuOpen(false);
              onOpenFeedback("bug");
            }}
          >
            {tKey("nav.feedback", "Report Bug & Feedback")}
          </button>
        </div>
      </>
    )}
    </>
  );
};
