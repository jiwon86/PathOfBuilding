// PoB 공유코드 · 외부 공유 URL · XML · PoE 2 인게임 .build 입력 판별 및 임포트 페이로드 변환 공용 모듈

import type { LocaleId } from "./locales/registry.ts";
import { extractShareCodeFromHash } from "./sessionStorage.ts";
import type { GameSelection } from "./types.ts";

export const BUILD_FILE_ACCEPT = ".xml,.txt,.build,.json";

const APPROVED_HOSTS =
  "(?:www\\.)?(pobb\\.in|maxroll\\.gg|poe\\.ninja|poe2\\.ninja|pob\\.codes|poe2db\\.tw|poedb\\.tw|pastebin\\.com|rentry\\.co|mobalytics\\.gg)";

export const EXTERNAL_BUILD_URL_RE = new RegExp(`^https?:\\/\\/${APPROVED_HOSTS}(?:\\/[^\\s,]*)?$`, "i");
const SCHEMELESS_EXTERNAL_BUILD_URL_RE = new RegExp(`^${APPROVED_HOSTS}\\/[^\\s,]+$`, "i");
const ANY_HTTP_URL_RE = /^https?:\/\/[^\s,]+$/i;
const URL_OCCURRENCE_RE = new RegExp(
  `(?:https?:\\/\\/|(?:^|[^A-Za-z0-9.-])${APPROVED_HOSTS}\\/)[^\\s,]+`,
  "i",
);
const ITEM_CLIPBOARD_HEADER_RE =
  /^(?:Item Class|Rarity|아이템 (?:종류|유형|클래스|희귀도|등급)|희귀도|アイテムクラス|アイテム種類|レアリティ)\s*[:：]/m;

export type BuildInputKind = "empty" | "url" | "share-url" | "xml" | "build" | "code";
export type BuildInputErrorCode =
  | "item_clipboard"
  | "multiple_or_prose_url"
  | "unsupported_url"
  | "url_required";

export class BuildInputError extends Error {
  code: BuildInputErrorCode;
  constructor(code: BuildInputErrorCode, message: string) {
    super(message);
    this.name = "BuildInputError";
    this.code = code;
  }
}

function normalizeApprovedUrl(trimmed: string): string | null {
  if (EXTERNAL_BUILD_URL_RE.test(trimmed)) return trimmed;
  if (SCHEMELESS_EXTERNAL_BUILD_URL_RE.test(trimmed)) return `https://${trimmed}`;
  return null;
}

function extractStandaloneShareHash(trimmed: string): string | null {
  if (/\s|,/.test(trimmed)) return null;
  return extractShareCodeFromHash(trimmed);
}

/**
 * 한 줄 입력칸(<input type="text">)에 붙여넣으면 브라우저가 줄바꿈을 공백으로 바꾼다.
 * PoB XML의 아이템은 줄 단위 텍스트라 줄바꿈이 사라지면 PoB가 베이스 줄을 못 찾고 아이템을 버린다.
 * 줄바꿈이 있는 붙여넣기는 이 원문을 그대로 보관해 제출하고, 없으면 null(브라우저 기본 붙여넣기)이다.
 */
export function multilineBuildPaste(pasted: string): string | null {
  return /[\r\n]/.test(pasted) ? pasted : null;
}

export function detectBuildInputKind(raw: string): BuildInputKind {
  const trimmed = raw.trim();
  if (!trimmed) return "empty";
  if (trimmed.startsWith("<")) return "xml";
  if (trimmed.startsWith("{")) return "build";
  if (extractStandaloneShareHash(trimmed)) return "share-url";
  if (normalizeApprovedUrl(trimmed)) return "url";
  return "code";
}

export function detectExternalUrlBadge(raw: string): string {
  const trimmed = raw.trim();
  const m =
    trimmed.match(EXTERNAL_BUILD_URL_RE) ??
    trimmed.match(SCHEMELESS_EXTERNAL_BUILD_URL_RE);
  if (!m) return "URL";
  const host = m[1].toLowerCase();
  if (host === "maxroll.gg") return "Maxroll";
  if (host === "poe.ninja" || host === "poe2.ninja") return "poe.ninja";
  if (host === "pobb.in") return "pobb.in";
  if (host === "pob.codes") return "pob.codes";
  if (host === "poe2db.tw" || host === "poedb.tw") return host;
  if (host === "pastebin.com") return "Pastebin";
  if (host === "rentry.co") return "Rentry";
  if (host === "mobalytics.gg") return "Mobalytics";
  return host;
}

export function resolveBuildImportPayload(
  raw: string,
  opts?: {
    game?: GameSelection;
    name?: string;
    mode?: "auto" | "code" | "url";
    isKo?: boolean;
    lang?: LocaleId;
  },
): { code?: string; url?: string; xml?: string; game?: GameSelection; name?: string } {
  const trimmed = raw.trim();
  const game = opts?.game ?? "auto";
  const name = opts?.name?.trim() || undefined;
  const uiLang: LocaleId = opts?.lang ?? (opts?.isKo === false ? "en" : "ko");
  const pickMsg = (ko: string, en: string, ja: string) =>
    uiLang === "ko" ? ko : uiLang === "ja" ? ja : en;

  // XML(<PathOfBuilding>)과 .build JSON({ ... })은 내부 노트/링크에 URL·해시가 포함될 수 있으므로 최우선으로 판별한다.
  if (trimmed.startsWith("<") || trimmed.startsWith("{")) {
    if (opts?.mode === "url") {
      throw new BuildInputError(
        "url_required",
        pickMsg(
          "외부 공유 URL 탭입니다. XML/.build 텍스트는 [공유코드 / XML] 탭 또는 파일 첨부로 불러와 주세요.",
          "Use the Share Code / XML tab or file upload for raw XML / .build text.",
          "外部共有URLタブです。XMLや.buildテキストは［共有コード / XML］タブまたはファイル添付から読み込んでください。",
        ),
      );
    }
    return { xml: trimmed, game, ...(name ? { name } : {}) };
  }
  if (ITEM_CLIPBOARD_HEADER_RE.test(trimmed)) {
    throw new BuildInputError(
      "item_clipboard",
      pickMsg(
        "아이템 클립보드 텍스트입니다. 빌드 가져오기 대신 빌드 화면의 [장비] 탭에서 아이템을 붙여넣어 주세요.",
        "This looks like copied item text. Open a build and paste it in the Items tab instead of Build Import.",
        "アイテムのコピーテキストです。ビルド取り込みではなく、ビルド画面の［装備］タブに貼り付けてください。",
      ),
    );
  }

  // 입력 내 URL 출현 건수·위치를 검사해 복수 링크(공백·쉼표 구분)와 문장 혼입(공백 유무 무관)을 먼저 차단한다.
  // 스킴 없는 URL 앞의 구분자까지 매칭하므로 단독 링크 여부는 전체 입력으로 판별한다.
  if (
    URL_OCCURRENCE_RE.test(trimmed) &&
    !ANY_HTTP_URL_RE.test(trimmed) &&
    !SCHEMELESS_EXTERNAL_BUILD_URL_RE.test(trimmed)
  ) {
    throw new BuildInputError(
      "multiple_or_prose_url",
      pickMsg(
        "문장이나 여러 링크가 함께 입력되었습니다. 빌드 공유 링크 1개 또는 PoB 코드만 붙여넣어 주세요.",
        "Multiple links or extra text were detected. Paste a single build share URL or PoB code.",
        "文章または複数のリンクが含まれています。ビルド共有URLを1つ、またはPoBコードのみ貼り付けてください。",
      ),
    );
  }

  const hashCode = extractStandaloneShareHash(trimmed);
  if (hashCode) {
    return { code: hashCode, game, ...(name ? { name } : {}) };
  }
  const approvedUrl = normalizeApprovedUrl(trimmed);
  if (approvedUrl) {
    return { url: approvedUrl, game, ...(name ? { name } : {}) };
  }
  if (ANY_HTTP_URL_RE.test(trimmed)) {
    throw new BuildInputError(
      "unsupported_url",
      pickMsg(
        "지원하지 않는 외부 사이트 링크입니다. pobb.in, Maxroll(/poe2/pob), poe.ninja(/poe2/pob), pob.codes, poe2db.tw, Pastebin, Rentry 링크나 PoB 공유코드를 입력해 주세요.",
        "Unsupported URL host. Use a pobb.in, Maxroll (/poe2/pob), poe.ninja (/poe2/pob), pob.codes, poe2db.tw, Pastebin, or Rentry link, or paste a PoB share code.",
        "未対応の外部サイトURLです。pobb.in・Maxroll(/poe2/pob)・poe.ninja(/poe2/pob)・pob.codes・poe2db.tw・Pastebin・RentryのURL、またはPoB共有コードを入力してください。",
      ),
    );
  }
  if (opts?.mode === "url") {
    throw new BuildInputError(
      "url_required",
      pickMsg(
        "올바른 외부 공유 URL 형식이 아닙니다. pobb.in, Maxroll(/poe2/pob), poe.ninja(/poe2/pob), pob.codes 등의 링크를 입력해 주세요.",
        "Enter a valid supported share URL such as pobb.in, Maxroll (/poe2/pob), poe.ninja (/poe2/pob), or pob.codes.",
        "有効な外部共有URL形式ではありません。pobb.in・Maxroll(/poe2/pob)・poe.ninja(/poe2/pob)・pob.codesなどのURLを入力してください。",
      ),
    );
  }
  return { code: trimmed, game, ...(name ? { name } : {}) };
}
