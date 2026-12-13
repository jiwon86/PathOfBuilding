// 공용 원형 직업 초상화 메뉴 레일 (빌드 가이드 필터 레일 · 홈 빈 빌드 시작 캐릭터 메뉴 공용)

import React, { type ReactNode } from "react";
import { Loader2, Plus } from "lucide-react";
import "./ClassMenuRail.css";

export interface ClassMenuItem {
  id: string;
  label: string;
  iconUrl?: string | null;
  /** RGB 트리플 문자열 (예: "96, 196, 132") */
  accentRgb?: string;
  active?: boolean;
  muted?: boolean;
  loading?: boolean;
  count?: number;
  disabled?: boolean;
  title?: string;
  onClick: () => void;
}

export interface ClassMenuLeadingItem {
  label: string;
  icon?: ReactNode;
  active?: boolean;
  count?: number;
  disabled?: boolean;
  onClick: () => void;
}

export interface ClassMenuRailProps {
  items: ClassMenuItem[];
  leadingItem?: ClassMenuLeadingItem;
  /** "rail": 풀블리드 가로 스크롤 레일(가이드 허브) / "inline": 중앙 정렬 랩형 메뉴(홈 시작 캐릭터) */
  layout?: "rail" | "inline";
  /** inline 모드에서 항목을 N줄로 나눠 배치할 때 지정 */
  rows?: number;
  /** rows=2일 때 첫 줄에 배치할 항목 수 (미지정 시 균등 분할) */
  firstRowCount?: number;
  ariaLabel: string;
  className?: string;
  innerClassName?: string;
}

export const ClassMenuRail: React.FC<ClassMenuRailProps> = ({
  items,
  leadingItem,
  layout = "rail",
  rows,
  firstRowCount,
  ariaLabel,
  className = "",
  innerClassName = "",
}) => {
  const rootClass = `class-menu-rail is-${layout} ${rows && rows > 1 ? "is-multi-row" : ""} ${className}`.trim();
  const innerClass = `class-menu-inner ${innerClassName}`.trim();

  const renderItem = (item: ClassMenuItem) => (
    <button
      key={item.id}
      type="button"
      className={`class-menu-tab ${item.active ? "is-active" : ""} ${item.muted ? "is-empty" : ""}`}
      style={
        item.accentRgb
          ? ({ "--class-accent": item.accentRgb } as React.CSSProperties)
          : undefined
      }
      aria-pressed={item.active !== undefined ? item.active : undefined}
      disabled={item.disabled}
      title={item.title}
      onClick={item.onClick}
    >
      <span className="class-menu-avatar" aria-hidden="true">
        {item.loading ? (
          <Loader2 size={14} className="spin" />
        ) : item.iconUrl ? (
          <img src={item.iconUrl} alt="" loading="lazy" decoding="async" />
        ) : (
          <Plus size={13} />
        )}
      </span>
      <span className="class-menu-name">{item.label}</span>
      {item.count !== undefined && item.count > 0 && (
        <span className="class-menu-count">{item.count}</span>
      )}
    </button>
  );

  const rowChunks =
    layout === "inline" && rows && rows > 1 && items.length > 1
      ? (() => {
          if (rows === 2 && firstRowCount && firstRowCount > 0 && firstRowCount < items.length) {
            return [items.slice(0, firstRowCount), items.slice(firstRowCount)];
          }
          const perRow = Math.ceil(items.length / rows);
          const chunks: ClassMenuItem[][] = [];
          for (let i = 0; i < items.length; i += perRow) {
            chunks.push(items.slice(i, i + perRow));
          }
          return chunks;
        })()
      : null;

  return (
    <div className={rootClass}>
      <div className={innerClass} role="group" aria-label={ariaLabel}>
        {leadingItem && (
          <button
            type="button"
            className={`class-menu-tab is-leading ${leadingItem.active ? "is-active" : ""}`}
            aria-pressed={leadingItem.active !== undefined ? leadingItem.active : undefined}
            disabled={leadingItem.disabled}
            onClick={leadingItem.onClick}
          >
            {leadingItem.icon && (
              <span className="class-menu-avatar is-leading" aria-hidden="true">
                {leadingItem.icon}
              </span>
            )}
            <span className="class-menu-name">{leadingItem.label}</span>
            {leadingItem.count !== undefined && leadingItem.count > 0 && (
              <span className="class-menu-count">{leadingItem.count}</span>
            )}
          </button>
        )}

        {rowChunks
          ? rowChunks.map((chunk, idx) => (
              <div key={idx} className="class-menu-row">
                {chunk.map(renderItem)}
              </div>
            ))
          : items.map(renderItem)}
      </div>
    </div>
  );
};
