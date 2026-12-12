// Three.js 기반 PoE2 중앙 시작점(6클래스 V자 쌍분기) 성운 패시브 트리 & 실제 PoE2 키스톤 아트워크 점등 연출
// - 과한 마법진/레이저 플레어를 모두 제거하고 절제된 다크 브론즈 성좌 무드 유지
// - 광맥이 키스톤에 도달하면 실제 PoE2 키스톤 아트워크(고딕 로제트 프레임 포함)가 또렷하게 나타나며,
//   해당 키스톤 고유의 주/보조 색상이 주변 성운·인접 성좌 간선·노드로 은은하게 번져 나간다.

import React, { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import poe2KeystonesUrl from "../assets/sprites/poe2_keystones.webp";
import { computeNebulaSize, computeRenderPixelRatio, createFrameSchedule } from "./astrolabeRendering";

// 성좌 간선·노드 선명도(MSAA)는 유지하되 불필요한 depth/stencil 버퍼와 외장 GPU 강제 부스트("high-performance")는 피한다.
function createResilientWebGLRenderer(): THREE.WebGLRenderer | null {
  const attempts: THREE.WebGLRendererParameters[] = [
    { antialias: true, alpha: false, depth: false, stencil: false, powerPreference: "default" },
    { antialias: false, alpha: false, depth: false, stencil: false, powerPreference: "default" },
    { antialias: false, alpha: false, failIfMajorPerformanceCaveat: false },
  ];
  for (const opts of attempts) {
    try {
      return new THREE.WebGLRenderer(opts);
    } catch {
      // 다음 단계 옵션으로 폴백 재시도
    }
  }
  return null;
}

const TARGET_FPS = 60;
const NEBULA_TARGET_FPS = 15;

export type AstrolabeDetectedKind = "empty" | "url" | "share-url" | "xml" | "code";

export interface PoeAstrolabeCanvasProps {
  detectedKind: AstrolabeDetectedKind;
  isFocused: boolean;
  isDragging: boolean;
  isBusy: boolean;
}

interface RuntimeFlags {
  detectedKind: AstrolabeDetectedKind;
  isFocused: boolean;
  isDragging: boolean;
  isBusy: boolean;
}

// 4x4 아틀라스(poe2_keystones.webp)에 수록된 실제 PoE2 키스톤 16종과 아트워크 고유 주/보조 발광 색상
interface KeystoneVisualSpec {
  name: string;
  atlasIndex: number; // 0..15 (좌상단 0 -> 우하단 15)
  primary: string;
  secondary: string;
}

const KEYSTONE_SPECS: readonly KeystoneVisualSpec[] = [
  // 0: Witch / Sorceress (12시 지능 영역)
  { name: "Chaos Inoculation", atlasIndex: 0, primary: "#d946ef", secondary: "#2ec8f2" },
  { name: "Eldritch Battery", atlasIndex: 3, primary: "#38d2ff", secondary: "#7c4dff" },
  { name: "Blackflame Covenant", atlasIndex: 5, primary: "#9342ff", secondary: "#ef5b25" },
  // 1: Monk / Shadow (2시 지능·민첩 영역)
  { name: "Mind Over Matter", atlasIndex: 4, primary: "#ebd060", secondary: "#3b72f2" },
  { name: "Hollow Palm Technique", atlasIndex: 7, primary: "#dfa35c", secondary: "#fae5b2" },
  { name: "Whispers of Doom", atlasIndex: 13, primary: "#2982f2", secondary: "#f2623c" },
  // 2: Ranger / Huntress (4시 민첩 영역)
  { name: "Conduit", atlasIndex: 10, primary: "#4ee04b", secondary: "#28d6b6" },
  { name: "Oasis", atlasIndex: 9, primary: "#ebb234", secondary: "#ffe570" },
  // 3: Mercenary / Duelist (6시 민첩·힘 영역)
  { name: "Dance with Death", atlasIndex: 8, primary: "#f09235", secondary: "#cf2c1a" },
  { name: "Pain Attunement", atlasIndex: 14, primary: "#e62e3f", secondary: "#f7b245" },
  // 4: Warrior / Marauder (8시 힘 영역)
  { name: "Blood Magic", atlasIndex: 1, primary: "#e5251c", secondary: "#f26b30" },
  { name: "Avatar of Fire", atlasIndex: 2, primary: "#ff9d2e", secondary: "#f03814" },
  { name: "Giant's Blood", atlasIndex: 6, primary: "#ea3b18", secondary: "#f7a828" },
  // 5: Druid / Templar (10시 힘·지능 영역)
  { name: "Lord of the Wilds", atlasIndex: 11, primary: "#2b8aff", secondary: "#6eddff" },
  { name: "Wildsurge Incantation", atlasIndex: 12, primary: "#6c68ff", secondary: "#f0853c" },
  { name: "Zealot's Oath", atlasIndex: 15, primary: "#36d6a8", secondary: "#e63532" },
];

// 섹터별 어울리는 실제 PoE2 키스톤 매핑 테이블
const SECTOR_KEYSTONE_INDICES: readonly (readonly number[])[] = [
  [0, 1, 2],    // 12시 Witch/Sorceress
  [3, 4, 5],    // 2시 Monk/Shadow
  [6, 7, 4],    // 4시 Ranger/Huntress
  [8, 9, 12],   // 6시 Mercenary/Duelist
  [10, 11, 12], // 8시 Warrior/Marauder
  [13, 14, 15], // 10시 Druid/Templar
];

// 0: Small, 1: Notable, 2: Keystone, 3: PoE2 ClassStart
type NodeKind = 0 | 1 | 2 | 3;

interface PassiveNode3D {
  id: number;
  pos: THREE.Vector3;
  kind: NodeKind;
  sector: number;
  keystoneSpecIdx: number; // kind === 2일 때 KEYSTONE_SPECS 인덱스
  adj: Array<{ to: number; edgeIdx: number }>;
}

interface PassiveEdge3D {
  u: number;
  v: number;
  segStart: number;
  segCount: number;
}

interface ConstellationGraph {
  nodes: PassiveNode3D[];
  edges: PassiveEdge3D[];
  totalSegments: number;
  segmentPositions: Float32Array;
  segmentProgressPair: Float32Array;
  startHubs: number[];
  keystones: number[];
}

function createRng(seed = 20261210): () => number {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

const X_ASPECT = 1.16;
const Y_ASPECT = 0.70;

function polarPos(r: number, rad: number, z = 0): THREE.Vector3 {
  return new THREE.Vector3(Math.cos(rad) * r * X_ASPECT, Math.sin(rad) * r * Y_ASPECT, z);
}

function buildPoe2ConstellationGraph(): ConstellationGraph {
  const rand = createRng(772026);
  const nodes: PassiveNode3D[] = [];
  const edges: PassiveEdge3D[] = [];
  const rawSegPos: number[] = [];
  const rawSegProg: number[] = [];
  const startHubs: number[] = [];
  const keystones: number[] = [];
  const sectorKsCursor = [0, 0, 0, 0, 0, 0];

  const addNode = (pos: THREE.Vector3, kind: NodeKind, sector: number): number => {
    const id = nodes.length;
    let keystoneSpecIdx = 0;
    if (kind === 2) {
      const bucket = SECTOR_KEYSTONE_INDICES[sector % 6];
      keystoneSpecIdx = bucket[sectorKsCursor[sector % 6] % bucket.length];
      sectorKsCursor[sector % 6] += 1;
      keystones.push(id);
    }
    if (kind === 3) startHubs.push(id);
    nodes.push({ id, pos: pos.clone(), kind, sector, keystoneSpecIdx, adj: [] });
    return id;
  };

  const addEdge = (u: number, v: number, arcCenter?: THREE.Vector3, subDiv = 7): number => {
    const edgeIdx = edges.length;
    const a = nodes[u].pos;
    const b = nodes[v].pos;
    const segStart = rawSegPos.length / 6;
    let segCount = 1;

    if (arcCenter) {
      segCount = subDiv;
      const va = new THREE.Vector2((a.x - arcCenter.x) / X_ASPECT, (a.y - arcCenter.y) / Y_ASPECT);
      const vb = new THREE.Vector2((b.x - arcCenter.x) / X_ASPECT, (b.y - arcCenter.y) / Y_ASPECT);
      const rA = va.length();
      const rB = vb.length();
      const angA = Math.atan2(va.y, va.x);
      let dAng = Math.atan2(vb.y, vb.x) - angA;
      while (dAng > Math.PI) dAng -= Math.PI * 2;
      while (dAng < -Math.PI) dAng += Math.PI * 2;

      let px = a.x;
      let py = a.y;
      let pz = a.z;
      for (let s = 1; s <= subDiv; s += 1) {
        const t0 = (s - 1) / subDiv;
        const t1 = s / subDiv;
        const r = rA + (rB - rA) * t1;
        const ang = angA + dAng * t1;
        const nx = arcCenter.x + Math.cos(ang) * r * X_ASPECT;
        const ny = arcCenter.y + Math.sin(ang) * r * Y_ASPECT;
        const nz = a.z + (b.z - a.z) * t1;
        rawSegPos.push(px, py, pz, nx, ny, nz);
        rawSegProg.push(t0, t1);
        px = nx;
        py = ny;
        pz = nz;
      }
    } else {
      rawSegPos.push(a.x, a.y, a.z, b.x, b.y, b.z);
      rawSegProg.push(0, 1);
    }

    edges.push({ u, v, segStart, segCount });
    nodes[u].adj.push({ to: v, edgeIdx });
    nodes[v].adj.push({ to: u, edgeIdx });
    return edgeIdx;
  };

  const origin = new THREE.Vector3(0, 0, 0);
  const sectorAttrLeftEnd: number[] = [];
  const sectorAttrRightEnd: number[] = [];
  const sectorMidSpokeLeft: number[] = [];
  const sectorMidSpokeRight: number[] = [];

  for (let s = 0; s < 6; s += 1) {
    const baseDeg = 90 - s * 60;
    const baseRad = (baseDeg * Math.PI) / 180;
    const zBase = Math.sin(s * 1.4 + 0.3) * 0.45;

    // 실제 PoE2 6대 직업 시작점 (열린 중앙 보이드 바깥 r = 2.75)
    const startId = addNode(polarPos(2.75, baseRad, zBase - 0.15), 3, s);

    // V자 쌍분기 (좌/우 ±6.8°, 넓은 간격)
    const degOff1 = (6.8 * Math.PI) / 180;
    const hop1L = addNode(polarPos(3.58, baseRad - degOff1, zBase), 0, s);
    const hop1R = addNode(polarPos(3.58, baseRad + degOff1, zBase), 0, s);
    addEdge(startId, hop1L);
    addEdge(startId, hop1R);

    // 내측 꽃잎 노터블 루프
    const petalMidL = addNode(polarPos(4.45, baseRad - (9.2 * Math.PI) / 180, zBase + 0.16), 0, s);
    const petalMidR = addNode(polarPos(4.45, baseRad + (9.2 * Math.PI) / 180, zBase + 0.16), 0, s);
    const petalCenter = addNode(polarPos(4.6, baseRad, zBase + 0.22), 1, s);
    addEdge(hop1L, petalMidL, origin);
    addEdge(hop1R, petalMidR, origin);
    addEdge(petalMidL, petalCenter, origin);
    addEdge(petalMidR, petalCenter, origin);

    const innerApex = addNode(polarPos(5.72, baseRad, zBase + 0.34), 1, s);
    addEdge(petalCenter, innerApex);

    // 외측 6각 스캘럽 능력치 하이웨이 링
    const attr1L = addNode(polarPos(4.32, baseRad - (15.5 * Math.PI) / 180, zBase - 0.08), 0, s);
    const attr1R = addNode(polarPos(4.32, baseRad + (15.5 * Math.PI) / 180, zBase - 0.08), 0, s);
    addEdge(hop1L, attr1L, origin);
    addEdge(hop1R, attr1R, origin);

    const attr2L = addNode(polarPos(4.88, baseRad - (23.2 * Math.PI) / 180, zBase - 0.16), 0, s);
    const attr2R = addNode(polarPos(4.88, baseRad + (23.2 * Math.PI) / 180, zBase - 0.16), 0, s);
    addEdge(attr1L, attr2L, origin);
    addEdge(attr1R, attr2R, origin);

    sectorAttrLeftEnd.push(attr2L);
    sectorAttrRightEnd.push(attr2R);

    // 중거리 분기 허브
    const spokeAngL = baseRad - (13.5 * Math.PI) / 180;
    const spokeAngR = baseRad + (13.5 * Math.PI) / 180;
    const spokeL = addNode(polarPos(6.0, spokeAngL, zBase + 0.26), 0, s);
    const spokeR = addNode(polarPos(6.0, spokeAngR, zBase - 0.22), 0, s);
    addEdge(petalMidL, spokeL);
    addEdge(petalMidR, spokeR);
    addEdge(attr1L, spokeL);
    addEdge(attr1R, spokeR);
    addEdge(innerApex, spokeL, origin);
    addEdge(innerApex, spokeR, origin);

    sectorMidSpokeLeft.push(spokeL);
    sectorMidSpokeRight.push(spokeR);

    // 좌측 넓은 4노드 클러스터 휠 + 외곽 키스톤
    {
      const cAng = baseRad - (16.8 * Math.PI) / 180;
      const cCenter = polarPos(7.05, cAng, zBase + 0.44);
      const wheelR = 0.90;
      const entryAng = Math.atan2(
        (nodes[spokeL].pos.y - cCenter.y) / Y_ASPECT,
        (nodes[spokeL].pos.x - cCenter.x) / X_ASPECT,
      );
      const wIds: number[] = [];
      for (let w = 0; w < 4; w += 1) {
        const wa = entryAng + (w / 4) * Math.PI * 2;
        const wPos = new THREE.Vector3(
          cCenter.x + Math.cos(wa) * wheelR * X_ASPECT,
          cCenter.y + Math.sin(wa) * wheelR * Y_ASPECT,
          cCenter.z + Math.sin(w * 1.6) * 0.14,
        );
        wIds.push(addNode(wPos, w === 2 ? 1 : 0, s));
      }
      for (let w = 0; w < 4; w += 1) {
        addEdge(wIds[w], wIds[(w + 1) % 4], cCenter, 8);
      }
      addEdge(spokeL, wIds[0]);

      const ksPos = polarPos(7.95, cAng - 0.05, cCenter.z + 0.24);
      const ksId = addNode(ksPos, 2, s);
      addEdge(wIds[2], ksId);
    }

    // 우측 초승달 아크 클러스터 + 외곽 키스톤
    {
      const rAng = baseRad + (15.0 * Math.PI) / 180;
      const forkCenter = polarPos(6.95, rAng, zBase - 0.28);
      const arcA = addNode(polarPos(6.72, rAng - 0.09, zBase - 0.20), 0, s);
      const arcB = addNode(polarPos(7.10, rAng + 0.08, zBase - 0.28), 1, s);
      addEdge(spokeR, arcA);
      addEdge(spokeR, arcB, forkCenter, 6);
      addEdge(arcA, arcB, forkCenter, 6);

      const ksRad = baseRad + (s % 3 === 0 ? 0.16 : 0.06);
      const ksR = s % 3 === 0 ? 7.55 : 7.90;
      const ksId = addNode(polarPos(ksR, ksRad, zBase + 0.30), 2, s);
      addEdge(innerApex, arcA, origin);
      addEdge(arcA, ksId);
    }
  }

  for (let s = 0; s < 6; s += 1) {
    const nextS = (s + 1) % 6;
    const borderDeg = 90 - s * 60 - 30;
    const borderRad = (borderDeg * Math.PI) / 180;
    const zBorder = (s % 2 === 0 ? 1 : -1) * 0.22;

    const borderHub = addNode(polarPos(5.18, borderRad, zBorder), 1, s);
    addEdge(sectorAttrLeftEnd[s], borderHub, origin);
    addEdge(borderHub, sectorAttrRightEnd[nextS], origin);

    const outerBridge = addNode(polarPos(6.58, borderRad, zBorder + 0.16), 0, s);
    addEdge(borderHub, outerBridge);
    addEdge(sectorMidSpokeLeft[s], outerBridge, origin);
    addEdge(outerBridge, sectorMidSpokeRight[nextS], origin);

    if (s % 2 === 1) {
      const borderKs = addNode(polarPos(7.65, borderRad + (rand() - 0.5) * 0.04, zBorder + 0.30), 2, s);
      addEdge(outerBridge, borderKs);
    }
  }

  // 심연 원경 배경 성좌
  for (let c = 0; c < 8; c += 1) {
    const ang = (c / 8) * Math.PI * 2 + 0.28;
    const dist = 4.8 + (c % 2) * 2.8;
    const center = polarPos(dist, ang, -4.5 - (c % 3) * 1.1);
    const ringN = 4;
    const r = 0.9 + (c % 2) * 0.32;
    const ids: number[] = [];
    for (let k = 0; k < ringN; k += 1) {
      const ka = (k / ringN) * Math.PI * 2 + c * 0.7;
      ids.push(
        addNode(
          new THREE.Vector3(
            center.x + Math.cos(ka) * r * X_ASPECT,
            center.y + Math.sin(ka) * r * Y_ASPECT,
            center.z + Math.sin(ka) * 0.2,
          ),
          k === 0 ? 1 : 0,
          c % 6,
        ),
      );
    }
    for (let k = 0; k < ringN; k += 1) {
      addEdge(ids[k], ids[(k + 1) % ringN], center, 6);
    }
  }

  return {
    nodes,
    edges,
    totalSegments: rawSegPos.length / 6,
    segmentPositions: new Float32Array(rawSegPos),
    segmentProgressPair: new Float32Array(rawSegProg),
    startHubs,
    keystones,
  };
}

function findPathWithBranches(
  graph: ConstellationGraph,
  startId: number,
  goalId: number,
): {
  mainEdges: Array<{ edgeIdx: number; forward: boolean }>;
  sideEdges: Array<{ atStep: number; edgeIdx: number; forward: boolean }>;
} {
  const prevNode = new Int32Array(graph.nodes.length).fill(-1);
  const prevEdge = new Int32Array(graph.nodes.length).fill(-1);
  const queue: number[] = [startId];
  prevNode[startId] = startId;

  let head = 0;
  while (head < queue.length) {
    const cur = queue[head++];
    if (cur === goalId) break;
    for (const nb of graph.nodes[cur].adj) {
      if (prevNode[nb.to] === -1) {
        prevNode[nb.to] = cur;
        prevEdge[nb.to] = nb.edgeIdx;
        queue.push(nb.to);
      }
    }
  }

  const mainNodes: number[] = [];
  const mainEdges: Array<{ edgeIdx: number; forward: boolean }> = [];
  if (prevNode[goalId] === -1) return { mainEdges, sideEdges: [] };

  let cur = goalId;
  while (cur !== startId) {
    const p = prevNode[cur];
    const eIdx = prevEdge[cur];
    const e = graph.edges[eIdx];
    mainNodes.push(cur);
    mainEdges.push({ edgeIdx: eIdx, forward: e.u === p });
    cur = p;
  }
  mainNodes.push(startId);
  mainNodes.reverse();
  mainEdges.reverse();

  const mainEdgeSet = new Set(mainEdges.map((m) => m.edgeIdx));
  const sideEdges: Array<{ atStep: number; edgeIdx: number; forward: boolean }> = [];
  for (let step = 1; step < mainNodes.length - 1; step += 1) {
    const nid = mainNodes[step];
    for (const nb of graph.nodes[nid].adj) {
      if (!mainEdgeSet.has(nb.edgeIdx) && sideEdges.length < 6 && step % 2 === 1) {
        const e = graph.edges[nb.edgeIdx];
        sideEdges.push({
          atStep: step,
          edgeIdx: nb.edgeIdx,
          forward: e.u === nid,
        });
        break;
      }
    }
  }

  return { mainEdges, sideEdges };
}

// ============================================================================
// GLSL 셰이더 1A: 오프스크린 저해상도·15fps용 5옥타브 도메인 워핑 성운 노이즈 생성
// ============================================================================
const NEBULA_VERT = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = vec4(position.xy, 0.999, 1.0);
  }
`;

const NEBULA_CLOUD_FRAG = /* glsl */ `
  uniform float uTime;
  uniform vec2 uResolution;
  varying vec2 vUv;

  float hash(vec2 p) {
    return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123);
  }

  float noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(
      mix(hash(i + vec2(0.0, 0.0)), hash(i + vec2(1.0, 0.0)), u.x),
      mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x),
      u.y
    );
  }

  float fbm(vec2 p) {
    float v = 0.0;
    float a = 0.5;
    mat2 rot = mat2(0.8, -0.6, 0.6, 0.8);
    for (int i = 0; i < 5; i++) {
      v += a * noise(p);
      p = rot * p * 2.02 + vec2(1.7, 9.2);
      a *= 0.5;
    }
    return v;
  }

  void main() {
    vec2 aspect = vec2(uResolution.x / max(uResolution.y, 1.0), 1.0);
    vec2 centered = (vUv - 0.5) * aspect;
    float t = uTime * 0.024;

    vec2 q = vec2(fbm(centered * 1.45 + vec2(t, -t * 0.6)), fbm(centered * 1.45 + vec2(-t * 0.7, t * 0.8)));
    float neb = fbm(centered * 1.95 + q * 1.6 - vec2(0.0, t * 0.35));

    gl_FragColor = vec4(neb, 0.0, 0.0, 1.0);
  }
`;

// ============================================================================
// GLSL 셰이더 1B: 풀스크린 합성 (오프스크린 성운 텍스처 샘플 + 키스톤 고유색 광원 확산 + 비네트)
// ============================================================================
const NEBULA_FRAG = /* glsl */ `
  uniform sampler2D uNebulaTex;
  uniform float uTime;
  uniform vec2 uResolution;
  uniform vec2 uPointerUv;
  uniform float uEnergy;
  uniform vec3 uAccent;
  // 최대 4개 활성 키스톤의 화면 UV 좌표(xy)와 발광 강도(z), 고유 색상
  uniform vec3 uKsScreen[4];
  uniform vec3 uKsPrimary[4];
  uniform vec3 uKsSecondary[4];
  varying vec2 vUv;

  void main() {
    vec2 aspect = vec2(uResolution.x / max(uResolution.y, 1.0), 1.0);
    vec2 centered = (vUv - 0.5) * aspect;
    float neb = texture2D(uNebulaTex, vUv).r;

    vec3 abyss = vec3(0.022, 0.020, 0.028);
    vec3 astralSlate = vec3(0.050, 0.064, 0.108);
    vec3 bronzeDust = mix(vec3(0.17, 0.118, 0.058), uAccent * 0.24, 0.22);

    vec3 col = abyss;
    col = mix(col, astralSlate, smoothstep(0.34, 0.8, neb) * 0.5);
    col += bronzeDust * smoothstep(0.45, 0.9, neb) * (0.30 + 0.14 * uEnergy);

    // 활성화된 소형 성운 키스톤의 고유 색상들(주색·보조색)이 성운 구름 결에만 아주 은은하게 스며듦 (네온 스포트라이트 방지)
    for (int i = 0; i < 4; i++) {
      float strength = uKsScreen[i].z;
      if (strength > 0.001) {
        vec2 d = (vUv - uKsScreen[i].xy) * aspect;
        float distSq = dot(d, d);
        if (distSq < 1.2) {
          float ang = atan(d.y, d.x);
          float cloudMod = 0.45 + 0.85 * neb;
          float dualMix = clamp(0.5 + 0.46 * sin(ang - uTime * 0.18 + neb * 2.4), 0.0, 1.0);
          vec3 ksHue = mix(uKsPrimary[i], uKsSecondary[i], dualMix);
          float innerGlow = exp(-distSq * 26.0) * strength;
          float wideWash = exp(-distSq * 5.6) * cloudMod * strength;
          col += uKsPrimary[i] * innerGlow * 0.09 + ksHue * wideWash * 0.075;
        }
      }
    }

    vec2 ptrDelta = (vUv - uPointerUv) * aspect;
    float ptrGlow = exp(-dot(ptrDelta, ptrDelta) * 5.5);
    col += mix(vec3(0.22, 0.16, 0.08), uAccent * 0.26, 0.35) * ptrGlow * 0.11;

    // 중앙 텍스트 영역 보호 비네트
    vec2 sanctuary = vec2(centered.x / 0.52, (centered.y - 0.01) / 0.26);
    float centerMask = smoothstep(0.35, 1.32, length(sanctuary));
    col = mix(abyss * 0.92, col, 0.25 + 0.75 * centerMask);

    float outerVig = 1.0 - smoothstep(0.6, 1.38, length(centered));
    col *= 0.64 + 0.36 * outerVig;

    gl_FragColor = vec4(col, 1.0);
  }
`;

// ============================================================================
// GLSL 셰이더 2: 성좌 간선 (절제된 황금 광맥 + 활성 키스톤 주변 간선에 키스톤 고유 색상 물듦)
// ============================================================================
const EDGE_VERT = /* glsl */ `
  attribute float aSegProgress;
  attribute float aHead;
  attribute float aBranchKind;
  attribute float aAlpha;

  uniform vec2 uPointerWorld;

  varying vec3 vLocalPos;
  varying float vSegProgress;
  varying float vHead;
  varying float vBranchKind;
  varying float vAlpha;
  varying float vDepthFade;
  varying float vCenterCalm;
  varying float vPtrBoost;

  void main() {
    vLocalPos = position;
    vSegProgress = aSegProgress;
    vHead = aHead;
    vBranchKind = aBranchKind;
    vAlpha = aAlpha;

    vDepthFade = smoothstep(-8.0, 0.8, position.z) * 0.76 + 0.24;

    vec2 cNorm = vec2(position.x / 4.1, (position.y + 0.08) / 1.9);
    vCenterCalm = mix(0.24, 1.0, smoothstep(0.45, 1.2, length(cNorm)));

    float pDist = length(position.xy - uPointerWorld);
    vPtrBoost = exp(-pDist * pDist * 0.24);

    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const EDGE_FRAG = /* glsl */ `
  uniform vec3 uGold;
  uniform vec3 uAccent;
  uniform float uEnergy;
  uniform vec4 uKsLocal[4];   // xyz = 키스톤 로컬 좌표, w = 발광 강도
  uniform vec3 uKsPrimary[4];
  uniform vec3 uKsSecondary[4];

  varying vec3 vLocalPos;
  varying float vSegProgress;
  varying float vHead;
  varying float vBranchKind;
  varying float vAlpha;
  varying float vDepthFade;
  varying float vCenterCalm;
  varying float vPtrBoost;

  void main() {
    // 키스톤 주변 성좌 간선이 해당 키스톤의 고유 색상들(주색·보조색) 빛을 반사
    vec3 ksTint = vec3(0.0);
    float ksWeight = 0.0;
    for (int i = 0; i < 4; i++) {
      float s = uKsLocal[i].w;
      if (s > 0.001) {
        vec3 delta = vLocalPos - uKsLocal[i].xyz;
        float d = length(delta);
        float w = exp(-d * d * 0.12) * s;
        float side = 0.5 + 0.5 * sin(atan(delta.y, delta.x) + d * 0.55);
        vec3 c = mix(uKsPrimary[i], uKsSecondary[i], clamp(side * 0.75 + (1.0 - exp(-d * 0.35)) * 0.25, 0.0, 1.0));
        ksTint += c * w;
        ksWeight += w;
      }
    }
    vec3 localTint = ksWeight > 0.001 ? ksTint / max(ksWeight, 0.001) : uGold;
    float tintMix = clamp(ksWeight * 1.1, 0.0, 0.90);

    vec3 dormantCol = mix(vec3(0.42, 0.33, 0.20), localTint, tintMix * 0.72);
    float dormantAlpha = (0.13 + vPtrBoost * 0.20 + clamp(ksWeight, 0.0, 0.55) * 0.16) * vDepthFade * vCenterCalm;

    vec3 baseActive = vBranchKind > 0.5
      ? mix(vec3(0.56, 0.72, 0.94), uAccent, 0.4)
      : mix(uGold, uAccent, 0.18);
    vec3 activeCol = mix(baseActive, localTint, vBranchKind > 0.5 ? 0.25 : tintMix);

    float litAlpha = 0.0;
    float headFlare = 0.0;

    if (vHead >= 0.0) {
      if (vHead >= 1.9) {
        float surge = clamp(vHead - 2.0, 0.0, 1.0);
        litAlpha = (0.56 + surge * 0.22) * vAlpha;
      } else {
        float behind = smoothstep(vHead + 0.03, vHead - 0.08, vSegProgress);
        float dHead = abs(vSegProgress - vHead);
        headFlare = exp(-dHead * dHead * 115.0);
        litAlpha = (behind * (vBranchKind > 0.5 ? 0.34 : 0.58) + headFlare * 0.82) * vAlpha;
      }
    }

    vec3 finalCol = mix(dormantCol, activeCol, clamp(litAlpha * 1.45, 0.0, 1.0));
    finalCol += mix(vec3(1.0, 0.96, 0.86), localTint, tintMix * 0.45) * headFlare * 0.65 * vAlpha;

    float finalAlpha = max(dormantAlpha, litAlpha * vDepthFade * mix(0.48, 1.0, vCenterCalm) * (0.9 + 0.12 * uEnergy));
    gl_FragColor = vec4(finalCol, clamp(finalAlpha, 0.0, 1.0));
  }
`;

// ============================================================================
// GLSL 셰이더 3: 절제된 SDF 패시브 노드 (키스톤은 활성화 시 실제 이미지 메쉬에 자리를 양보)
// ============================================================================
const NODE_VERT = /* glsl */ `
  attribute float aKind;       // 0: Small, 1: Notable, 2: Keystone, 3: ClassStart
  attribute float aActivation; // 0..1.2
  attribute float aReveal;     // 0..1 키스톤 성운 이미지 전환 비율
  attribute float aPhase;

  uniform float uTime;
  uniform float uPixelRatio;
  uniform vec2 uPointerWorld;

  varying vec3 vLocalPos;
  varying float vKind;
  varying float vActivation;
  varying float vReveal;
  varying float vDepthBlur;
  varying float vDepthFade;
  varying float vCenterCalm;
  varying float vPtrBoost;

  void main() {
    vLocalPos = position;
    vKind = aKind;
    vReveal = aReveal;

    float pDist = length(position.xy - uPointerWorld);
    vPtrBoost = exp(-pDist * pDist * 0.26);
    vActivation = max(aActivation, vPtrBoost * 0.45);

    vDepthFade = smoothstep(-8.2, 0.6, position.z) * 0.78 + 0.22;
    vDepthBlur = clamp(abs(position.z) * 0.14, 0.035, 0.4);

    vec2 cNorm = vec2(position.x / 4.1, (position.y + 0.08) / 1.9);
    vCenterCalm = mix(0.28, 1.0, smoothstep(0.42, 1.2, length(cNorm)));

    float baseSize = aKind > 2.5
      ? 20.0
      : (aKind > 1.5 ? 28.0 : (aKind > 0.5 ? 20.0 : 12.5));
    float flareScale = 1.0 + clamp(vActivation, 0.0, 1.1) * 0.18;

    vec4 mvPos = modelViewMatrix * vec4(position, 1.0);
    float persp = 17.5 / max(-mvPos.z, 1.0);
    gl_PointSize = clamp(baseSize * flareScale * uPixelRatio * persp, 3.5, 64.0);
    gl_Position = projectionMatrix * mvPos;
  }
`;

const NODE_FRAG = /* glsl */ `
  uniform vec3 uGold;
  uniform vec3 uAccent;
  uniform vec4 uKsLocal[4];
  uniform vec3 uKsPrimary[4];

  varying vec3 vLocalPos;
  varying float vKind;
  varying float vActivation;
  varying float vReveal;
  varying float vDepthBlur;
  varying float vDepthFade;
  varying float vCenterCalm;
  varying float vPtrBoost;

  float sdBox(vec2 p, vec2 b) {
    vec2 d = abs(p) - b;
    return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0);
  }

  void main() {
    vec2 p = (gl_PointCoord - 0.5) * 2.0;
    float r = length(p);
    if (r > 1.0) discard;

    // 키스톤(vKind == 2)이 활성화되면 같은 성운 노드 형태의 키스톤 렌즈와 끊김 없이 교차 페이드
    float revealFade = (vKind > 1.5 && vKind < 2.5) ? (1.0 - smoothstep(0.0, 0.75, vReveal)) : 1.0;
    if (revealFade <= 0.005) discard;

    float act = clamp(vActivation, 0.0, 1.1);
    float blur = vDepthBlur;

    // 인접한 활성 키스톤의 고유 색상 반사광 계산
    vec3 ksTint = vec3(0.0);
    float ksWeight = 0.0;
    for (int i = 0; i < 4; i++) {
      float s = uKsLocal[i].w;
      if (s > 0.001) {
        float d = length(vLocalPos - uKsLocal[i].xyz);
        float w = exp(-d * d * 0.14) * s;
        ksTint += uKsPrimary[i] * w;
        ksWeight += w;
      }
    }
    vec3 nearTint = ksWeight > 0.001 ? ksTint / max(ksWeight, 0.001) : uGold;
    float tintMix = clamp(ksWeight * 1.05, 0.0, 0.88);

    vec3 dormantMetal = mix(vec3(0.44, 0.34, 0.21), nearTint, tintMix * 0.5);
    vec3 litCol = mix(mix(uGold, uAccent, 0.18), nearTint, tintMix);
    vec3 hotCore = mix(vec3(1.0, 0.96, 0.86), nearTint, tintMix * 0.35);

    float shape = 0.0;
    float core = 0.0;
    float halo = exp(-r * r * (5.8 - blur * 3.5));

    if (vKind < 0.5) {
      float ring = 1.0 - smoothstep(0.02, 0.075 + blur * 0.24, abs(r - 0.35));
      core = exp(-r * r * (36.0 - blur * 20.0));
      shape = ring * 0.68 + core * (0.34 + act * 0.78);
    } else if (vKind < 1.5) {
      float outerRing = 1.0 - smoothstep(0.018, 0.06 + blur * 0.2, abs(r - 0.44));
      float innerRing = 1.0 - smoothstep(0.015, 0.055 + blur * 0.18, abs(r - 0.25));
      core = exp(-r * r * (30.0 - blur * 16.0));
      shape = outerRing * 0.8 + innerRing * 0.5 + core * (0.4 + act * 0.85);
    } else if (vKind < 2.5) {
      // 비활성 상태의 잠든 키스톤 소켓
      vec2 p45 = mat2(0.7071, -0.7071, 0.7071, 0.7071) * p;
      float oct = (1.0 - smoothstep(0.016, 0.06 + blur * 0.18, abs(sdBox(p, vec2(0.35))))) * 0.7
                + (1.0 - smoothstep(0.016, 0.06 + blur * 0.18, abs(sdBox(p45, vec2(0.35))))) * 0.75;
      core = exp(-r * r * 28.0);
      shape = oct + core * 0.32;
    } else {
      // PoE2 6대 직업 시작 소켓 (절제된 브론즈 이중 링)
      float rimOuter = 1.0 - smoothstep(0.018, 0.065, abs(r - 0.45));
      float rimInner = 1.0 - smoothstep(0.016, 0.055, abs(r - 0.26));
      core = exp(-r * r * 30.0);
      shape = rimOuter * 0.78 + rimInner * 0.55 + core * (0.35 + act * 0.65);
    }

    vec3 baseCol = mix(dormantMetal, litCol, clamp(act * 1.1, 0.0, 1.0));
    vec3 col = mix(baseCol, hotCore, clamp(core * act * 0.78, 0.0, 1.0));
    col += litCol * halo * act * 0.32;

    float dormantVis = (vKind > 2.5 ? 0.38 : 0.26 + vPtrBoost * 0.30) * vCenterCalm;
    float activeVis = (0.52 + 0.36 * clamp(act, 0.0, 1.0)) * mix(0.48, 1.0, vCenterCalm);
    float vis = mix(dormantVis, activeVis, clamp(act, 0.0, 1.0));

    float alpha = (shape + halo * act * 0.34) * vis * vDepthFade * revealFade;
    gl_FragColor = vec4(col, clamp(alpha, 0.0, 1.0));
  }
`;

// ============================================================================
// GLSL 셰이더 4A: 소형 성운 노드형 키스톤 (1px 세선 SDF 성좌 링·팔각 소켓 + 내부 반투명 성운화된 실제 키스톤 원화)
// ============================================================================
const MEDALLION_VERT = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const MEDALLION_FRAG = /* glsl */ `
  uniform sampler2D uAtlas;
  uniform vec2 uTileOffset; // 0..3 col, 0..3 row -> UV offset
  uniform float uOpacity;
  uniform float uSheen;     // 활성화 직후 세선 링을 스치는 미세 별빛 (0..1)
  uniform vec3 uGold;
  uniform vec3 uPrimary;
  uniform vec3 uSecondary;

  varying vec2 vUv;

  float sdBox(vec2 p, vec2 b) {
    vec2 d = abs(p) - b;
    return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0);
  }

  void main() {
    if (uOpacity <= 0.003) discard;

    vec2 p = vUv * 2.0 - 1.0;
    float r = length(p);
    if (r > 0.98) discard;

    float px = max(fwidth(r), 0.018);
    float ang = atan(p.y, p.x);
    vec3 ringHue = mix(uPrimary, uSecondary, 0.5 + 0.5 * sin(ang - 0.6));
    vec3 astralRimCol = mix(uGold, ringHue, 0.58);

    // 1) 기존 성운 노드(NODE_FRAG)와 동일한 1px 세선 팔각 소켓 + 이중 원형 아스트랄 링
    vec2 p45 = mat2(0.7071, -0.7071, 0.7071, 0.7071) * p;
    float octA = 1.0 - smoothstep(px * 0.35, px * 1.55, abs(sdBox(p, vec2(0.55))));
    float octB = 1.0 - smoothstep(px * 0.35, px * 1.55, abs(sdBox(p45, vec2(0.55))));
    float octFrame = (octA * 0.30 + octB * 0.36);

    float outerRing = 1.0 - smoothstep(px * 0.4, px * 1.55, abs(r - 0.60));
    float innerRing = (1.0 - smoothstep(px * 0.35, px * 1.45, abs(r - 0.50))) * 0.62;
    float wireShape = clamp(outerRing * 0.92 + innerRing + octFrame, 0.0, 1.0);

    // 2) 세선 성운 링 내부(r < 0.56)에 프레임 없는 실제 키스톤 원화를 반투명 성운광처럼 투영
    vec2 iconLocal = p / (2.0 * 0.56) + 0.5;
    float inLens = 1.0 - smoothstep(0.41, 0.57, r);
    vec3 abyss = vec3(0.022, 0.020, 0.028);

    vec3 artCol = abyss;
    float artAlpha = 0.0;
    if (r < 0.58) {
      vec2 safeUv = clamp(iconLocal, 0.02, 0.98);
      vec2 atlasUv = vec2(
        (uTileOffset.x + safeUv.x) * 0.25,
        1.0 - (uTileOffset.y + (1.0 - safeUv.y)) * 0.25
      );
      vec4 tex = texture2D(uAtlas, atlasUv);
      float luma = dot(tex.rgb, vec3(0.299, 0.587, 0.114));

      // 어두운 배경부는 심연 우주색으로 자연스럽게 녹이고, 밝은 실루엣·문양은 성운 별빛처럼 은은하게 발광
      float motifLift = smoothstep(0.03, 0.38, luma) * 0.80 + 0.20;
      vec3 graded = pow(max(tex.rgb, vec3(0.0)), vec3(1.06)) * 1.08;
      graded = mix(graded, mix(graded, ringHue * (0.35 + luma * 0.95), 0.18), 1.0);

      artCol = mix(abyss, graded, motifLift * tex.a);
      // 뒤쪽 간선 끝점이 어두운 실루엣을 뚫지 않도록 심연 렌즈가 부드럽게 받쳐주되 가장자리는 완전히 페더링
      artAlpha = inLens * clamp(0.68 + motifLift * 0.28, 0.0, 0.94) * tex.a;
    }

    // 점등 순간 세선 링만을 따라 한 번 스치는 미세 별빛
    float sweep = exp(-pow(((p.x + p.y) - (uSheen * 2.2 - 1.1)) * 5.2, 2.0)) * (1.0 - uSheen);
    vec3 rimLit = mix(astralRimCol, vec3(1.0, 0.97, 0.90), 0.28 + sweep * 0.45);
    float softEdgeHalo = exp(-pow(max(r - 0.56, 0.0) * 6.5, 2.0)) * 0.22;

    float totalAlpha = clamp(max(artAlpha, wireShape * 0.88) + softEdgeHalo, 0.0, 1.0) * uOpacity;
    vec3 finalCol = mix(artCol, rimLit, clamp(wireShape * 0.92, 0.0, 1.0));
    finalCol += ringHue * softEdgeHalo * 0.55;

    gl_FragColor = vec4(finalCol, totalAlpha);
  }
`;

// ============================================================================
// GLSL 셰이더 4B: 소형 성운 노드 주변의 절제된 별빛 후광 (거대 네온 원·충격파 링 없이 노드 결만 유지)
// ============================================================================
const GLOW_FRAG = /* glsl */ `
  uniform float uAge;
  uniform float uIntensity;
  uniform float uTime;
  uniform vec3 uPrimary;
  uniform vec3 uSecondary;

  varying vec2 vUv;

  void main() {
    if (uIntensity <= 0.003) discard;
    vec2 p = (vUv - 0.5) * 2.0;
    float r = length(p);
    if (r > 1.0) discard;

    float ang = atan(p.y, p.x);
    float organic = 0.88 + 0.12 * sin(ang * 3.0 + uTime * 0.7) * cos(ang * 2.0 - uTime * 0.5);
    float outR = max(r - 0.14, 0.0);
    float starHalo = exp(-outR * outR * 15.0);
    float subtleMist = exp(-outR * outR * 4.8) * organic;

    float dualLobe = clamp(0.5 + 0.48 * sin(ang - uTime * 0.35 + r * 1.2), 0.0, 1.0);
    vec3 col = mix(uPrimary, uSecondary, dualLobe);

    float edgeFade = 1.0 - smoothstep(0.65, 1.0, r);
    float alpha = (starHalo * 0.26 + subtleMist * 0.13) * uIntensity * edgeFade;

    gl_FragColor = vec4(col, clamp(alpha, 0.0, 0.36));
  }
`;

// ============================================================================
// GLSL 셰이더 5: 키스톤 고유 색상으로 천천히 피어오르는 미세 색먼지(10개/슬롯) + 성간 먼지
// ============================================================================
const MOTE_VERT = /* glsl */ `
  attribute vec3 aOrigin;
  attribute vec3 aVelocity;
  attribute vec3 aColor;
  attribute float aBirth;
  attribute float aLife;
  attribute float aSize;

  uniform float uSimTime;
  uniform float uPixelRatio;

  varying vec3 vColor;
  varying float vAlpha;

  void main() {
    float age = uSimTime - aBirth;
    if (age < 0.0 || age > aLife) {
      vAlpha = 0.0;
      gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
      gl_PointSize = 0.0;
      return;
    }

    float norm = age / aLife;
    float drift = (1.0 - exp(-age * 1.4)) / 1.4;
    vec3 pos = aOrigin + aVelocity * drift;
    pos.y += age * 0.18;

    vColor = aColor;
    vAlpha = sin(norm * 3.14159265) * (1.0 - norm * 0.35);

    vec4 mvPos = modelViewMatrix * vec4(pos, 1.0);
    gl_PointSize = clamp(aSize * uPixelRatio * (17.5 / max(-mvPos.z, 1.0)), 2.0, 18.0);
    gl_Position = projectionMatrix * mvPos;
  }
`;

const MOTE_FRAG = /* glsl */ `
  varying vec3 vColor;
  varying float vAlpha;

  void main() {
    if (vAlpha <= 0.002) discard;
    vec2 p = gl_PointCoord - vec2(0.5);
    float r = length(p);
    if (r > 0.5) discard;

    float g = exp(-r * r * 18.0);
    gl_FragColor = vec4(mix(vColor, vec3(1.0, 0.97, 0.92), exp(-r * r * 48.0) * 0.45), g * vAlpha * 0.62);
  }
`;

const DUST_VERT = /* glsl */ `
  attribute float aSize;
  attribute float aSeed;

  uniform float uTime;
  uniform float uPixelRatio;

  varying float vAlpha;

  void main() {
    vec3 pos = position;
    pos.y += sin(uTime * 0.2 + aSeed * 18.0) * 0.28;
    pos.x += cos(uTime * 0.16 + aSeed * 14.0) * 0.28;
    vAlpha = 0.2 + 0.5 * (0.5 + 0.5 * sin(uTime * (0.85 + aSeed * 1.4) + aSeed * 29.0));

    vec4 mvPos = modelViewMatrix * vec4(pos, 1.0);
    gl_PointSize = clamp(aSize * uPixelRatio * (17.5 / max(-mvPos.z, 1.0)), 1.5, 16.0);
    gl_Position = projectionMatrix * mvPos;
  }
`;

const DUST_FRAG = /* glsl */ `
  uniform vec3 uGold;
  varying float vAlpha;

  void main() {
    vec2 p = gl_PointCoord - vec2(0.5);
    float r = length(p);
    if (r > 0.5) discard;
    float g = exp(-r * r * 22.0);
    gl_FragColor = vec4(mix(uGold, vec3(0.84, 0.89, 1.0), 0.25), g * vAlpha * 0.4);
  }
`;

interface PathScout {
  mainEdges: Array<{ edgeIdx: number; forward: boolean }>;
  sideEdges: Array<{ atStep: number; edgeIdx: number; forward: boolean }>;
  goalNodeId: number;
  awakenedTriggered: boolean;
  surgeTimer: number;
  delay: number;
  cursor: number;
  speed: number;
  holdTimer: number;
  fadeOut: number;
  phase: "walking" | "holding" | "fading";
}

interface KeystoneRevealSlot {
  group: THREE.Group;
  medallionUniforms: {
    uAtlas: { value: THREE.Texture };
    uTileOffset: { value: THREE.Vector2 };
    uOpacity: { value: number };
    uSheen: { value: number };
    uGold: { value: THREE.Color };
    uPrimary: { value: THREE.Color };
    uSecondary: { value: THREE.Color };
  };
  glowUniforms: {
    uAge: { value: number };
    uIntensity: { value: number };
    uTime: { value: number };
    uPrimary: { value: THREE.Color };
    uSecondary: { value: THREE.Color };
  };
  localPos: THREE.Vector3;
  primaryColor: THREE.Color;
  secondaryColor: THREE.Color;
  birthTime: number;
  duration: number;
  currentIntensity: number;
  nodeId: number;
  active: boolean;
}

// 커스텀 ShaderMaterial(비-톤매핑 sRGB 출력)에서 아트워크 본연의 색조가 암부 감마로 뭉개지지 않도록 보정
function artworkGlowColor(hex: string, target = new THREE.Color()): THREE.Color {
  const clean = hex.startsWith("#") ? hex.slice(1) : hex;
  const num = parseInt(clean, 16);
  const r = Math.pow(((num >> 16) & 255) / 255, 1.22);
  const g = Math.pow(((num >> 8) & 255) / 255, 1.22);
  const b = Math.pow((num & 255) / 255, 1.22);
  return target.setRGB(r, g, b, THREE.LinearSRGBColorSpace);
}

function accentColorForKind(kind: AstrolabeDetectedKind, isDragging: boolean): THREE.Color {
  if (isDragging) return new THREE.Color("#f0c978");
  switch (kind) {
    case "url":
    case "share-url":
      return new THREE.Color("#8ea8ff");
    case "xml":
      return new THREE.Color("#8ed6a6");
    case "code":
      return new THREE.Color("#f0c978");
    default:
      return new THREE.Color("#d8b268");
  }
}

export const PoeAstrolabeCanvas: React.FC<PoeAstrolabeCanvasProps> = ({
  detectedKind,
  isFocused,
  isDragging,
  isBusy,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [webglFailed, setWebglFailed] = useState(false);
  const [recoveryAttempt, setRecoveryAttempt] = useState(0);

  const flagsRef = useRef<RuntimeFlags>({
    detectedKind,
    isFocused,
    isDragging,
    isBusy,
  });
  flagsRef.current = { detectedKind, isFocused, isDragging, isBusy };

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const createdRenderer = createResilientWebGLRenderer();
    if (!createdRenderer) {
      setWebglFailed(true);
      return;
    }
    const renderer = createdRenderer;
    setWebglFailed(false);

    const geometries: THREE.BufferGeometry[] = [];
    const materials: THREE.Material[] = [];

    const initialW = container.clientWidth || window.innerWidth;
    const initialH = Math.max(container.clientHeight || window.innerHeight, 1);
    const pixelRatio = computeRenderPixelRatio(initialW, initialH, window.devicePixelRatio);
    renderer.setPixelRatio(pixelRatio);
    renderer.setSize(initialW, initialH);
    renderer.setClearColor(0x060609, 1);
    renderer.domElement.className = "poe-astrolabe-canvas";
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(
      42,
      (container.clientWidth || window.innerWidth) /
        Math.max(container.clientHeight || window.innerHeight, 1),
      0.1,
      70,
    );
    camera.position.set(0, -0.18, 20.4);

    // 실제 PoE2 키스톤 4x4 WebP 아틀라스 텍스처 로드
    // (커스텀 ShaderMaterial이 sRGB 프레임버퍼로 직접 출력하므로 NoColorSpace + LinearFilter로 원본 색감·선명도 유지)
    const textureLoader = new THREE.TextureLoader();
    const keystoneAtlasTex = textureLoader.load(poe2KeystonesUrl);
    keystoneAtlasTex.colorSpace = THREE.NoColorSpace;
    keystoneAtlasTex.generateMipmaps = false;
    keystoneAtlasTex.minFilter = THREE.LinearFilter;
    keystoneAtlasTex.magFilter = THREE.LinearFilter;

    // 최대 4개 활성 키스톤 광원 공유 유니폼 배열
    const ksScreenArr = [
      new THREE.Vector3(0, 0, 0),
      new THREE.Vector3(0, 0, 0),
      new THREE.Vector3(0, 0, 0),
      new THREE.Vector3(0, 0, 0),
    ];
    const ksLocalArr = [
      new THREE.Vector4(0, 0, 0, 0),
      new THREE.Vector4(0, 0, 0, 0),
      new THREE.Vector4(0, 0, 0, 0),
      new THREE.Vector4(0, 0, 0, 0),
    ];
    const ksPrimaryArr = [
      new THREE.Color("#000000"),
      new THREE.Color("#000000"),
      new THREE.Color("#000000"),
      new THREE.Color("#000000"),
    ];
    const ksSecondaryArr = [
      new THREE.Color("#000000"),
      new THREE.Color("#000000"),
      new THREE.Color("#000000"),
      new THREE.Color("#000000"),
    ];

    // 1A) 오프스크린 5옥타브 성운 노이즈 렌더 타깃 (최대 960px 폭, 15fps 갱신)
    const { nebW: initNebW, nebH: initNebH } = computeNebulaSize(initialW, initialH);
    const nebulaTarget = new THREE.WebGLRenderTarget(initNebW, initNebH, {
      minFilter: THREE.LinearFilter,
      magFilter: THREE.LinearFilter,
      depthBuffer: false,
      stencilBuffer: false,
    });
    const nebulaCloudScene = new THREE.Scene();
    const nebulaCloudCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    const nebulaCloudUniforms = {
      uTime: { value: 0 },
      uResolution: { value: new THREE.Vector2(initialW, initialH) },
    };
    const nebulaCloudGeo = new THREE.PlaneGeometry(2, 2);
    const nebulaCloudMat = new THREE.ShaderMaterial({
      uniforms: nebulaCloudUniforms,
      vertexShader: NEBULA_VERT,
      fragmentShader: NEBULA_CLOUD_FRAG,
      depthTest: false,
      depthWrite: false,
    });
    geometries.push(nebulaCloudGeo);
    materials.push(nebulaCloudMat);
    const nebulaCloudQuad = new THREE.Mesh(nebulaCloudGeo, nebulaCloudMat);
    nebulaCloudQuad.frustumCulled = false;
    nebulaCloudScene.add(nebulaCloudQuad);

    // 1B) 풀스크린 다크 성운 합성 배경 (오프스크린 텍스처 샘플링 + 키스톤 광원)
    const nebulaUniforms = {
      uNebulaTex: { value: nebulaTarget.texture },
      uTime: { value: 0 },
      uResolution: {
        value: new THREE.Vector2(initialW, initialH),
      },
      uPointerUv: { value: new THREE.Vector2(0.5, 0.5) },
      uEnergy: { value: 1.0 },
      uAccent: { value: new THREE.Color("#d8b268") },
      uKsScreen: { value: ksScreenArr },
      uKsPrimary: { value: ksPrimaryArr },
      uKsSecondary: { value: ksSecondaryArr },
    };
    const nebulaGeo = new THREE.PlaneGeometry(2, 2);
    const nebulaMat = new THREE.ShaderMaterial({
      uniforms: nebulaUniforms,
      vertexShader: NEBULA_VERT,
      fragmentShader: NEBULA_FRAG,
      depthTest: false,
      depthWrite: false,
    });
    geometries.push(nebulaGeo);
    materials.push(nebulaMat);
    const nebulaQuad = new THREE.Mesh(nebulaGeo, nebulaMat);
    nebulaQuad.frustumCulled = false;
    nebulaQuad.renderOrder = -10;
    scene.add(nebulaQuad);

    // 2) PoE2 패시브 트리 성좌 루트
    const constellationRoot = new THREE.Group();
    const baseRotX = -0.17;
    const baseRotY = 0.05;
    constellationRoot.rotation.set(baseRotX, baseRotY, 0);
    scene.add(constellationRoot);

    const graph = buildPoe2ConstellationGraph();
    const sharedGold = new THREE.Color("#dbb468");

    // PoE2 중앙 보이드 초미세 가이드 링
    const voidPts: THREE.Vector3[] = [];
    for (let i = 0; i < 72; i += 1) {
      const a = (i / 72) * Math.PI * 2;
      voidPts.push(polarPos(2.38, a, -0.25));
    }
    const voidRingGeo = new THREE.BufferGeometry().setFromPoints(voidPts);
    const voidRingMat = new THREE.LineBasicMaterial({
      color: "#614c30",
      transparent: true,
      opacity: 0.14,
      depthWrite: false,
    });
    geometries.push(voidRingGeo);
    materials.push(voidRingMat);
    constellationRoot.add(new THREE.LineLoop(voidRingGeo, voidRingMat));

    // 성좌 간선 버퍼
    const vertCount = graph.totalSegments * 2;
    const edgeSegProgress = new Float32Array(vertCount);
    const edgeHead = new Float32Array(vertCount).fill(-1);
    const edgeBranchKind = new Float32Array(vertCount);
    const edgeAlpha = new Float32Array(vertCount);
    edgeSegProgress.set(graph.segmentProgressPair);

    const edgeGeo = new THREE.BufferGeometry();
    edgeGeo.setAttribute("position", new THREE.BufferAttribute(graph.segmentPositions, 3));
    const attrSegProg = new THREE.BufferAttribute(edgeSegProgress, 1);
    const attrHead = new THREE.BufferAttribute(edgeHead, 1);
    const attrBranch = new THREE.BufferAttribute(edgeBranchKind, 1);
    const attrAlpha = new THREE.BufferAttribute(edgeAlpha, 1);
    attrSegProg.setUsage(THREE.DynamicDrawUsage);
    attrHead.setUsage(THREE.DynamicDrawUsage);
    attrBranch.setUsage(THREE.DynamicDrawUsage);
    attrAlpha.setUsage(THREE.DynamicDrawUsage);
    edgeGeo.setAttribute("aSegProgress", attrSegProg);
    edgeGeo.setAttribute("aHead", attrHead);
    edgeGeo.setAttribute("aBranchKind", attrBranch);
    edgeGeo.setAttribute("aAlpha", attrAlpha);
    geometries.push(edgeGeo);

    const edgeUniforms = {
      uGold: { value: sharedGold },
      uAccent: { value: new THREE.Color("#d8b268") },
      uEnergy: { value: 1.0 },
      uPointerWorld: { value: new THREE.Vector2(99, 99) },
      uKsLocal: { value: ksLocalArr },
      uKsPrimary: { value: ksPrimaryArr },
      uKsSecondary: { value: ksSecondaryArr },
    };
    const edgeMat = new THREE.ShaderMaterial({
      uniforms: edgeUniforms,
      vertexShader: EDGE_VERT,
      fragmentShader: EDGE_FRAG,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    materials.push(edgeMat);
    constellationRoot.add(new THREE.LineSegments(edgeGeo, edgeMat));

    // 3) SDF 패시브 노드 Points
    const nodeCount = graph.nodes.length;
    const nodePos = new Float32Array(nodeCount * 3);
    const nodeKind = new Float32Array(nodeCount);
    const nodeActivation = new Float32Array(nodeCount);
    const nodeReveal = new Float32Array(nodeCount);
    const nodePhase = new Float32Array(nodeCount);

    for (let i = 0; i < nodeCount; i += 1) {
      const nd = graph.nodes[i];
      nodePos[i * 3] = nd.pos.x;
      nodePos[i * 3 + 1] = nd.pos.y;
      nodePos[i * 3 + 2] = nd.pos.z;
      nodeKind[i] = nd.kind;
      nodePhase[i] = (i * 0.37) % 1;
    }

    const nodeGeo = new THREE.BufferGeometry();
    nodeGeo.setAttribute("position", new THREE.BufferAttribute(nodePos, 3));
    nodeGeo.setAttribute("aKind", new THREE.BufferAttribute(nodeKind, 1));
    const attrNodeAct = new THREE.BufferAttribute(nodeActivation, 1);
    attrNodeAct.setUsage(THREE.DynamicDrawUsage);
    nodeGeo.setAttribute("aActivation", attrNodeAct);
    const attrNodeReveal = new THREE.BufferAttribute(nodeReveal, 1);
    attrNodeReveal.setUsage(THREE.DynamicDrawUsage);
    nodeGeo.setAttribute("aReveal", attrNodeReveal);
    nodeGeo.setAttribute("aPhase", new THREE.BufferAttribute(nodePhase, 1));
    geometries.push(nodeGeo);

    const nodeUniforms = {
      uTime: { value: 0 },
      uPixelRatio: { value: pixelRatio },
      uGold: { value: sharedGold },
      uAccent: { value: new THREE.Color("#d8b268") },
      uPointerWorld: { value: new THREE.Vector2(99, 99) },
      uKsLocal: { value: ksLocalArr },
      uKsPrimary: { value: ksPrimaryArr },
    };
    const nodeMat = new THREE.ShaderMaterial({
      uniforms: nodeUniforms,
      vertexShader: NODE_VERT,
      fragmentShader: NODE_FRAG,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    materials.push(nodeMat);
    constellationRoot.add(new THREE.Points(nodeGeo, nodeMat));

    // 4) 소형 성운 노드형 키스톤 렌즈(0.62) + 절제된 별빛 후광(1.75) 슬롯 풀 (최대 4개)
    const medallionGeo = new THREE.PlaneGeometry(0.62, 0.62);
    const glowGeo = new THREE.PlaneGeometry(1.75, 1.75);
    geometries.push(medallionGeo, glowGeo);

    const revealPool: KeystoneRevealSlot[] = [];
    for (let i = 0; i < 4; i += 1) {
      const group = new THREE.Group();
      group.visible = false;

      const glowUniforms = {
        uAge: { value: 0 },
        uIntensity: { value: 0 },
        uTime: { value: 0 },
        uPrimary: { value: new THREE.Color("#d946ef") },
        uSecondary: { value: new THREE.Color("#2ec8f2") },
      };
      const glowMat = new THREE.ShaderMaterial({
        uniforms: glowUniforms,
        vertexShader: MEDALLION_VERT,
        fragmentShader: GLOW_FRAG,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        side: THREE.DoubleSide,
      });
      materials.push(glowMat);
      const glowMesh = new THREE.Mesh(glowGeo, glowMat);
      glowMesh.position.z = -0.02;
      glowMesh.renderOrder = 3;
      group.add(glowMesh);

      const medallionUniforms = {
        uAtlas: { value: keystoneAtlasTex },
        uTileOffset: { value: new THREE.Vector2(0, 0) },
        uOpacity: { value: 0 },
        uSheen: { value: 0 },
        uGold: { value: sharedGold },
        uPrimary: { value: new THREE.Color("#d946ef") },
        uSecondary: { value: new THREE.Color("#2ec8f2") },
      };
      const medallionMat = new THREE.ShaderMaterial({
        uniforms: medallionUniforms,
        vertexShader: MEDALLION_VERT,
        fragmentShader: MEDALLION_FRAG,
        transparent: true,
        depthWrite: false,
        blending: THREE.NormalBlending,
        side: THREE.DoubleSide,
      });
      materials.push(medallionMat);
      const medallionMesh = new THREE.Mesh(medallionGeo, medallionMat);
      medallionMesh.position.z = 0.04;
      medallionMesh.renderOrder = 5;
      group.add(medallionMesh);

      constellationRoot.add(group);
      revealPool.push({
        group,
        medallionUniforms,
        glowUniforms,
        localPos: new THREE.Vector3(),
        primaryColor: new THREE.Color(),
        secondaryColor: new THREE.Color(),
        birthTime: -99,
        duration: 3.4,
        currentIntensity: 0,
        nodeId: -1,
        active: false,
      });
    }

    // 5) 키스톤 성운 노드에서 피어오르는 초미세 색먼지 (4슬롯 × 7개 = 28개)
    const motesPerSlot = 7;
    const totalMotes = revealPool.length * motesPerSlot;
    const moteDummyPos = new Float32Array(totalMotes * 3);
    const moteOrigin = new Float32Array(totalMotes * 3);
    const moteVel = new Float32Array(totalMotes * 3);
    const moteColor = new Float32Array(totalMotes * 3);
    const moteBirth = new Float32Array(totalMotes).fill(-999);
    const moteLife = new Float32Array(totalMotes).fill(1);
    const moteSize = new Float32Array(totalMotes);

    const moteGeo = new THREE.BufferGeometry();
    moteGeo.setAttribute("position", new THREE.BufferAttribute(moteDummyPos, 3));
    const attrMoteOrigin = new THREE.BufferAttribute(moteOrigin, 3);
    const attrMoteVel = new THREE.BufferAttribute(moteVel, 3);
    const attrMoteColor = new THREE.BufferAttribute(moteColor, 3);
    const attrMoteBirth = new THREE.BufferAttribute(moteBirth, 1);
    const attrMoteLife = new THREE.BufferAttribute(moteLife, 1);
    const attrMoteSize = new THREE.BufferAttribute(moteSize, 1);
    attrMoteOrigin.setUsage(THREE.DynamicDrawUsage);
    attrMoteVel.setUsage(THREE.DynamicDrawUsage);
    attrMoteColor.setUsage(THREE.DynamicDrawUsage);
    attrMoteBirth.setUsage(THREE.DynamicDrawUsage);
    attrMoteLife.setUsage(THREE.DynamicDrawUsage);
    attrMoteSize.setUsage(THREE.DynamicDrawUsage);
    moteGeo.setAttribute("aOrigin", attrMoteOrigin);
    moteGeo.setAttribute("aVelocity", attrMoteVel);
    moteGeo.setAttribute("aColor", attrMoteColor);
    moteGeo.setAttribute("aBirth", attrMoteBirth);
    moteGeo.setAttribute("aLife", attrMoteLife);
    moteGeo.setAttribute("aSize", attrMoteSize);
    moteGeo.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 40);
    geometries.push(moteGeo);

    const moteUniforms = {
      uSimTime: { value: 0 },
      uPixelRatio: { value: pixelRatio },
    };
    const moteMat = new THREE.ShaderMaterial({
      uniforms: moteUniforms,
      vertexShader: MOTE_VERT,
      fragmentShader: MOTE_FRAG,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    materials.push(moteMat);
    const motePoints = new THREE.Points(moteGeo, moteMat);
    motePoints.frustumCulled = false;
    motePoints.renderOrder = 6;
    constellationRoot.add(motePoints);

    let nextRevealSlot = 0;
    const triggerKeystoneReveal = (nodeId: number, nowSim: number, birthOffset = 0) => {
      const nd = graph.nodes[nodeId];
      if (!nd) return;
      const spec = KEYSTONE_SPECS[nd.keystoneSpecIdx % KEYSTONE_SPECS.length];

      // 이미 같은 노드에 활성 슬롯이 있으면 재사용
      let slotIdx = revealPool.findIndex((s) => s.active && s.nodeId === nodeId);
      if (slotIdx < 0) {
        slotIdx = nextRevealSlot % revealPool.length;
        nextRevealSlot += 1;
      }

      const slot = revealPool[slotIdx];
      slot.active = true;
      slot.nodeId = nodeId;
      slot.birthTime = nowSim - birthOffset;
      slot.localPos.copy(nd.pos);
      artworkGlowColor(spec.primary, slot.primaryColor);
      artworkGlowColor(spec.secondary, slot.secondaryColor);

      const col = spec.atlasIndex % 4;
      const row = Math.floor(spec.atlasIndex / 4);
      slot.medallionUniforms.uTileOffset.value.set(col, row);
      slot.medallionUniforms.uPrimary.value.copy(slot.primaryColor);
      slot.medallionUniforms.uSecondary.value.copy(slot.secondaryColor);
      slot.glowUniforms.uPrimary.value.copy(slot.primaryColor);
      slot.glowUniforms.uSecondary.value.copy(slot.secondaryColor);

      slot.group.position.copy(nd.pos);
      slot.group.visible = true;

      const baseIdx = slotIdx * motesPerSlot;
      for (let i = 0; i < motesPerSlot; i += 1) {
        const idx = baseIdx + i;
        const ang = (i / motesPerSlot) * Math.PI * 2 + (Math.random() - 0.5) * 0.45;
        const speed = 0.28 + Math.random() * 0.45;
        const c = i % 2 === 0 ? slot.primaryColor : slot.secondaryColor;
        moteOrigin[idx * 3] = nd.pos.x + Math.cos(ang) * 0.16;
        moteOrigin[idx * 3 + 1] = nd.pos.y + Math.sin(ang) * 0.16;
        moteOrigin[idx * 3 + 2] = nd.pos.z + 0.04;
        moteVel[idx * 3] = Math.cos(ang) * speed;
        moteVel[idx * 3 + 1] = Math.sin(ang) * speed;
        moteVel[idx * 3 + 2] = (Math.random() - 0.3) * 0.25;
        moteColor[idx * 3] = c.r;
        moteColor[idx * 3 + 1] = c.g;
        moteColor[idx * 3 + 2] = c.b;
        moteBirth[idx] = nowSim - birthOffset + Math.random() * 0.3;
        moteLife[idx] = 1.5 + Math.random() * 1.0;
        moteSize[idx] = 1.8 + Math.random() * 2.4;
      }
      attrMoteOrigin.needsUpdate = true;
      attrMoteVel.needsUpdate = true;
      attrMoteColor.needsUpdate = true;
      attrMoteBirth.needsUpdate = true;
      attrMoteLife.needsUpdate = true;
      attrMoteSize.needsUpdate = true;
    };

    // 6) 심연 우주 성간 먼지 (150개)
    const dustCount = 150;
    const dustPos = new Float32Array(dustCount * 3);
    const dustSize = new Float32Array(dustCount);
    const dustSeed = new Float32Array(dustCount);
    for (let i = 0; i < dustCount; i += 1) {
      dustPos[i * 3] = (Math.random() - 0.5) * 26;
      dustPos[i * 3 + 1] = (Math.random() - 0.5) * 18;
      dustPos[i * 3 + 2] = (Math.random() - 0.5) * 10 - 1.5;
      dustSize[i] = 1.5 + Math.random() * 3.4;
      dustSeed[i] = Math.random();
    }
    const dustGeo = new THREE.BufferGeometry();
    dustGeo.setAttribute("position", new THREE.BufferAttribute(dustPos, 3));
    dustGeo.setAttribute("aSize", new THREE.BufferAttribute(dustSize, 1));
    dustGeo.setAttribute("aSeed", new THREE.BufferAttribute(dustSeed, 1));
    geometries.push(dustGeo);

    const dustUniforms = {
      uTime: { value: 0 },
      uPixelRatio: { value: pixelRatio },
      uGold: { value: sharedGold },
    };
    const dustMat = new THREE.ShaderMaterial({
      uniforms: dustUniforms,
      vertexShader: DUST_VERT,
      fragmentShader: DUST_FRAG,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    materials.push(dustMat);
    scene.add(new THREE.Points(dustGeo, dustMat));

    // =========================================================================
    // 실시간 AI 패시브 경로 탐색 스카우트 (기본 2~3개로 차분하고 여유 있게 운영)
    // =========================================================================
    let scoutCounter = 0;
    let simTime = 5.0;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const spawnScout = (initialProgress = 0, initialDelay = 0): PathScout => {
      const idx = scoutCounter++;
      // 인접하지 않은 반대편 섹터들을 번갈아 선택해 화면 균형 유지
      const sectorOrder = [0, 3, 1, 4, 2, 5];
      const chosenSector = sectorOrder[idx % sectorOrder.length];
      const startId = graph.startHubs[chosenSector];
      const sectorKeystones = graph.keystones.filter((kid) => graph.nodes[kid].sector === chosenSector);
      const pool = sectorKeystones.length > 0 ? sectorKeystones : graph.keystones;
      const goalId = pool[Math.floor(idx / 6) % pool.length];
      const { mainEdges, sideEdges } = findPathWithBranches(graph, startId, goalId);

      const alreadyReached = initialProgress >= 0.99;
      if (alreadyReached) {
        triggerKeystoneReveal(goalId, simTime, 0.35);
      }

      return {
        mainEdges,
        sideEdges,
        goalNodeId: goalId,
        awakenedTriggered: alreadyReached,
        surgeTimer: alreadyReached ? 0.65 : 0,
        delay: alreadyReached ? 0 : initialDelay,
        cursor: initialProgress * Math.max(mainEdges.length, 1),
        speed: 1.32 + (idx % 2) * 0.24,
        holdTimer: 2.5,
        fadeOut: 1.0,
        phase: alreadyReached ? "holding" : "walking",
      };
    };

    // 새로고침 직후 키스톤이 미리 켜져 있지 않고 중앙 허브에서 노드 광맥이 순차적으로 뻗어 나가며
    // 키스톤에 도달할 때 자연스럽게 점등되도록 초기 스카우트를 0에서 시차 출발 (정적 모드에서만 완성 프레임 표시)
    const scouts: PathScout[] = reducedMotion
      ? [spawnScout(1.0, 0), spawnScout(0.55, 0), spawnScout(0.08, 0)]
      : [spawnScout(0, 0.0), spawnScout(0, 0.75), spawnScout(0, 1.55)];

    const writeEdgeState = (
      edgeIdx: number,
      forward: boolean,
      headVal: number,
      branchKind: number,
      alphaVal: number,
    ) => {
      const e = graph.edges[edgeIdx];
      const startVert = e.segStart * 2;
      const endVert = startVert + e.segCount * 2;
      if (edgeAlpha[startVert] > alphaVal && edgeBranchKind[startVert] <= branchKind) {
        return;
      }
      for (let vi = startVert; vi < endVert; vi += 1) {
        const baseProg = graph.segmentProgressPair[vi];
        edgeSegProgress[vi] = forward ? baseProg : 1.0 - baseProg;
        edgeHead[vi] = headVal;
        edgeBranchKind[vi] = branchKind;
        edgeAlpha[vi] = alphaVal;
      }
    };

    const boostNode = (nodeId: number, val: number) => {
      if (val > nodeActivation[nodeId]) {
        nodeActivation[nodeId] = val;
      }
    };

    // =========================================================================
    // 리사이즈 · 포인터 패럴랙스 · 렌더 루프
    // =========================================================================
    let halfWorldH = Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5)) * camera.position.z;
    let halfWorldW = halfWorldH * camera.aspect;

    const sceneSchedule = createFrameSchedule(TARGET_FPS);
    const nebulaSchedule = createFrameSchedule(NEBULA_TARGET_FPS);

    const handleResize = () => {
      const w = container.clientWidth || window.innerWidth;
      const h = Math.max(container.clientHeight || window.innerHeight, 1);
      const nextRatio = computeRenderPixelRatio(w, h, window.devicePixelRatio);
      renderer.setPixelRatio(nextRatio);
      renderer.setSize(w, h);
      nebulaUniforms.uResolution.value.set(w, h);
      nebulaCloudUniforms.uResolution.value.set(w, h);
      const { nebW, nebH } = computeNebulaSize(w, h);
      nebulaTarget.setSize(nebW, nebH);
      nebulaSchedule.reset();
      nodeUniforms.uPixelRatio.value = nextRatio;
      moteUniforms.uPixelRatio.value = nextRatio;
      dustUniforms.uPixelRatio.value = nextRatio;

      camera.aspect = w / h;
      camera.position.z = w < 760 ? 24.2 : 20.4;
      camera.updateProjectionMatrix();

      halfWorldH = Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5)) * camera.position.z;
      halfWorldW = halfWorldH * camera.aspect;
    };
    handleResize();

    const resizeObserver = new ResizeObserver(handleResize);
    resizeObserver.observe(container);

    let ptrNormX = 0;
    let ptrNormY = 0;
    let camSmoothX = 0;
    let camSmoothY = 0;

    const handlePointerMove = (e: PointerEvent) => {
      const w = window.innerWidth || 1;
      const h = window.innerHeight || 1;
      ptrNormX = (e.clientX / w - 0.5) * 2;
      ptrNormY = -(e.clientY / h - 0.5) * 2;
      nebulaUniforms.uPointerUv.value.set(e.clientX / w, 1.0 - e.clientY / h);
      const wx = ptrNormX * halfWorldW;
      const wy = ptrNormY * halfWorldH;
      edgeUniforms.uPointerWorld.value.set(wx, wy);
      nodeUniforms.uPointerWorld.value.set(wx, wy);
    };
    window.addEventListener("pointermove", handlePointerMove, { passive: true });

    let rafId = 0;
    let disposed = false;
    let prevMs = performance.now();
    let energySmooth = 1.0;
    let speedMultSmooth = 1.0;
    const accentSmooth = new THREE.Color("#d8b268");
    const projTemp = new THREE.Vector3();

    let contextLost = false;
    let recoveryTimer: number | null = null;

    const scheduleContextRebuild = () => {
      if (disposed) return;
      if (recoveryAttempt < 2) {
        setRecoveryAttempt((n) => n + 1);
      } else {
        setWebglFailed(true);
      }
    };

    // 탭 전환·모바일 절전으로 WebGL 컨텍스트가 일시 소실될 때 즉시 구버전 폴백으로 고정하지 않고 복구를 대기
    const handleContextLost = (e: Event) => {
      e.preventDefault();
      contextLost = true;
      if (rafId) {
        cancelAnimationFrame(rafId);
        rafId = 0;
      }
    };
    const handleContextRestored = () => {
      if (disposed) return;
      contextLost = false;
      if (recoveryTimer !== null) {
        window.clearTimeout(recoveryTimer);
        recoveryTimer = null;
      }
      scheduleContextRebuild();
    };
    renderer.domElement.addEventListener("webglcontextlost", handleContextLost);
    renderer.domElement.addEventListener("webglcontextrestored", handleContextRestored);

    const stepFrame = (dt: number, nowMs: number) => {
      const flags = flagsRef.current;
      const desiredScouts =
        flags.isBusy || flags.isDragging
          ? 5
          : flags.detectedKind !== "empty" || flags.isFocused
            ? 4
            : 3;
      while (scouts.length < desiredScouts) {
        scouts.push(spawnScout(0));
      }

      const targetEnergy = flags.isBusy
        ? 1.4
        : flags.isDragging
          ? 1.32
          : flags.detectedKind !== "empty"
            ? 1.18
            : flags.isFocused
              ? 1.1
              : 1.0;
      const targetSpeed = flags.isBusy
        ? 2.0
        : flags.isDragging
          ? 1.65
          : flags.detectedKind !== "empty"
            ? 1.25
            : 1.0;
      const targetAccent = accentColorForKind(flags.detectedKind, flags.isDragging);

      const smoothAlpha60 = 1 - Math.exp(-3.6 * dt);
      const camSmoothAlpha = 1 - Math.exp(-2.4 * dt);
      energySmooth += (targetEnergy - energySmooth) * smoothAlpha60;
      speedMultSmooth += (targetSpeed - speedMultSmooth) * smoothAlpha60;
      accentSmooth.lerp(targetAccent, smoothAlpha60);

      simTime += dt;

      camSmoothX += (ptrNormX - camSmoothX) * camSmoothAlpha;
      camSmoothY += (ptrNormY - camSmoothY) * camSmoothAlpha;

      camera.position.x = camSmoothX * 0.88 + Math.sin(simTime * 0.12) * 0.3;
      camera.position.y = -0.18 + camSmoothY * 0.64 + Math.cos(simTime * 0.09) * 0.22;
      camera.lookAt(0, -0.05, -0.5);

      constellationRoot.rotation.z = Math.sin(simTime * 0.06) * 0.055;
      constellationRoot.rotation.x = baseRotX + camSmoothY * 0.07;
      constellationRoot.rotation.y = baseRotY + camSmoothX * 0.09;
      constellationRoot.updateMatrixWorld();

      const decay = Math.max(0, 1.0 - dt * 1.4);
      for (let i = 0; i < nodeCount; i += 1) {
        nodeActivation[i] *= decay;
      }
      nodeReveal.fill(0);
      edgeHead.fill(-1);
      edgeAlpha.fill(0);

      for (let s = 0; s < scouts.length; s += 1) {
        const sc = scouts[s];
        const totalSteps = sc.mainEdges.length;
        if (totalSteps === 0) {
          scouts[s] = spawnScout(0);
          continue;
        }

        if (sc.delay > 0) {
          sc.delay = Math.max(0, sc.delay - dt);
          continue;
        }

        if (sc.phase === "walking") {
          sc.cursor += dt * sc.speed * speedMultSmooth;
          if (sc.cursor >= totalSteps) {
            sc.cursor = totalSteps;
            sc.phase = "holding";
            if (!sc.awakenedTriggered) {
              sc.awakenedTriggered = true;
              sc.surgeTimer = 0.85;
              triggerKeystoneReveal(sc.goalNodeId, simTime, 0);
            }
          }
        } else if (sc.phase === "holding") {
          sc.surgeTimer = Math.max(0, sc.surgeTimer - dt * 1.1);
          sc.holdTimer -= dt * speedMultSmooth;
          if (sc.holdTimer <= 0) {
            sc.phase = "fading";
          }
        } else {
          sc.surgeTimer = 0;
          sc.fadeOut -= dt * 0.8 * speedMultSmooth;
          if (sc.fadeOut <= 0) {
            if (scouts.length > desiredScouts) {
              scouts.splice(s, 1);
              s -= 1;
              continue;
            }
            scouts[s] = spawnScout(0);
            continue;
          }
        }

        const activeStep = Math.floor(sc.cursor);
        const stepFrac = sc.cursor - activeStep;
        const alpha = sc.fadeOut;
        const surgeHead = 2.0 + sc.surgeTimer;

        const firstEdge = graph.edges[sc.mainEdges[0].edgeIdx];
        const startNode = sc.mainEdges[0].forward ? firstEdge.u : firstEdge.v;
        const startRamp = Math.min(1, sc.cursor / 0.35);
        boostNode(startNode, 0.85 * alpha * startRamp);

        const limit = Math.min(activeStep, totalSteps - 1);
        for (let i = 0; i <= limit; i += 1) {
          const item = sc.mainEdges[i];
          const e = graph.edges[item.edgeIdx];
          const targetNode = item.forward ? e.v : e.u;
          const isGoal = i === totalSteps - 1;

          if (i < activeStep) {
            writeEdgeState(item.edgeIdx, item.forward, surgeHead, 0, alpha);
            boostNode(targetNode, (isGoal ? 1.0 : 0.92) * alpha);
          } else if (sc.phase === "walking") {
            writeEdgeState(item.edgeIdx, item.forward, stepFrac, 0, alpha);
            if (stepFrac > 0.72 && !isGoal) {
              boostNode(targetNode, ((stepFrac - 0.72) / 0.28) * 0.95 * alpha);
            }
          } else {
            writeEdgeState(item.edgeIdx, item.forward, surgeHead, 0, alpha);
            boostNode(targetNode, 1.0 * alpha);
          }
        }

        for (const side of sc.sideEdges) {
          const delta = sc.cursor - side.atStep;
          if (delta > 0 && delta < 1.5) {
            const probeHead = Math.min(delta * 0.92, 0.88);
            const probeFade = Math.sin((delta / 1.5) * Math.PI) * 0.58 * alpha;
            writeEdgeState(side.edgeIdx, side.forward, probeHead, 1, probeFade);
            const se = graph.edges[side.edgeIdx];
            const sideNode = side.forward ? se.v : se.u;
            boostNode(sideNode, probeFade * 0.6);
          }
        }
      }

      // 실제 키스톤 메달리온 & 고유색 광원 확산 유니폼 업데이트
      for (let i = 0; i < revealPool.length; i += 1) {
        const slot = revealPool[i];
        if (!slot.active) {
          ksScreenArr[i].set(0, 0, 0);
          ksLocalArr[i].set(0, 0, 0, 0);
          continue;
        }

        const ageNorm = (simTime - slot.birthTime) / slot.duration;
        if (ageNorm > 1.0) {
          slot.active = false;
          slot.group.visible = false;
          slot.currentIntensity = 0;
          ksScreenArr[i].set(0, 0, 0);
          ksLocalArr[i].set(0, 0, 0, 0);
          continue;
        }

        // 부드러운 등장(0 -> 0.12) 후 안정 유지, 마지막(0.72 -> 1.0) 서서히 감광
        const fadeIn = Math.min(1.0, ageNorm / 0.12);
        const easeIn = 1.0 - Math.pow(1.0 - fadeIn, 3);
        const fadeOut = ageNorm > 0.72 ? 1.0 - (ageNorm - 0.72) / 0.28 : 1.0;
        const env = easeIn * Math.max(0, fadeOut);
        slot.currentIntensity = env;

        // 카메라를 정면으로 바라보게 하여 소형 성운 노드 렌즈 왜곡 방지 + 미세 확장(0.78 -> 1.0)
        slot.group.quaternion.copy(constellationRoot.quaternion).invert().multiply(camera.quaternion);
        const scale = 0.78 + 0.22 * easeIn;
        slot.group.scale.set(scale, scale, 1);
        if (slot.nodeId >= 0 && slot.nodeId < nodeCount) {
          nodeReveal[slot.nodeId] = Math.max(nodeReveal[slot.nodeId], env);
        }

        slot.medallionUniforms.uOpacity.value = env;
        slot.medallionUniforms.uSheen.value = Math.min(1.0, ageNorm / 0.35);

        slot.glowUniforms.uAge.value = ageNorm;
        slot.glowUniforms.uIntensity.value = env;
        slot.glowUniforms.uTime.value = simTime;

        // 성좌 간선·노드·성운으로 키스톤 고유 색상 광원 전달
        ksLocalArr[i].set(slot.localPos.x, slot.localPos.y, slot.localPos.z, env);
        ksPrimaryArr[i].copy(slot.primaryColor);
        ksSecondaryArr[i].copy(slot.secondaryColor);

        projTemp.copy(slot.localPos).applyMatrix4(constellationRoot.matrixWorld).project(camera);
        ksScreenArr[i].set(projTemp.x * 0.5 + 0.5, projTemp.y * 0.5 + 0.5, env);
      }

      attrSegProg.needsUpdate = true;
      attrHead.needsUpdate = true;
      attrBranch.needsUpdate = true;
      attrAlpha.needsUpdate = true;
      attrNodeAct.needsUpdate = true;
      attrNodeReveal.needsUpdate = true;

      nebulaUniforms.uTime.value = simTime;
      nebulaUniforms.uEnergy.value = energySmooth;
      nebulaUniforms.uAccent.value.copy(accentSmooth);

      edgeUniforms.uEnergy.value = energySmooth;
      edgeUniforms.uAccent.value.copy(accentSmooth);

      nodeUniforms.uTime.value = simTime;
      nodeUniforms.uAccent.value.copy(accentSmooth);

      moteUniforms.uSimTime.value = simTime;
      dustUniforms.uTime.value = simTime;

      if (!contextLost && nebulaSchedule.shouldRender(nowMs)) {
        nebulaCloudUniforms.uTime.value = simTime;
        renderer.setRenderTarget(nebulaTarget);
        renderer.render(nebulaCloudScene, nebulaCloudCamera);
        renderer.setRenderTarget(null);
      }

      if (!contextLost) {
        renderer.render(scene, camera);
      }
    };

    const tick = (now: number) => {
      if (disposed || document.hidden || contextLost) {
        rafId = 0;
        return;
      }
      if (sceneSchedule.shouldRender(now)) {
        const dt = Math.max(0, Math.min((now - prevMs) / 1000, 0.08));
        prevMs = now;
        stepFrame(dt, now);
      }
      rafId = requestAnimationFrame(tick);
    };

    const startLoop = () => {
      if (disposed || reducedMotion || document.hidden || contextLost || rafId !== 0) return;
      prevMs = performance.now();
      sceneSchedule.reset();
      nebulaSchedule.reset();
      rafId = requestAnimationFrame(tick);
    };

    const handleVisibility = () => {
      if (document.hidden) {
        if (rafId) {
          cancelAnimationFrame(rafId);
          rafId = 0;
        }
        return;
      }
      prevMs = performance.now();
      if (contextLost && recoveryTimer === null) {
        recoveryTimer = window.setTimeout(() => {
          recoveryTimer = null;
          if (contextLost && !disposed) {
            scheduleContextRebuild();
          }
        }, 1200);
      } else {
        startLoop();
      }
    };
    document.addEventListener("visibilitychange", handleVisibility);

    if (reducedMotion) {
      stepFrame(0.016, performance.now());
    } else {
      startLoop();
    }

    return () => {
      disposed = true;
      if (rafId) cancelAnimationFrame(rafId);
      if (recoveryTimer !== null) window.clearTimeout(recoveryTimer);
      window.removeEventListener("pointermove", handlePointerMove);
      document.removeEventListener("visibilitychange", handleVisibility);
      renderer.domElement.removeEventListener("webglcontextlost", handleContextLost);
      renderer.domElement.removeEventListener("webglcontextrestored", handleContextRestored);
      resizeObserver.disconnect();

      keystoneAtlasTex.dispose();
      nebulaTarget.dispose();
      for (const g of geometries) g.dispose();
      for (const m of materials) m.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [recoveryAttempt]);

  if (webglFailed) {
    return <div className="poe-astrolabe-backdrop is-static-fallback" aria-hidden="true" />;
  }

  return <div ref={containerRef} className="poe-astrolabe-canvas-wrap" aria-hidden="true" />;
};
