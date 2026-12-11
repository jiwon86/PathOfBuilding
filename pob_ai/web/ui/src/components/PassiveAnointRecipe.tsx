import { useState } from "react";
import { api } from "../api";
import { passiveAnointMaterial } from "../passiveAnoint";
import type { GameId, TreeAssetManifest } from "../types";

function MaterialIcon({ id, assets }: { id: string; assets?: TreeAssetManifest }) {
  const [failedUrl, setFailedUrl] = useState<string>();
  const rect = assets?.oils?.[id];
  if (!assets || !rect || !(rect.sheetW > 0 && rect.sheetH > 0 && rect.w > 0 && rect.h > 0)) return null;
  const url = api.treeAssetSheetUrl(assets, rect.sheet);
  if (!url || url === failedUrl) return null;
  // 원본 시트의 재료 영역만 잘라낸다. 독립 성유 이미지도 같은 좌표계를 쓴다.
  const scale = 22 / Math.max(rect.w, rect.h);
  return (
    <svg aria-hidden="true" focusable="false" width={rect.w * scale} height={rect.h * scale}
      viewBox={`${rect.x} ${rect.y} ${rect.w} ${rect.h}`} overflow="hidden">
      <image href={url} width={rect.sheetW} height={rect.sheetH} onError={() => setFailedUrl(url)} />
    </svg>
  );
}

interface Props {
  game: GameId;
  recipe: readonly string[];
  useKo: boolean;
  assets?: TreeAssetManifest;
}

export function PassiveAnointRecipe({ game, recipe, useKo, assets }: Props) {
  const heading = game === "poe2" ? (useKo ? "주입 재료" : "Instill") : (useKo ? "성유 조합" : "Anoint");
  return (
    <div className="poe-tt-anoint">
      <div className="poe-tt-section-label">{heading}</div>
      <ul aria-label={heading} className="poe-tt-anoint-materials">
        {recipe.map((key, index) => {
          const material = passiveAnointMaterial(game, key);
          const fullName = useKo ? material.fullKo : material.fullEn;
          return (
            <li key={`${key}-${index}`} title={fullName} aria-label={fullName}>
              <MaterialIcon id={key} assets={assets} />
              <span>{useKo ? material.ko : material.en}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
