// Path of Exile 아틀라스 지도 장치(Map Device) · 패시브 별자리 스타일 다층 회전 아스트롤라베 SVG

import React, { useMemo } from "react";

const CX = 550;
const CY = 550;

function polar(radius: number, deg: number): { x: number; y: number } {
  const rad = ((deg - 90) * Math.PI) / 180;
  return {
    x: Number((CX + radius * Math.cos(rad)).toFixed(2)),
    y: Number((CY + radius * Math.sin(rad)).toFixed(2)),
  };
}

function polygonPoints(radius: number, sides: number, offsetDeg = 0): string {
  const pts: string[] = [];
  for (let i = 0; i < sides; i += 1) {
    const p = polar(radius, offsetDeg + (360 / sides) * i);
    pts.push(`${p.x},${p.y}`);
  }
  return pts.join(" ");
}

function arcPath(radius: number, startDeg: number, endDeg: number): string {
  const a = polar(radius, startDeg);
  const b = polar(radius, endDeg);
  const largeArc = Math.abs(endDeg - startDeg) > 180 ? 1 : 0;
  return `M ${a.x} ${a.y} A ${radius} ${radius} 0 ${largeArc} 1 ${b.x} ${b.y}`;
}

export const PoeAstrolabeSvg: React.FC = () => {
  // 각도 눈금·6포탈 메달리온·패시브 노드 궤도·바알 톱니바퀴 좌표를 1회 계산
  const geometry = useMemo(() => {
    // 1) 외곽 72개 나침반 눈금 (5도 간격)
    const ticks: Array<{ x1: number; y1: number; x2: number; y2: number; major: boolean; mid: boolean }> = [];
    for (let deg = 0; deg < 360; deg += 5) {
      const major = deg % 30 === 0;
      const mid = !major && deg % 15 === 0;
      const rOuter = 504;
      const rInner = major ? 476 : mid ? 486 : 494;
      const a = polar(rOuter, deg);
      const b = polar(rInner, deg);
      ticks.push({ x1: a.x, y1: a.y, x2: b.x, y2: b.y, major, mid });
    }

    // 2) 외곽 6개 지도 장치 포탈 / 6직업 영역 소켓 (0, 60, 120, 180, 240, 300도)
    const portals = [0, 60, 120, 180, 240, 300].map((deg) => ({
      deg,
      center: polar(426, deg),
      outerPin: polar(468, deg),
      innerPin: polar(382, deg),
    }));

    // 3) 중간 링 12개 장식 마름모 시길
    const sigils = Array.from({ length: 12 }, (_, i) => {
      const deg = i * 30 + 15;
      return { deg, pos: polar(452, deg) };
    });

    // 4) 패시브 스킬 트리 궤도 노드 군집 (6개 섹터의 소형·노터블·키스톤 노드 & 연결선)
    const passiveArcs: string[] = [];
    const passiveLinks: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
    const passiveNodes: Array<{ x: number; y: number; kind: "small" | "notable" | "keystone" }> = [];

    for (let s = 0; s < 6; s += 1) {
      const base = s * 60 + 30;
      passiveArcs.push(arcPath(354, base - 16, base + 16));
      passiveArcs.push(arcPath(318, base - 11, base + 11));

      const left = polar(354, base - 16);
      const midL = polar(354, base - 8);
      const peak = polar(354, base);
      const midR = polar(354, base + 8);
      const right = polar(354, base + 16);
      const innerL = polar(318, base - 10);
      const innerR = polar(318, base + 10);
      const hub = polar(286, base);

      passiveNodes.push(
        { ...left, kind: "small" },
        { ...midL, kind: "small" },
        { ...peak, kind: s % 2 === 0 ? "keystone" : "notable" },
        { ...midR, kind: "small" },
        { ...right, kind: "small" },
        { ...innerL, kind: "small" },
        { ...innerR, kind: "small" },
        { ...hub, kind: "notable" },
      );

      passiveLinks.push(
        { x1: hub.x, y1: hub.y, x2: innerL.x, y2: innerL.y },
        { x1: hub.x, y1: hub.y, x2: innerR.x, y2: innerR.y },
        { x1: innerL.x, y1: innerL.y, x2: midL.x, y2: midL.y },
        { x1: innerR.x, y1: innerR.y, x2: midR.x, y2: midR.y },
        { x1: hub.x, y1: hub.y, x2: peak.x, y2: peak.y },
      );
    }

    // 5) 내부 바알 아스트롤라베 톱니 (24개 각진 브론즈 치형)
    const gearTeeth = Array.from({ length: 24 }, (_, i) => {
      const deg = i * 15;
      const p1 = polar(226, deg - 2.6);
      const p2 = polar(240, deg - 1.8);
      const p3 = polar(240, deg + 1.8);
      const p4 = polar(226, deg + 2.6);
      return `M ${p1.x} ${p1.y} L ${p2.x} ${p2.y} L ${p3.x} ${p3.y} L ${p4.x} ${p4.y} Z`;
    });

    // 6) 중앙 8방위 바알 나침반 로즈
    const compassPoints: string[] = [];
    for (let i = 0; i < 8; i += 1) {
      const deg = i * 45;
      const tip = polar(i % 2 === 0 ? 156 : 112, deg);
      const wingL = polar(34, deg - 22.5);
      const wingR = polar(34, deg + 22.5);
      compassPoints.push(`M ${CX} ${CY} L ${wingL.x} ${wingL.y} L ${tip.x} ${tip.y} L ${wingR.x} ${wingR.y} Z`);
    }

    return { ticks, portals, sigils, passiveArcs, passiveLinks, passiveNodes, gearTeeth, compassPoints };
  }, []);

  return (
    <div className="poe-astrolabe-wrap" aria-hidden="true">
      <svg
        className="poe-astrolabe-svg"
        viewBox="0 0 1100 1100"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        <defs>
          {/* 망치질한 고대 브론즈 / 골드 메탈릭 그라데이션 */}
          <linearGradient id="poeBronzeRim" x1="120" y1="80" x2="980" y2="1020" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#e5c88c" stopOpacity="0.95" />
            <stop offset="32%" stopColor="#9f7d46" stopOpacity="0.72" />
            <stop offset="68%" stopColor="#654d2a" stopOpacity="0.55" />
            <stop offset="100%" stopColor="#d2ae6c" stopOpacity="0.88" />
          </linearGradient>

          <linearGradient id="poeHairline" x1="0" y1="0" x2="1100" y2="1100" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#d9ba7b" stopOpacity="0.65" />
            <stop offset="50%" stopColor="#7a613a" stopOpacity="0.32" />
            <stop offset="100%" stopColor="#c59e5c" stopOpacity="0.58" />
          </linearGradient>

          <linearGradient id="poeSteel" x1="1100" y1="0" x2="0" y2="1100" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#9e9586" stopOpacity="0.48" />
            <stop offset="50%" stopColor="#5c5347" stopOpacity="0.24" />
            <stop offset="100%" stopColor="#b9975b" stopOpacity="0.45" />
          </linearGradient>

          <radialGradient id="poePortalGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#e6c47f" stopOpacity="0.55" />
            <stop offset="45%" stopColor="#9c7335" stopOpacity="0.18" />
            <stop offset="100%" stopColor="#09080a" stopOpacity="0" />
          </radialGradient>

          <radialGradient id="poeCenterEmber" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#b8893e" stopOpacity="0.16" />
            <stop offset="55%" stopColor="#6b4e23" stopOpacity="0.06" />
            <stop offset="100%" stopColor="#08080a" stopOpacity="0" />
          </radialGradient>
        </defs>

        {/* 은은한 중심 브론즈 비네트 */}
        <circle cx={CX} cy={CY} r="490" fill="url(#poeCenterEmber)" />

        {/* ============================================================
            LAYER 1: 외곽 지도 장치(Map Device) 각인 베젤 & 6포탈 링 (초저속 시계 방향)
            ============================================================ */}
        <g className="astrolabe-ring astrolabe-outer">
          <circle cx={CX} cy={CY} r="514" stroke="url(#poeHairline)" strokeWidth="0.9" opacity="0.55" />
          <circle cx={CX} cy={CY} r="504" stroke="url(#poeBronzeRim)" strokeWidth="1.8" />
          <circle cx={CX} cy={CY} r="474" stroke="url(#poeBronzeRim)" strokeWidth="1.2" opacity="0.78" />
          <circle cx={CX} cy={CY} r="466" stroke="url(#poeHairline)" strokeWidth="0.7" strokeDasharray="2 6" />
          <circle cx={CX} cy={CY} r="426" stroke="url(#poeSteel)" strokeWidth="0.9" strokeDasharray="10 8" opacity="0.65" />

          {/* 72개 정밀 각도 눈금 */}
          {geometry.ticks.map((tk, idx) => (
            <line
              key={idx}
              x1={tk.x1}
              y1={tk.y1}
              x2={tk.x2}
              y2={tk.y2}
              stroke={tk.major ? "#d9b673" : "#8b724a"}
              strokeWidth={tk.major ? 1.5 : tk.mid ? 1.0 : 0.65}
              opacity={tk.major ? 0.85 : tk.mid ? 0.55 : 0.36}
            />
          ))}

          {/* 12개 외곽 마름모 인장 */}
          {geometry.sigils.map((s, idx) => (
            <g key={idx} transform={`translate(${s.pos.x} ${s.pos.y}) rotate(${s.deg})`}>
              <polygon
                points="0,-7 5,0 0,7 -5,0"
                fill="#110e0a"
                stroke="#b89457"
                strokeWidth="1"
                opacity="0.75"
              />
              <circle cx="0" cy="0" r="1.5" fill="#e5c88c" opacity="0.7" />
            </g>
          ))}

          {/* 6개 지도 장치 포탈 / 6직업 주얼 소켓 메달리온 */}
          {geometry.portals.map((pt, idx) => (
            <g key={idx}>
              <line
                x1={pt.outerPin.x}
                y1={pt.outerPin.y}
                x2={pt.innerPin.x}
                y2={pt.innerPin.y}
                stroke="#a78349"
                strokeWidth="1"
                opacity="0.55"
              />
              <circle cx={pt.center.x} cy={pt.center.y} r="32" fill="url(#poePortalGlow)" />
              <circle
                cx={pt.center.x}
                cy={pt.center.y}
                r="22"
                fill="#0b0908"
                stroke="url(#poeBronzeRim)"
                strokeWidth="1.5"
              />
              <circle
                cx={pt.center.x}
                cy={pt.center.y}
                r="16"
                stroke="#7a613a"
                strokeWidth="0.85"
                strokeDasharray="3 3"
              />
              <g transform={`translate(${pt.center.x} ${pt.center.y}) rotate(${pt.deg})`}>
                <polygon
                  points="0,-10 7,0 0,10 -7,0"
                  fill="#19130c"
                  stroke="#d9b673"
                  strokeWidth="1.1"
                />
                <circle cx="0" cy="0" r="2.6" fill="#e6c88a" opacity="0.85" />
              </g>
            </g>
          ))}
        </g>

        {/* ============================================================
            LAYER 2: 아틀라스 육망성 & 패시브 트리 궤도 별자리 (역회전)
            ============================================================ */}
        <g className="astrolabe-ring astrolabe-mid">
          {/* 6직업 영역을 잇는 아틀라스 이중 육망성 */}
          <polygon
            points={polygonPoints(390, 3, 0)}
            stroke="url(#poeHairline)"
            strokeWidth="1.05"
            opacity="0.65"
          />
          <polygon
            points={polygonPoints(390, 3, 60)}
            stroke="url(#poeHairline)"
            strokeWidth="1.05"
            opacity="0.65"
          />
          <polygon
            points={polygonPoints(382, 6, 0)}
            stroke="url(#poeSteel)"
            strokeWidth="0.75"
            opacity="0.5"
          />

          {/* 궤도 트랙 */}
          <circle cx={CX} cy={CY} r="388" stroke="url(#poeBronzeRim)" strokeWidth="1.15" opacity="0.7" />
          <circle cx={CX} cy={CY} r="354" stroke="url(#poeSteel)" strokeWidth="0.7" opacity="0.42" />
          <circle cx={CX} cy={CY} r="318" stroke="url(#poeSteel)" strokeWidth="0.7" opacity="0.38" />
          <circle cx={CX} cy={CY} r="286" stroke="url(#poeBronzeRim)" strokeWidth="1.1" opacity="0.68" />

          {/* 패시브 스킬 트리 궤도 호 & 노드 간선 */}
          {geometry.passiveArcs.map((d, idx) => (
            <path key={`arc-${idx}`} d={d} stroke="#c8a567" strokeWidth="1.25" opacity="0.62" />
          ))}
          {geometry.passiveLinks.map((lk, idx) => (
            <line
              key={`lk-${idx}`}
              x1={lk.x1}
              y1={lk.y1}
              x2={lk.x2}
              y2={lk.y2}
              stroke="#9c7c49"
              strokeWidth="1.0"
              opacity="0.5"
            />
          ))}

          {/* 패시브 노드 소켓 (Small / Notable / Keystone 각인 형태) */}
          {geometry.passiveNodes.map((nd, idx) => {
            if (nd.kind === "keystone") {
              return (
                <g key={`nd-${idx}`} transform={`translate(${nd.x} ${nd.y})`}>
                  <polygon
                    points="0,-13 9,-9 13,0 9,9 0,13 -9,9 -13,0 -9,-9"
                    fill="#120e09"
                    stroke="#e2bf79"
                    strokeWidth="1.35"
                  />
                  <circle cx="0" cy="0" r="6.5" fill="#21180d" stroke="#a68144" strokeWidth="0.9" />
                  <circle cx="0" cy="0" r="2.2" fill="#f0d599" />
                </g>
              );
            }
            if (nd.kind === "notable") {
              return (
                <g key={`nd-${idx}`} transform={`translate(${nd.x} ${nd.y})`}>
                  <circle cx="0" cy="0" r="9.5" fill="#110e0a" stroke="#cfa863" strokeWidth="1.25" />
                  <circle cx="0" cy="0" r="5" fill="#1e170e" stroke="#856839" strokeWidth="0.85" />
                </g>
              );
            }
            return (
              <circle
                key={`nd-${idx}`}
                cx={nd.x}
                cy={nd.y}
                r="4.2"
                fill="#0d0b09"
                stroke="#9a7d4c"
                strokeWidth="1"
              />
            );
          })}
        </g>

        {/* ============================================================
            LAYER 3: 내부 바알 톱니바퀴 · 성소 원환 · 8방위 나침반 (정회전)
            ============================================================ */}
        <g className="astrolabe-ring astrolabe-inner">
          {/* 바알 브론즈 치형 톱니 */}
          {geometry.gearTeeth.map((d, idx) => (
            <path
              key={`gear-${idx}`}
              d={d}
              fill="#19140d"
              stroke="#9c7c48"
              strokeWidth="0.95"
              opacity="0.72"
            />
          ))}

          <circle cx={CX} cy={CY} r="226" stroke="url(#poeBronzeRim)" strokeWidth="1.5" opacity="0.82" />
          <circle cx={CX} cy={CY} r="212" stroke="url(#poeHairline)" strokeWidth="0.85" strokeDasharray="6 4" />
          <circle cx={CX} cy={CY} r="176" stroke="url(#poeBronzeRim)" strokeWidth="1.0" opacity="0.62" />
          <circle cx={CX} cy={CY} r="118" stroke="url(#poeHairline)" strokeWidth="0.85" opacity="0.55" />

          {/* 내접 12각형 룬 구조 */}
          <polygon
            points={polygonPoints(212, 12, 15)}
            stroke="url(#poeSteel)"
            strokeWidth="0.75"
            opacity="0.45"
          />

          {/* 중앙 8방위 나침반 장미 */}
          {geometry.compassPoints.map((d, idx) => (
            <path
              key={`cp-${idx}`}
              d={d}
              fill={idx % 2 === 0 ? "rgba(180, 140, 74, 0.08)" : "rgba(96, 76, 44, 0.05)"}
              stroke="#b89354"
              strokeWidth={idx % 2 === 0 ? 1.0 : 0.75}
              opacity={idx % 2 === 0 ? 0.65 : 0.42}
            />
          ))}

          {/* 중심 소켓 인장 */}
          <circle cx={CX} cy={CY} r="36" fill="#0b0908" stroke="url(#poeBronzeRim)" strokeWidth="1.4" />
          <circle cx={CX} cy={CY} r="24" stroke="#85683a" strokeWidth="0.85" strokeDasharray="2 4" />
          <polygon
            points={polygonPoints(14, 4, 0)}
            fill="#1e170e"
            stroke="#e2bf79"
            strokeWidth="1.1"
          />
        </g>
      </svg>
    </div>
  );
};
