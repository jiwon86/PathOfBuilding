import { BookOpen, Sparkles } from "lucide-react";
import type { GameId } from "../types";

export function DbLink({ onOpen, game, className = "" }: {
  onOpen: (path: string) => void; game?: GameId; className?: string;
}) {
  const href = game ? "/db/" + game + "/items" : "/db";
  return (
    <a
      className={"db-entry " + className}
      href={href}
      aria-label="DB"
      title="DB"
      onClick={(event) => {
        if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        onOpen(href);
      }}
    >
      <BookOpen size={15} className="db-entry-icon" aria-hidden="true" />
      <span>DB</span>
      <Sparkles size={11} className="db-entry-sparkle" aria-hidden="true" />
    </a>
  );
}
