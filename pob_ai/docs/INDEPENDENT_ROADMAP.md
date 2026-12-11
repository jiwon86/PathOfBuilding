# POB AGENT — 독자 노선 아키텍처 & 실행 로드맵 (Single Source of Truth)

> **승인 기준**: 2026-12-12 · **합의**: PL(Antigravity) · Codex(엔진/데이터/런타임) · Claude(웹/알고리즘/제품) 3자 만장일치, 사용자 승인 완료.  
> 이 문서는 `docs/HYBRID_DATA_PIPELINE.md` 및 `docs/AGENT_READY_ARCHITECTURE.md`와 함께 PoB Agent의 장기 기술·제품 방향을 고정하는 기준서다.

---

## 1. 전략 명제

> **"계산기 경주가 아니라, '측정 · 검증 · 패치 영향 · 한국어 코칭' 위층(Intelligence & Trust Layer)을 소유한다."**  
> **"엔진 노선은 Option A+ → 조건부 B / Partial C: 데이터·검증·UX를 100% 소유하고, 계산 백엔드는 계약으로 감싸 교체 가능하게 유지한다."**

### 1.1 피해야 할 함정
- **Rust 계산 엔진 일괄 바닥 재작성**: 원저자(LocalIdentity · Solved Exile)와의 수식 전체 재작성 정면 승부는 출시 속도와 엣지케이스 정확도 모두 불리하다.
- **범용 편집기 UI 무한 경쟁**: 전담 UI 팀과의 범용 편집기 러닝머신 대신, 실제 빌드 의사결정에 직결되는 UX에 집중한다.
- **"패치 당일 완전 계산" 과장**: 새 데이터에 구 수식을 붙여 정확한 숫자처럼 노출하면 신뢰를 잃는다. 미반영·미검증 상태를 정직하게 공개하는 것 자체가 차별점이다.

### 1.2 4대 독자 해자 (Moat)
1. **측정 기반 추론·처방**: 씬(Sin) 진단·추천·탐색은 숫자가 아니라 실엔진 `what_if`로 *"왜, 무엇을 바꾸면 얼마나"*를 답한다.
2. **투명한 검증 소유권 (Golden Corpus)**: 닫힌 소스 경쟁자 앞에서 엔티티·메커니즘별 검증 상태를 공개해 *"숫자를 믿을 이유"*를 증명한다.
3. **패치 시계열 × 내 빌드 ("패치 영향 리포트")**: `0.1 → 1.0` DB 스냅샷·인라인 수치 디프를 저장/임포트한 유저 빌드에 연결해 *"이번 패치가 내 빌드에 준 실제 변화 + 미반영 신규 줄"*을 리포트한다.
4. **한국어 퍼스트 코치**: 1.0 공식 한글 사전·플레이버·성유 아이콘·한국어 코칭까지 한국 유저 기준으로 설계된 경험.

---

## 2. 두 가지 분리된 계약 (필수 불변식)

엔티티 자체의 **모델·검증 상태**와 개별 시뮬레이션의 **실행 가능 여부**를 절대 섞지 않는다.  
*(예: `Consideration` 무기 숙련은 할당 후 Spirit 환불이 정확히 검증된 엔티티지만, 미할당 상태에서 무기 세트 선택 없이 추가하는 `what_if`는 거절된다.)*

### 2.1 엔티티 5상태 측정 가능성 계약 (`pob_ai/measurability.py`)
스킬·보조 젬·유니크·패시브 노드·모드 줄의 패치별 모델링·검증 범위를 5개 상태로 통일한다.

| 상태 | 의미 | UI · Sin · LLM 규칙 |
| :--- | :--- | :--- |
| `data_only` | GGPK 정적 데이터에만 존재 (엔진 미등록) | DB 카탈로그 노출 / Sin 순위 제외(게임 내 확인 방법 안내) / LLM 수치 창작 금지 |
| `unmodelled_lines` | 일부 옵션 줄이 계산에 미반영 | 공식 한글 문구 + `계산 미반영` 칩 / DPS에 `≥ X (미반영 n줄)` 정직 표기 |
| `modelled` | PoB 계산 중이나 골든 미검증 | 기본 계산 노출 (검증 대기 메타 보존) |
| `verified` | Golden Corpus 관측값과 허용 오차 내 일치 | `검증됨` 신뢰 배지 노출 |
| `diverged` | 게임 실측과 불일치 확인됨 | 경고 배지 + 오버레이 우선 수정 대기열 등재 |

### 2.2 요청별 `what_if` 배치 상태 계약 (`perCaseStatus` / `per_case_status`)
- 기본값(`per_case_status=False`): 기존 하위 호환 유지(거절 케이스 시 `EngineCommandError`).
- Opt-in(`per_case_status=True`): 개별 케이스가 스칼라/인자 규칙으로 거절돼도 이웃 케이스는 정상 계산하고, 각 항목에 `{ status: "ok", stats }` 또는 `{ status: "unsupported", code, reason }`를 반환한다.
- 워커 크래시·잘못된 배치 스키마·런타임 Lua 오류는 기존과 동일하게 배치 전체 fail-loud 에러를 유지한다.

---

## 3. 엔진 노선 및 정량적 전환 기준

| 노선 | 구조 | 채택 시점 및 정량 게이트 |
| :--- | :--- | :--- |
| **Option A+ (현행 표준)** | 고정 PoB2 백엔드 + 격리 오버레이(`poe2_*.lua`) + **자체 GGPK 데이터 릴리스 & 검증 상태 소유** | **즉시 적용**. `ModItem`·`Bases` → 기존 `Gems/Skills` 수치 → `Uniques` 수치 재생성 순으로 데이터 독립. |
| **Option B (직접 포크)** | PoB2 Git 포크 + 선별 체리픽 | **정량 조건 충족 시 승격**: ① 래더 상위 빌드 X% 이상 영향 메커니즘이 N주 이상 상류 미구현, ② 반복 앵커 보수 시간 > 포크 rebase 시간 실측, ③ 격리 브리지 패치가 K건 초과. |
| **Partial C + WASM Lua** | 독립 고속 모듈(사전 필터·슬라이스) + 브라우저 WASM Lua 스파이크 | **Phase 2~3**. 골든 코퍼스 일치 + `warm batch p95`/메모리 개선이 입증된 좁은 범위부터 그림자 비교 → 단계적 이양. |

- **병목 계측 분리**: `(패치 공개 → 기대값 확보)`와 `(기대값 확보 → 사용자 계산 반영)` 지연을 별도 계측해 다음 투자가 분석인지 엔진 구조인지 판별한다.
- **간극 계기판 (`sync_upstream.py check`)**: 활성/은퇴/구버전 오버레이, `client_gems` 변경량, 엔진 격리 Lua 오버레이 수, i18n 커버리지, 스냅샷·골든 코퍼스 현황을 단일 리포트로 상시 감시한다.

---

## 4. 골든 코퍼스 & GGG 이용약관 제7조(i) 컴플라이언스 경계

- **골든 코퍼스 표준 스키마** (`pob_ai/tests/fixtures/golden/`):
  - `{ gamePatch, game, buildInput, conditions, source, observedValue, tolerance, holdout? }`
  - 경계값(쿨다운 브레이크포인트 직전/직후 발동 횟수 등)과 수식 도출에 쓰지 않은 홀드아웃 조합을 포함해 과적합을 방지한다.
- **GGG 약관 제7조(i) & 공식 OAuth API 준수**:
  - **1순위 기본 골든 소스 (리스크 0)**: 정상 플레이 중 캡처한 **블랙박스 캐릭터 시트·툴팁 스냅샷** + GGG 공식 JSON/OAuth API.
  - **GGPK 정적 추출**: PoB·PoEDB·RePoE와 동일한 정적 파일 추출 관행 유지 및 GGG 저작권·출처 명시.
  - **동적 클라이언트 분석(ParkMan) 격리**: 라이브 서버/운영 계정과 철저히 분리하고 승인·로컬 연구 경계를 준수하며, 도구·코드는 절대 배포하지 않고 재현 가능한 수학적 규칙·골든 기대 수치만 저장소에 반영한다.
- **GGG 공식 OAuth 2.1 API 현황 (2026-12 확인)**:
  - 엔드포인트: `/oauth/authorize`, `/oauth/token`, `GET /character[/<realm>]`, `GET /character[/<realm>]/<name>` (스코프 `account:characters`, `account:profile`).
  - 지원 `<realm>`: `pc` (PoE 1 PC), `xbox`, `sony`, **`poe2`** (PoE 2 — 장비·패시브 반환, 인벤토리 미반환).
  - **카카오 렐름**: 글로벌 GGG OAuth API에 별도 `kakao` realm 파라미터는 미지원(글로벌/스팀 GGG 계정 우선 연동, 카카오 유저는 PoB 코드/스냅샷 임포트 보조).

---

## 5. 단계별 실행 로드맵

- **Phase 1 (지금 ~ 6주)**:
  1. 녹색 기준선 복구(`HEAD` 기존 실패 3건 + `Twisted Empyrean` `TypeError`)
  2. 측정 가능성 5상태 단일 계약(`pob_ai/measurability.py`) + `what_if` 케이스별 상태(`per_case_status`) + `sync_upstream.py check` 간극 계기판 + UI 정직 표기(`≥ X, 미반영 n줄`)
  3. `PathOfBuilding-PoE2 v0.25.0` 읽기 전용 호환 비교 & 어댑터 리포트(`pob_ai/docs/POB2_V025_MIGRATION_REPORT.md`)
  4. GGG OAuth 2.1 앱 등록 신청 준비
  5. GGPK → `ModItem`·`Bases`·기존 `Gems` 계산용 데이터 팩 파일럿 + 크래프팅/어픽스 DB + Golden Corpus v1
- **Phase 2 (1 ~ 3개월)**:
  - 패치 영향 리포트("이번 패치가 내 빌드에 준 영향") · 씬(Sin) 실측 + LLM 한국어 코칭(출처/상태 인용 강제) · 서버 계산 큐/할당량/캐시 + 브라우저 WASM Lua 스파이크 · 크래프팅 가능성 탐색 연동
- **Phase 3 (3 ~ 6개월+)**:
  - Golden Corpus 및 실측 지연·보수 비용 지표 기반 조건부 Option B 또는 Partial C 이양
