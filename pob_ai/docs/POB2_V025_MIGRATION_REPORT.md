# PoB2 v0.25.0 승격 검토

## 2026-12-13 로컬 전환 결과

PoB2 `dev`의 [7567f615e](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/commit/7567f615ecad84b2826537bbe2435cc93b764fa3)로 로컬 워커와 Docker·Compose·런북의 리비전을 맞췄다. 이 커밋은 버전 표시가 0.25.0이지만 아래에서 먼저 검토한 정식 태그보다 뒤의 1.0 데이터와 계산 수정까지 포함한다. 이전 체크아웃은 로컬 참조 `refs/pob-ai/rollback/pre-7567f615e`에 보존했다. 같은 `1_0` 버전의 트리 파일이 바뀌었으므로 운영 배포 직후 `/api/tree-assets/*` 캐시를 비워야 한다.

- **저장과 계산** — 기존 브리지와 `54cf4ba6f`에서 만든 세트 I·II·III 및 잠긴 III 빌드를 XML과 공유 코드로 가져와 새 엔진에서 다시 저장하고 원래 엔진에서 복원했다. 장비 프리셋 두 개, III 전용 스킬과 숙련, 종속 노드가 유지됐다. 기본 공격은 보조 장비 조합을 먼저 조회하고 해당 조합이 없을 때 1.0 데이터의 `Any`를 사용한다. 세 세트의 기본 공격 선택 시 힘이 각각 21, 31, 41로 계산됐다.
- **트리** — 노드 ID 5,422개와 레시피 960개의 순서를 대조했다. 변형 노드 15개에 선택지 47개가 있다. Traveller's Wisdom의 추가 선택지는 0.4·0.5에만 있으며 1.0은 기본 속성 세 개를 제공한다. 미리보기 경로에서 부여 스킬이나 속성 잠금이 달라져 단순 계산으로 재현할 수 없으면 `node_delta`로 전체 편집을 평가한다.
- **메커니즘** — Spark의 마나 소모가 30에서 Archmage 적용 후 88, Unleash도 적용하면 132가 됐다. Arcane Archery에서 완드 지능 +100의 기여분은 50, 보너스 20% 감소를 추가하면 40이었다. Trarthan Ingenuity의 수류탄 사용 조건은 동작하지만 마나 플라스크 10충전 소모는 `unsupportedLines`에 남는다.
- **DB** — 기존 클라이언트 전용 젬 153개의 ID가 전부 네이티브 목록에 있다. 젬·신규 젬·접사 수치 오버레이는 비활성화하고 과거 자료는 보존한다. 접사는 ID와 영문 이름, 접두·접미 구분이 같은 경우에만 공식 한국어 이름을 재사용한다.

## 최초 정식 태그 검토 기록

**판정은 후보 유지다.** v0.25.0은 현재 빌드에 필요한 전투 조건과 계산 수정을 제공한다. 다만 현재 브리지는 후보의 네이티브 무기 세트 III 구현을 인식하지 못하고, 이어서 적용하는 기존 소스 패치의 첫 앵커도 후보에서 사라졌다. 승격하려면 먼저 저장 형식과 세트별 계산을 연결하는 어댑터가 필요하다. 이번 검토에서는 두 리비전의 소스와 데이터를 읽어 비교했다. 후보 워커의 실행 결과는 아래 승격 조건에서 확인해야 한다.

## 비교 기준

| 항목 | 현재 핀 | 승격 후보 |
| --- | --- | --- |
| 커밋 | `54cf4ba6f1430d06678a56c94f56837f4b112da2` | `9a094f80853e72e5ca4a71530363dd5ea478dcb0` |
| 매니페스트 | `0.24.0`, 1.0 트리 작업 브랜치에 당시 upstream을 병합한 커밋 | 공식 `v0.25.0` 태그 |
| 공통 조상 이후 고유 커밋 | 3개 | 17개 |

공통 조상은 `b2daddb68760058a2011ce7d49307ce256b8f713`이다. 현재 핀의 Git 트리와 태그의 전체 Git 트리에서 같은 경로의 blob ID를 직접 비교했다. 현재 2,032개 파일과 후보 2,035개 파일 사이에 수정 56개, 추가 3개, 삭제 0개가 있다. 릴리스 노트의 비교 시작점은 정식 v0.24.0이므로, 거기 실린 기능 중 일부는 현재 핀에도 들어 있다. [현재 핀](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/commit/54cf4ba6f1430d06678a56c94f56837f4b112da2) · [후보 트리](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/tree/9a094f80853e72e5ca4a71530363dd5ea478dcb0) · [공식 릴리스 노트](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/releases/tag/v0.25.0)

## 스킬·유니크·메커니즘의 실제 증분

| 영역 | 현재 핀에서 후보로 바뀌는 내용 | 사용자에게 보이는 차이 |
| --- | --- | --- |
| 젬과 스킬 | `src/Data/Gems.lua`가 동일하다. `Data/Skills`에서 바뀐 파일은 `act_int.lua` 하나로, 스킬 ID 157개가 양쪽 모두 같다. Archmage의 비집중 주문 마나 비용 계수가 `ManaCostNoMult`에서 `ManaCostBase`로 바뀐다. | 새 젬 레코드 0개. 기존 Archmage 빌드의 주문 마나 소모는 달라질 수 있다. Empowered Sparks II와 Manifest Weapon의 Talisman 공격은 이미 핀에 있다. [Archmage 수정](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2697) · [Empowered Sparks II](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2690) · [Manifest Weapon](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2676) |
| 유니크와 아이템 | `src/Data/Uniques/`, `src/Data/Bases/`, `src/Data/ModItem.lua`의 blob이 모두 동일하다. Tetzlapokal's Desire의 생명력 재충전, Zerphi's Genesis·Calgyra's Arc·Blood of the Warrior의 관련 모드 지원도 이미 핀에 있다. | 새 유니크 정의 0개. 같은 장비도 변경된 조건 파서나 무기 세트 선택에 따라 결과가 바뀔 수 있다. [유니크 모드](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2678) · [생명력 재충전](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2681) |
| 전투 조건 | Readied, Opening Blow, Stealth와 해제 직후, 주변 Buried Blade 수, 충전 소모·플라스크 사용 시간 문구, 무술 무기 조건, 최대 ES에서 기절·원소 상태 이상·동결 한계치로 가는 문구를 해석한다. | 새 패시브와 아이템의 조건부 줄을 계산에 넣을 수 있다. 설정의 on/off나 개수로 넣은 조건은 실제 발동률 또는 유지율의 검증과 별개다. [전투 상태](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2706) · [플라스크·충전](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2705) · [ES 한계치](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2704) |
| 키스톤과 계산 수정 | Trarthan Ingenuity의 주 무술 무기 수류탄 사용, Arcane Archery의 완드 보너스 `less` 배율, 계산 간 Armour Break 임시 값 격리, Max Hit 평가의 EHP 계산이 들어온다. | Trarthan Ingenuity의 마나 플라스크 충전 소모는 여전히 별도 검증 대상이다. PoE2 발동·흡수, Critical Weakness, Withered, Inevitable Crits, 완전 방어구 파괴 25%는 이미 핀에 있다. [수류탄의 지원 범위](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2698) · [완드 배율](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2703) · [방어구 파괴](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2695) · [Max Hit](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2691) |
| 트리 선택지 | 양쪽 1.0 트리의 숫자 노드 ID 5,422개가 일치한다. 후보는 다중 선택 변형 노드 15개의 옵션을 내보내고 읽는다. Traveller's Wisdom은 속성 이동 노드의 동적 옵션을 읽고 저장할 수 있게 한다. | 실제 트리 버전도 확인해야 한다. 후보의 0.5 노드 `722`에는 기본 세 속성에 Damage·Defences·Cost Efficiency가 추가돼 있다. 같은 후보의 1.0 노드 `722`는 기본 세 속성만 가지며, 1.0 원본 전체에 `unlockedBy`가 없다. 1.0에서의 추가 선택지 지원은 후보 실행으로 확인할 항목이다. [다중 선택 노드](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2711) · [동적 속성 선택](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/1665) · [후보 트리 원본](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/v0.25.0/src/TreeData/1_0/tree.lua) |

## 무기 세트 III 어댑터

1. **부팅 시 구현 선택.** 현재 `pob_ai/engine/lua/poe2_weapon_set3.lua`의 `hasNativeSupport`는 ItemsTab의 `activeWeaponSet`·`ReconcileWeaponSet3`와 SkillsTab의 복수형 메서드를 요구한다. 후보 원본에 세 식별자가 없고, 기존 ItemsTab 변환의 첫 `local swapSlot` 블록은 현재 핀에서 정확히 1회, 후보에서 0회 일치한다. 현재 핀용 변환과 후보용 어댑터를 구분하고, 후보에서는 네이티브 슬롯 생성과 계산 함수를 호출한다. 알 수 없는 소스 조합은 기존처럼 부팅 오류로 드러나야 한다. [무기 세트 III 변경](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2684) · [후보 슬롯명 함수](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/v0.25.0/src/Modules/Common.lua#L604)
2. **장비 프리셋과 XML.** 후보의 단일 상태는 `itemSet.weaponSet`이다. XML 읽기는 `weaponSet`과 구형 `useSecondWeaponSet`을 지원하고 저장은 Items 및 각 ItemSet에 `weaponSet`을 쓴다. 현재 브리지는 III 활성 상태를 `activeWeaponSet="3"`으로 저장하고 `useThirdWeaponSet`도 읽는다. 어댑터가 입력 경계에서 세 형식을 해석해 네이티브 숫자 값 하나에 연결하고, 기존 XML·공유 코드 왕복 및 롤백 읽기를 보장해야 한다. 후보의 세트 수는 `AdditionalWeaponSet` 플래그 또는 이미 선택된 III를 보지만, 현재 앱은 Manifold Master(`50042`) 환불 시 I로 전환하고 III 선택을 보관한다. 저장된 숫자 하나로 잠금이 풀리지 않는지 검증한다. [후보 XML 읽기](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/v0.25.0/src/Classes/ItemsTab.lua#L85) · [저장](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/v0.25.0/src/Classes/ItemsTab.lua#L1352) · [세트 수](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/v0.25.0/src/Classes/ItemsTab.lua#L1603)
3. **스킬과 패시브.** 후보의 `GetSocketGroupWeaponSet(group)`은 한 세트를 고르고 `set1/2/3`은 그룹 설정을 보관한다. 앱은 `configured`, `effective`, `active`, `locked`, `inactiveReason`을 함께 노출한다. 장비 부여 스킬은 원래 슬롯을 따라야 하며, 잠긴 III 전용 그룹은 다시 열 때까지 계산에서 빠져야 한다. 후보 `CountAllocNodes()`의 7번째 값은 III 사용량이다. 앱이 소유한 세트별 무료 숙련, 포인트 예산, 잠긴 분기·주얼의 보관과 복원, `tree.nodes`의 `dormantWeaponSets`도 어댑터 계약에 포함한다. [후보 스킬 선택](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/v0.25.0/src/Classes/SkillsTab.lua#L1419) · [패시브 포인트 집계](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/v0.25.0/src/Classes/PassiveSpec.lua#L1138)
4. **계산 경로.** 후보 `CalcSetup`은 현재 세트와 다른 보조 스킬에 별도 `weaponSetEnvs`를 만들고, 명시한 `override.weaponSet`을 받는다. PR 작성자는 Calcs 탭이 세트를 반영하지 않는 기존 제약을 보고했다. 브리지에서의 영향은 후보 워커를 실행해 확인해야 한다. MAIN, CALCULATOR, CALCS 각각에서 I·II·III에 서로 다른 장비 수치를 넣고 실제 적용 결과를 대조한다. 이어서 주 스킬, 장비 부여 스킬, 보조 버프, FullDPS, `what_if`와 `node_delta`가 같은 빌드 상태를 계산하는지 본다. [후보 계산 문맥](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/v0.25.0/src/Modules/CalcSetup.lua#L2550) · [Calcs 제약을 기록한 PR](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2684)

## 1.0 트리에서 유지할 보정

`src/TreeData/1_0/tree.lua`의 숫자 노드 ID별로 원본 필드를 읽고, `pob_ai/engine/lua/data/poe2_1_0.lua`와 비교했다. 아래 개수는 보정 적용 전 원본 값이다. [태그의 1.0 트리](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/v0.25.0/src/TreeData/1_0/tree.lua) · [GGG 1.0 트리 내보내기](https://github.com/grindinggear/poe2-skilltree-export/tree/73854d1d3484e99dac5a4f82f3b6e0ab9ee45c18)

| 필드 | 현재 핀 | 후보 | 브리지 보정 | 후보에서의 처리 |
| --- | ---: | ---: | ---: | --- |
| `recipe` | 0 | 0 | 960 | 960개 대상 ID가 후보에도 있다. GGG 레시피와 증류 재료의 순서를 유지하고 실제 목걸이 인챈트 결과를 확인한다. |
| `applyToArmour` | 0 | 0 | 12 | 12개 대상 ID가 후보에도 있다. 기존 보정을 유지하고 Smith의 연결된 방어구 노드 효과를 재검증한다. |
| `sinister` | 0 | 6 | 6 | 후보의 ID와 값이 보정의 6개와 모두 일치한다. 후보에서는 네이티브 값을 쓴다. |

일치한 `sinister` ID는 `3367, 11184, 23960, 26178, 39087, 62152`이며 모두 `true`다. 현재 보정 로더는 필드를 가진 네이티브 노드가 하나라도 있으면 그 필드의 보정을 통째로 건너뛴다. 후보에서는 이 여섯 개가 정확히 일치한다. 이후 핀에서는 ID별 누락·값 차이를 다시 비교하고 명시적 `false`도 보존한다. `applyToArmour`와 기존 `sinister` 보정은 생성기가 보관된 0.5 데이터의 이름·효과·종류를 대조한 결과다. [후보의 sinister 추출 변경](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2707)

## 승격 전 통과 조건

- [ ] **리비전과 부팅.** 격리된 후보에서 `POB2_REPO_ROOT`와 테스트 워커가 여는 경로의 HEAD가 모두 `9a094f80853e72e5ca4a71530363dd5ea478dcb0`인지 확인한다. 후보 어댑터로 PoE2 워커가 기동해야 한다.
- [ ] **저장 호환성.** 기존 I/II 빌드, III 활성 빌드와 III가 잠긴 빌드를 각각 XML·공유 코드로 가져와 다시 저장하고 재시작한다. 선택 세트, 종속 분기·주얼, 장비 프리셋, 스킬 그룹과 포인트가 보존돼야 한다. 후보가 쓴 저장본도 롤백 대상 리더에서 검증한다. 형식 변환이 필요하면 그 변환을 실제 저장 경로에 포함한다.
- [ ] **실제 계산과 예측.** 세 세트의 물리 장비를 바꿔 각 세트 고유 스탯, 보조 스킬 기여와 FullDPS를 확인한다. Manifold Master와 Consideration의 할당·환불, 잠금·해제와 실행 취소, 새 그룹 활성화 전후를 실제 편집과 대조한다. 혼합 `what_if`에서 성공 수치와 거절 사유를 확인한다.
- [ ] **트리와 데이터.** 1.0 숫자 ID, 세 필드의 값, 레시피 순서와 실제 장착·계산을 대조한다. 0.4/0.5 보관 트리, 다중 선택 변형, Traveller's Wisdom 1.0 옵션, Archmage 비용, Arcane Archery 배율, Trarthan Ingenuity의 미검증 비용을 별도로 확인한다.
- [ ] **소비자와 번들.** 동일 빌드를 웹에서 열어 장비·스킬·트리 표시, 검색·진단·추천 결과까지 대조한다. 젬·유니크 레코드 증분이 0인 만큼, 버전 도달만으로 1.0 클라이언트 오버레이를 퇴역시켜 목록이 줄지 않는지 확인한다. 승격 시 워커, Docker/Compose 핀과 배포 DB 번들의 `sourceRevision`을 검증한 SHA로 맞춘다.

후보에서 실행할 기존 회귀 테스트는 다음과 같다. 먼저 위 경로와 커밋을 확인한 환경에서 실행한다. 이 목록 외의 새 메커니즘과 양방향 저장 호환성은 위 통과 조건에 맞는 빌드가 필요하다.

```powershell
git -C $env:POB2_REPO_ROOT rev-parse HEAD
python -m pytest -q pob_ai/tests/test_poe2_weapon_set3.py pob_ai/tests/test_poe2_tree_versions.py pob_ai/tests/test_poe2_weapon_set3_consumers.py pob_ai/tests/test_web_weapon_set3.py
```
