// 헤더·홈·DB 공용 가이드 디렉터리(/guides) 진입 링크 컴포넌트

import { PoeGuideScrollIcon } from "../components/PoeIcons";
import { useI18n } from "../i18n";
import type { GameId } from "../types";

export function GuideLink({
  onOpen,
  game,
  className = "",
}: {
  onOpen: (path: string) => void;
  game?: GameId;
  className?: string;
}) {
  const { t } = useI18n();
  const href = game ? `/guides?game=${game}` : "/guides";
  const label = t("빌드 가이드", "Build Guides");
  const isNavTab = className.split(/\s+/).includes("nav-tab");
  return (
    <a
      className={`guide-entry ${className}`.trim()}
      href={href}
      aria-label={label}
      title={t("빌드 가이드 목록", "Build Guides")}
      onClick={(event) => {
        if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
          return;
        }
        event.preventDefault();
        onOpen(href);
      }}
    >
      <PoeGuideScrollIcon size={15} className={isNavTab ? undefined : "guide-entry-icon"} />
      <span>{label}</span>
    </a>
  );
}
