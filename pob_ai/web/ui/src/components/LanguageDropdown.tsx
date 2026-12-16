// 국기 SVG + 자국어 언어명 드롭다운 공용 컴포넌트
// Windows 환경에서 유니코드 국기 이모지가 문자(KR/US/JP)로 깨지는 문제를 막기 위해 인라인 SVG 국기를 사용한다.

import React, { useEffect, useId, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";
import type { LocaleId } from "../locales/registry";
import "./LanguageDropdown.css";

export interface LanguageOption {
  readonly code: LocaleId;
  readonly nativeLabel: string;
  readonly shortLabel?: string;
}

export interface LanguageDropdownProps {
  value: LocaleId;
  options: readonly LanguageOption[];
  onChange: (next: LocaleId) => void;
  ariaLabel?: string;
  /** 데스크톱 오버레이 등 높이가 24px인 콤팩트 툴바용 변형 */
  compact?: boolean;
  align?: "left" | "right";
  placement?: "down" | "up";
  className?: string;
}

/** OS 폰트에 의존하지 않는 인라인 SVG 국기 (18x12 기준) */
export const LocaleFlag: React.FC<{ code: LocaleId; className?: string }> = ({
  code,
  className,
}) => {
  const cls = className ? `lang-flag-svg ${className}` : "lang-flag-svg";
  switch (code) {
    case "ko":
      return (
        <svg viewBox="0 0 24 16" className={cls} aria-hidden="true">
          <rect width="24" height="16" fill="#ffffff" />
          {/* 태극 원 */}
          <circle cx="12" cy="8" r="3.6" fill="#cd2e3a" />
          <path
            d="M 8.4 8 A 3.6 3.6 0 0 0 15.6 8 A 1.8 1.8 0 0 1 12 8 A 1.8 1.8 0 0 0 8.4 8 Z"
            fill="#0047a0"
          />
          <circle cx="10.2" cy="8" r="1.8" fill="#cd2e3a" />
          <circle cx="13.8" cy="8" r="1.8" fill="#0047a0" />
          {/* 건곤감리 4괘 (간결한 기하학 획) */}
          <g stroke="#111111" strokeWidth="0.95" strokeLinecap="butt">
            {/* 좌상 건 */}
            <line x1="4.1" y1="4.7" x2="6.6" y2="2.3" />
            <line x1="5.0" y1="5.6" x2="7.5" y2="3.2" />
            <line x1="5.9" y1="6.5" x2="8.4" y2="4.1" />
            {/* 우하 곤 */}
            <line x1="15.6" y1="11.9" x2="18.1" y2="9.5" />
            <line x1="16.5" y1="12.8" x2="19.0" y2="10.4" />
            <line x1="17.4" y1="13.7" x2="19.9" y2="11.3" />
            {/* 우상 감 */}
            <line x1="15.6" y1="4.1" x2="18.1" y2="6.5" />
            <line x1="16.5" y1="3.2" x2="19.0" y2="5.6" />
            <line x1="17.4" y1="2.3" x2="19.9" y2="4.7" />
            {/* 좌하 리 */}
            <line x1="4.1" y1="11.3" x2="6.6" y2="13.7" />
            <line x1="5.0" y1="10.4" x2="7.5" y2="12.8" />
            <line x1="5.9" y1="9.5" x2="8.4" y2="11.9" />
          </g>
        </svg>
      );
    case "ja":
      return (
        <svg viewBox="0 0 24 16" className={cls} aria-hidden="true">
          <rect width="24" height="16" fill="#ffffff" />
          <circle cx="12" cy="8" r="4.4" fill="#bc002d" />
        </svg>
      );
    case "zh-tw":
      return (
        <svg viewBox="0 0 24 16" className={cls} aria-hidden="true">
          <rect width="24" height="16" fill="#fe0000" />
          <rect width="12" height="8.5" fill="#000095" />
          <circle cx="6" cy="4.25" r="2.1" fill="#ffffff" />
        </svg>
      );
    case "ru":
      return (
        <svg viewBox="0 0 24 16" className={cls} aria-hidden="true">
          <rect width="24" height="5.34" y="0" fill="#ffffff" />
          <rect width="24" height="5.34" y="5.33" fill="#0039a6" />
          <rect width="24" height="5.34" y="10.66" fill="#d52b1e" />
        </svg>
      );
    case "en":
    default:
      return (
        <svg viewBox="0 0 24 16" className={cls} aria-hidden="true">
          <rect width="24" height="16" fill="#ffffff" />
          <rect width="24" height="2.29" y="0" fill="#b22234" />
          <rect width="24" height="2.29" y="4.57" fill="#b22234" />
          <rect width="24" height="2.29" y="9.14" fill="#b22234" />
          <rect width="24" height="2.29" y="13.71" fill="#b22234" />
          <rect width="10.4" height="9.14" fill="#3c3b6e" />
          <g fill="#ffffff">
            <circle cx="2.3" cy="2.1" r="0.6" />
            <circle cx="5.2" cy="2.1" r="0.6" />
            <circle cx="8.1" cy="2.1" r="0.6" />
            <circle cx="3.75" cy="4.55" r="0.6" />
            <circle cx="6.65" cy="4.55" r="0.6" />
            <circle cx="2.3" cy="7.0" r="0.6" />
            <circle cx="5.2" cy="7.0" r="0.6" />
            <circle cx="8.1" cy="7.0" r="0.6" />
          </g>
        </svg>
      );
  }
};

export const LanguageDropdown: React.FC<LanguageDropdownProps> = ({
  value,
  options,
  onChange,
  ariaLabel = "Language switcher",
  compact = false,
  align = "right",
  placement = "down",
  className,
}) => {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuId = useId();

  const current = options.find((opt) => opt.code === value) ?? options[0];

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointerDown, true);
    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown, true);
      document.removeEventListener("keydown", onKeyDown, true);
    };
  }, [open]);

  const handleSelect = (code: LocaleId) => {
    setOpen(false);
    if (code !== value) {
      onChange(code);
    }
    triggerRef.current?.focus();
  };

  const handleTriggerKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) {
        setOpen(true);
        return;
      }
      const idx = options.findIndex((o) => o.code === value);
      if (idx < 0 || options.length === 0) return;
      const step = e.key === "ArrowDown" ? 1 : -1;
      const next = options[(idx + step + options.length) % options.length];
      if (next) onChange(next.code);
    }
  };

  if (!current) return null;

  return (
    <div
      ref={rootRef}
      className={`lang-dropdown ${compact ? "is-compact" : ""} ${open ? "is-open" : ""} ${
        className ?? ""
      }`.trim()}
    >
      <button
        ref={triggerRef}
        type="button"
        className="lang-dropdown-trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={ariaLabel}
        title={ariaLabel}
        onClick={() => setOpen((prev) => !prev)}
        onKeyDown={handleTriggerKeyDown}
      >
        <LocaleFlag code={current.code} />
        <span className="lang-dropdown-label">{current.nativeLabel}</span>
        <ChevronDown size={12} className="lang-dropdown-chevron" aria-hidden="true" />
      </button>

      {open && (
        <ul
          id={menuId}
          role="listbox"
          aria-label={ariaLabel}
          className={`lang-dropdown-menu align-${align} place-${placement}`}
        >
          {options.map((opt) => {
            const active = opt.code === value;
            return (
              <li key={opt.code} role="presentation">
                <button
                  type="button"
                  role="option"
                  aria-selected={active}
                  className={`lang-dropdown-option ${active ? "is-active" : ""}`}
                  onClick={() => handleSelect(opt.code)}
                >
                  <LocaleFlag code={opt.code} />
                  <span className="lang-dropdown-option-name">{opt.nativeLabel}</span>
                  {active && (
                    <Check size={12} className="lang-dropdown-check" aria-hidden="true" />
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
};
