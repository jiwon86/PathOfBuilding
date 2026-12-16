import type { ReactNode } from "react";
import { Crown, Gem, History, Layers, Network, Shield, Wrench } from "lucide-react";
import { useI18n } from "../i18n";
import type { GameId } from "../types";
import { extractGameVersion, formatGameTitle } from "./patchVersionLabels";
import { dbCategories, dbPath } from "./route";
import type { DbSection } from "./types";

export const sectionTitles = {
  items: ["장비", "Items"],
  gems: ["스킬 젬", "Skill gems"],
  classes: ["클래스", "Classes"],
  passives: ["패시브", "Passives"],
  socketables: ["룬·주얼", "Socketables"],
  affixes: ["어픽스", "Affixes"],
  history: ["패치 이력", "Patch history"],
} as const satisfies Record<DbSection, readonly [string, string]>;

export const sectionTitleKeys = {
  items: "db.section.items",
  gems: "db.section.gems",
  classes: "db.section.classes",
  passives: "db.section.passives",
  socketables: "db.section.socketables",
  affixes: "db.section.affixes",
  history: "db.section.history",
} as const satisfies Record<DbSection, string>;

const icons = {
  items: Shield,
  gems: Gem,
  classes: Crown,
  passives: Network,
  socketables: Layers,
  affixes: Wrench,
  history: History,
};

interface LayoutProps {
  game: GameId;
  category: DbSection;
  /** 현재 URL에 명시된 lang 쿼리 파라미터(게임·분류 전환 시 언어 파라미터 유실 방지). */
  langParam?: string;
  navigate: (url: string) => void;
  children: ReactNode;
}

export function DbTabLayout({ game, category, langParam, navigate, children }: LayoutProps) {
  const { lang, tKey } = useI18n();
  // URL에 lang 파라미터가 있었더라도 언어 전환기로 EN으로 바꾼 뒤에는 이전 ?lang=ko를 되살리지 않는다.
  const tabParams = langParam && lang !== "en" ? new URLSearchParams({ lang }) : undefined;
  return (
    <>
      <div className="db-navigation">
        <div className="db-navigation-inner">
          <div className="db-game" role="group" aria-label={tKey("db.game.aria", "Game")}>
            {(["poe2", "poe1"] as const).map(g => (
              <button
                key={g}
                aria-pressed={g === game}
                onClick={() => { if (g !== game) navigate(dbPath(g, category, undefined, tabParams)); }}
              >
                {formatGameTitle(g)}
              </button>
            ))}
          </div>
          <nav className="db-cats" aria-label={tKey("db.categories.aria", "DB categories")}>
            {dbCategories.map(section => {
              const Icon = icons[section];
              const url = dbPath(game, section, undefined, tabParams);
              return (
                <a
                  key={section}
                  href={url}
                  aria-current={section === category ? "page" : undefined}
                  onClick={e => {
                    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
                    e.preventDefault();
                    navigate(url);
                  }}
                >
                  <Icon size={16} aria-hidden="true" />
                  {tKey(sectionTitleKeys[section], sectionTitles[section][1])}
                </a>
              );
            })}
          </nav>
        </div>
      </div>
      <div className="db-tab-content">{children}</div>
    </>
  );
}

interface HeaderProps {
  game: GameId;
  category: DbSection;
  version?: string | null;
  hint?: string;
  children?: ReactNode;
}

export function DbTabHeader({ game, category, version, hint, children }: HeaderProps) {
  const { tKey } = useI18n();
  const patch = extractGameVersion({ treeVersion: version });
  return (
    <header className="db-controls">
      <div className="db-catalog-heading">
        <div className="db-heading-main">
          <h1>{tKey(sectionTitleKeys[category], sectionTitles[category][1])}</h1>
          {hint && <p className="db-heading-hint">{hint}</p>}
        </div>
        <span className="db-version-badge">{formatGameTitle(game)}{patch && ` · ${patch}`}</span>
      </div>
      {children}
    </header>
  );
}
