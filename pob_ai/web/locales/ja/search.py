"""일본어 검색 키 정규화.

프론트엔드 `ui/src/locales/ja/search.ts`와 같은 규칙이며, 두 쪽 테스트가
`tests/locales/ja/search_vectors.json`의 같은 벡터를 검증한다.

1. NFKC: 전각 영숫자·기호 → 반각, 반각 가타카나 → 전각(탁점 합성 포함).
2. 소문자화(`str.lower`, JS `toLowerCase`와 같은 결과를 위해 casefold는 쓰지 않는다).
3. 가타카나 → 히라가나 (U+30A1–U+30F6, 반복 부호 U+30FD·U+30FE).
   작은 가나와 장음 부호 U+30FC는 뜻이 달라 그대로 둔다.
4. 가운뎃점 U+30FB는 공백으로, 연속 공백은 하나로, 앞뒤 공백은 제거한다.
5. 일본어 문자 사이의 공백은 지운다(`ウィル・オ・ウィスプ`와 `ウィルオウィスプ`가 같다).
"""

from __future__ import annotations

import re
import unicodedata

_KATAKANA_FIRST = "ァ"
_KATAKANA_LAST = "ヶ"
_KANA_OFFSET = ord("ァ") - ord("ぁ")
_ITERATION_MARKS = {"ヽ": "ゝ", "ヾ": "ゞ"}
# 히라가나·가타카나 블록, CJK 통합 한자(확장 A·호환 포함), 々·〆.
_JAPANESE = "[぀-ヿ㐀-䶿一-鿿豈-﫿々〆]"
_SPACE_BETWEEN_JAPANESE = re.compile(f"(?<={_JAPANESE}) (?={_JAPANESE})")


def to_hiragana(text: str) -> str:
    return "".join(
        chr(ord(c) - _KANA_OFFSET)
        if _KATAKANA_FIRST <= c <= _KATAKANA_LAST
        else _ITERATION_MARKS.get(c, c)
        for c in text
    )


def normalize_search(text: str) -> str:
    folded = to_hiragana(unicodedata.normalize("NFKC", text).lower())
    spaced = " ".join(folded.replace("・", " ").split())
    return _SPACE_BETWEEN_JAPANESE.sub("", spaced)
