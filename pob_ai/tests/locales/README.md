# 언어별 인게임 클립보드 표본 (`tests/locales/`)

`item_clipboard_normalizer.py`가 각 게임 언어의 `Ctrl+C`·`Ctrl+Alt+C` 원문을
오판 없이 정규화하거나 명시적으로 차단하는지 실물 표본으로 채점한다.
채점기는 `harness.py`, 게이트 테스트는 `test_locale_fixtures.py`,
언어 판별 계약은 `test_clipboard_language.py`다.

```
python -m pytest pob_ai/tests/locales -q
```

## 폴더와 manifest

| 폴더 | 언어 코드 | 지금의 기대 |
| --- | --- | --- |
| `en/` | `en` | 영문 원문 그대로 통과 (회귀 방지) |
| `ko/` | `ko` | 영문 PoB 문법으로 정확 변환 |
| `ja/` | `ja` | `unsupported_language` 차단 |
| `zh_tw/` | `zh-tw` | `unsupported_language` 차단 (헤더 없는 한자 전용 조각은 `unknown`) |
| `ru/` | `ru` | `unsupported_language` 차단 |

폴더마다 `manifest.json`이 표본을 나열한다.

```json
{
  "folder": "ja",
  "samples": [
    {
      "id": "poe2-rare-ring-advanced-001",
      "game": "poe2",
      "source": "ingame",
      "clipboard": "poe2-rare-ring-advanced-001.txt",
      "english": "poe2-rare-ring-advanced-001.en.txt",
      "expect": {"detectedLang": "ja", "status": "blocked", "blockCategory": "unsupported_language"}
    }
  ]
}
```

- `source`: `ingame`은 게임 클라이언트에서 실제로 복사한 원문, `constructed`는
  공식 라벨로 만든 표본이다. `constructed` 표본의 헤더·속성 라벨은
  `ClientStrings`(`ItemDisplayStringClass`, `ItemDisplayStringRarity`, `Quality`,
  `ItemPopupCorrupted` 등) 실측값이고, 이름·베이스·옵션 줄은 공식 번역이 아닌 자리표시다.
- `expect.status`가 `ok`·`partial`이면 `english`(영문 대응문)가 반드시 있어야 한다.
  `blocked`이면 `blockCategory`를 적고, 헤더 없는 한국어 조각처럼 사유가 있으면
  `reasonCode`도 적는다. 적지 않은 `reasonCode`는 "없어야 함"으로 채점한다.
- `requiresDb: true`: 아이템 DB 번들이 있어야 해석되는 표본. 번들이 없으면 채점하지 않고 건너뛴다.
- 원문 파일은 UTF-8로 그대로 저장한다. 하네스는 CRLF와 공백을 바꾸지 않고 읽는다.

## 채점과 출시 게이트

표본마다 정규화기를 실제로 돌려 다음 중 하나로 판정한다.

| 판정 | 뜻 |
| --- | --- |
| `exact` | 통과를 기대했고, 정규화 결과가 영문 대응문과 같다 |
| `blocked_as_expected` | 차단을 기대했고, 언어·분류·사유까지 같다 |
| `silent_misjudgement` | 차단돼야 할 것이 통과했거나, 통과한 결과가 영문 대응문과 다르다 |
| `false_block` | 통과를 기대했는데 차단됐다 (시끄러운 실패, 정확 일치율을 깎는다) |
| `degraded` | `ok`를 기대했는데 미해석 줄을 알리는 `partial`이 나왔다 (정확 일치율을 깎는다) |
| `wrong_block` | 차단은 됐지만 언어·분류·사유가 다르다 |

비교는 줄바꿈 방식(`\r\n`/`\n`), 줄 끝 공백, 앞뒤 빈 줄만 무시한다.
게이트(계획서 6장): 조용한 오판 0건, 잘못된 차단 0건, 정확 일치율 95% 이상,
미지원 언어 표본 100% `unsupported_language` 차단. Phase 0의 만든 표본은 전부 맞아야 한다.

## 실물 표본 100건 이상 더하기

1. 같은 아이템을 해당 언어 클라이언트와 영문 클라이언트에서 각각 `Ctrl+C`로 복사한다.
   고급 복사(`Ctrl+Alt+C`)는 따로 한 쌍을 더 만든다. 게임 설정의 언어만 바꾸면 된다.
2. 현지어 원문을 `<game>-<종류>-<번호>.txt`, 영문 원문을 같은 이름의 `.en.txt`로 저장한다.
   메모장 등에 붙여 넣어 UTF-8로 저장하고 줄바꿈·공백은 손대지 않는다.
3. 영문 원문을 이 프로젝트의 정규화 결과 형태로 맞춘다. 한국어 표본에서 보듯
   희귀 아이템 이름은 `Rare Item`이 되는 등 서버가 정한 영문 표기가 기준이다.
   손댄 곳은 manifest에 `"note"`로 남긴다.
4. `manifest.json`에 `"source": "ingame"`으로 넣는다. 그 언어의 문법이 아직 없으면
   기대값은 `blocked`·`unsupported_language`이고, 문법이 들어오면 같은 표본의 기대를
   `ok`로 바꿔 영문 대응문과 정확 일치를 채점한다.
5. 종류를 고르게 섞는다: 일반·마법·희귀·고유, 무기·방어구·장신구·주얼·플라스크·호신부,
   룬·소켓, 타락·미러, 착용 불가 경고, 거래소 가격 메모, 헤더 없는 부분 복사와 단일 옵션 줄.
   게임·언어별로 일반 복사와 고급 복사 각각 100건 이상이 목표다.
6. 개인정보: 아이템 원문에는 계정 정보가 없지만, 직접 적은 메모(`Note:`/현지어 메모)는 지운다.
