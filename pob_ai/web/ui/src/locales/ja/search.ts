// 일본어(ja) 검색 정규화 — 백엔드 pob_ai/web/locales/ja/search.py 및 공유 벡터(search_vectors.json)와 100% 동일 규칙.
// 다른 언어팩(locales/<lang>/)을 직접 import하지 않는다.

const JA_CHAR_CLASS = "[\\u3040-\\u30FF\\u3400-\\u4DBF\\u4E00-\\u9FFF\\uF900-\\uFAFF\\u3005\\u3006]";
const SPACE_BETWEEN_JA_RE = new RegExp(`(?<=${JA_CHAR_CLASS}) (?=${JA_CHAR_CLASS})`, "g");

/**
 * 일본어 DB·자동완성 검색용 정규화 키를 생성한다.
 * 1) NFKC (전각 영숫자·기호→반각, 반각 가타카나→전각, 탁점·반탁점 합성)
 * 2) 소문자화 (toLowerCase = Python str.lower)
 * 3) 가타카나(U+30A1..U+30F6)→히라가나(U+3041..U+3096), 반복 부호(U+30FD..U+30FE)→(U+309D..U+309E)
 * 4) 가운뎃점(U+30FB)→공백, 연속 공백 축약, 앞뒤 제거
 * 5) 일본어 문자(가나·한자·々〆) 사이 공백만 제거(라틴 단어·숫자·기호 경계 공백은 유지)
 */
export function normalizeJaSearchKey(text: string): string {
  if (!text) return "";
  const lowered = text.normalize("NFKC").toLowerCase();
  let folded = "";
  for (let i = 0; i < lowered.length; i++) {
    const code = lowered.charCodeAt(i);
    if ((code >= 0x30a1 && code <= 0x30f6) || code === 0x30fd || code === 0x30fe) {
      folded += String.fromCharCode(code - 0x60);
    } else if (code === 0x30fb) {
      folded += " ";
    } else {
      folded += lowered[i];
    }
  }
  const collapsed = folded.replace(/\s+/g, " ").trim();
  return collapsed.replace(SPACE_BETWEEN_JA_RE, "");
}
