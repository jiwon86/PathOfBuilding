# POB AGENT — Agent-Ready 핵심 설계 원칙 및 아키텍처 기준서

> **목적**: 현재 단계에서는 생성형 LLM 연동을 의도적으로 보류하고, **Path of Building(PoE 1 · PoE 2) 실측 계산 엔진과 결정론적 도구·API·UI 기반**을 먼저 견고하게 다진다. 이 문서는 향후 어떤 LLM/에이전트(MCP 또는 웹 Tool-Calling)를 연결하더라도 **환각 없이, 데이터 손실 없이, 재현 가능하게** 프로젝트를 제어할 수 있도록 지켜야 할 아키텍처 불변 규칙을 명문화한다.

---

## 1. 전략적 방향: Foundation First, Plug-in LLM Later

1. **LLM과 실측 엔진의 역할 분리**
   - **결정론적 엔진/도구(`engine/`, `validate/`, `diagnose/`, `search/`, `improve/`)**: 합법성 판정, 수치 계산, 제약 검증, 후보 탐색, 변경 전후 실측 비교를 100% 담당한다.
   - **향후 연결될 LLM 계층(`agent/` MCP 또는 `web/sin_advisor.py` 하이브리드 라우터)**: 자유 자연어 의도 해석, 빌드 방향성 트레이드오프 결정, 우선순위 설명, 핀(Pin)/제외(Avoid) 조향을 담당한다.
   - 수치가 말해주지 않는 플레이 성향 결정은 도구에 하드코딩하지 않고, 반대로 수치 검증·탐색·계산은 절대 LLM 추측에 맡기지 않는다.
2. **Thin UI 원칙**
   - 프론트엔드(`pob_ai/web/ui/`)는 게임 규칙·수치 공식·변형 파싱을 독자 구현하지 않는다. 모든 계산·가시성·합법성·부여 노드·반경 판정은 백엔드/PoB 네이티브 계약에서 받아 시각화하고, 사용자 입력을 정준 계약으로 전달한다.

---

## 2. 계층 구조 및 의존 방향

```text
[미래 LLM / 외부 MCP 클라이언트]     [Web UI (pob_ai/web/ui)]
                \                           /
                 v                         v
      pob_ai/agent (MCP Toolbox)     pob_ai/web (REST / SSE)
                  \                       /
                   v                     v
    improve / discover / search / diagnose / validate / ladder
                              |
                              v
                   pob_ai/engine (Lua Bridge)
                              |
                              v
         Upstream Path of Building (PoE1 src/ · PoE2 src/)  [무수정 원칙]
```

- 업스트림 PoB 소스(`src/`, `runtime/`, `spec/`, `pob_ai/out/PathOfBuilding-PoE2/`)는 리그 패치 병합을 위해 직접 수정하지 않고 반드시 `pob_ai/engine/` 브릿지 경유로 접근한다.
- 모든 상위 계층은 하위 계층의 공개 계약만 사용한다.

---

## 3. 8대 Agent-Ready 핵심 불변 원칙

### 원칙 ① 완전한 재현 단위 (Reproducible State Unit)
- 모든 빌드 상태·비교·진단·추천의 최소 재현 단위는 다음 요소의 조합이다.
  1. `game` (`"poe1"` | `"poe2"`)
  2. PoB 데이터 및 패시브 트리 버전(`treeVersion` + 파일 스탬프)
  3. 활성 스펙·아이템 세트·전투 설정 세트(`activeSetId`, `activeWeaponSet`)
  4. 정준 XML 스냅샷(`XML`)
  5. *(시세·사다리 기반 추천 시 추가)* 시세/사다리 스냅샷 시점(`prices`, `corpus`)과 탐색 예산·제약(`max_divines`, `max_item_divines`, `pins`, `steering`)
- 세션 패시베이션/재기동이나 백그라운드 추천 워커 분기 시에도 이 단위만으로 동일한 계산 결과를 100% 재현해야 한다.

### 원칙 ② 미리보기·적용 동일 엔진 경로 & 원자적 검증 (Same-Path & Atomic Commit)
- **미리보기와 실제 적용은 동일한 엔진 규칙을 따른다**: 노드 델타(`node-delta`), 커스텀 모드 검증(`validate-custom-mods`), 후보 비교는 실제 적용 시 호출되는 PoB 네이티브 파서/계산기와 동일한 경로를 사용한다.
- **원자적 거절(Atomic Reject)**: 잘못된 옵션·파싱 불가 커스텀 모드·부적합 슬롯 장착·필수 변형 누락 등은 일부만 반영하지 않고 전체 요청을 거절하며, 공통 오류 계약(`error`, `code`, 상황별 `details` — 예: 커스텀 모드는 `details.lines: [{blockIndex, lineNumber, text}]`, 필수 변형 누락은 `details.requiresVariant`)을 반환해 UI와 에이전트가 스스로 수정할 수 있게 한다.
- **실측 결과와 부수 효과 명시**: 변경이 성공하면 재계산된 실제 수치와 함께 연쇄 부수 효과(`itemChange: {slot, allocated, deallocated, displaced}`, `changed`)를 반드시 함께 보고한다.

### 원칙 ③ 트리 변형 주얼의 격리 평가 (Tree-Changing Jewel Isolation)
- 네이티브 `what_if` 결과가 실제 장착/제거와 동일함이 검증된 단순 교체(예: `Against the Darkness`, PoE2 `Megalomaniac`, 단순 `Voices` 비교)와 달리, 주얼 착탈로 외딴 노드가 환불되거나 트리 연결성·경로가 바뀌는 경우(예: `From Nothing`, `Split Personality`, `Cluster Jewel`, `Intuitive Leap`, `Thread of Hope` 등)는 부정확한 `what_if` 미리보기를 **명시적으로 거절**한다.
- 거절된 트리 변형 주얼은 독립 엔진 복사본에서 실제 장착·제거 후 `rebuild`로 재계산해 정확한 수치와 환불 노드(`deallocated`)를 산출한다.

### 원칙 ④ 아이템 · 주얼 6단계 상태 분리 (Distinct Item Lifecycle States)
에이전트와 UI는 아이템/주얼과 패시브의 다음 6가지 상태를 명확히 구분해야 한다.
1. **데이터 존재(Catalogue/Database)**: 유니크/베이스 DB에 정의가 존재함 (변형 목록 포함).
2. **장착(Equipped in Slot)**: 특정 슬롯(`Jewel <nodeId>`, `Amulet` 등)에 아이템이 들어 있음.
3. **활성(Active)**: 주얼 소켓 노드가 패시브 트리에 할당되어 있거나(`slot.active == true`), 플라스크/참이 활성화됨.
4. **할당 가능(Allocatable)**: `From Nothing` / `Controlled Metamorphosis` / `Intuitive Leap` 등의 반경 효과로 미연결 노드를 찍을 수 있음.
5. **직접 부여(Granted Passive)**: PoE 2 `Megalomaniac`(`Allocates ...`) · 성유(Anoint) 등에 의해 포인트 소모 없이 특정 패시브 노드(`grantedNodeIds`)가 직접 부여됨.
6. **수치 적용(Applied in Calc)**: 현재 전투 설정·스킬 태그·조건(`ifCond`/`ifFlag`) 하에서 실제 DPS/EHP에 반영됨(예: `Flesh Crucible`은 `grantedNodeIds` 없이 키스톤 효과를 아이템 모드로 직접 수치에 적용).

- 예를 들어 `Megalomaniac`이 장착되어 있고 소켓이 활성이며 `Allocates Ruin`이 직접 부여되었더라도, 주력 스킬이 범위 피해(Area Damage) 태그가 없으면 DPS 변화가 0일 수 있다. 6단계를 분리해 표시하면 "미적용 버그"와 "스킬 태그 비해당"을 오인하지 않는다.

### 원칙 ⑤ 정준 영문 키 vs 한국어 표현 계층 분리 & 불확실성 전파 (Canonical EN + Fail-Loud)
- **정준 저장/도구 키는 영문 + 원시 타입 보존**:
  - `var`, `optionId`, `nodeId`, `slotName`, `title`, `variant`, `altVariants`, `variantGroups`는 항상 PoB 정준 영문/ID와 원시 타입(`boolean`, `number`, `string`)을 유지한다.
  - 특히 **`false` · `0` · `null`(기본값 복원)을 엄격히 구분**한다(예: 기본값이 `true`인 PoE2 `1장: 클리어펠` 퀘스트 보상 해제 시 `false`, 복원 시 `null`).
  - 임포트된 PoB XML의 비활성 커스텀 모드 블록, 빈 제목, 앞뒤 공백, 롤 수치, 타락 여부는 다른 항목을 편집하더라도 원형 보존한다(`raw` 기반 변형 수정). 임포트 고유 아이템의 인라인 변형 편집은 원본 DB에서 명확히 식별되는 단일 줄 옵션(`Megalomaniac`, `From Nothing`, `Heart of the Well` 등)에 한해 지원하며, 변경하지 않은 줄은 보존하고 교체한 줄은 기존 상대 롤을 PoB 범위로 환산한다.
- **한국어는 표현·검색 계층에서만 결합**:
  - 공식 클라이언트/GGPK 사전, `config-i18n`, `keywords`, `gameI18n`으로 표시와 한·영 통합 검색을 제공하되, 번역 문자열을 역파싱해 엔진에 쓰지 않는다.
  - 게임 패치나 사전 갱신 시 지문(`fingerprint`) 기반으로 자동 재동기화한다.
- **불확실성 · 미모델링 전파 (Fail-Loud)**:
  - PoB가 계산할 수 없는 줄(`unsupportedLines`, `unmodelled`), 조건부 미체크 가정(`conditionChecks`), 검증 경고(`validation.findings`)는 숨기거나 정상 성공으로 위장하지 않고 UI와 향후 LLM 컨텍스트에 원문 그대로 전달한다.

### 원칙 ⑥ 읽기 전용 분석과 명시적 쓰기 경계 (Read-Only vs Explicit Mutation)
- **읽기 전용 경로**: `diagnose`, `tree/node-delta`, `config/validate-custom-mods`, `config/tooltip`, `recommend`(독립 워커), `items/unique/{title}`, `sin/ask`의 조회 응답은 활성 세션 빌드를 절대 변경하지 않는다.
- **명시적 쓰기 경로**: 사용자가 클릭·저장하거나 에이전트가 명시적 변경 도구를 호출해 성공한 경우에만 활성 빌드를 갱신한다.
- **경합 방지**: 비동기 응답은 `(sessionId, activeSetId, requestSeq)`가 일치할 때만 UI 상태를 갱신하고, 세션/스펙 전환 후 늦게 도착한 응답은 폐기한다.

### 원칙 ⑦ 스키마 · 실데이터 계약 테스트 동반 진화 (Contract-First Evolution)
- 모의(Mock) 엔진을 쓰지 않는다. 모든 신규 계약과 버그 수정은 **실제 PoE 1 / PoE 2 헤드리스 엔진과 실제 캐릭터 XML**을 구동하는 회귀 테스트로 검증한다.
- API 계약·JSON 스키마·에이전트 도구 정의(`pob_ai/agent/tools/`)·이 문서는 기능 변경 시 함께 갱신한다.
- 테스트 전용 변형(예: PoE2 `From Nothing`의 `Everything (QoL Test Variant)`)은 신규 장착 기본 후보에서 제외하되, 기존 임포트 XML에 들어 있는 경우는 원형을 보존 표시한다.

### 원칙 ⑧ 하이브리드 데이터 출처 분리 및 오버레이 자동 승격 (Hybrid Base + Auto-Promoting Overlay)
- **출처 분리**: 빌드 수치 계산과 정식 버전 스냅샷은 공식 PoB 엔진(Base Layer)이 소유하고, 패치 당일 선행 반영(한글 사전·플레이버·클라이언트 젬 실측 비교)은 GGPK 마이닝 오버레이(Overlay Layer)가 소유한다. 두 계층을 혼합해 원본 PoB 소스를 직접 수정하지 않는다.
- **자동 승격(Auto-Promotion)**: 클라이언트 오버레이(`client_gems_*.json.gz` 등)는 `overlayPolicy`(`basePobRevision`, `basePobVersion`, `targetGameVersion`, `retiresAtPobVersion`)를 명시하며, 공식 PoB가 목표 버전에 도달하면 `build_db_bundle.py`가 자동으로 오버레이를 비활성화하고 `manifest.json`의 `retiredOverlays`에 기록한다. 상세 절차는 [HYBRID_DATA_PIPELINE.md](./HYBRID_DATA_PIPELINE.md)를 따른다.
- **워커 점유 0 정적 DB**: DB 조회·버전 비교·툴팁 미리보기(`qualityStats` + PoE 2 젬링 리저네어 `altQualityStats`)는 오프라인/빌드 시 생성된 정적 번들과 읽기 전용 `details.sqlite`로 서빙해 실시간 빌드 계산 워커 슬롯을 점유하지 않는다.

---

## 4. 향후 LLM 연결 청사진 (Plug-in Architecture)

기반 구조가 위 8대 원칙을 만족하면, LLM 연결은 기존 엔진·UI를 뜯어고치지 않고 **오케스트레이션 레이어 1개만 추가**하면 된다.

1. **도구 표면 통합**: `pob_ai/agent/toolbox.py`의 도구 계약과 `pob_ai/web/server.py`의 세션 액션(`allocate`, `equip`, `patch_gem`, `set_config`, `diagnose`, `node_delta`, `recommend`)을 동일한 정준 스키마로 정렬한다.
2. **2단계 검증 루프**:
   - `LLM`: 사용자 자연어 질문(한/영) → 의도 파악 → 읽기 도구(`diagnose`, `node_delta`, `unique detail`, `keywords`) 호출로 사실 수집 → 근거 있는 제안 생성.
   - `UI / 사용자`: 제안 카드의 실측 `DPS/EHP 델타`와 `unmodelled` 경고를 확인 후 1클릭으로 실제 쓰기 API 호출(또는 자동 검증 후 롤백 가능).
3. **토큰 효율 및 안전성**:
   - 대용량 카탈로그(예: `Megalomaniac` 874개 변형, 591개 설정 옵션)는 전체 덤프하지 않고 네이티브 가시성(`visibleOptionIds`)·검색·선택 항목 상세 조회(`GET .../items/unique/{title}`)로 경계(bounded) 조회한다.

---

## 5. 공개 출시 전 기반 강화 로드맵 (현재 우선순위)

- [x] **전투 설정 네이티브 가시성 · 100% KOR · 다중 커스텀 블록 보존 · `false`/`0`/`null` 저장 정확성**
- [x] **주얼 장착칸 아트워크 · 고유 주얼(`Megalomaniac`, `From Nothing`, `Heart of the Well`, `Voices`, `Grand Spectrum` 등) 인챈트/변형/부여 노드/반경 표시 및 MCP 도구 정합성**
- [x] **새로고침(F5) 세션 복구 · 빌드 공유 URL · 패시브 트리 Undo/Redo** (SQLite 원자 세션·40단계 이력 영속화, `/b/{sid}` F5 복구 + 404 한정 `localStorage` 백업 폴백, 무상태 `#pob=` 공유 URL, `expectedRevision` 낙관적 동시성 보호 및 타 전직 노드 단일 트랜잭션 `allocateNodeId`)
- [ ] **PoE 1 / PoE 2 편집 기능 균형(주얼·클러스터·장비 크래프팅·숙련) 검증**
- [x] **공개 배포 인프라(Linux LuaJIT 포팅 · Docker · 세션 격리 · 추천 큐 · Rate Limit · 정적 한국어 사전 번들 · 운영 런북)** — 상세: [BETA_LAUNCH_RUNBOOK.md](./BETA_LAUNCH_RUNBOOK.md) (WSL Ubuntu 24.04 양 게임 실엔진 43테스트·Win/Linux 7대 지표 일치 + Ubuntu VM Docker Engine 29.10/Compose v2.40 실기동·PoE1/PoE2 추천 대기열·세션 500개 보존·Undo·`feedback_admin`·`429` IP 격리 최종 검증 완료)
- [ ] **씬(Sin) 하이브리드 LLM 에이전트 연결 (보류 — 기반 완성 후 착수)**
