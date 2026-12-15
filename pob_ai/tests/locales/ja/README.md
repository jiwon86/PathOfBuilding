# 일본어 표본 (`ja`)

공식 헤더(`ClientStrings` 실측): `アイテムクラス` / `レアリティ`. 판별은 이 헤더 또는
가나 문자로 한다.

## 두 묶음

| 위치 | 채점 | 기대 |
| --- | --- | --- |
| `manifest.json` | `test_locale_fixtures.py` (레지스트리 정책 그대로) | ja가 `internal`인 동안 모두 `unsupported_language` 차단 |
| `fixtures/manifest.json` | `test_release_gate.py` (ja를 켠 정규화기) | 영문 대응문과 정확 일치, 또는 적은 분류로 명시 차단 |

`fixtures/`는 같은 하네스 형식(`load_samples("fixtures", LOCALES_DIR / "ja")`)이다.
지금 표본은 모두 `constructed`다. 일본어 원문과 영문 대응문을 서버 전용 클립보드 사전과
`poe2-ja` 웹 사전의 실측 이름·옵션 문장에서 각각 만들었고, 정규화기 출력을 베끼지 않았다.
희귀 아이템 이름과 수치만 지어낸 값이다. 일반 장비 전 부위(반지·목걸이·허리띠·투구·갑옷·
장갑·장화·한손/양손 무기·활·방패류·집중구·화살통·셉터), 고유·룬포지 베이스 변형,
룬·絆, 고급 복사, 착용 불가 경고, 동명이인을 담는다. 레지스트리 정책으로 돌리면 이
표본도 모두 `unsupported_language`로 막혀야 한다(잠금 확인).

## 출시 게이트 (`test_release_gate.py`, 계획서 6장)

늘 지켜야 하는 것:
- ja 사전의 원천은 `ggg-cdn`·`pob2`뿐이고 한국어 사전의 원천과 겹치지 않는다. 한글 0자.
- 백엔드 일본어 팩은 표준 라이브러리, 팩 계약(`..base`), 자기 모듈만 import한다.
  프론트 일본어 팩은 다른 언어 팩을 import하지 않는다.
- 검색 정규화는 두 게임 ja 사전 문자열 전부에서 백엔드와 프론트가 같다.
- `fixtures/`의 구성 표본은 전부 정답이다. 실물은 조용히 틀리지 않고, 차단을 기대한
  실물은 기대대로 막힌다.
- PoE 2 DB의 ja 번역 비율이 하한 아래로 떨어지지 않는다. 번역 판정은 SSR(`db_seo.py`)과
  같다: 일본어 문자가 있고, 영문과 다르고, `{0}` 같은 틀이 남지 않은 이름만 번역으로 센다.
  패시브는 노드 ID(변형이면 variantId)로 찾되 영문이 같을 때만 쓴다. 사전은 DB와 같은
  트리 버전이어야 한다. 두 범위를 따로 센다.
  - `dictionary`: DB의 모든 영문 이름(아이템은 고유·베이스·숨은 베이스, 패시브는 이름 있는 노드).
  - `indexed`: SSR이 색인하는 페이지. 게이트가 번역으로 센 페이지와 사이트맵의 일본어 대체
    링크가 붙은 페이지가 같아야 한다.

출시를 막는 것(남아 있으면 레지스트리가 ja를 `internal`, 모든 기능 `False`로 잠가 둔다):
- PoE 2 실물 게이트. 모수는 지원 대상(기대가 차단이 아닌) 고유 실물 EN/JA 쌍이다.
  같은 아이템을 여러 번 복사해도 한 쌍이다. 100쌍 이상, 정확 일치 95% 이상, 조용한 오판 0.
  지금 0쌍이다. 미지원·명시 차단을 기대한 실물은 모수에서 빼고 따로 확인한다.
- 두 범위의 번역 공백. 영문 하나에 일본어가 여럿인 이름(웹 사전이 하나를 고를 수 없다)은
  따로 센다.

## 실물 표본 더하기 (2-pass 수집기 CLI)

실물 표본 100쌍은 `pob_ai/scripts/collect_ja_ingame_samples.py`로 게임 언어 전환 **1회**만으로 수집할 수 있다:

```powershell
# 0) 현재 수집 현황 및 부족한 부위 확인
python pob_ai/scripts/collect_ja_ingame_samples.py --status

# 1) Pass 1: PoE 2를 일본어(日本語)로 두고 보관함·장비 아이템마다 Ctrl+C / Ctrl+Alt+C 복사
python pob_ai/scripts/collect_ja_ingame_samples.py --phase ja

# 2) PoE 2 게임 설정에서 언어를 English로 1회 전환

# 3) Pass 2: 안내되는 순서대로 같은 아이템을 같은 모드(Ctrl+C / Ctrl+Alt+C)로 복사해 자동 짝짓기·등록
python pob_ai/scripts/collect_ja_ingame_samples.py --phase en
```

파일 1쌍 직접 등록(`--import-pair ja.txt en.txt`)과 차단 기대 실물 등록(`--import-blocked ja.txt --expect-blocked unrecognized_base`)도 지원한다.

### 정답 대응문(`.en.txt`) 결정 규칙 및 무결성 원칙

수집기의 `format_en_reference`는 **절대 `ItemClipboardNormalizer` 출력을 정답으로 복사하지 않는다.**
실제 영문 클라이언트 복사 원문에 아래 문서화된 정적 규칙만 적용한다:

1. 말미 개인 보관함 메모(`Note:` / `メモ:` / `メモ：`) 제거 (중간 메모 차단 표본은 `メモ: redacted`로 마스킹).
2. `Rarity:` 직후 `--------` + 착용 불가 경고(`You cannot use this item...`) 블록 제거, 본문 안내 문구(착용 불가·화살통·주얼) 제거.
3. `Rarity: Rare`의 무작위 희귀 이름 줄을 `Rare Item`으로 치환.
4. `Rarity: Unique`의 정적 `unique_flavour` 사전(`lookup_unique_flavour`)과 완전 일치하는 말미 플레이버 텍스트 제거.
5. **영문 동명 베이스 `Base Type Id:` 부여**: PoB에 동일 영문 이름 베이스가 2개 이상(`levelReq != None`)일 때, 실제 영문 클라이언트 복사에는 `Base Type Id:` 줄이 없으므로 정적 `poe2-ja-clipboard.json.gz` `baseCandidates`에서 일본어 베이스명(+요구 레벨)으로 유일하게 확정되는 경우에 한해 베이스 줄 바로 아래에 `Base Type Id: <id>` 1줄을 추가한다.
6. **차이(diff) 처리 원칙**: 등록 직후 `harness.judge` 채점에서 `exact`가 아닌 표본이 나오더라도 **`.en.txt`를 정규화기 출력 쪽으로 고치거나 diff 표본을 삭제하지 않는다(선택 편향 금지).** 정규화기 결함을 수정하거나 위 기준 규칙을 검토한다.
7. 실물은 `fixtures/manifest.json`에 `"source": "ingame"`으로 넣는다(상위 `ja/manifest.json`에 두면 게이트가 막는다). 실물을 추가하면 `test_release_gate.py`의 `test_no_ingame_samples_are_counted_yet`을 함께 갱신한다.
