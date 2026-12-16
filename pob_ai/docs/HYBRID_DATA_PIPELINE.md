# POB AGENT — 하이브리드 데이터 · GGPK 마이닝 · DB 운영 기준서

> **단일 기준(Single Source of Truth)**: PoE 1 · PoE 2 게임 패치 대응, 로컬 클라이언트 GGPK 마이닝, 정적 DB 번들, 버전별 변경 이력, 업스트림 PoB 동기화를 수행하는 모든 에이전트(Antigravity · Codex · Claude)와 운영자는 이 문서를 기준으로 작업한다. 임의의 일회성 추출 스크립트를 새로 만들거나 중복 로더를 작성하지 않는다.

---

## 1. 2단 하이브리드 아키텍처

Path of Building 업스트림 업데이트는 게임 패치보다 며칠~몇 주 늦을 수 있다. POB Agent는 이를 해결하기 위해 **공식 PoB 베이스**와 **실시간 GGPK 클라이언트 오버레이**를 분리해 운영한다.

| 레이어 | 소유 데이터·책임 | 갱신 시점 | 대표 진입점 |
| :--- | :--- | :--- | :--- |
| **Base Layer (공식 PoB 엔진)** | 빌드 DPS/EHP 실측 계산, 정식 버전 스냅샷(`db_history/{game}/`), 기본 DB 인덱스·툴팁 | 공식 PoB 1·PoB 2 릴리즈 시 | `pob_ai/scripts/sync_upstream.py` |
| **Overlay Layer (GGPK 실시간 마이닝)** | 공식 한국어 사전(`i18n/`), 고유 서사(`unique_flavour.json.gz`), 키워드, 클라이언트 젬 실측 비교(`client_gems_*.json.gz`), 향후 `--overlay-dir` 확장 | **GGG 클라이언트 패치 당일 즉시** | `pob_ai/scripts/sync_client_data.py` |

```text
[로컬 PoE1/PoE2 Content.ggpk · Bundles2]
        │  sync_client_data.py (ggpk_runtime.py + ggpk/lib.mjs)
        ▼
  ┌───────────────────────────────────────────────────────────┐
  │ Overlay 산출물 (Git 추적)                                  │
  │  • pob_ai/web/data/i18n/{poe1,poe2}-*.json.gz + manifest  │
  │  • pob_ai/web/data/unique_flavour.json.gz                 │
  │  • pob_ai/web/data/db_history/poe2/client_gems_*.json.gz  │
  └──────────────────────────┬────────────────────────────────┘
                             │  (overlayPolicy 자동 승격 판정)
                             ▼
[공식 PoB1/PoB2 체크아웃] ──▶ build_db_bundle.py ──▶ 정적 DB 번들 (워커 점유 0)
  (POE2_REVISION 고정)       (Lua db.lua +          • index / items / gems / socketables .json.gz
                              db_history.py)        • details.sqlite (단건 조회 전용)
                                                    • history.json.gz + diff-names-ko.json.gz + tree-layout.json.gz
```

---

## 2. 스크립트 · 모듈 소유권 맵 (중복 작성 금지)

| 파일 | 역할 및 소유 책임 | 비고 |
| :--- | :--- | :--- |
| `pob_ai/scripts/ggpk/lib.mjs` | **Node GGPK 공용 코어** (`GgpkBundleLoader`, `DiskBundleLoader`, `SchemaMismatchError`, `buildHeaders`, `.datc64`/`.csd` 공통 파서) | 신규 Node 추출기는 반드시 이 코어를 import |
| `pob_ai/scripts/ggpk_extract.mjs` | GGPK → 한/영 사전·노드·키워드·플레이버·`.csd` 추출기 | `ggpk/lib.mjs` 사용 |
| `pob_ai/scripts/ggpk_gems_extract.mjs` | GGPK → PoE 2 스킬/보조 젬·레벨·`GrantedEffectQualityStats`(`Stats`/`AltStats`) 구조 추출기 | `ggpk/lib.mjs` 사용 |
| `pob_ai/scripts/ggpk_runtime.py` | **Python GGPK 공용 런타임** (클라이언트 아카이브 탐색, `pob_ai/out/ggpk-extractor/` 부트스트랩, `schema.min.json` 갱신, 원자적 JSON/gzip 쓰기) | 신규 Python 마이닝 스크립트는 반드시 이 모듈을 import |
| `pob_ai/scripts/sync_client_data.py` | **클라이언트 패치 통합 단일 진입점 CLI** (`i18n` → `gems` 순차 실행, `clientOnlyGems` 감사 리포트) | 패치 당일 기본 실행 명령 |
| `pob_ai/scripts/sync_client_i18n.py` | 한국어 사전·키워드·플레이버·`mt_cache_ko.json` 감사/동기화 하위 CLI | `sync_client_data.py`가 호출 |
| `pob_ai/scripts/sync_client_gems.py` | PoE 2 클라이언트 젬 vs PoB 0.5 기준 실측 비교 및 `client_gems_*.json.gz` 생성 하위 CLI | `sync_client_data.py`가 호출 |
| `pob_ai/scripts/sync_client_granted_skills.py` | PoE 2 트리·아이템 부여 스킬의 효과, 표시명, 번역 및 부여 근거를 별도 팩으로 추출 | 1.0 원본 지문을 확인하는 독립 CLI |
| `pob_ai/scripts/sync_client_icons.py` | DB의 ID와 스킬명·별칭을 클라이언트 이미지에 연결하고 게임별 ZIP 생성 | 아이콘을 포함해 빌드한 DB 사용 |
| `pob_ai/scripts/sync_upstream.py` | **업스트림 PoB 1/2 통합 동기화 CLI** (병합, `POE2_REVISION` 일괄 고정, i18n 갱신, 오버레이 상태 점검, 선택적 `--capture-history`, 호환성 게이트, 배포) | PoB 릴리즈 당일 기본 실행 명령 |
| `pob_ai/web/build_db_bundle.py` | 정적 DB 번들(`index`, `details.sqlite`, `history`, `tree-layout`) 빌더 + `overlayPolicy` 자동 승격 + `--overlay-dir` 결합 | Docker 빌드 시 자동 실행 |
| `pob_ai/web/db_history.py` | 버전 스냅샷 투영(`project_snapshot`)·보관(`capture_snapshot`)·PoB 변형 이력(`pob_variant_history`) | 불변 스냅샷 아카이브 관리 |
| `pob_ai/web/db_diff.py` | 스냅샷 간 버프/너프/조정 극성 판정 순수 함수 | 오판보다 `adjusted` 우선 |
| `pob_ai/scripts/backfill_db_history.py` | 과거 PoB 2 릴리즈 태그(`v0.5.0`~`v0.24.0`) 소급 스냅샷 백필 CLI | 원본 체크아웃 무수정(`git archive`) |
| `pob_ai/engine/lua/gem_tooltip.lua` | 네이티브 젬 툴팁 생성기 (`qualityStats` + PoE 2 `altQualityStats`) | Lua 탭 들여쓰기 준수 |
| `pob_ai/engine/lua/commands/db.lua` | DB 전용 Lua 내보내기(`db.export_items`, `db.export_gems`, `db.export_socketables`) | 빈 빌드에서도 PoE 2 `altQualityStats` 포함 |

---

## 3. 핵심 데이터 계약

### 3.1 오버레이 자동 승격 정책 (`overlayPolicy`)
`pob_ai/web/data/db_history/{game}/client_gems_*.json.gz` 최상위에는 자동 승격(비활성화) 메타데이터를 기록한다.

```json
"overlayPolicy": {
  "basePobRevision": "54cf4ba6f1430d06678a56c94f56837f4b112da2",
  "basePobVersion": "0.24.0",
  "targetGameVersion": "1.0.0",
  "retiresAtPobVersion": "0.25.0"
}
```

- **활성 조건**: 현재 PoB 버전이 `basePobVersion` 이하이고 `retiresAtPobVersion` 미만일 때 오버레이가 자동 적용된다.
- **자동 승격(비활성화) 조건**: 공식 PoB가 `retiresAtPobVersion` 이상이 되거나 `basePobVersion`을 초과하면, `build_db_bundle.py`는 **파일이 남아 있더라도 오버레이를 자동 건너뛰고** `manifest.json`의 `retiredOverlays`에 사유를 기록한다. 이로써 수동 삭제 누락 시 발생하는 1.0 이력 이중 표기·`PoE2 0.5` 오라벨링을 원천 차단한다.
- **리비전 드리프트 경고**: 같은 `basePobVersion` 안에서 `sourceRevision`만 바뀐 경우 경고 로그와 `sync_upstream.py check`의 `stale_revision` 상태로 재검증을 안내한다.
- **Docker 빌드 리비전 연동**: Docker 이미지 빌드(`/opt/poe2`에 `.git` 없음)에서도 `build_db_bundle.py`는 `POE2_REVISION` 환경변수를 `sourceRevision`으로 읽어 정책 판정 일관성을 유지한다.

### 3.2 젬 퀄리티 및 젬링 리저네어 추가 퀄리티 (`altQualityStats`)
PoE 2 액티브 스킬 젬은 일반 퀄리티 효과와 **젬링 리저네어(Gemling Legionnaire)** 전직 전용 추가 퀄리티 효과(`GemlingQuality` 플래그, GGPK `GrantedEffectQualityStats.AltStats`)를 함께 가진다.

- **엔진/툴팁 스키마 (`GemTooltipData`)**:
  - `qualityStats?: GemTooltipStatLine[]` — 일반 20% 퀄리티 추가 효과
  - `altQualityStats?: GemTooltipStatLine[]` — PoE 2 젬링 리저네어 20% 추가 퀄리티 효과(`altQuality: true`)
- **빌드 모드 vs DB 모드 분리**:
  - **빌드 계산 모드**(`gem_tooltip.lua` `M.describe`): 활성 빌드에 `GemlingQuality` 플래그가 있을 때만 실제 `statSets` 수치 계산에 반영하고 `altQualityStats`를 표시한다.
  - **DB · 젬 미리보기 모드**(`db.lua` `db.export_gems`, `gem_tooltip.lua` `M.preview`): 빈 빌드에서도 `{ includeAltQualityPreview = true }`로 항상 `altQualityStats`를 포함하여 DB 사용자가 전 젬의 젬링 추가 퀄리티를 즉시 확인할 수 있게 한다.
- **UI 렌더링 (`PoeTooltip.tsx`)**: `qualityStats` 아래에 별도 섹션(`젬링 리저네어 퀄리티 추가 효과 (20% 기준)`)으로 분리해 `mod-enchant` 스타일로 표시하고, `useAutoTempTranslate` 공식 한글 매칭·임시번역 대상에 함께 포함한다.
- **스냅샷·변경 이력**:
  - `db_history.py`는 `lines["quality"]`와 `lines["altQuality"]`를 분리 저장한다.
  - `sync_client_gems.py`는 1.0.0 클라이언트 `AltStats`/`AltStatValuesPermille` 변경분을 `field: "altQuality.<statId>"` + `ko` 공식 한글 문장으로 기록하고, `DbChanges.tsx`가 장비 변경 이력과 동일한 형식으로 표시한다.

---

### 3.3 DB 전용 부여 스킬과 아이콘

PoE 1은 `db.export_gems`에서 `data.skills`의 비보조 부여 스킬을 보강한다. PoE 2는 트리 버전이 일치하는 `client_granted_skills_*.json.gz`를 읽고 PoB가 같은 이름이나 ID를 내보내면 해당 항목을 건너뛴다. 양쪽 모두 DB 전용 상세에 `skillOnly`를 표시해 젬 출시 스냅샷에서 제외한다. 기존 젬의 부여명은 `lookupAliases`로만 연결한다.

진 명령의 소모량과 시전 시간은 플레이어의 `effectId`에서, 설명과 그림은 진이 사용하는 `iconEffectId`에서 가져온다. 검토한 1.0 원본에서 다시 생성할 때는 아래 순서로 실행한다. 원본 지문이 바뀌면 먼저 테이블과 부여 근거를 대조한다.

```powershell
python -m pob_ai.scripts.sync_client_granted_skills
python -m pob_ai.web.build_db_bundle --out pob_ai/out/db --games poe1 poe2
python -m pob_ai.scripts.sync_client_icons --game poe1 --bundle-dir pob_ai/out/db
python -m pob_ai.scripts.sync_client_icons --game poe2 --bundle-dir pob_ai/out/db
python -m pob_ai.web.build_db_bundle --out pob_ai/out/db --games poe1 poe2 --fail-on-missing-icons
```

## 4. 시나리오별 표준 운영 플레이북

### 시나리오 A — GGG 클라이언트 패치 당일 (PoB 미업데이트)
로컬 PC의 PoE 2(또는 PoE 1) 클라이언트가 최신 패치로 업데이트된 직후 실행한다.

```powershell
# 1) 현재 클라이언트 아카이브 · i18n · 젬 차이 · PoB 미등록 신규 젬(clientOnlyGems) 사전 점검
python pob_ai/scripts/sync_client_data.py check --game poe2 --json

# 2) GGPK 추출 → 한국어 번들/키워드/플레이버 갱신 → 젬 실측 오버레이 갱신 (단일 명령)
#    (필요 시 POB_GEM_BASELINE_DIR에 직전 PoB 기준 번들 경로 지정)
python pob_ai/scripts/sync_client_data.py sync --game poe2 --force-extract --json

# 3) 로컬 정적 DB 번들 재빌드
python -m pob_ai.web.build_db_bundle --out pob_ai/out/db --games poe2

# 4) 검증 (마이닝·i18n·DB·UI)
python -m pytest pob_ai/tests/test_ggpk_mining.py pob_ai/tests/test_sync_client_i18n.py pob_ai/tests/test_sync_client_gems.py pob_ai/tests/test_web_db.py pob_ai/tests/test_web_db_history.py -q
python -m ruff check pob_ai/scripts pob_ai/web
python -m ruff format --check pob_ai/scripts pob_ai/web
```

- `sync_client_data.py` 결과의 `actionRequired`에 신규 PoB Config 라벨이나 UI 포맷 예외가 있으면 `pob_ai/web/config_korean_text.py` 또는 `pob_ai/web/ui/src/gameI18n.tsx`만 보완한다.
- 이상 없으면 커밋 후 `.\pob_ai\scripts\deploy_prod.ps1`로 운영 배포한다.

### 시나리오 B — 공식 PoB 1.0.0 / 정식 버전 릴리즈 당일
업스트림 `PathOfBuildingCommunity/PathOfBuilding-PoE2`(또는 PoB 1)에 정식 패치가 올라온 날 실행한다.

```powershell
# 1) 업스트림 최신 커밋 · 트리 버전 · 신규 직업 · POE2_REVISION · 클라이언트 오버레이 승격 상태 조회
python pob_ai/scripts/sync_upstream.py check

# 2) 업스트림 동기화 + POE2_REVISION 일괄 고정 + i18n 갱신 + DB 스냅샷 캡처 + 호환성 게이트
python pob_ai/scripts/sync_upstream.py sync --capture-history
```

3. **임시 선행 반영물 정리 점검**:
   - `sync_upstream.py` 출력 또는 `pob_ai/out/db/poe2/manifest.json`의 `retiredOverlays`에서 `client_gems_1_0.json.gz`가 **자동 승격(비활성화)** 되었는지 확인한다.
   - 공식 PoB2 1.0.0이 모든 1.0 젬을 흡수했다면 더 이상 쓰지 않는 `pob_ai/web/data/db_history/poe2/client_gems_1_0.json.gz` 파일을 저장소에서 정리(삭제)한다.
   - 트리만 1.0이었던 임시 프리뷰 스냅샷 `poe2-0.24.0-1_0`을 `0.5 → 공식 1.0` 단일 비교로 깔끔하게 통합하려면, `manifest.json`에서 `poe2-0.24.0-1_0`을 제거한 뒤 `--capture-history`로 공식 1.0 스냅샷을 재기록한다.
4. **트리 캐시 점검 및 배포**:
   - `sync_upstream.py`가 **동일 `treeVersion` 내 `TreeData` 변경** 경고를 출력하면, `.\pob_ai\scripts\deploy_prod.ps1` 배포 직후 Cloudflare에서 `/api/tree-assets/*` 캐시를 퍼지한다.

### 시나리오 C — 에이전트 절대 금지 규칙 (혼선 방지)
1. **업스트림 무수정**: `src/`, `runtime/`, `spec/`, `pob_ai/out/PathOfBuilding-PoE2/` 파일을 직접 수정하지 않는다.
2. **마이닝 코드 중복 금지**: 새 `.ggpk` / `Bundles2` / `.datc64` / `.csd` 파서를 별도 스크립트에 복붙하지 말고 `pob_ai/scripts/ggpk/lib.mjs`와 `pob_ai/scripts/ggpk_runtime.py`를 확장한다.
3. **용어 통일**: 사용자 노출 UI·API·안내 문구에는 `"도감"` 대신 항상 **`"DB"`**를 사용한다.
4. **Fail-Loud 유지**: 스키마 행 너비 불일치, 아카이브 누락, 잘못된 `overlayPolicy`, 누락된 번역 소스를 조용히 무시하거나 임시 번역 캐시(`mt_cache_ko.json`)로 덮지 않는다.
5. **POE2_REVISION 단일 기준**: `POE2_REVISION`은 `docker-compose.yml` · `pob_ai/web/Dockerfile` · `pob_ai/docs/BETA_LAUNCH_RUNBOOK.md` 3곳이 항상 일치해야 하며 수동 편집 대신 `sync_upstream.py`로 갱신한다.

---

## 5. 필수 검증 게이트

| 변경 범위 | 실행 명령 |
| :--- | :--- |
| GGPK 마이닝 · i18n · 젬 오버레이 | `python -m pytest pob_ai/tests/test_ggpk_mining.py pob_ai/tests/test_sync_client_i18n.py pob_ai/tests/test_sync_client_gems.py -q` |
| Lua 젬 툴팁 · DB 번들 · 이력 · 오버레이 승격 | `python -m pytest pob_ai/tests/engine/test_skill_gem_tooltips.py pob_ai/tests/test_web_db.py pob_ai/tests/test_web_db_history.py -q` |
| 업스트림 동기화 CLI | `python -m pytest pob_ai/tests/test_sync_upstream.py -q` |
| Python 정적 검사 | `python -m ruff check pob_ai` 및 `python -m ruff format --check pob_ai` |
| 프론트엔드 타입체크 · 빌드 | `pob_ai/web/ui`에서 `npm run build` |
