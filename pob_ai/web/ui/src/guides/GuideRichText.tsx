import type { ReactNode } from "react";
import { useI18n } from "../i18n";
import { useGameI18n } from "../gameI18n";
import type { GameId, TreeLayout } from "../types";
import {
  GuideChip, GuideDbTooltip, GuideGemTooltip, GuidePassiveChip, GuideSlotTooltip,
  mainGroupGem, useGuideIndex, useGuideLanguage,
} from "./GuideEntity";
import type { GuideDocument, GuideFocusTarget, GuideStage, GuideStageSnapshot } from "./types";

interface ReferenceContext {
  game: GameId;
  guideId?: string;
  stageId?: string;
  snapshot?: GuideStageSnapshot | null;
  snapshots?: GuideDocument["snapshots"];
  stages?: GuideStage[];
  treeLayout?: TreeLayout | null;
  onFocusEntity?: (target: GuideFocusTarget) => void;
}

interface GuideRichTextProps extends ReferenceContext {
  text: string;
  inline?: boolean;
  className?: string;
}

function stageSnapshot(context: ReferenceContext, id?: string) {
  if (!id || id === context.stageId && context.snapshot) return context.snapshot;
  const stage = context.stages?.find(entry => entry.stageId === id);
  if (stage?.snapshotId) return context.snapshots?.[stage.snapshotId];
  return undefined;
}

function GuideReference({ kind, target, context, index }: {
  kind: string;
  target: string;
  context: ReferenceContext;
  index: ReturnType<typeof useGuideIndex>;
}) {
  const { game, guideId, treeLayout, onFocusEntity } = context;
  const { isKo, t } = useI18n();
  const { translateGem, translateItemName } = useGameI18n();
  const missing = <span className="guide-ref-missing">{target} · {t("참조 없음", "Unavailable")}</span>;
  const focus = (entity: GuideFocusTarget) => onFocusEntity && (() => onFocusEntity(entity));

  if (kind === "passive") {
    const match = /^(\d+)(?:@([a-zA-Z0-9_.-]{1,40}))?$/.exec(target);
    if (!match || !Number.isSafeInteger(Number(match[1])) || match[2] === "." || match[2] === "..") return missing;
    const nodeId = Number(match[1]);
    const version = match[2];
    const active = stageSnapshot(context, context.stageId);
    const snapshot = active && (!version || version === active.treeVersion)
      ? active
      : Object.values(context.snapshots ?? {}).find(s => s.game === game && (!version || s.treeVersion === version));
    const treeVersion = version ?? snapshot?.treeVersion ?? treeLayout?.treeVersion;
    return (
      <GuidePassiveChip game={game} nodeId={nodeId} guideId={guideId} version={treeVersion}
        treeLayout={treeLayout} snapshot={snapshot} onActivate={focus({ kind, nodeId, treeVersion })} />
    );
  }

  if (kind === "slot" || kind === "skill") {
    const split = target.indexOf("/");
    if (split < 1) return missing;
    const stageId = target.slice(0, split);
    const key = target.slice(split + 1);
    const snapshot = stageSnapshot(context, stageId);
    if (!snapshot || snapshot.game !== game) return missing;
    if (kind === "slot") {
      const slot = snapshot.slots.find(entry => entry.name === key);
      if (!slot?.item) return missing;
      const item = slot.item;
      return (
        <GuideChip name={translateItemName(game, item.title || item.name).text}
          icon={item.iconUrl} tone={item.rarity} preview={<GuideSlotTooltip game={game} slot={slot} />}
          onActivate={focus({ kind, stageId, slotName: key })} />
      );
    }
    if (!/^\d+$/.test(key)) return missing;
    const group = snapshot.skills.groups.find(g => g.index === Number(key));
    const gem = group && mainGroupGem(group);
    if (!group || !gem) return missing;
    return (
      <GuideChip name={translateGem(game, gem.name).text} icon={gem.iconUrl} tone={gem.color}
        preview={<GuideGemTooltip game={game} gem={gem} />}
        onActivate={focus({ kind, stageId, groupIndex: group.index })} />
    );
  }

  if (index.loading) return <span aria-busy="true">{t("DB 로딩 중…", "Loading DB…")}</span>;
  if (index.error != null) return <code>{target}</code>;
  const category = kind === "item" ? "items" : kind === "gem" ? "gems" : "socketables";
  const row = index.data?.[category].find(entry => entry.id === target);
  if (!row) return missing;
  let tone: string = "normal";
  if ("color" in row) tone = row.color;
  else if (row.kind === "unique" || (row.kind === "jewel" && !row.id.startsWith("jewel--base--"))) tone = "unique";
  return (
    <GuideChip name={isKo && row.nameKo || row.name} icon={row.iconUrl} tone={tone}
      preview={<GuideDbTooltip game={game} category={category} id={row.id} />} />
  );
}

// 문서에 입력한 HTML은 모두 텍스트로 둔다. 동영상은 허용한 주소에서 영상 ID만 추출한다.
function youtubeId(input: string): string | undefined {
  let url: URL;
  try {
    url = new URL(input);
  } catch {
    return;
  }
  if (url.protocol !== "https:" || url.username || url.password || url.port) return;

  let id: string | null | undefined;
  if (url.hostname === "youtu.be" || url.hostname === "www.youtu.be") {
    id = url.pathname.slice(1);
  } else if (["www.youtube.com", "youtube.com", "m.youtube.com", "www.youtube-nocookie.com"].includes(url.hostname)) {
    id = url.pathname === "/watch"
      ? url.searchParams.get("v")
      : /^\/(?:embed|shorts|live)\/([^/]+)\/?$/.exec(url.pathname)?.[1];
  }
  return id && /^[a-zA-Z0-9_-]{11}$/.test(id) ? id : undefined;
}

export function GuideVideo({ url }: { url: string }) {
  const { t } = useI18n();
  const id = youtubeId(url);
  if (!id) return null;
  return (
    <iframe
      className="guide-video"
      src={"https://www.youtube-nocookie.com/embed/" + id}
      title={t("공략 영상", "Guide video")}
      loading="lazy"
      referrerPolicy="strict-origin-when-cross-origin"
      allow="encrypted-media; picture-in-picture; fullscreen"
      allowFullScreen
    />
  );
}

const listMarker = /^\s*(?:([-+*])|(\d+)[.)])\s+(.+)$/;
const heading = /^(#{2,3})\s+(.+)$/;
const quote = /^\s*>\s?/;
const singleTokenLine = /^\[\[\s*(?:item|gem|socketable|passive|slot|skill)\s*:[^\[\]\n]+\]\]$/i;
const flowLinePattern = /^\[\[\s*(?:item|gem|socketable|passive|slot|skill)\s*:[^\[\]\n]+\]\](?:\s*(?:→|->|=>)\s*\[\[\s*(?:item|gem|socketable|passive|slot|skill)\s*:[^\[\]\n]+\]\]){1,4}$/i;

function splitFlowTokens(line: string): string[] {
  return line
    .split(/\s*(?:→|->|=>)\s*/)
    .map((part) => part.trim())
    .filter(Boolean);
}

function tableCells(line: string): string[] {
  const row = line.trim().replace(/^\||\|$/g, "");
  const cells: string[] = [];
  let start = 0;
  for (let i = 0; i <= row.length; i++) {
    if (i === row.length || (row[i] === "|" && row[i - 1] !== "\\")) {
      cells.push(row.slice(start, i).trim().replace(/\\\|/g, "|"));
      start = i + 1;
    }
  }
  return cells;
}

function tableStart(lines: string[], i: number): boolean {
  if (!lines[i]?.includes("|") || !lines[i + 1]?.includes("-")) return false;
  const cells = tableCells(lines[i + 1]);
  return cells.length === tableCells(lines[i]).length && cells.every(cell => /^:?-{3,}:?$/.test(cell));
}

function renderBlocks(text: string, inline: (value: string) => ReactNode): ReactNode[] {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const start = i;
    const line = lines[i].trim();
    if (!line) {
      i++;
      continue;
    }
    const title = heading.exec(line);
    const marker = listMarker.exec(line);
    if (title) {
      const Title = title[1].length === 2 ? "h2" : "h3";
      blocks.push(<Title key={i}>{inline(title[2])}</Title>);
      i++;
    } else if (marker) {
      const ordered = Boolean(marker[2]);
      const List = ordered ? "ol" : "ul";
      const items: ReactNode[] = [];
      while (i < lines.length) {
        const next = listMarker.exec(lines[i].trim());
        if (!next || Boolean(next[2]) !== ordered) break;
        items.push(<li key={i}>{inline(next[3])}</li>);
        i++;
      }
      blocks.push(<List key={start} start={ordered ? Number(marker[2]) : undefined}>{items}</List>);
    } else if (quote.test(line)) {
      const body: string[] = [];
      while (i < lines.length && quote.test(lines[i])) body.push(lines[i++].replace(quote, ""));
      blocks.push(<blockquote key={start}>{inline(body.join("\n"))}</blockquote>);
    } else if (tableStart(lines, i)) {
      const headers = tableCells(line);
      i += 2;
      const rows: ReactNode[] = [];
      while (i < lines.length && lines[i].includes("|")) {
        const values = tableCells(lines[i]);
        rows.push(<tr key={i}>{values.map((value, n) => <td key={n}>{inline(value)}</td>)}</tr>);
        i++;
      }
      blocks.push(
        <div key={start} className="guide-table-scroll">
          <table>
            <thead><tr>{headers.map((name, n) => <th scope="col" key={n}>{inline(name)}</th>)}</tr></thead>
            <tbody>{rows}</tbody>
          </table>
        </div>,
      );
    } else if (line.startsWith("https://") && youtubeId(line)) {
      blocks.push(<GuideVideo key={i} url={line} />);
      i++;
    } else if (flowLinePattern.test(line)) {
      // "[[토큰]] → [[토큰]]" 단독 줄은 자동으로 큰 아이콘 콤보/교체 흐름도로 시각화한다
      const steps = splitFlowTokens(line);
      blocks.push(
        <div key={start} className="guide-flow-strip" role="group">
          {steps.map((tok, idx) => (
            <span key={idx} className="guide-flow-step">
              {idx > 0 && (
                <span className="guide-flow-arrow" aria-hidden="true">→</span>
              )}
              <span className="guide-flow-node">{inline(tok)}</span>
            </span>
          ))}
        </div>,
      );
      i++;
    } else if (singleTokenLine.test(line)) {
      // 단일 참조 토큰만 있는 단독 줄은 강조 스포트라이트 행으로 렌더링한다
      blocks.push(
        <div key={start} className="guide-spotlight-row">
          {inline(line)}
        </div>,
      );
      i++;
    } else {
      i++;
      while (i < lines.length) {
        const next = lines[i].trim();
        if (
          !next ||
          heading.test(next) ||
          quote.test(next) ||
          listMarker.test(next) ||
          tableStart(lines, i) ||
          flowLinePattern.test(next) ||
          singleTokenLine.test(next)
        ) {
          break;
        }
        if (next.startsWith("https://") && youtubeId(next)) break;
        i++;
      }
      blocks.push(<p key={start}>{inline(lines.slice(start, i).join("\n"))}</p>);
    }
  }
  return blocks;
}

export function GuideRichText({ text, className, inline = false, ...context }: GuideRichTextProps) {
  const hasDbRef = /\[\[\s*(?:item|gem|socketable)\s*:/i.test(text);
  useGuideLanguage(context.game);
  const index = useGuideIndex(context.game, hasDbRef);
  const { t } = useI18n();

  // 인라인 코드 안은 그대로 유지한다. 중첩 강조의 재귀 깊이를 제한하고 임의의 링크를 실행하지 않는다.
  function renderInline(value: string, depth = 0): ReactNode {
    if (depth > 3) return value;
    const parts: ReactNode[] = [];
    const pattern = /`([^`\n]+)`|\[\[\s*(item|gem|socketable|passive|slot|skill)\s*:([^\[\]\n]+)\]\]|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*|_([^_\n]+)_(?![\p{L}\d_])/giu;
    let last = 0;
    let match: RegExpExecArray | null;
    while ((match = pattern.exec(value)) !== null) {
      const [token, code, kind, target, bold, italic, italicAlt] = match;
      const key = match.index;
      // 앞 글자가 UTF-16 두 단위일 수 있다. 단어 안의 밑줄만 건너뛰고 뒤의 구문은 다시 읽는다.
      if (italicAlt && /[\p{L}\d_]$/iu.test(value.slice(Math.max(0, key - 2), key))) {
        pattern.lastIndex = key + 1;
        continue;
      }
      if (key > last) parts.push(value.slice(last, key));
      if (code) {
        parts.push(<code key={key}>{code}</code>);
      } else if (kind) {
        // 발행 검증과 같이 표시 문구를 ID에서 분리하고 실제 DB 명칭을 함께 보여 준다.
        const [id, ...caption] = target.split("|");
        parts.push(<GuideReference key={key} kind={kind.toLowerCase()} target={id.trim()} context={context} index={index} />);
        if (caption.length) parts.push(" (" + caption.join("|").trim() + ")");
      } else if (bold) {
        parts.push(<strong key={key}>{renderInline(bold, depth + 1)}</strong>);
      } else {
        parts.push(<em key={key}>{renderInline(italic || italicAlt, depth + 1)}</em>);
      }
      last = key + token.length;
    }
    if (last < value.length) parts.push(value.slice(last));
    return parts;
  }

  const Container = inline ? "span" : "div";
  return (
    <Container className={["guide-rich-text", className].filter(Boolean).join(" ")}>
      {inline ? renderInline(text) : renderBlocks(text, renderInline)}
      {index.error != null && (
        <button type="button" className="guide-ref-retry" onClick={index.retry}>
          {t("DB 명칭 다시 불러오기", "Retry loading DB names")}
        </button>
      )}
    </Container>
  );
}
