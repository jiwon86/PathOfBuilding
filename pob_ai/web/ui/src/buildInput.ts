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

const POE_NINJA_ID_RE = /^[A-Za-z0-9_-]{3,64}$/;

export type BuildInputKind = "empty" | "url" | "share-url" | "xml" | "build" | "code" | "invalid-url";
export type BuildInputErrorCode =
  | "item_clipboard"
  | "multiple_or_prose_url"
  | "unsupported_url"
  | "invalid_poe_ninja_url"
  | "url_required";

type PoeNinjaPathCheck =
  | { valid: true }
  | { valid: false; kind: "character" | "list" | "format" };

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

/**
 * poe.ninja / poe2.ninja 링크가 직접 임포트 가능한 /pob/<ID> 공유 경로인지 판별한다.
 * 캐릭터·프로필·빌드 목록·경제 페이지 등은 서버 400(invalid_provider_url) 호출 전 프론트에서 안내한다.
 */
function classifyPoeNinjaUrl(normalizedUrl: string): PoeNinjaPathCheck | null {
  let parsed: URL;
  try {
    parsed = new URL(normalizedUrl);
  } catch {
    return null;
  }
  const host = parsed.hostname.toLowerCase().replace(/^www\./, "");
  if (host !== "poe.ninja" && host !== "poe2.ninja") return null;

  const pathname = parsed.pathname;
  const segments = pathname.split("/").filter(Boolean);
  const lower = segments.map((seg) => seg.toLowerCase());
  const rest = lower[0] === "poe1" || lower[0] === "poe2" ? segments.slice(1) : segments;
  const restLower = rest.map((seg) => seg.toLowerCase());

  if (!pathname.includes("//") && restLower[0] === "pob") {
    if (rest.length === 2 && restLower[1] !== "raw" && POE_NINJA_ID_RE.test(rest[1])) {
      return { valid: true };
    }
    if (rest.length === 3 && restLower[1] === "raw" && POE_NINJA_ID_RE.test(rest[2])) {
      return { valid: true };
    }
    if (restLower[1] === "raw" && rest.length > 3) {
      return { valid: false, kind: "character" };
    }
    return { valid: false, kind: "format" };
  }

  if (restLower[0] === "profile" || (restLower[0] === "builds" && restLower.includes("character"))) {
    return { valid: false, kind: "character" };
  }
  if (restLower[0] === "builds") {
    return { valid: false, kind: "list" };
  }
  return { valid: false, kind: "format" };
}

function formatPoeNinjaUrlGuidance(kind: "character" | "list" | "format", uiLang: LocaleId): string {
  const pickMsg = (ko: string, en: string, ja: string) =>
    uiLang === "ko" ? ko : uiLang === "ja" ? ja : en;

  if (kind === "character") {
    return pickMsg(
      "poe.ninja 캐릭터 페이지 링크는 직접 불러올 수 없습니다. 페이지 내 'Copy PoB code' 버튼으로 PoB 코드나 /pob/ 링크를 복사해 붙여넣어 주세요.",
      "poe.ninja character page links cannot be imported directly. Click 'Copy PoB code' on that page to copy the PoB code or /pob/ link instead.",
      "poe.ninjaのキャラクターページURLは直接読み込めません。ページ内の「Copy PoB code」ボタンからPoBコードまたは /pob/ リンクをコピーして貼り付けてください。",
    );
  }
  if (kind === "list") {
    return pickMsg(
      "poe.ninja 빌드 목록 링크는 직접 불러올 수 없습니다. 원하는 캐릭터 페이지에서 'Copy PoB code' 버튼으로 PoB 코드나 /pob/ 링크를 복사해 붙여넣어 주세요.",
      "poe.ninja build list links cannot be imported directly. Open a character page and click 'Copy PoB code' to copy the PoB code or /pob/ link instead.",
      "poe.ninjaのビルド一覧URLは直接読み込めません。キャラクターページを開き、「Copy PoB code」からPoBコードまたは /pob/ リンクをコピーして貼り付けてください。",
    );
  }
  return pickMsg(
    "poe.ninja는 .../poe1/pob/<ID> 또는 .../poe2/pob/<ID> 형식의 PoB 공유 링크만 불러올 수 있습니다. 페이지 내 'Copy PoB code' 버튼으로 PoB 코드나 /pob/ 링크를 복사해 붙여넣어 주세요.",
    "Only poe.ninja PoB share links (.../poe1/pob/<ID> or .../poe2/pob/<ID>) can be imported. Click 'Copy PoB code' on poe.ninja to copy the PoB code or /pob/ link.",
    "poe.ninjaは .../poe1/pob/<ID> または .../poe2/pob/<ID> 形式のPoB共有リンクのみ読み込めます。ページ内の「Copy PoB code」からPoBコードまたは /pob/ リンクをコピーして貼り付けてください。",
  );
}

/** 입력 즉시 사용자에게 선제 안내해야 할 링크 경고(예: poe.ninja 캐릭터·목록 링크)를 판별한다. */
export function detectBuildInputWarning(
  raw: string,
  opts?: { isKo?: boolean; lang?: LocaleId },
): { code: BuildInputErrorCode; message: string } | null {
  const trimmed = raw.trim();
  if (!trimmed || trimmed.startsWith("<") || trimmed.startsWith("{")) return null;
  if (extractStandaloneShareHash(trimmed)) return null;
  const approvedUrl = normalizeApprovedUrl(trimmed);
  if (!approvedUrl) return null;
  const poeNinja = classifyPoeNinjaUrl(approvedUrl);
  if (poeNinja && !poeNinja.valid) {
    const uiLang: LocaleId = opts?.lang ?? (opts?.isKo === false ? "en" : "ko");
    return {
      code: "invalid_poe_ninja_url",
      message: formatPoeNinjaUrlGuidance(poeNinja.kind, uiLang),
    };
  }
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
  const approvedUrl = normalizeApprovedUrl(trimmed);
  if (approvedUrl) {
    const poeNinja = classifyPoeNinjaUrl(approvedUrl);
    if (poeNinja && !poeNinja.valid) return "invalid-url";
    return "url";
  }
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
  if (host === "poe.ninja" || host === "poe2.ninja") {
    const approvedUrl = normalizeApprovedUrl(trimmed);
    const poeNinja = approvedUrl ? classifyPoeNinjaUrl(approvedUrl) : null;
    return poeNinja?.valid ? "poe.ninja" : "";
  }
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
    const poeNinja = classifyPoeNinjaUrl(approvedUrl);
    if (poeNinja && !poeNinja.valid) {
      throw new BuildInputError(
        "invalid_poe_ninja_url",
        formatPoeNinjaUrlGuidance(poeNinja.kind, uiLang),
      );
    }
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
