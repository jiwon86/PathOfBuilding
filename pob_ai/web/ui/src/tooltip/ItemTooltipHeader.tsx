import type { CSSProperties, ReactNode } from "react";
import veiledItemSymbolUrl from "../assets/tooltip-mods/veiled-item-symbol.webp";
import { resolveTooltipHeaderAssets, type TooltipHeaderGame, type TooltipHeaderKind } from "./tooltipHeaderAssets";
import "./ItemTooltipHeader.css";

interface HeaderText {
  game: TooltipHeaderGame;
  title: ReactNode;
  subtitle?: ReactNode;
}

interface HeaderProps extends HeaderText {
  kind: TooltipHeaderKind;
  runic?: boolean;
  /** PoE 2 훼손(Desecrated) 아이템 여부 — 헤더 좌우 메달리온에 공식 심연 마크(VeiledItemSymbol) 표기 */
  desecrated?: boolean;
}

export function ItemTooltipHeader({ game, kind, title, subtitle, runic, desecrated }: HeaderProps) {
  const hasSubtitle = subtitle != null && subtitle !== false && subtitle !== "";
  const frame = resolveTooltipHeaderAssets(game, kind, {
    lines: hasSubtitle ? "double" : "single",
    runic,
  });
  const showDesecratedSymbol =
    Boolean(desecrated) &&
    game === "poe2" &&
    kind !== "gem" &&
    kind !== "currency" &&
    kind !== "quest";
  const style = {
    "--header-left": `url("${frame.left}")`,
    "--header-middle": `url("${frame.middle}")`,
    "--header-right": `url("${frame.right}")`,
    "--header-side": `${frame.sideWidth}px`,
    "--header-cap-ratio": frame.sideWidth / frame.height,
    "--header-tile-ratio": frame.middleWidth / frame.height,
    "--header-subtitle": frame.subtitleColor,
    minHeight: frame.height,
    color: frame.textColor,
  } as CSSProperties;

  return (
    <div
      className={`item-tooltip-header${showDesecratedSymbol ? " is-desecrated" : ""}`}
      data-kind={kind}
      style={style}
    >
      <span className="item-tooltip-header-art" aria-hidden="true" />
      {showDesecratedSymbol && (
        <>
          <img
            src={veiledItemSymbolUrl}
            alt=""
            className="item-tooltip-header-influence is-left"
            aria-hidden="true"
            draggable={false}
          />
          <img
            src={veiledItemSymbolUrl}
            alt=""
            className="item-tooltip-header-influence is-right"
            aria-hidden="true"
            draggable={false}
          />
        </>
      )}
      <div className="item-tooltip-header-title">{title}</div>
      {hasSubtitle && <div className="item-tooltip-header-subtitle">{subtitle}</div>}
    </div>
  );
}

export function ItemTooltipSeparator({ game, kind }: Pick<HeaderProps, "game" | "kind">) {
  const { separator } = resolveTooltipHeaderAssets(game, kind);
  return (
    <div className="item-tooltip-separator" aria-hidden="true" style={{ backgroundImage: `url("${separator}")` }} />
  );
}

export const NormalItemTooltipHeader = (props: HeaderText) => <ItemTooltipHeader {...props} kind="normal" />;
export const MagicItemTooltipHeader = (props: HeaderText) => <ItemTooltipHeader {...props} kind="magic" />;
export const RareItemTooltipHeader = (props: HeaderText) => <ItemTooltipHeader {...props} kind="rare" />;
export const UniqueItemTooltipHeader = (props: HeaderText) => <ItemTooltipHeader {...props} kind="unique" />;
export const FoilItemTooltipHeader = (props: HeaderText) => <ItemTooltipHeader {...props} kind="foil" />;
export const GemTooltipHeader = (props: HeaderText) => <ItemTooltipHeader {...props} kind="gem" />;
export const CurrencyTooltipHeader = (props: HeaderText) => <ItemTooltipHeader {...props} kind="currency" />;
export const QuestItemTooltipHeader = (props: HeaderText) => <ItemTooltipHeader {...props} kind="quest" />;

type RunicHeaderProps = Omit<HeaderText, "game"> & {
  kind: "normal" | "magic" | "rare" | "unique" | "foil";
};

export const RunicItemTooltipHeader = (props: RunicHeaderProps) => <ItemTooltipHeader {...props} game="poe2" runic />;
