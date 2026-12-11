import { BookOpen } from "lucide-react";
import { useI18n } from "../i18n";
import type { GameId } from "../types";

export function DbLink({ onOpen, game, className = "" }: {
  onOpen: (path: string) => void; game?: GameId; className?: string;
}) {
  const { t } = useI18n();
  const href = game ? "/db/" + game + "/items" : "/db";
  return <a className={"db-entry " + className} href={href} aria-label={t("도감", "Database")}
    onClick={(event) => {
      if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault(); onOpen(href);
    }}><BookOpen size={16} aria-hidden="true" /><span>{t("도감", "DB")}</span></a>;
}
