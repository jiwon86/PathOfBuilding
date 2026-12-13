import type { ReactNode } from "react";
import { Gem, History, Layers, Network, Shield, Wrench } from "lucide-react";
import { useI18n } from "../i18n";
import type { GameId } from "../types";
import { extractGameVersion, formatGameTitle } from "./patchVersionLabels";
import { dbCategories, dbPath } from "./route";
import type { DbSection } from "./types";

export const sectionTitles = {
  items: ["장비", "Items"],
  gems: ["스킬 젬", "Skill gems"],
  passives: ["패시브", "Passives"],
  socketables: ["룬·주얼", "Socketables"],
  affixes: ["어픽스", "Affixes"],
  history: ["패치 이력", "Patch history"],
} as const satisfies Record<DbSection, readonly [string, string]>;

const icons = {
  items: Shield,
  gems: Gem,
  passives: Network,
  socketables: Layers,
  affixes: Wrench,
  history: History,
};

interface LayoutProps {
  game: GameId;
  category: DbSection;
  navigate: (url: string) => void;
  children: ReactNode;
}

export function DbTabLayout({ game, category, navigate, children }: LayoutProps) {
  const { t, isKo } = useI18n();
  return (
    <>
      <div className="db-navigation">
        <div className="db-navigation-inner">
          <div className="db-game" role="group" aria-label={t("게임", "Game")}>
            {(["poe2", "poe1"] as const).map(g => (
              <button
                key={g}
                aria-pressed={g === game}
                onClick={() => { if (g !== game) navigate(dbPath(g, category)); }}
              >
                {formatGameTitle(g)}
              </button>
            ))}
          </div>
          <nav className="db-cats" aria-label={t("DB 분류", "DB categories")}>
            {dbCategories.map(section => {
              const Icon = icons[section];
              const url = dbPath(game, section);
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
                  {sectionTitles[section][isKo ? 0 : 1]}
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
  const { isKo } = useI18n();
  const patch = extractGameVersion({ treeVersion: version });
  return (
    <header className="db-controls">
      <div className="db-catalog-heading">
        <div className="db-heading-main">
          <h1>{sectionTitles[category][isKo ? 0 : 1]}</h1>
          {hint && <p className="db-heading-hint">{hint}</p>}
        </div>
        <span className="db-version-badge">{formatGameTitle(game)}{patch && ` · ${patch}`}</span>
      </div>
      {children}
    </header>
  );
}
