// 일본어(ja) 공용 UI 의미키 카탈로그 — 선택 시점에만 동적 import로 지연 로드한다.
// 다른 언어팩(locales/<lang>/)을 직접 import하지 않는다.

export const JA_COMMON_MESSAGES: Readonly<Record<string, string>> = {
  "lang.switcher.aria": "言語切り替え",
  "common.retry": "再試行",
  "common.close": "閉じる",
  "common.cancel": "キャンセル",
  "common.loading": "読み込み中…",
};
