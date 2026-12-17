// 백엔드 Starlette REST + SSE API 클라이언트

import { formatDetectedLocaleName, type LocaleId } from "./locales/registry.ts";
import type { CraftCandidatesResponse } from "./overlay/craftUpside";
import type {
  CraftEconomySnapshot,
  CraftImportResponse,
  CraftRulesBundle,
} from "./craft/types";
import type {
  AdminAuthStatus,
  AdminClientFilter,
  AdminErrorCategory,
  AdminErrorLevel,
  AdminErrorLogsResponse,
  AdminFeedbackDetail,
  AdminFeedbackRow,
  AdminFeedbackStatus,
  AdminOverview,
  AdminSessionAnomaliesResponse,
  AdminUpdateWatchResponse,
  AdminUserDetail,
  AdminUserDetailResponse,
  AdminUserPatchPayload,
  AdminUsersListResponse,
  AdminUserStatus,
  AuthStatus,
  AuthTokenCreateRequest,
  AuthTokenCreateResponse,
  AuthTokenRevokeResponse,
  AuthTokensListResponse,
  AuthUser,
  BuildState,
  CharacterRunesState,
  CompatibleSupportsResponse,
  ConfigLocalizationPack,
  CraftAffixesResponse,
  CraftPreviewResponse,
  CraftSpec,
  CustomModBlock,
  CustomModLineError,
  DesktopReleaseInfo,
  DualWieldMeta,
  EconomyLookupKind,
  EconomyLookupResponse,
  FeedbackReceipt,
  FeedbackSubmitRequest,
  GameCatalogue,
  GameId,
  GameKeywordsPack,
  GameLocalizationPack,
  GameSelection,
  GemTooltipData,
  ItemCompareRequest,
  ItemCompareResponse,
  ItemCompareSlotsRequest,
  ItemCompareSlotsResponse,
  ItemModRollPatch,
  ItemSummary,
  ManagePresetRequest,
  MyBuildsResponse,
  NodeDeltaResponse,
  OverlayDevicesListResponse,
  OverlayPairingApproveResponse,
  OverlayPairingInfoResponse,
  PatchImpactReport,
  RecommendJobSnapshot,
  RecommendRequestOptions,
  SelectPresetRequest,
  ServerCapacity,
  SinAskRequest,
  SinAskResponse,
  SinCommandsResponse,
  SkillGemPatch,
  SlotBaseEntry,
  SlotRuneEntry,
  TempTranslateResponse,
  TreeAssetManifest,
  TreeBatchRequest,
  TreeLayout,
  WeaponSetAllocMode,
  WeaponSetNumber,
} from "./types";

export class ApiError extends Error {
  status: number;
  code?: string;
  retryAfter?: number;
  details?: Record<string, unknown>;
  capacity?: Partial<ServerCapacity>;
  params?: Record<string, unknown>;
  traceId?: string;

  constructor(
    message: string,
    status: number,
    code?: string,
    details?: Record<string, unknown>,
    retryAfter?: number,
    capacity?: Partial<ServerCapacity>,
    params?: Record<string, unknown>,
    traceId?: string,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
    this.retryAfter = retryAfter;
    this.capacity = capacity;
    this.params = params;
    this.traceId = traceId;
  }
}

/** 계산 슬롯이 모두 사용 중이라 거절된 요청(503 server_busy): 실패가 아니라 Retry-After만큼 기다릴 대상 */
export function isServerBusyError(err: unknown): err is ApiError {
  return err instanceof ApiError && err.status === 503 && err.code === "server_busy";
}

/** 버그 제보 컨텍스트에 첨부할 안전한 오류 식별자만 추출한다(클립보드 원문·민감 본문 제외). */
export function formatErrorDiagnostic(err: unknown): string | null {
  if (err instanceof ApiError) {
    const parts = [`HTTP ${err.status}`];
    if (err.code) parts.push(`code=${err.code}`);
    if (err.traceId) parts.push(`trace=${err.traceId}`);
    const norm = err.details?.normalization as
      | { blockCategory?: unknown; copyMode?: unknown; reasonCode?: unknown }
      | undefined;
    if (typeof norm?.blockCategory === "string") parts.push(`block=${norm.blockCategory}`);
    else if (typeof norm?.reasonCode === "string") parts.push(`reason=${norm.reasonCode}`);
    if (typeof norm?.copyMode === "string") parts.push(`copy=${norm.copyMode}`);
    return parts.join(" ");
  }
  if (err instanceof Error) {
    return `${err.name || "Error"}`;
  }
  return null;
}

// 429(요청 과다·대기열 만석) / 503(동시 접속자 포화) / 502·504 지연 등을 사용자 친화적으로 안내
function resolveUiLang(langOrIsKo: boolean | LocaleId): LocaleId {
  return typeof langOrIsKo === "boolean" ? (langOrIsKo ? "ko" : "en") : langOrIsKo;
}

export function formatItemNormalizationReason(
  reasonCode: unknown,
  langOrIsKo: boolean | LocaleId,
): string | null {
  const uiLang = resolveUiLang(langOrIsKo);
  if (reasonCode === "partial_item_copy") {
    if (uiLang === "ko") {
      return "아이템 정보 일부만 복사된 것 같습니다. 게임에서 아이템에 마우스를 올리고 Ctrl+C 또는 Ctrl+Alt+C로 전체를 복사해 주세요.";
    }
    if (uiLang === "ja") {
      return "アイテム情報の一部のみがコピーされたようです。ゲーム内でアイテムにカーソルを合わせ、Ctrl+C または Ctrl+Alt+C で全体をコピーしてください。";
    }
    return "Only part of the item tooltip appears to have been copied. Hover over the item in game and press Ctrl+C or Ctrl+Alt+C to copy the full item.";
  }
  if (reasonCode === "single_mod_line") {
    if (uiLang === "ko") {
      return "옵션 한 줄만으로는 장착할 수 없습니다. 게임에서 Ctrl+C 또는 Ctrl+Alt+C로 아이템 전체를 복사해 붙여넣어 주세요.";
    }
    if (uiLang === "ja") {
      return "モッド1行のみでは装備できません。ゲーム内で Ctrl+C または Ctrl+Alt+C を使ってアイテム全体をコピーしてください。";
    }
    return "A single modifier line cannot be equipped. Copy the full item in game with Ctrl+C or Ctrl+Alt+C.";
  }
  return null;
}

export interface FormattedItemNormalizationError {
  message: string;
  lines: string[];
}

/** 아이템 클립보드 차단 사유를 복사 방식(copyMode)·차단 분류(blockCategory)에 맞춰 정확히 안내한다. */
export function formatItemNormalizationError(
  rawNorm: unknown,
  langOrIsKo: boolean | LocaleId,
  context: "equip" | "compare" = "equip",
): FormattedItemNormalizationError {
  const uiLang = resolveUiLang(langOrIsKo);
  const isKo = uiLang === "ko";
  const isJa = uiLang === "ja";
  const norm =
    rawNorm && typeof rawNorm === "object"
      ? (rawNorm as {
          detectedLang?: unknown;
          unresolvedLines?: unknown;
          reasonCode?: unknown;
          blockCategory?: unknown;
          copyMode?: unknown;
        })
      : undefined;
  const lines = Array.isArray(norm?.unresolvedLines)
    ? norm.unresolvedLines.filter((v): v is string => typeof v === "string")
    : [];
  const reasonGuidance = formatItemNormalizationReason(
    norm?.reasonCode ?? norm?.blockCategory,
    uiLang,
  );
  if (reasonGuidance) {
    return { message: reasonGuidance, lines };
  }

  const category = typeof norm?.blockCategory === "string" ? norm.blockCategory : null;
  const copyMode =
    norm?.copyMode === "advanced" || norm?.copyMode === "basic" ? norm.copyMode : null;
  const actionKo = context === "compare" ? "비교를 중단했습니다" : "장착을 중단했습니다";
  const actionJa = context === "compare" ? "比較を中止しました" : "装備を中止しました";
  const actionEn = context === "compare" ? "comparison was stopped" : "equipping was stopped";

  if (category === "unsupported_language") {
    const langLabel = formatDetectedLocaleName(norm?.detectedLang, uiLang);
    if (isKo) {
      return {
        message: langLabel
          ? `${langLabel} 게임 클라이언트에서 복사한 아이템은 아직 지원하지 않아 ${actionKo}. 현재는 한국어·영어 클라이언트 복사본만 지원합니다.`
          : `현재 지원하지 않는 언어의 게임 클라이언트에서 복사한 아이템이라 ${actionKo}. 현재는 한국어·영어 클라이언트 복사본만 지원합니다.`,
        lines,
      };
    }
    if (isJa) {
      return {
        message: langLabel
          ? `${langLabel}ゲームクライアントからコピーしたアイテムにはまだ対応していないため${actionJa}。現在は韓国語・英語クライアントのコピーに対応しています。`
          : `未対応の言語のゲームクライアントからコピーしたアイテムのため${actionJa}。現在は韓国語・英語クライアントのコピーに対応しています。`,
        lines,
      };
    }
    return {
      message: langLabel
        ? `Items copied from the ${langLabel} game client are not supported yet, so ${actionEn}. Currently only Korean and English client copies are supported.`
        : `Items copied from an unsupported game client language cannot be parsed yet, so ${actionEn}. Currently only Korean and English client copies are supported.`,
      lines,
    };
  }
  if (category === "header_missing") {
    return {
      message: isKo
        ? "아이템 종류와 희귀도 헤더가 빠져 있습니다. 게임에서 아이템 위에 마우스를 올린 채 Ctrl+C 또는 Ctrl+Alt+C로 전체를 복사해 주세요."
        : isJa
          ? "アイテムクラスとレアリティのヘッダーが不足しています。ゲーム内でアイテムにカーソルを合わせ、Ctrl+C または Ctrl+Alt+C で全体をコピーしてください。"
          : "The item class and rarity header is missing. Hover over the item in game and copy the full tooltip with Ctrl+C or Ctrl+Alt+C.",
      lines,
    };
  }
  if (category === "unrecognized_base") {
    return {
      message: isKo
        ? `이 아이템의 베이스 이름을 PoB 데이터에서 찾지 못해 ${actionKo}. 신규 패치 아이템이거나 인게임 복사가 일부 잘렸을 수 있습니다.`
        : isJa
          ? `このアイテムのベース名を PoB データで特定できなかったため${actionJa}。新パッチのアイテムか、コピーが途中で切れている可能性があります。`
          : `Could not match this item's base type in Path of Building, so ${actionEn}. It may be a new patch item or a truncated copy.`,
      lines,
    };
  }
  if (category === "rune_conflict") {
    return {
      message: isKo
        ? `홈에 장착된 룬·영혼핵 효과와 기본 옵션의 중복 여부를 확정할 수 없어 ${actionKo}.`
        : isJa
          ? `ソケットに装着されたルーン・ソウルコアの効果と通常モッドの重複を確定できないため${actionJa}。`
          : `Socketed rune or soul core effects could not be disambiguated safely, so ${actionEn}.`,
      lines,
    };
  }
  if (category === "ambiguous_mod") {
    const tipKo =
      copyMode === "advanced"
        ? "같은 한글 문구가 여러 효과에 해당해 추측 적용을 막았습니다. 기본 복사(Ctrl+C)로 다시 시도하거나 아래 옵션을 확인해 주세요."
        : "같은 한글 문구가 여러 효과에 해당해 추측 적용을 막았습니다. 인게임에서 Ctrl+Alt+C로 복사해 다시 시도해 주세요.";
    const tipJa =
      copyMode === "advanced"
        ? "複数のモッド候補に一致する行があるため推測適用を止めました。通常コピー(Ctrl+C)で再試行するか、下の行をご確認ください。"
        : "複数のモッド候補に一致する行があるため推測適用を止めました。ゲーム内で Ctrl+Alt+C を使ってコピーし再試行してください。";
    const tipEn =
      copyMode === "advanced"
        ? "One or more localized lines match multiple modifiers and cannot be guessed safely. Try a basic Ctrl+C copy or review the lines below."
        : "One or more localized lines match multiple modifiers and cannot be guessed safely. Try copying with Ctrl+Alt+C in game.";
    return { message: isKo ? tipKo : isJa ? tipJa : tipEn, lines };
  }

  // 이미 고급 복사(Ctrl+Alt+C)를 쓴 사용자에게 다시 Ctrl+Alt+C를 권하는 모순된 안내를 방지한다.
  if (copyMode === "advanced") {
    return {
      message: isKo
        ? `고급 복사(Ctrl+Alt+C) 중 일부 한글 옵션을 정확히 해석하지 못해 ${actionKo}. 기본 복사(Ctrl+C)로 다시 시도하거나 아래 미반영 옵션을 확인해 주세요.`
        : isJa
          ? `詳細コピー(Ctrl+Alt+C)内の一部モッドを正確に解釈できなかったため${actionJa}。通常コピー(Ctrl+C)で再試行するか、下の未反映行をご確認ください。`
          : `Some lines from the advanced copy (Ctrl+Alt+C) could not be normalized safely, so ${actionEn}. Try a basic Ctrl+C copy or check the lines below.`,
      lines,
    };
  }
  return {
    message: isKo
      ? `일부 한글 옵션을 정확히 해석하지 못해 ${actionKo}. 인게임에서 Ctrl+Alt+C로 복사해 다시 시도해 주세요.`
      : isJa
        ? `一部のモッドを正確に解釈できなかったため${actionJa}。ゲーム内で Ctrl+Alt+C でコピーして再試行してください。`
        : `Some localized item lines could not be normalized safely, so ${actionEn}. Try copying with Ctrl+Alt+C in game.`,
    lines,
  };
}

function traceSuffix(traceId: string | undefined, isKo: boolean): string {
  if (!traceId) return "";
  return isKo ? ` (추적 ID: ${traceId})` : ` (Ref: ${traceId})`;
}

function strParam(params: Record<string, unknown> | undefined, key: string): string {
  const val = params?.[key];
  return typeof val === "string" && val.trim() ? val.trim() : "";
}

function numParam(params: Record<string, unknown> | undefined, key: string): number | null {
  const val = params?.[key];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

const RAW_INTERNAL_ERROR_RE =
  /(Classes\/[\w/.-]+\.lua|In 'OnFrame':|stack traceback:|attempt to (?:index|call|perform)|Traceback \(most recent call last\))/i;

function formatProviderUrlError(
  provider: string,
  kind: string,
  isKo: boolean,
): string {
  if (provider === "poe.ninja") {
    if (kind === "character") {
      return isKo
        ? "poe.ninja 캐릭터 페이지 주소는 직접 열 수 없습니다. 해당 페이지에서 PoB 공유 링크 또는 내보내기 코드를 복사해 붙여넣어 주세요."
        : "poe.ninja character page URLs cannot be imported directly. Copy the PoB share link or export code from that page instead.";
    }
    if (kind === "list") {
      return isKo
        ? "poe.ninja 빌드 목록 주소입니다. 원하는 캐릭터 페이지에서 PoB 공유 링크 또는 내보내기 코드를 복사해 붙여넣어 주세요."
        : "That is a poe.ninja build list URL. Open a character page and copy its PoB share link or export code.";
    }
    return isKo
      ? "poe.ninja 링크는 .../poe2/pob/<ID> 또는 .../poe1/pob/<ID> 형식이어야 합니다."
      : "poe.ninja links must be in .../poe2/pob/<ID> or .../poe1/pob/<ID> format.";
  }
  if (provider === "pobb.in") {
    return isKo
      ? "pobb.in 링크 형식이 올바르지 않습니다. https://pobb.in/<ID> 형식으로 붙여넣어 주세요."
      : "Invalid pobb.in link. Please paste a link like https://pobb.in/<ID>.";
  }
  if (provider === "poe2db.tw" || provider === "poedb.tw") {
    return isKo
      ? `${provider} 링크는 https://${provider}/pob/<ID> 형식이어야 합니다.`
      : `${provider} links must be in https://${provider}/pob/<ID> format.`;
  }
  if (provider === "pob.codes") {
    return isKo
      ? "pob.codes 링크는 https://pob.codes/b/<ID> 형식이어야 합니다."
      : "pob.codes links must be in https://pob.codes/b/<ID> format.";
  }
  if (provider === "maxroll.gg") {
    return isKo
      ? "Maxroll 링크는 https://maxroll.gg/poe2/pob/... 또는 https://maxroll.gg/poe/pob/... 형식이어야 합니다."
      : "Maxroll links must be in https://maxroll.gg/poe2/pob/... or https://maxroll.gg/poe/pob/... format.";
  }
  if (provider) {
    return isKo
      ? `${provider} 링크 형식이 올바르지 않습니다. 공개된 PoB 공유 링크나 코드를 붙여넣어 주세요.`
      : `Invalid ${provider} link format. Please paste a valid public PoB share link or export code.`;
  }
  return isKo
    ? "외부 빌드 링크 형식이 올바르지 않습니다. 공개된 PoB 공유 링크나 코드를 확인해 주세요."
    : "Invalid external build URL format. Please check the public PoB share link or code.";
}

const SLOT_LABELS_KO: Record<string, string> = {
  "Weapon 1": "주무기",
  "Weapon 2": "보조무기",
  "Weapon 1 Swap": "교체 주무기",
  "Weapon 2 Swap": "교체 보조무기",
  "Weapon 1 Set 3": "무기 세트 III 주무기",
  "Weapon 2 Set 3": "무기 세트 III 보조무기",
  Helmet: "투구",
  "Body Armour": "갑옷",
  Gloves: "장갑",
  Boots: "장화",
  Amulet: "목걸이",
  "Ring 1": "반지 1",
  "Ring 2": "반지 2",
  Belt: "허리띠",
  "Flask 1": "플라스크 1",
  "Flask 2": "플라스크 2",
  "Flask 3": "플라스크 3",
  "Flask 4": "플라스크 4",
  "Flask 5": "플라스크 5",
  "Charm 1": "호신부 1",
  "Charm 2": "호신부 2",
  "Charm 3": "호신부 3",
};

const ITEM_TYPE_LABELS_KO: Record<string, string> = {
  Focus: "집중구",
  Sceptre: "셉터",
  Shield: "방패",
  Buckler: "버클러",
  Quiver: "화살통",
  Dagger: "단검",
  Claw: "클로",
  Wand: "마법봉",
  Spear: "창",
  Flail: "도리깨",
  Staff: "지팡이",
  Quarterstaff: "육척봉",
  Bow: "활",
  Crossbow: "석궁",
  Talisman: "부적",
  "One Handed Sword": "한손 검",
  "One Handed Axe": "한손 도끼",
  "One Handed Mace": "한손 철퇴",
  "Two Handed Sword": "양손 검",
  "Two Handed Axe": "양손 도끼",
  "Two Handed Mace": "양손 철퇴",
  Sword: "검",
  Axe: "도끼",
  Mace: "철퇴",
  Helmet: "투구",
  "Body Armour": "갑옷",
  Gloves: "장갑",
  Boots: "장화",
  Amulet: "목걸이",
  Ring: "반지",
  Belt: "허리띠",
  Jewel: "주얼",
  Flask: "플라스크",
  Charm: "호신부",
};

function labelSlot(slot: string, isKo: boolean): string {
  return isKo ? (SLOT_LABELS_KO[slot] ?? slot) : slot;
}

function labelItemType(itemType: string, isKo: boolean): string {
  return isKo ? (ITEM_TYPE_LABELS_KO[itemType] ?? itemType) : itemType;
}

function stringArray(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string" && item.trim().length > 0)
    : [];
}

/** 슬롯 장착 거절(invalid_slot)의 구조화 근거를 사용자 언어로 정확히 안내한다. */
function formatInvalidSlotError(err: ApiError, isKo: boolean): string {
  const details = err.details ?? {};
  const reasonCode = typeof details.reasonCode === "string" ? details.reasonCode : "";
  const slot = typeof details.slot === "string" ? details.slot : "";
  const mainHandSlot = typeof details.mainHandSlot === "string" ? details.mainHandSlot : "";
  const itemType = typeof details.itemType === "string" ? details.itemType : "";
  const allowedTypes = stringArray(details.allowedItemTypes);
  const candidateSlots = stringArray(details.candidateSlots);

  if (reasonCode === "two_handed_main_hand") {
    const mainLabel = mainHandSlot ? labelSlot(mainHandSlot, isKo) : isKo ? "주무기" : "the main hand";
    const offLabel = slot ? labelSlot(slot, isKo) : isKo ? "보조무기" : "the off-hand";
    return isKo
      ? `${mainLabel}에 양손 무기가 장착되어 있어 ${offLabel} 슬롯에는 장착할 수 없습니다.`
      : `${mainLabel} holds a two-handed weapon, so nothing can be equipped in ${offLabel}.`;
  }
  if (reasonCode === "giants_blood_required") {
    const offLabel = slot ? labelSlot(slot, isKo) : isKo ? "보조무기" : "the off-hand";
    return isKo
      ? `양손 무기 옆 ${offLabel} 슬롯에 무기를 장착하려면 '거인의 피(Giant's Blood)' 키스톤이 필요합니다.`
      : `Equipping a weapon in ${offLabel} alongside a two-handed weapon requires the Giant's Blood keystone.`;
  }
  if (reasonCode === "off_hand_gear_only" && allowedTypes.length > 0) {
    const offLabel = slot ? labelSlot(slot, isKo) : isKo ? "보조무기" : "the off-hand";
    const allowedText = allowedTypes.map((t) => labelItemType(t, isKo)).join(", ");
    return isKo
      ? `현재 주무기 조합에서는 ${offLabel} 슬롯에 ${allowedText}만 장착할 수 있습니다.`
      : `With the current main-hand weapon, ${offLabel} accepts only: ${allowedText}.`;
  }
  if (reasonCode === "weapon_set_locked") {
    return isKo
      ? "무기 세트 III가 잠겨 있어 장착할 수 없습니다. '다재다능한 대가' 패시브 노드를 먼저 할당해 주세요."
      : "Weapon Set III is locked. Allocate the Manifold Master passive first.";
  }
  if (candidateSlots.length > 0) {
    const slotsText = candidateSlots.map((s) => labelSlot(s, isKo)).join(", ");
    return isKo
      ? `선택한 슬롯에는 장착할 수 없습니다. 장착 가능한 슬롯: ${slotsText}`
      : `Cannot equip in this slot. Compatible slots: ${slotsText}`;
  }
  if (slot && itemType) {
    const slotText = labelSlot(slot, isKo);
    const typeText = labelItemType(itemType, isKo);
    return isKo
      ? `${typeText} 아이템은 ${slotText} 슬롯에 장착할 수 없습니다. 주무기 조합과 슬롯을 확인해 주세요.`
      : `A ${typeText} cannot be equipped in the ${slotText} slot. Check your main-hand weapon and slot.`;
  }
  return isKo
    ? "이 아이템은 선택한 슬롯에 장착할 수 없습니다. 슬롯과 주무기 조합을 확인해 주세요."
    : "This item cannot be equipped in the selected slot. Check the slot and main-hand weapon compatibility.";
}

export function formatApiError(err: unknown, isKo: boolean): string {
  if (err instanceof ApiError) {
    const waitSec =
      typeof err.retryAfter === "number" && Number.isFinite(err.retryAfter) && err.retryAfter > 0
        ? Math.ceil(err.retryAfter)
        : null;
    const ref = traceSuffix(err.traceId, isKo);

    // 1) 명시적 code 우선 분기 (HTTP 상태 코드만으로 서로 다른 장애를 뭉개지 않는다)
    if (err.code === "recommend_queue_full") {
      const cap = err.capacity;
      const capText =
        cap && typeof cap.recommendQueued === "number" && typeof cap.recommendMaxQueued === "number"
          ? isKo
            ? ` (대기 ${cap.recommendQueued}/${cap.recommendMaxQueued})`
            : ` (queue ${cap.recommendQueued}/${cap.recommendMaxQueued})`
          : "";
      return isKo
        ? waitSec
          ? `현재 동시 빌드 추천 요청이 최대치에 도달해 잠시 추천을 시작할 수 없습니다${capText}. 약 ${waitSec}초 후 다시 시도해 주세요. (패시브 트리·장비·스킬 편집은 계속 이용 가능합니다)`
          : `현재 동시 빌드 추천 요청이 최대치에 도달해 잠시 추천을 시작할 수 없습니다${capText}. 잠시 후 다시 시도해 주세요. (패시브 트리·장비·스킬 편집은 계속 이용 가능합니다)`
        : waitSec
          ? `Build recommendation capacity is currently full${capText}. Please try again in ~${waitSec}s. (Tree, gear, and skill editing remain available.)`
          : `Build recommendation capacity is currently full${capText}. Please try again shortly. (Tree, gear, and skill editing remain available.)`;
    }
    if (err.code === "session_store_unavailable") {
      return isKo
        ? `빌드 저장소에 일시적으로 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.${ref}`
        : `Build storage is temporarily unavailable. Please try again shortly.${ref}`;
    }
    if (err.code === "item_dictionary_unavailable") {
      return isKo
        ? `아이템 번역 사전을 일시적으로 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.${ref}`
        : `Item localization dictionary is temporarily unavailable. Please try again shortly.${ref}`;
    }
    if (err.code === "i18n_tree_mismatch") {
      return isKo
        ? `현재 게임 패치 버전에 맞는 번역 사전이 아직 준비되지 않았습니다. 잠시 후 다시 시도해 주세요.${ref}`
        : `The localization dictionary for the current game patch is not ready yet. Please try again shortly.${ref}`;
    }
    if (err.code === "server_error") {
      return isKo
        ? `서버에서 요청을 처리하지 못했습니다. 잠시 후 다시 시도하거나 이 오류를 제보해 주세요.${ref}`
        : `Server error while processing your request. Please try again or report this issue.${ref}`;
    }
    if (err.code === "server_busy") {
      return isKo
        ? waitSec
          ? `현재 PoB 계산 요청이 순간 몰려 잠시 대기 중입니다. 약 ${waitSec}초 후 다시 시도해 주세요.`
          : "현재 PoB 계산 요청이 순간 몰려 잠시 대기 중입니다. 잠시 후 다시 시도해 주세요."
        : waitSec
          ? `PoB calculation slots are momentarily busy due to high traffic. Please try again in ~${waitSec}s.`
          : "PoB calculation slots are momentarily busy due to high traffic. Please try again shortly.";
    }
    if (err.code === "invalid_json_response") {
      return isKo
        ? "서버가 예상하지 못한 응답 형식(HTML 등)을 반환했습니다. 잠시 후 새로고침해 다시 시도해 주세요."
        : "The server returned an unexpected non-JSON response. Please refresh and try again shortly.";
    }
    if (err.code === "account_suspended") {
      return isKo
        ? "정지된 계정에서는 이 작업을 수행할 수 없습니다."
        : "This action is unavailable for suspended accounts.";
    }
    if (err.code === "guide_forbidden") {
      return isKo
        ? "이 공략을 수정할 권한이 없습니다."
        : "You do not have permission to edit this guide.";
    }
    if (err.code === "session_not_owned") {
      return isKo
        ? "공유된 원본 빌드는 바로 캡처할 수 없습니다. 먼저 [내 빌드로 복제]한 뒤 스냅샷을 캡처해 주세요."
        : "Cannot capture a shared source build directly. Fork your own copy first, then capture.";
    }
    if (err.code === "session_read_only") {
      return isKo
        ? "공유된 원본 빌드는 직접 수정할 수 없습니다. 복사본으로 복제해 편집해 주세요."
        : "Shared source builds are read-only. Fork a personal copy to edit.";
    }
    if (err.code === "origin_forbidden") {
      return isKo
        ? "보안 검증(요청 출처)이 통과하지 않아 요청이 차단되었습니다. 페이지를 새로고침한 뒤 다시 시도해 주세요."
        : "Request blocked by origin security check. Please refresh the page and try again.";
    }
    if (err.code === "guide_limit_reached") {
      return isKo
        ? err.message
        : "Guide or stage storage limit reached. Please remove an unused guide or stage.";
    }
    if (err.code === "missing_title") {
      return isKo ? "공략 제목을 입력해 주세요." : "Please enter a guide title before publishing.";
    }
    if (err.code === "missing_snapshot") {
      return isKo
        ? "최소 1개 이상의 단계에 빌드 스냅샷을 캡처해야 발행할 수 있습니다."
        : "Capture a build snapshot in at least one stage before publishing.";
    }
    if (err.code === "snapshot_too_large") {
      return isKo
        ? "빌드 스냅샷 크기가 제한을 초과했습니다."
        : "Captured build snapshot exceeds the maximum allowed size.";
    }
    if (err.code === "user_build_limit_reached") {
      return isKo
        ? err.message
        : "You have reached your account build storage limit. Please delete an unused build and try again.";
    }
    if (err.code === "item_normalization_blocked") {
      const formatted = formatItemNormalizationError(err.details?.normalization, isKo, "equip");
      const preview = formatted.lines.slice(0, 3);
      const suffix = preview.length > 0 ? ` (${preview.join(", ")})` : "";
      return `${formatted.message}${suffix}`;
    }
    if (err.code === "invalid_item_base" || err.code === "invalid_item") {
      return isKo
        ? "PoB가 이 아이템의 베이스를 인식하지 못했습니다. 인게임에서 아이템 전체를 Ctrl+C 또는 Ctrl+Alt+C로 복사했는지 확인해 주세요."
        : "Path of Building does not recognise this item's base type. Check that you copied the full item in game with Ctrl+C or Ctrl+Alt+C.";
    }
    if (err.code === "invalid_share_code") {
      return isKo
        ? "유효한 PoB 공유 코드가 아닙니다. 코드 앞뒤가 잘리지 않았는지 확인하고 전체를 다시 복사해 붙여넣어 주세요."
        : "Invalid PoB share code. Please make sure the full code was copied without missing characters.";
    }
    if (err.code === "build_item_text_flattened") {
      // 서버 한국어 안내에는 손상된 아이템 수가 들어 있다.
      return isKo
        ? err.message
        : "The build XML lost its line breaks, so Path of Building cannot read its items. Pasting XML into a one-line field turns line breaks into spaces. Paste the PoB share code or attach the XML file instead.";
    }
    if (err.code === "unsupported_url_host") {
      return isKo
        ? "지원하지 않는 외부 URL입니다. pobb.in, poe.ninja(/pob), maxroll.gg(/pob), poe2db.tw(/pob), pob.codes, pastebin.com, rentry.co 링크나 PoB 공유 코드를 붙여넣어 주세요."
        : "Unsupported external URL. Please paste a pobb.in, poe.ninja (/pob), maxroll.gg (/pob), poe2db.tw (/pob), pob.codes, pastebin.com, rentry.co link, or a PoB share code.";
    }
    if (err.code === "unsupported_guide_url") {
      const provider = strParam(err.params, "provider");
      if (provider === "maxroll.gg") {
        return isKo
          ? "Maxroll 플래너/가이드 웹 주소는 직접 가져올 수 없습니다. Maxroll 페이지에서 PoB 코드를 복사하거나 'Export Build Planner (.build)' 파일을 내려받아 첨부해 주세요."
          : "Maxroll planner/guide web URLs cannot be imported directly. Copy the PoB code from Maxroll or attach an exported '.build' file.";
      }
      if (provider === "mobalytics.gg") {
        return isKo
          ? "Mobalytics 가이드 URL은 독자 포맷이라 직접 열 수 없습니다. 가이드 내 pobb.in/PoB 코드를 붙여넣거나 'Download Build File (.build)' 파일을 첨부해 주세요."
          : "Mobalytics guide URLs use a proprietary format and cannot be imported directly. Paste the PoB/pobb.in code or attach a '.build' file.";
      }
      return isKo
        ? `${provider || "해당 사이트"} 가이드 주소는 직접 가져올 수 없습니다. 페이지 내 PoB 공유 코드나 .build 파일을 사용해 주세요.`
        : `${provider || "This site"}'s guide URL cannot be imported directly. Please use a PoB share code or '.build' file instead.`;
    }
    if (err.code === "invalid_provider_url") {
      return formatProviderUrlError(
        strParam(err.params, "provider"),
        strParam(err.params, "kind"),
        isKo,
      );
    }
    if (err.code === "upstream_fetch_failed") {
      const provider = strParam(err.params, "provider") || (isKo ? "외부 사이트" : "external host");
      const upStatus = numParam(err.params, "upstreamStatus");
      if (upStatus !== null) {
        return isKo
          ? `${provider}에서 빌드를 가져오지 못했습니다 (HTTP ${upStatus}). 공개된 링크인지 확인하거나 잠시 후 다시 시도해 주세요.${ref}`
          : `Failed to fetch build from ${provider} (HTTP ${upStatus}). Verify the link is public or try again shortly.${ref}`;
      }
      return isKo
        ? `${provider} 응답이 지연되거나 연결할 수 없어 빌드를 가져오지 못했습니다. 잠시 후 다시 시도하거나 PoB 코드를 직접 붙여넣어 주세요.${ref}`
        : `Could not reach ${provider} to fetch the build. Try again shortly or paste the PoB export code directly.${ref}`;
    }
    if (err.code === "invalid_build_file") {
      return isKo
        ? "유효한 .build 또는 PoB XML 파일이 아닙니다. 파일이 손상되지 않았는지 확인하고 다시 첨부해 주세요."
        : "Invalid '.build' or PoB XML file. Please verify the file is intact and try attaching it again.";
    }
    if (err.code === "import_too_large" || err.status === 413) {
      return isKo
        ? "빌드 코드 또는 파일 크기가 허용 한도를 초과했습니다."
        : "The build code or file exceeds the maximum allowed size.";
    }
    if (err.code === "game_mismatch") {
      const expected = strParam(err.params, "expected").toUpperCase();
      const detected = strParam(err.params, "detected").toUpperCase();
      if (expected && detected) {
        return isKo
          ? `선택한 게임(${expected})과 입력한 빌드의 게임(${detected})이 서로 다릅니다. 게임 선택을 [자동] 또는 ${detected}로 바꿔 다시 시도해 주세요.`
          : `Selected game (${expected}) does not match the build's game (${detected}). Switch game selection to Auto or ${detected} and try again.`;
      }
      return isKo
        ? "선택한 게임과 입력한 빌드의 게임이 일치하지 않습니다. 게임 선택을 [자동]으로 바꿔 다시 시도해 주세요."
        : "The selected game does not match the imported build. Switch to Auto detection and try again.";
    }
    if (err.code === "build_load_failed") {
      if (err.status >= 500) {
        return isKo
          ? `빌드를 계산 엔진에 불러오는 중 내부 오류가 발생했습니다. 잠시 후 다시 시도하거나 이 오류를 제보해 주세요.${ref}`
          : `An internal engine error occurred while loading this build. Please try again or report this issue.${ref}`;
      }
      return isKo
        ? `빌드 데이터 형식이 현재 PoB 버전과 맞지 않아 불러오지 못했습니다. 최신 PoB에서 다시 내보낸 코드인지 확인해 주세요.${ref}`
        : `This build data could not be loaded by the current PoB engine. Check that it was exported from a compatible PoB version.${ref}`;
    }
    if (err.code === "engine_internal_error" || err.code === "internal") {
      return isKo
        ? `PoB 계산 엔진 처리 중 내부 오류가 발생했습니다. 잠시 후 다시 시도하거나 이 오류를 제보해 주세요.${ref}`
        : `An internal PoB engine error occurred. Please try again shortly or report this issue.${ref}`;
    }
    if (err.code === "session_not_found") {
      return isKo
        ? "빌드 세션을 찾을 수 없거나 만료되었습니다."
        : "Build session not found or expired.";
    }
    if (err.code === "invalid_slot") {
      return formatInvalidSlotError(err, isKo);
    }
    if (err.code === "invalid_input") {
      // 한국어 모드에서는 룬 검증·시세 입력 등 서버가 제공한 안전한 한국어 상세 안내를 그대로 보존한다.
      if (
        isKo &&
        err.message &&
        /[가-힣]/.test(err.message) &&
        !RAW_INTERNAL_ERROR_RE.test(err.message)
      ) {
        return err.message;
      }
      return isKo
        ? "입력 형식이 올바르지 않습니다. 입력 내용을 확인하고 다시 시도해 주세요."
        : "Invalid request input. Please check your input and try again.";
    }
    if (err.code === "auth_required" || err.status === 401) {
      return isKo ? "Google 로그인이 필요합니다." : "Please sign in with Google first.";
    }
    if (
      err.code === "recommend_job_not_found" ||
      (err.status === 404 &&
        (err.message.includes("추천 작업을 찾을 수 없습니다") ||
          err.message.includes("추천 작업이 만료")))
    ) {
      return isKo
        ? "이전 빌드 추천 작업이 만료되었거나 서버 업데이트로 초기화되었습니다. 추천을 다시 실행해 주세요."
        : "This build recommendation job expired or was reset by a server update. Please run the recommendation again.";
    }

    // 2) HTTP 상태 코드 일반 폴백 (code가 없는 경우에만 적용)
    if (err.status === 403) {
      return isKo
        ? "이 요청을 수행할 권한이 없습니다. 페이지를 새로고침하거나 로그인 상태를 확인해 주세요."
        : "You do not have permission to perform this action. Please refresh or check your sign-in status.";
    }
    if (err.status === 429) {
      return isKo
        ? waitSec
          ? `짧은 시간에 요청이 많아 잠시 제한되었습니다. 약 ${waitSec}초 후 다시 시도해 주세요.`
          : "짧은 시간에 요청이 많아 잠시 제한되었습니다. 잠시 후 다시 시도해 주세요."
        : waitSec
          ? `Too many requests in a short time. Please try again in ~${waitSec}s.`
          : "Too many requests in a short time. Please try again shortly.";
    }
    if (err.status === 503) {
      return isKo
        ? waitSec
          ? `서버가 일시적으로 혼잡합니다. 약 ${waitSec}초 후 다시 시도해 주세요.${ref}`
          : `서버가 일시적으로 혼잡합니다. 잠시 후 다시 시도해 주세요.${ref}`
        : waitSec
          ? `The server is temporarily busy. Please try again in ~${waitSec}s.${ref}`
          : `The server is temporarily busy. Please try again shortly.${ref}`;
    }
    if (err.status === 502 || err.status === 504) {
      return isKo
        ? `서버 응답이 지연되고 있습니다. 잠시 후 다시 시도해 주세요.${ref}`
        : `The server took too long to respond. Please try again shortly.${ref}`;
    }
    if (err.status >= 500) {
      return isKo
        ? `서버에서 요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.${ref}`
        : `Server error while processing your request. Please try again shortly.${ref}`;
    }

    // 3) 원시 내부 오류·영문/한국어 혼재 메시지 방어 필터
    const msg = err.message || "";
    if (RAW_INTERNAL_ERROR_RE.test(msg)) {
      return isKo
        ? `빌드 처리 중 내부 엔진 오류가 발생했습니다. 잠시 후 다시 시도하거나 오류를 제보해 주세요.${ref}`
        : `An internal engine error occurred while processing the build. Please try again or report this issue.${ref}`;
    }
    if (/invalid PoB share code|incomplete or trailing data in PoB share code/i.test(msg)) {
      return isKo
        ? "유효한 PoB 공유 코드가 아닙니다. 코드 전체가 올바르게 복사되었는지 확인해 주세요."
        : "Invalid PoB share code. Please verify that the complete share code was copied.";
    }
    if (/Path of Building does not recognise the base type/i.test(msg)) {
      return isKo
        ? "PoB가 이 아이템의 베이스를 인식하지 못했습니다. 인게임에서 아이템 전체를 복사했는지 확인해 주세요."
        : "Path of Building does not recognise this item's base type.";
    }
    if (/interactive worker slots are in use/i.test(msg)) {
      return isKo
        ? "현재 PoB 계산 요청이 몰려 잠시 대기 중입니다. 잠시 후 다시 시도해 주세요."
        : "PoB calculation slots are momentarily busy. Please try again shortly.";
    }
    if (!isKo) {
      // ENG 모드에서 서버 기본 한국어 오류 문구가 그대로 노출되지 않도록 주요 안내를 영어로 변환
      if (msg.includes("pobb.in 뿐입니다")) {
        return "Only pobb.in URLs are supported right now. Please paste a pobb.in link, PoB share code, or XML file.";
      }
      if (msg.includes("공유코드, XML, 파일 또는 pobb.in URL 중 하나를 입력")) {
        return "Please enter a PoB share code, pobb.in URL, or XML file.";
      }
      if (msg.includes("세션을 찾을 수 없습니다")) {
        return "Build session not found or expired.";
      }
      if (msg.includes("서버에서 요청을 처리하지 못했습니다")) {
        return `Server error while processing your request. Please try again.${ref}`;
      }
      if (msg.includes("빌드 저장소를 사용할 수 없습니다")) {
        return `Build storage is temporarily unavailable. Please try again shortly.${ref}`;
      }
      const httpMatch = /^요청 실패 \(HTTP (\d+)\)$/.exec(msg);
      if (httpMatch) {
        return `Request failed (HTTP ${httpMatch[1]}).${ref}`;
      }
      // 남은 미매핑 한국어 메시지가 ENG 모드에 그대로 새는 것을 방지한다.
      if (/[가-힣]/.test(msg)) {
        return `Request failed (HTTP ${err.status}). Please check your input and try again.${ref}`;
      }
    }
    return ref && !msg.includes(err.traceId ?? "") ? `${msg}${ref}` : msg;
  }
  if (err instanceof Error) {
    if (RAW_INTERNAL_ERROR_RE.test(err.message)) {
      return isKo
        ? "요청 처리 중 예기치 않은 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."
        : "An unexpected error occurred while processing your request. Please try again.";
    }
    return err.message;
  }
  return String(err);
}

export type SessionAccess = "owner" | "shared";
export type SessionScope = "account" | "guest" | "shared";
export type SessionForkListener = (
  sourceSid: string,
  forked: BuildState,
  applied?: BuildState,
  editFailed?: boolean,
) => void;

const sessionAccessMap = new Map<string, SessionAccess>();
const sessionScopeMap = new Map<string, SessionScope>();
const forkedSessionMap = new Map<string, string>();
const forkInFlight = new Map<string, Promise<BuildState>>();
let sessionForkListener: SessionForkListener | null = null;

export function setSessionForkListener(listener: SessionForkListener | null): void {
  sessionForkListener = listener;
}

export function resolveActiveSessionId(sid: string): string {
  let cur = sid;
  const seen = new Set<string>();
  while (forkedSessionMap.has(cur) && !seen.has(cur)) {
    seen.add(cur);
    cur = forkedSessionMap.get(cur)!;
  }
  return cur;
}

export function isSessionShared(sid: string): boolean {
  return sessionAccessMap.get(resolveActiveSessionId(sid)) === "shared";
}

export function getSessionScope(sid: string): SessionScope | null {
  return sessionScopeMap.get(resolveActiveSessionId(sid)) ?? null;
}

export function clearSessionAccessCache(): void {
  sessionAccessMap.clear();
  sessionScopeMap.clear();
  forkedSessionMap.clear();
}

function recordSessionAccess(res: Response, data: unknown): void {
  const access = res.headers.get("X-PoB-Session-Access");
  const scope = res.headers.get("X-PoB-Session-Scope");
  if (
    data &&
    typeof data === "object" &&
    typeof (data as { sessionId?: unknown }).sessionId === "string"
  ) {
    const sid = (data as { sessionId: string }).sessionId;
    if (access === "owner" || access === "shared") {
      sessionAccessMap.set(sid, access);
    }
    if (scope === "account" || scope === "guest" || scope === "shared") {
      sessionScopeMap.set(sid, scope);
    }
  }
}

export async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, { credentials: "same-origin", ...init });
  if (!res.ok) {
    const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    const headerRetry = Number(res.headers.get("Retry-After") ?? "");
    const bodyRetry =
      typeof data.retryAfter === "number"
        ? data.retryAfter
        : typeof data.retry_after === "number"
          ? data.retry_after
          : NaN;
    const retryAfter = Number.isFinite(bodyRetry)
      ? bodyRetry
      : Number.isFinite(headerRetry) && headerRetry > 0
        ? headerRetry
        : undefined;
    throw new ApiError(
      typeof data.error === "string" && data.error.trim()
        ? data.error
        : `요청 실패 (HTTP ${res.status})`,
      res.status,
      typeof data.code === "string" ? data.code : undefined,
      data.details && typeof data.details === "object"
        ? (data.details as Record<string, unknown>)
        : undefined,
      retryAfter,
      data.capacity && typeof data.capacity === "object"
        ? (data.capacity as Partial<ServerCapacity>)
        : undefined,
      data.params && typeof data.params === "object"
        ? (data.params as Record<string, unknown>)
        : undefined,
      typeof data.traceId === "string" && data.traceId.trim() ? data.traceId.trim() : undefined,
    );
  }
  if (res.status === 204) {
    return undefined as T;
  }
  let data: unknown;
  try {
    // 200 OK여도 프록시 HTML 오류 페이지 등 비JSON 본문을 빈 객체 성공으로 오인하지 않는다.
    data = await res.json();
  } catch {
    throw new ApiError(
      "서버가 예상하지 못한 응답 형식(HTML 등)을 반환했습니다.",
      res.status,
      "invalid_json_response",
    );
  }
  recordSessionAccess(res, data);
  return data as T;
}

function requestFork(sid: string): Promise<BuildState> {
  const existing = forkInFlight.get(sid);
  if (existing) return existing;
  const pending = requestJson<BuildState>(
    `/api/sessions/${encodeURIComponent(sid)}/fork`,
    { method: "POST" },
  ).then((forked) => {
    forkedSessionMap.set(sid, forked.sessionId);
    sessionAccessMap.set(forked.sessionId, "owner");
    return forked;
  }).finally(() => {
    forkInFlight.delete(sid);
  });
  forkInFlight.set(sid, pending);
  return pending;
}

async function mutateSession<T extends BuildState>(
  sid: string,
  run: (effectiveSid: string, forkedBase: BuildState | null) => Promise<T>,
): Promise<T> {
  const effectiveSid = resolveActiveSessionId(sid);
  if (sessionAccessMap.get(effectiveSid) === "shared") {
    const forked = await requestFork(effectiveSid);
    try {
      const result = await run(forked.sessionId, forked);
      sessionForkListener?.(effectiveSid, forked, result, false);
      return result;
    } catch (err) {
      sessionForkListener?.(effectiveSid, forked, undefined, true);
      throw err;
    }
  }
  try {
    return await run(effectiveSid, null);
  } catch (err) {
    // 쿠키 만료 등으로 서버가 뒤늦게 403(session_read_only)을 반환하면 즉시 복제 후 1회 재시도한다
    if (err instanceof ApiError && err.status === 403 && err.code === "session_read_only") {
      sessionAccessMap.set(effectiveSid, "shared");
      const forked = await requestFork(effectiveSid);
      try {
        const result = await run(forked.sessionId, forked);
        sessionForkListener?.(effectiveSid, forked, result, false);
        return result;
      } catch (retryErr) {
        sessionForkListener?.(effectiveSid, forked, undefined, true);
        throw retryErr;
      }
    }
    throw err;
  }
}

function editSkills<T extends { expectedRevision?: number }>(
  sid: string, method: "PUT" | "PATCH", suffix: string, body: T,
) {
  return mutateSession(sid, (effectiveSid, forkedBase) => {
    const nextBody = forkedBase && body.expectedRevision !== undefined
      ? { ...body, expectedRevision: forkedBase.history?.revision ?? 0 }
      : body;
    return requestJson<BuildState>(`/api/sessions/${encodeURIComponent(effectiveSid)}/skills${suffix}`, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(nextBody),
    });
  });
}

// 공개 게임 데이터만 페이지 수명 동안 재사용한다. 실패는 다음 요청에서 다시 읽을 수 있다.
function publicGameResource<T>() {
  const entries = new Map<string, { promise: Promise<T>; refreshing: boolean }>();
  return (url: string, refresh = false): Promise<T> => {
    const old = entries.get(url);
    if (old && (!refresh || old.refreshing)) return old.promise;
    const promise = requestJson<T>(refresh ? url + "?refresh=1" : url, refresh ? { cache: "reload" } : undefined);
    const entry = { promise, refreshing: refresh };
    entries.set(url, entry);
    void promise.then(() => { entry.refreshing = false; }, () => {
      if (entries.get(url) === entry) entries.delete(url);
    });
    return promise;
  };
}
const readCatalogue = publicGameResource<GameCatalogue>();
const readKeywords = publicGameResource<GameKeywordsPack>();
const readStaticTree = publicGameResource<TreeLayout>();

export const api = {
  health: () =>
    requestJson<{
      ok: boolean;
      games: { poe1: boolean; poe2: boolean };
      versions?: { poe1?: string | null; poe2?: string | null };
      capacity?: ServerCapacity;
    }>("/api/health"),

  authMe: () => requestJson<AuthStatus>("/api/auth/me", { cache: "no-store" }),

  updateAuthProfile: (name: string) =>
    requestJson<{ user: AuthUser }>("/api/auth/profile", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    }),

  uploadAuthAvatar: (file: Blob | File, filename = "avatar.webp") => {
    const form = new FormData();
    form.append("file", file, file instanceof File ? file.name : filename);
    return requestJson<{ user: AuthUser }>("/api/auth/avatar", {
      method: "POST",
      body: form,
    });
  },

  resetAuthAvatar: () =>
    requestJson<{ user: AuthUser }>("/api/auth/avatar", {
      method: "DELETE",
    }),

  authLogout: () => requestJson<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),

  myBuilds: () => requestJson<MyBuildsResponse>("/api/me/builds", { cache: "no-store" }),

  claimSession: (sid: string) =>
    requestJson<{ claimed: boolean; status: string; sessionId: string }>(
      `/api/sessions/${encodeURIComponent(resolveActiveSessionId(sid))}/claim`,
      { method: "POST" },
    ),

  googleLoginUrl: (nextPath?: string) => {
    const safeNext =
      nextPath && nextPath.startsWith("/") && !nextPath.startsWith("//") ? nextPath : "/";
    return `/api/auth/google/start?next=${encodeURIComponent(safeNext)}`;
  },

  listSessions: () =>
    requestJson<{
      sessions: Array<{
        sessionId: string;
        name: string;
        game: GameId;
        className: string;
        ascendClassName: string;
        level: number;
      }>;
    }>("/api/sessions"),

  catalogue: (game: GameId) =>
    // PoE 2 각인 레벨을 포함하지 않는 이전 캐시와 구분한다.
    readCatalogue(`/api/games/${game}/catalogue${game === "poe2" ? "?v=2" : ""}`),

  importBuild: (
    payload: {
      code?: string;
      xml?: string;
      url?: string;
      game?: GameSelection;
      name?: string;
    },
    opts?: { source?: "share" },
  ) =>
    requestJson<BuildState>(
      `/api/sessions/import${opts?.source ? `?source=${encodeURIComponent(opts.source)}` : ""}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    ),

  importFile: (file: File, game: GameSelection = "auto", name?: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("game", game);
    if (name) form.append("name", name);
    return requestJson<BuildState>("/api/sessions/import", {
      method: "POST",
      body: form,
    });
  },

  newBuild: (payload: {
    game: GameId;
    className?: string;
    ascendancy?: string;
    level?: number;
    mainSkill?: { gems: Array<{ name: string; level?: number; quality?: number }>; slot?: string };
    name?: string;
  }) =>
    requestJson<BuildState>("/api/sessions/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  getSession: (sid: string, opts?: { source?: "share" }) =>
    requestJson<BuildState>(
      `/api/sessions/${encodeURIComponent(sid)}${opts?.source ? `?source=${encodeURIComponent(opts.source)}` : ""}`,
    ),

  forkSession: (sid: string) => requestFork(resolveActiveSessionId(sid)),

  undoSession: (sid: string, expectedRevision?: number) =>
    requestJson<BuildState>(`/api/sessions/${encodeURIComponent(sid)}/undo`, {
      method: "POST",
      ...(expectedRevision !== undefined
        ? {
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ expectedRevision }),
          }
        : {}),
    }),

  redoSession: (sid: string, expectedRevision?: number) =>
    requestJson<BuildState>(`/api/sessions/${encodeURIComponent(sid)}/redo`, {
      method: "POST",
      ...(expectedRevision !== undefined
        ? {
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ expectedRevision }),
          }
        : {}),
    }),

  deleteSession: (sid: string) =>
    requestJson<{ deleted: boolean }>(`/api/sessions/${encodeURIComponent(sid)}`, {
      method: "DELETE",
    }),

  exportSession: (sid: string) =>
    requestJson<{ game: GameId; code: string; xml: string; filename: string }>(
      `/api/sessions/${encodeURIComponent(sid)}/export`,
    ),

  exportPoE2Build: (sid: string, lang?: string) =>
    requestJson<{
      json: string;
      filename: string;
      buildName?: string;
      treeVersion?: string;
      nodeCount?: number;
      warnings?: Array<{ code: string; message: string }>;
    }>(
      `/api/sessions/${encodeURIComponent(sid)}/export/build-planner${
        lang ? `?lang=${encodeURIComponent(lang)}` : ""
      }`,
      { cache: "no-store" },
    ),

  getStaticTreeLayout: (game: GameId, version?: string) =>
    readStaticTree(`/api/games/${game}/tree-layout${version ? "?version=" + encodeURIComponent(version) : ""}`),

  treeLayout: (sid: string, includeDynamic = false) =>
    requestJson<TreeLayout>(
      `/api/sessions/${sid}/tree-layout?include_dynamic=${includeDynamic ? "true" : "false"}`,
      { cache: "no-cache" },
    ),

  treeAssetsManifest: (game: GameId, treeVersion: string, refresh = false) =>
    requestJson<TreeAssetManifest>(
      `/api/tree-assets/${encodeURIComponent(game)}/${encodeURIComponent(treeVersion)}/manifest?v=3`,
      refresh ? { cache: "reload" } : undefined,
    ),

  treeAssetSheetUrl: (manifest: TreeAssetManifest, sheetKey: string) => {
    const file = manifest.sheets[sheetKey];
    if (!file) return null;
    const base = file.startsWith("/") || file.startsWith("http")
      ? file
      : `/api/tree-assets/${encodeURIComponent(manifest.game)}/${encodeURIComponent(manifest.treeVersion)}/sheet/${encodeURIComponent(file)}`;
    const version = manifest.sheetVersions?.[sheetKey] ?? manifest.sheetVersions?.[file];
    return version ? `${base}${base.includes("?") ? "&" : "?"}v=${encodeURIComponent(version)}` : base;
  },

  patchCharacter: (
    sid: string,
    body: {
      name?: string;
      className?: string;
      ascendancy?: string;
      bloodline?: string;
      level?: number;
      activeWeaponSet?: WeaponSetNumber;
      allocateNodeId?: number;
      expectedRevision?: number;
    },
  ) =>
    mutateSession(sid, (effectiveSid, forkedBase) => {
      const nextBody =
        forkedBase && body.expectedRevision !== undefined
          ? { ...body, expectedRevision: forkedBase.history?.revision ?? 0 }
          : body;
      return requestJson<BuildState>(
        `/api/sessions/${encodeURIComponent(effectiveSid)}/character`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(nextBody),
        },
      );
    }),

  selectPreset: (sid: string, body: SelectPresetRequest) =>
    mutateSession(sid, (effectiveSid) =>
      requestJson<BuildState>(`/api/sessions/${encodeURIComponent(effectiveSid)}/preset`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    ),

  managePreset: (sid: string, body: ManagePresetRequest) =>
    mutateSession(sid, (effectiveSid, forkedBase) => {
      const nextBody =
        forkedBase && body.expectedRevision !== undefined
          ? { ...body, expectedRevision: forkedBase.history?.revision ?? 0 }
          : body;
      return requestJson<BuildState>(
        `/api/sessions/${encodeURIComponent(effectiveSid)}/presets/manage`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(nextBody),
        },
      );
    }),

  allocateNode: (
    sid: string,
    nodeId: number,
    opts?: {
      masteryEffect?: number;
      variantEffect?: number;
      attribute?: string;
      attributeIndex?: number;
      weaponSet?: WeaponSetAllocMode;
      expectedRevision?: number;
    },
  ) =>
    mutateSession(sid, (effectiveSid, forkedBase) => {
      const nextOpts =
        forkedBase && opts?.expectedRevision !== undefined
          ? { ...opts, expectedRevision: forkedBase.history?.revision ?? 0 }
          : (opts ?? {});
      return requestJson<BuildState>(
        `/api/sessions/${encodeURIComponent(effectiveSid)}/tree/allocate`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ nodeId, ...nextOpts }),
        },
      );
    }),

  deallocateNode: (sid: string, nodeId: number, opts?: { expectedRevision?: number }) =>
    mutateSession(sid, (effectiveSid, forkedBase) => {
      const expectedRevision =
        forkedBase && opts?.expectedRevision !== undefined
          ? (forkedBase.history?.revision ?? 0)
          : opts?.expectedRevision;
      return requestJson<BuildState>(
        `/api/sessions/${encodeURIComponent(effectiveSid)}/tree/deallocate`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(
            expectedRevision !== undefined ? { nodeId, expectedRevision } : { nodeId },
          ),
        },
      );
    }),

  batchTreeOps: (sid: string, body: TreeBatchRequest) =>
    mutateSession(sid, (effectiveSid, forkedBase) => {
      const nextBody = forkedBase
        ? { ...body, expectedRevision: forkedBase.history?.revision ?? 0 }
        : body;
      return requestJson<BuildState>(
        `/api/sessions/${encodeURIComponent(effectiveSid)}/tree/batch`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(nextBody),
        },
      );
    }),

  treeNodeDelta: (
    sid: string,
    nodeId: number,
    opts?: {
      attribute?: string;
      weaponSet?: WeaponSetAllocMode;
      masteryEffect?: number;
      variantEffect?: number;
      signal?: AbortSignal;
    },
  ) => {
    const qs = new URLSearchParams({ nodeId: String(nodeId) });
    if (opts?.attribute) qs.set("attribute", opts.attribute);
    if (opts?.weaponSet !== undefined && opts.weaponSet > 0) {
      qs.set("weaponSet", String(opts.weaponSet));
    }
    if (opts?.masteryEffect !== undefined) qs.set("masteryEffect", String(opts.masteryEffect));
    if (opts?.variantEffect !== undefined) qs.set("variantEffect", String(opts.variantEffect));
    return requestJson<NodeDeltaResponse>(
      `/api/sessions/${sid}/tree/node-delta?${qs.toString()}`,
      opts?.signal ? { signal: opts.signal } : undefined,
    );
  },

  updateSkills: (
    sid: string,
    body: { groups?: unknown[]; mainSocketGroup?: number; expectedRevision?: number },
  ) => editSkills(sid, "PUT", "", body),

  patchSkillGem: (sid: string, body: SkillGemPatch & { expectedRevision?: number }) =>
    editSkills(sid, "PATCH", "/gem", body),

  setSkillGroupWeaponSets: (sid: string, group: number, weaponSets: WeaponSetNumber[], expectedRevision?: number) =>
    editSkills(sid, "PATCH", `/${group}/weapon-sets`, { weaponSets, expectedRevision }),

  compatibleSupports: (sid: string, group: number, replaceIndex?: number, signal?: AbortSignal) => {
    const qs = new URLSearchParams();
    if (replaceIndex !== undefined) qs.set("replaceIndex", String(replaceIndex));
    const q = qs.toString();
    return requestJson<CompatibleSupportsResponse>(
      `/api/sessions/${sid}/skills/${group}/supports${q ? `?${q}` : ""}`,
      { signal },
    );
  },

  gemTooltip: (
    sid: string,
    params: { name: string; level?: number; quality?: number; support?: boolean },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams({ name: params.name });
    if (params.level !== undefined) qs.set("level", String(params.level));
    if (params.quality !== undefined) qs.set("quality", String(params.quality));
    if (params.support !== undefined) qs.set("support", params.support ? "1" : "0");
    return requestJson<{ tooltip: GemTooltipData; iconUrl?: string | null }>(
      `/api/sessions/${sid}/skills/gem-tooltip?${qs.toString()}`,
      { signal },
    );
  },

  slotDetail: (sid: string, slot: string, signal?: AbortSignal) =>
    requestJson<{
      slot: Record<string, unknown>;
      availableRunes: {
        sockets: number;
        runes: SlotRuneEntry[];
      };
      slotMeta?: DualWieldMeta | null;
    }>(`/api/sessions/${sid}/items/${encodeURIComponent(slot)}`, { signal }),

  slotBases: (sid: string, slot: string, signal?: AbortSignal) =>
    requestJson<{
      bases: SlotBaseEntry[];
      uniques: Array<{
        title: string;
        baseName: string;
        type: string;
        weaponForm?: string | null;
        iconUrl?: string | null;
      }>;
      slotMeta?: DualWieldMeta | null;
    }>(`/api/sessions/${sid}/items/${encodeURIComponent(slot)}/bases`, { signal }),

  uniqueDetail: (sid: string, title: string, baseName?: string) => {
    const qs = baseName ? `?baseName=${encodeURIComponent(baseName)}` : "";
    return requestJson<{ item: ItemSummary }>(
      `/api/sessions/${sid}/items/unique/${encodeURIComponent(title)}${qs}`,
    );
  },

  equipItem: (
    sid: string,
    body: {
      slot: string;
      unique?: string;
      baseName?: string;
      raw?: string;
      craft?: CraftSpec;
      variant?: string;
      altVariants?: string[];
      variantGroups?: Record<string, number>;
      modRolls?: ItemModRollPatch[];
      anoint?: string;
      runes?: string[];
      runeSockets?: number;
      flaskActive?: boolean;
      expectedRevision?: number;
    },
  ) =>
    mutateSession(sid, (effectiveSid, forkedBase) => {
      const nextBody =
        forkedBase && body.expectedRevision !== undefined
          ? { ...body, expectedRevision: forkedBase.history?.revision ?? 0 }
          : body;
      return requestJson<BuildState>(
        `/api/sessions/${encodeURIComponent(effectiveSid)}/items/equip`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(nextBody),
        },
      );
    }),

  // 정식 장비 제작: 현재 슬롯·베이스·희귀도·iLvl·선택 접사 기준 합법 접사 풀과 실시간 제작 툴팁 조회 (세션 무변경)
  craftAffixes: (
    sid: string,
    body: { slot: string; craft: CraftSpec; expectedRevision?: number },
    signal?: AbortSignal,
  ) =>
    requestJson<CraftAffixesResponse>(
      `/api/sessions/${encodeURIComponent(sid)}/items/craft/affixes`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal,
      },
    ),

  // 정식 장비 제작 미리보기: 실제 장착 없이 동일 craft 스펙의 DPS·EHP·저항 변화량 계산 (세션 무변경)
  craftPreview: (
    sid: string,
    body: { slot: string; craft: CraftSpec; expectedRevision?: number },
    signal?: AbortSignal,
  ) =>
    requestJson<CraftPreviewResponse>(
      `/api/sessions/${encodeURIComponent(sid)}/items/craft/preview`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal,
      },
    ),

  // 인게임 Ctrl+C 아이템 텍스트를 장착하지 않고 비교 (빌드는 바뀌지 않음)
  compareItem: (sid: string, body: ItemCompareRequest) =>
    requestJson<ItemCompareResponse>(`/api/sessions/${encodeURIComponent(sid)}/items/compare`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  // 다중 슬롯 비파괴 비교 + 한국어 클립보드 한→영 정규화 감사 (반지 최대 2슬롯 등)
  compareItemSlots: (sid: string, body: ItemCompareSlotsRequest, signal?: AbortSignal) =>
    requestJson<ItemCompareSlotsResponse>(
      `/api/sessions/${encodeURIComponent(sid)}/items/compare-slots`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal,
      },
    ),

  // 합법 공개 리그 참고 시세 조회 (poe.ninja 단일 백엔드 어댑터, 구조화 쿼리만 사용)
  lookupEconomy: (
    game: GameId,
    params: {
      name: string;
      kind: EconomyLookupKind;
      base?: string;
      league?: string;
      variant?: string;
      corrupted?: boolean;
    },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    qs.set("name", params.name);
    qs.set("kind", params.kind);
    if (params.base) qs.set("base", params.base);
    if (params.league) qs.set("league", params.league);
    if (params.variant) qs.set("variant", params.variant);
    if (typeof params.corrupted === "boolean") qs.set("corrupted", params.corrupted ? "true" : "false");
    return requestJson<EconomyLookupResponse>(
      `/api/economy/${encodeURIComponent(game)}/lookup?${qs.toString()}`,
      { signal },
    );
  },

  // 현재 활성 리그 목록 조회 (희귀·마법 아이템에서도 Standard 폴백 대신 실제 리그 거래소 연결)
  economyLeagues: (game: GameId, signal?: AbortSignal) =>
    requestJson<{ game: GameId; defaultLeague: string | null; leagues: string[] }>(
      `/api/economy/${encodeURIComponent(game)}/leagues`,
      { signal },
    ),

  // 크래프팅 시뮬레이터 정적 규칙 팩 로드 (게임별 1회 다운로드 후 브라우저 메모리 캐시)
  craftRules: (game: GameId, signal?: AbortSignal) =>
    requestJson<CraftRulesBundle>(`/api/craft/${encodeURIComponent(game)}/rules`, { signal }),

  // 크래프팅 재료(화폐·징조·에센스·룬) 일괄 리그 참고 시세 스냅샷 조회
  craftEconomy: (game: GameId, league?: string, signal?: AbortSignal) => {
    const qs = league ? `?league=${encodeURIComponent(league)}` : "";
    return requestJson<CraftEconomySnapshot>(
      `/api/craft/${encodeURIComponent(game)}/economy${qs}`,
      { signal },
    );
  },

  // 인게임 Ctrl+Alt+C(한/영)·Ctrl+C·PoB 원문 아이템을 시뮬레이터 상태로 무손실 반입
  craftImportText: (body: { game: GameId; text: string }, signal?: AbortSignal) =>
    requestJson<CraftImportResponse>("/api/craft/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    }),

  // 활성 PoB 빌드 세션의 특정 장착 슬롯 장비를 시뮬레이터 상태로 반입 (mutateSession 호환)
  craftImportSlot: (sid: string, slot: string, signal?: AbortSignal) =>
    requestJson<CraftImportResponse>(
      `/api/sessions/${encodeURIComponent(sid)}/items/craft/import-slot`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slot }),
        signal,
      },
    ),

  // PoB 엔진 호출 없이 클립보드 아이템명·베이스만으로 로컬 아이템 아트워크 URL 즉시 조회
  resolveItemIcon: (
    game: GameId,
    params: {
      name?: string;
      base?: string;
      rarity?: string;
      kind?: string;
    },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    if (params.name) qs.set("name", params.name);
    if (params.base) qs.set("base", params.base);
    if (params.rarity) qs.set("rarity", params.rarity);
    if (params.kind) qs.set("kind", params.kind);
    return requestJson<{ iconUrl: string | null }>(
      `/api/item-assets/${encodeURIComponent(game)}/resolve?${qs.toString()}`,
      { signal },
    );
  },

  // 빈 접사 크래프팅 합법 후보 온디맨드 1회 검증 (웹 모달 동출처 읽기 전용 경로)
  getCraftCandidates: (
    params: { game: GameId; league: string; raw: string; lang: "ko" | "en" },
    signal?: AbortSignal,
  ) =>
    requestJson<CraftCandidatesResponse>("/api/items/craft-candidates", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
      signal,
    }),

  unequipItem: (sid: string, slot: string) =>
    mutateSession(sid, (effectiveSid) =>
      requestJson<BuildState>(`/api/sessions/${encodeURIComponent(effectiveSid)}/items/unequip`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slot }),
      }),
    ),

  setFlaskActive: (sid: string, slot: string, active: boolean) =>
    mutateSession(sid, (effectiveSid) =>
      requestJson<BuildState>(`/api/sessions/${encodeURIComponent(effectiveSid)}/items/flask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slot, active }),
      }),
    ),

  characterRunes: (sid: string, signal?: AbortSignal) =>
    requestJson<CharacterRunesState>(
      `/api/sessions/${encodeURIComponent(sid)}/items/character-runes`,
      { signal },
    ),

  setCharacterRune: (
    sid: string,
    body: { slot: string; rune: string | null; expectedRevision?: number },
  ) =>
    mutateSession(sid, (effectiveSid, forkedBase) => {
      const nextBody = forkedBase
        ? { ...body, expectedRevision: forkedBase.history?.revision }
        : body;
      return requestJson<BuildState>(
        `/api/sessions/${encodeURIComponent(effectiveSid)}/items/character-runes`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(nextBody),
        },
      );
    }),

  updateConfig: (
    sid: string,
    body: {
      values?: Record<string, unknown>;
      customMods?: string;
      customModsBlocks?: CustomModBlock[];
      preset?: "honest" | "pinnacle" | "mapping" | "boss" | "uber" | "reset_combat" | "reset" | string;
      expectedRevision?: number;
    },
  ) =>
    mutateSession(sid, (effectiveSid, forkedBase) => {
      const nextBody =
        forkedBase && body.expectedRevision !== undefined
          ? { ...body, expectedRevision: forkedBase.history?.revision ?? 0 }
          : body;
      return requestJson<BuildState>(
        `/api/sessions/${encodeURIComponent(effectiveSid)}/config`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(nextBody),
        },
      );
    }),

  validateCustomMods: (
    sid: string,
    body: { customMods?: string; customModsBlocks?: CustomModBlock[] },
  ) =>
    requestJson<{ valid: boolean; lines: CustomModLineError[] }>(
      `/api/sessions/${sid}/config/validate-custom-mods`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      },
    ),

  configTooltip: (sid: string, optionId: string) =>
    requestJson<{ optionId: string; tooltip: string | null; tooltipKo?: string | null }>(
      `/api/sessions/${sid}/config/tooltip/${encodeURIComponent(optionId)}`,
    ),

  configLocalization: (game: GameId, refresh = false) =>
    requestJson<ConfigLocalizationPack>(
      `/api/games/${encodeURIComponent(game)}/config-i18n${refresh ? "?refresh=1" : ""}`,
      refresh ? { cache: "reload" } : undefined,
    ),

  diagnose: (sid: string) =>
    requestJson<Record<string, unknown>>(`/api/sessions/${sid}/diagnose`),

  patchImpact: (
    sid: string,
    opts?: { from?: string; to?: string; signal?: AbortSignal },
  ) => {
    const q = new URLSearchParams();
    if (opts?.from) q.set("from", opts.from);
    if (opts?.to) q.set("to", opts.to);
    const qs = q.toString();
    return requestJson<PatchImpactReport>(
      `/api/sessions/${sid}/patch-impact${qs ? `?${qs}` : ""}`,
      opts?.signal ? { signal: opts.signal } : undefined,
    );
  },

  startRecommend: (sid: string, body: RecommendRequestOptions = {}) =>
    requestJson<RecommendJobSnapshot>(`/api/sessions/${sid}/recommend`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  variantXmlUrl: (jobId: string, variantId: string) =>
    `/api/jobs/${encodeURIComponent(jobId)}/variants/${encodeURIComponent(variantId)}/xml`,

  getJob: (jobId: string) =>
    requestJson<RecommendJobSnapshot>(`/api/jobs/${jobId}`),

  openVariant: (jobId: string, variantId: string, name?: string) =>
    requestJson<BuildState>(`/api/jobs/${jobId}/open-variant`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ variantId, name }),
    }),

  localizationPack: (game: GameId, refresh = false, locale: LocaleId = "ko") =>
    requestJson<GameLocalizationPack>(
      `/api/i18n/${encodeURIComponent(game)}/${encodeURIComponent(locale)}${refresh ? "?refresh=1" : ""}`,
      { cache: refresh ? "reload" : "no-cache" },
    ),

  keywordsPack: (game: GameId, refresh = false) =>
    readKeywords(`/api/games/${encodeURIComponent(game)}/keywords`, refresh),

  tempTranslate: (game: GameId, texts: string[]) =>
    requestJson<TempTranslateResponse>("/api/i18n/translate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game, texts }),
    }),

  getSinCommands: (game: GameId, lang: LocaleId, signal?: AbortSignal) => {
    const apiLang = lang === "ko" ? "ko" : "en";
    return requestJson<SinCommandsResponse>(
      `/api/sin/commands?game=${encodeURIComponent(game)}&lang=${encodeURIComponent(apiLang)}`,
      { signal },
    );
  },

  askSin: (sid: string, body: SinAskRequest, signal?: AbortSignal) =>
    requestJson<SinAskResponse>(`/api/sessions/${encodeURIComponent(sid)}/sin/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    }),

  submitFeedback: (body: FeedbackSubmitRequest) =>
    requestJson<FeedbackReceipt>("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  // 시스템 브라우저 기반 오버레이 기기 페어링 승인 & 연결 기기 관리 (Google 로그인 쿠키 + 동일 출처)
  overlayPairingInfo: (code: string) =>
    requestJson<OverlayPairingInfoResponse>(
      `/api/overlay/pairing/info?code=${encodeURIComponent(code.trim().toUpperCase())}`,
      { cache: "no-store" },
    ),

  overlayPairingApprove: (
    body:
      | { userCode: string; sessionId: string; passiveAccess?: boolean }
      | { userCode: string; decision: "deny" },
  ) =>
    requestJson<OverlayPairingApproveResponse>("/api/overlay/pairing/approve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  myOverlayDevices: () =>
    requestJson<OverlayDevicesListResponse>("/api/me/overlay-devices", { cache: "no-store" }),

  revokeOverlayDevice: (tokenId: string) =>
    requestJson<{ revoked: boolean }>(
      `/api/me/overlay-devices/${encodeURIComponent(tokenId)}`,
      { method: "DELETE" },
    ),

  revokeAllOverlayDevices: () =>
    requestJson<{ revoked: boolean; count?: number }>("/api/me/overlay-devices", {
      method: "DELETE",
    }),

  // 계정 개인 접근 토큰(PAT) 발급·폐기 (Google 로그인 쿠키 전용 + 동일 출처, Bearer 인증은 서버가 거부)
  myApiTokens: () =>
    requestJson<AuthTokensListResponse>("/api/me/api-tokens", { cache: "no-store" }),

  createApiToken: (body: AuthTokenCreateRequest) =>
    requestJson<AuthTokenCreateResponse>("/api/me/api-tokens", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
    }),

  revokeApiToken: (tokenId: string) =>
    requestJson<AuthTokenRevokeResponse>(`/api/me/api-tokens/${encodeURIComponent(tokenId)}`, {
      method: "DELETE",
      cache: "no-store",
    }),

  // 운영자 전용 관리자 API (Google 계정 HttpOnly 세션 쿠키 인증)
  adminMe: () =>
    requestJson<AdminAuthStatus>("/api/admin/me", {
      credentials: "same-origin",
      cache: "no-store",
    }),

  adminLogout: () =>
    requestJson<AdminAuthStatus>("/api/admin/logout", {
      method: "POST",
      credentials: "same-origin",
    }),

  adminOverview: () =>
    requestJson<AdminOverview>("/api/admin/overview", {
      credentials: "same-origin",
      cache: "no-store",
    }),

  adminFeedbackList: (params?: {
    status?: "all" | AdminFeedbackStatus;
    kind?: "all" | "bug" | "suggestion";
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.status && params.status !== "all") qs.set("status", params.status);
    if (params?.kind && params.kind !== "all") qs.set("kind", params.kind);
    if (params?.limit) qs.set("limit", String(params.limit));
    const q = qs.toString();
    return requestJson<{ items: AdminFeedbackRow[] }>(
      `/api/admin/feedback${q ? `?${q}` : ""}`,
      { credentials: "same-origin", cache: "no-store" },
    );
  },

  adminFeedbackDetail: (id: string) =>
    requestJson<AdminFeedbackDetail>(
      `/api/admin/feedback/${encodeURIComponent(id)}`,
      { credentials: "same-origin", cache: "no-store" },
    ),

  adminFeedbackUpdateStatus: (id: string, status: AdminFeedbackStatus) =>
    requestJson<AdminFeedbackDetail>(
      `/api/admin/feedback/${encodeURIComponent(id)}`,
      {
        method: "PATCH",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      },
    ),

  adminUsersList: (params?: {
    q?: string;
    status?: "all" | AdminUserStatus;
    sort?: "last_login" | "created" | "name";
    limit?: number;
    offset?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.q?.trim()) qs.set("q", params.q.trim());
    if (params?.status && params.status !== "all") qs.set("status", params.status);
    if (params?.sort) qs.set("sort", params.sort);
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.offset) qs.set("offset", String(params.offset));
    const q = qs.toString();
    return requestJson<AdminUsersListResponse>(
      `/api/admin/users${q ? `?${q}` : ""}`,
      { credentials: "same-origin", cache: "no-store" },
    );
  },

  adminUserDetail: (userId: string) =>
    requestJson<AdminUserDetailResponse>(
      `/api/admin/users/${encodeURIComponent(userId)}`,
      { credentials: "same-origin", cache: "no-store" },
    ),

  adminUserUpdate: (userId: string, payload: AdminUserPatchPayload) =>
    requestJson<AdminUserDetailResponse>(
      `/api/admin/users/${encodeURIComponent(userId)}`,
      {
        method: "PATCH",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    ),

  adminUserRevokeSessions: (userId: string) =>
    requestJson<{ revoked: number; user: AdminUserDetail }>(
      `/api/admin/users/${encodeURIComponent(userId)}/revoke-sessions`,
      {
        method: "POST",
        credentials: "same-origin",
      },
    ),

  adminUserDeleteBuild: (userId: string, sid: string) =>
    requestJson<{ deleted: boolean; sessionId: string }>(
      `/api/admin/users/${encodeURIComponent(userId)}/builds/${encodeURIComponent(sid)}`,
      {
        method: "DELETE",
        credentials: "same-origin",
      },
    ),

  adminUserDelete: (userId: string) =>
    requestJson<{ deleted: boolean; deletedBuilds: number }>(
      `/api/admin/users/${encodeURIComponent(userId)}`,
      {
        method: "DELETE",
        credentials: "same-origin",
      },
    ),

  adminErrorLogs: (params?: {
    category?: "all" | AdminErrorCategory;
    level?: "all" | AdminErrorLevel;
    game?: "all" | GameId;
    client?: AdminClientFilter;
    hours?: number;
    q?: string;
    limit?: number;
    offset?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.category && params.category !== "all") qs.set("category", params.category);
    if (params?.level && params.level !== "all") qs.set("level", params.level);
    if (params?.game && params.game !== "all") qs.set("game", params.game);
    if (params?.client && params.client !== "all") qs.set("client", params.client);
    if (params?.hours) qs.set("hours", String(params.hours));
    if (params?.q?.trim()) qs.set("q", params.q.trim());
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.offset) qs.set("offset", String(params.offset));
    const q = qs.toString();
    return requestJson<AdminErrorLogsResponse>(
      `/api/admin/errors${q ? `?${q}` : ""}`,
      { credentials: "same-origin", cache: "no-store" },
    );
  },

  adminSessionAnomalies: (params?: { game?: "all" | GameId; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.game) qs.set("game", params.game);
    if (params?.limit) qs.set("limit", String(params.limit));
    const q = qs.toString();
    return requestJson<AdminSessionAnomaliesResponse>(
      `/api/admin/errors/session-anomalies${q ? `?${q}` : ""}`,
      { credentials: "same-origin", cache: "no-store" },
    );
  },

  adminUpdateWatch: () =>
    requestJson<AdminUpdateWatchResponse>("/api/admin/update-watch", {
      credentials: "same-origin",
      cache: "no-store",
    }),

  adminUpdateWatchCheck: () =>
    requestJson<AdminUpdateWatchResponse>("/api/admin/update-watch/check", {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
    }),

  // Windows 데스크톱 앱 최신 릴리즈 메타데이터 조회 (/download 페이지용)
  getDesktopRelease: () =>
    requestJson<DesktopReleaseInfo>("/api/desktop/release", {
      cache: "no-store",
    }),
};
