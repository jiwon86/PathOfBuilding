// PoE1 · PoE2 공식 RePoE 인게임 장비 아트워크 기반 미착용 슬롯 플레이스홀더 컴포넌트

import React, { useEffect, useState } from "react";
import type { GameId } from "../types";

const POE2_SLOT_ART: Record<string, string> = {
  weapon1: "Art/2DItems/Weapons/TwoHandWeapons/TwoHandSwords/Basetypes/2HSword01.webp",
  weapon2: "Art/2DItems/Offhand/Shields/Tower03.webp",
  helmet: "Art/2DItems/Armours/Helmets/Basetypes/HelmetStr02.webp",
  body: "Art/2DItems/Armours/BodyArmours/Basetypes/BodyStr03.webp",
  gloves: "Art/2DItems/Armours/Gloves/Basetypes/GlovesStrDex01.webp",
  boots: "Art/2DItems/Armours/Boots/Basetypes/BootsStr02.webp",
  amulet: "Art/2DItems/Amulets/Basetypes/AmberAmulet.webp",
  ring: "Art/2DItems/Rings/Basetypes/IronRing.webp",
  belt: "Art/2DItems/Belts/Basetypes/Belt05.webp",
  flaskLife: "Art/2DItems/Flasks/Basetypes/FlaskLife03.webp",
  flaskMana: "Art/2DItems/Flasks/Basetypes/FlaskMana02.webp",
  charm: "Art/2DItems/Charms/Basetypes/ThawingCharm.webp",
  coin1: "Art/2DItems/Jewels/ShadowProsperosCoin1.webp",
  coin2: "Art/2DItems/Jewels/ShadowProsperosCoin2.webp",
  jewel: "Art/2DItems/Jewels/RubyJewel.webp",
};

const POE1_SLOT_ART: Record<string, string> = {
  weapon1: "Art/2DItems/Weapons/TwoHandWeapons/TwoHandSwords/TwoHandSword1.webp",
  weapon2: "Art/2DItems/Armours/Shields/ShieldStr2.webp",
  helmet: "Art/2DItems/Armours/Helmets/HelmetStr3.webp",
  body: "Art/2DItems/Armours/BodyArmours/BodyStr1A.webp",
  gloves: "Art/2DItems/Armours/Gloves/GlovesStr1.webp",
  boots: "Art/2DItems/Armours/Boots/BootsStr1.webp",
  amulet: "Art/2DItems/Amulets/Amulet3.webp",
  ring: "Art/2DItems/Rings/Ring1.webp",
  belt: "Art/2DItems/Belts/Belt3.webp",
  flaskLife: "Art/2DItems/Flasks/lifeflask3.webp",
  flaskMana: "Art/2DItems/Flasks/manaflask2.webp",
  charm: "Art/2DItems/Flasks/lifeflask3.webp",
  jewel: "Art/2DItems/Jewels/basicstr.webp",
};

function resolveSlotKey(slotName: string): string {
  const s = slotName.toLowerCase();
  if (s.startsWith("weapon 1")) return "weapon1";
  if (s.startsWith("weapon 2")) return "weapon2";
  if (s.includes("helmet")) return "helmet";
  if (s.includes("body")) return "body";
  if (s.includes("amulet")) return "amulet";
  if (s.includes("ring")) return "ring";
  if (s.includes("glove")) return "gloves";
  if (s.includes("belt")) return "belt";
  if (s.includes("boot")) return "boots";
  if (s.includes("charm")) return "charm";
  if (s.includes("coin")) return s.includes("2") ? "coin2" : "coin1";
  if (s.includes("flask")) {
    // 2번 플라스크는 마나 플라스크, 나머지는 생명력 플라스크 대표 이미지 사용
    return s.includes("2") || s.includes("mana") ? "flaskMana" : "flaskLife";
  }
  return "jewel";
}

// 슬롯별 공식 PoE1/PoE2 WebP 에셋 URL 반환 (로컬 디스크 캐시 경유)
export function slotPlaceholderUrl(game: GameId, slotName: string): string {
  const table = game === "poe2" ? POE2_SLOT_ART : POE1_SLOT_ART;
  const key = resolveSlotKey(slotName);
  const relPath = table[key] ?? table.jewel;
  return `/api/item-assets/${game}/image/${relPath}`;
}

interface Props {
  game?: GameId;
  slotName: string;
  className?: string;
}

export const SlotSilhouette: React.FC<Props> = ({ game = "poe2", slotName, className }) => {
  const url = slotPlaceholderUrl(game, slotName);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setFailed(false);
  }, [url]);

  if (failed) {
    return null;
  }

  return (
    <img
      src={url}
      alt=""
      aria-hidden="true"
      loading="lazy"
      decoding="async"
      draggable={false}
      className={className}
      onError={() => setFailed(true)}
    />
  );
};
