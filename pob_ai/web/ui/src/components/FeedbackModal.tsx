// 버그 제보 · 기능 건의 모달 (현재 빌드·오류 컨텍스트 Opt-in 첨부 및 본인 접수 이력 표시)

import React, { useEffect, useState } from "react";
import { Check, Copy, Loader2, Send, X } from "lucide-react";
import { api, formatApiError } from "../api";
import { useI18n } from "../i18n";
import {
  copyTextToClipboard,
  formatRelativeTime,
  type WorkspaceTabId,
} from "../sessionStorage";
import type {
  BuildState,
  FeedbackContextPayload,
  FeedbackKind,
  FeedbackReceipt,
} from "../types";
import {
  PoeAtlasOracleIcon,
  PoeFeedbackScrollIcon,
  PoeScarabBugIcon,
} from "./PoeIcons";

interface Props {
  state: BuildState | null;
  activeTab: WorkspaceTabId;
  recentErrors: string[];
  initialKind?: FeedbackKind;
  onClose: () => void;
  onSubmitted?: (receipt: FeedbackReceipt) => void;
}

const RECEIPTS_STORAGE_KEY = "pob_agent_feedback_receipts_v1";
const MAX_LOCAL_RECEIPTS = 5;
const TITLE_MIN = 2;
const TITLE_MAX = 120;
const DESC_MIN = 5;
const DESC_MAX = 4000;
const CONTACT_MAX = 120;

const TAB_LABELS: Record<WorkspaceTabId, { ko: string; en: string }> = {
  tree: { ko: "패시브 트리", en: "Passive Tree" },
  skills: { ko: "스킬 · 젬", en: "Skills & Gems" },
  items: { ko: "장비 · 룬", en: "Items & Runes" },
  config: { ko: "전투 설정", en: "Combat Config" },
  calcs: { ko: "계산 · 진단", en: "Calcs & Diagnose" },
};

function loadLocalReceipts(): FeedbackReceipt[] {
  try {
    const raw = window.localStorage.getItem(RECEIPTS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (row): row is FeedbackReceipt =>
          Boolean(row) &&
          typeof row.id === "string" &&
          (row.kind === "bug" || row.kind === "suggestion") &&
          typeof row.title === "string" &&
          typeof row.createdAt === "number",
      )
      .slice(0, MAX_LOCAL_RECEIPTS);
  } catch {
    return [];
  }
}

function saveLocalReceipt(receipt: FeedbackReceipt): FeedbackReceipt[] {
  const prev = loadLocalReceipts().filter((r) => r.id !== receipt.id);
  const next = [receipt, ...prev].slice(0, MAX_LOCAL_RECEIPTS);
  try {
    window.localStorage.setItem(RECEIPTS_STORAGE_KEY, JSON.stringify(next));
  } catch {
    // 프라이빗 모드 등 저장 불가 환경 무시
  }
  return next;
}

export const FeedbackModal: React.FC<Props> = ({
  state,
  activeTab,
  recentErrors,
  initialKind = "bug",
  onClose,
  onSubmitted,
}) => {
  const { isKo, lang, t } = useI18n();
  const [kind, setKind] = useState<FeedbackKind>(initialKind);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [contact, setContact] = useState("");
  // 진정한 Opt-in: 홈·빌드·유형 전환과 무관하게 항상 기본 미선택으로 시작해 사용자가 직접 동의 시에만 첨부
  const [includeContext, setIncludeContext] = useState<boolean>(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<FeedbackReceipt | null>(null);
  const [copiedId, setCopiedId] = useState(false);
  const [localReceipts, setLocalReceipts] = useState<FeedbackReceipt[]>(() => loadLocalReceipts());

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !submitting) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose, submitting]);

  const handleSelectKind = (nextKind: FeedbackKind) => {
    setKind(nextKind);
    setError(null);
  };

  const handleResetForm = () => {
    setReceipt(null);
    setTitle("");
    setDescription("");
    setError(null);
    setCopiedId(false);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;

    const trimmedTitle = title.trim();
    const trimmedDesc = description.trim();
    const trimmedContact = contact.trim();

    if (trimmedTitle.length < TITLE_MIN) {
      setError(
        t(
          `제목은 최소 ${TITLE_MIN}자 이상 입력해 주세요.`,
          `Please enter a title of at least ${TITLE_MIN} characters.`,
        ),
      );
      return;
    }
    if (trimmedDesc.length < DESC_MIN) {
      setError(
        t(
          `상세 내용은 최소 ${DESC_MIN}자 이상 입력해 주세요.`,
          `Please enter at least ${DESC_MIN} characters of details.`,
        ),
      );
      return;
    }

    setSubmitting(true);
    setError(null);

    try {
      let context: FeedbackContextPayload | null = null;

      if (includeContext) {
        const ctx: FeedbackContextPayload = {
          lang,
          urlPath: window.location.pathname,
          viewport: `${window.innerWidth}x${window.innerHeight}`,
          userAgent: navigator.userAgent.slice(0, 240),
        };
        const collectedErrors = [...recentErrors];

        if (state) {
          ctx.game = state.game;
          ctx.sessionId = state.sessionId;
          ctx.buildName = state.summary.name;
          ctx.className = state.summary.className;
          ctx.ascendancy = state.summary.ascendClassName;
          ctx.level = state.summary.level;
          ctx.treeVersion = state.summary.treeVersion;
          ctx.activeTab = activeTab;

          // 빌드 공유코드는 사용자가 컨텍스트 첨부에 명시 동의한 경우에만 export하여 첨부하며,
          // 내보내기 실패 시 누락된 채로 조용히 제출하지 않고 사용자에게 알려 재시도/해제 선택을 받음
          try {
            const exp = await api.exportSession(state.sessionId);
            if (!exp.code) {
              throw new Error(
                t("공유코드가 비어 있습니다.", "Exported share code is empty."),
              );
            }
            ctx.shareCode = exp.code;
          } catch (expErr) {
            const expMsg = expErr instanceof Error ? expErr.message : String(expErr);
            setError(
              t(
                `현재 빌드 공유코드를 첨부하지 못했습니다 (${expMsg}). 다시 시도하거나 빌드 첨부 체크를 해제한 뒤 제출해 주세요.`,
                `Could not attach current build share code (${expMsg}). Retry or uncheck build attachment to submit without it.`,
              ),
            );
            return;
          }
        }

        if (collectedErrors.length > 0) {
          ctx.recentErrors = collectedErrors.slice(-10).map((s) => s.slice(0, 1000));
        }
        context = ctx;
      }

      const saved = await api.submitFeedback({
        kind,
        title: trimmedTitle,
        description: trimmedDesc,
        ...(trimmedContact ? { contact: trimmedContact } : {}),
        ...(context ? { context } : {}),
      });

      setReceipt(saved);
      setLocalReceipts(saveLocalReceipt(saved));
      onSubmitted?.(saved);
    } catch (err) {
      setError(formatApiError(err, isKo));
    } finally {
      setSubmitting(false);
    }
  };

  const tabLabel = TAB_LABELS[activeTab] ? (isKo ? TAB_LABELS[activeTab].ko : TAB_LABELS[activeTab].en) : activeTab;

  return (
    <div
      className="modal-backdrop"
      onClick={() => {
        if (!submitting) onClose();
      }}
    >
      <div
        className="modal-card feedback-modal-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="feedback-modal-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="feedback-modal-head">
          <div className="feedback-modal-title-wrap">
            <PoeFeedbackScrollIcon size={16} color="var(--gold-bright)" />
            <strong id="feedback-modal-title">
              {t("버그 제보 · 기능 건의", "Bug Report & Suggestions")}
            </strong>
          </div>
          <button
            type="button"
            className="topbar-icon-btn feedback-close-btn"
            disabled={submitting}
            onClick={onClose}
            aria-label={t("닫기", "Close")}
            title={t("닫기 (Esc)", "Close (Esc)")}
          >
            <X size={14} />
          </button>
        </div>

        {receipt ? (
          <div className="feedback-receipt-box">
            <div className="feedback-receipt-badge">
              <Check size={16} />
              <span>
                {receipt.kind === "bug"
                  ? t("버그 제보가 접수되었습니다", "Bug report received")
                  : t("기능 건의가 접수되었습니다", "Suggestion received")}
              </span>
            </div>
            <p className="feedback-receipt-desc">
              {t(
                "제보해 주신 내용은 서버 저장소에 안전하게 기록되었습니다. 확인 및 개선에 활용하겠습니다.",
                "Your report has been saved durably and will help improve POB AGENT.",
              )}
            </p>
            <div className="feedback-receipt-meta">
              <div className="feedback-receipt-row">
                <span className="k">{t("접수 번호", "Receipt ID")}</span>
                <span className="v feedback-receipt-id">
                  <code>{receipt.id}</code>
                  <button
                    type="button"
                    className="btn btn-sm feedback-copy-id-btn"
                    onClick={async () => {
                      const ok = await copyTextToClipboard(receipt.id);
                      if (ok) setCopiedId(true);
                    }}
                  >
                    {copiedId ? <Check size={12} /> : <Copy size={12} />}
                    {copiedId ? t("복사됨", "Copied") : t("복사", "Copy")}
                  </button>
                </span>
              </div>
              <div className="feedback-receipt-row">
                <span className="k">{t("제목", "Title")}</span>
                <span className="v">{receipt.title}</span>
              </div>
              <div className="feedback-receipt-row">
                <span className="k">{t("빌드 첨부", "Build Context")}</span>
                <span className="v">
                  {receipt.hasShareCode
                    ? t("현재 빌드 공유코드 첨부됨", "Current PoB share code attached")
                    : t("미첨부", "Not attached")}
                </span>
              </div>
            </div>
            <div className="feedback-modal-foot">
              <button type="button" className="btn btn-sm" onClick={handleResetForm}>
                {t("추가 제보 작성", "Submit Another")}
              </button>
              <button type="button" className="btn btn-gold btn-sm" onClick={onClose}>
                {t("닫기", "Done")}
              </button>
            </div>
          </div>
        ) : (
          <form className="feedback-form" onSubmit={handleSubmit}>
            {/* 유형 선택: 버그 제보 / 기능 건의 */}
            <div className="feedback-kind-grid" role="radiogroup" aria-label={t("제보 유형", "Feedback Type")}>
              <button
                type="button"
                role="radio"
                aria-checked={kind === "bug"}
                className={`feedback-kind-btn is-bug ${kind === "bug" ? "active" : ""}`}
                disabled={submitting}
                onClick={() => handleSelectKind("bug")}
              >
                <PoeScarabBugIcon size={16} />
                <div>
                  <strong>{t("버그 제보", "Bug Report")}</strong>
                  <span>{t("계산 오차 · UI 깨짐 · 오류 제보", "Calc mismatch, UI glitches, errors")}</span>
                </div>
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={kind === "suggestion"}
                className={`feedback-kind-btn is-suggestion ${kind === "suggestion" ? "active" : ""}`}
                disabled={submitting}
                onClick={() => handleSelectKind("suggestion")}
              >
                <PoeAtlasOracleIcon size={16} />
                <div>
                  <strong>{t("기능 건의", "Feature Suggestion")}</strong>
                  <span>{t("편의 기능 · PoE 1/2 지원 요청", "UX ideas, PoE 1/2 feature requests")}</span>
                </div>
              </button>
            </div>

            <label className="feedback-field">
              <div className="feedback-field-head">
                <span>{t("제목", "Title")} *</span>
                <small>{title.trim().length} / {TITLE_MAX}</small>
              </div>
              <input
                type="text"
                className="input-field"
                value={title}
                maxLength={TITLE_MAX}
                disabled={submitting}
                autoFocus
                onChange={(e) => {
                  setTitle(e.target.value);
                  if (error) setError(null);
                }}
                placeholder={
                  kind === "bug"
                    ? t("예: PoE 2 특정 고유 주얼 장착 시 DPS 변화가 표시되지 않음", "e.g. DPS delta missing when equipping a PoE 2 unique jewel")
                    : t("예: 장비 탭에서 룬 일괄 교체 프리셋 추가 건의", "e.g. Add quick rune swap preset in Items tab")
                }
              />
            </label>

            <label className="feedback-field">
              <div className="feedback-field-head">
                <span>{t("상세 내용", "Details")} *</span>
                <small>{description.trim().length} / {DESC_MAX}</small>
              </div>
              <textarea
                className="textarea-field feedback-textarea"
                value={description}
                maxLength={DESC_MAX}
                disabled={submitting}
                onChange={(e) => {
                  setDescription(e.target.value);
                  if (error) setError(null);
                }}
                placeholder={
                  kind === "bug"
                    ? t(
                        "1) 어떤 동작을 했는지(재현 방법)\n2) 기대한 결과와 실제 발생한 현상\n을 적어주시면 훨씬 빠르게 해결할 수 있습니다.",
                        "1) Steps to reproduce\n2) Expected vs actual behavior",
                      )
                    : t(
                        "불편했던 점이나 추가되었으면 하는 기능을 자유롭게 적어주세요.",
                        "Describe the workflow or feature you would like to see.",
                      )
                }
              />
            </label>

            <label className="feedback-field">
              <div className="feedback-field-head">
                <span>{t("연락처 (선택)", "Contact (Optional)")}</span>
                <small>{t("회신이 필요할 때만 입력", "Only if you want a reply")}</small>
              </div>
              <input
                type="text"
                className="input-field"
                value={contact}
                maxLength={CONTACT_MAX}
                disabled={submitting}
                onChange={(e) => setContact(e.target.value)}
                placeholder={t("이메일 · Discord ID · PoE 닉네임", "Email, Discord handle, or PoE IGN")}
              />
            </label>

            {/* Opt-in 진단/빌드 정보 첨부 (투명 미리보기) */}
            <div className={`feedback-context-box ${includeContext ? "is-on" : ""}`}>
              <label className="feedback-context-toggle">
                <input
                  type="checkbox"
                  checked={includeContext}
                  disabled={submitting}
                  onChange={(e) => {
                    setIncludeContext(e.target.checked);
                    if (error) setError(null);
                  }}
                />
                <span>
                  <strong>
                    {state
                      ? t("현재 빌드 및 환경 정보 함께 첨부", "Attach current build & environment diagnostics")
                      : t("현재 화면 환경 정보 함께 첨부", "Attach current environment diagnostics")}
                  </strong>
                  <small>
                    {t(
                      "동의한 경우에만 아래 항목이 함께 전송됩니다.",
                      "Only included when checked.",
                    )}
                  </small>
                </span>
              </label>

              {includeContext && (
                <div className="feedback-context-chips">
                  {state && (
                    <>
                      <span className="feedback-ctx-chip">
                        {state.game === "poe2" ? "PoE 2" : "PoE 1"} · {state.summary.name} (Lv.{state.summary.level})
                      </span>
                      <span className="feedback-ctx-chip">
                        {t(`탭: ${tabLabel}`, `Tab: ${tabLabel}`)}
                      </span>
                      <span className="feedback-ctx-chip is-gold">
                        {t("PoB 공유코드", "PoB Share Code")}
                      </span>
                    </>
                  )}
                  <span className="feedback-ctx-chip">
                    {window.innerWidth}×{window.innerHeight} · {lang.toUpperCase()}
                  </span>
                  {recentErrors.length > 0 && (
                    <span
                      className="feedback-ctx-chip is-err"
                      title={recentErrors[recentErrors.length - 1]}
                    >
                      {t(`최근 오류 ${recentErrors.length}건`, `${recentErrors.length} recent error(s)`)}
                    </span>
                  )}
                </div>
              )}
            </div>

            {error && <div className="error-banner">{error}</div>}

            <div className="feedback-modal-foot">
              <button
                type="button"
                className="btn btn-sm"
                disabled={submitting}
                onClick={onClose}
              >
                {t("취소", "Cancel")}
              </button>
              <button type="submit" className="btn btn-gold btn-sm" disabled={submitting}>
                {submitting ? <Loader2 size={14} className="spin" /> : <Send size={13} />}
                <span>
                  {submitting
                    ? t("접수 중...", "Submitting...")
                    : kind === "bug"
                      ? t("버그 제보 접수", "Submit Bug Report")
                      : t("기능 건의 접수", "Submit Suggestion")}
                </span>
              </button>
            </div>
          </form>
        )}

        {/* 이 브라우저에서 본인이 제출한 최근 접수 내역 (ID·제목·시각만 표시) */}
        {localReceipts.length > 0 && (
          <div className="feedback-history-box">
            <div className="feedback-history-title">
              {t("내 최근 접수 내역", "My Recent Submissions")}
            </div>
            <div className="feedback-history-list">
              {localReceipts.map((item) => (
                <div key={item.id} className="feedback-history-item">
                  <span className={`feedback-kind-pill is-${item.kind}`}>
                    {item.kind === "bug" ? t("버그", "Bug") : t("건의", "Idea")}
                  </span>
                  <span className="feedback-history-text" title={item.title}>
                    {item.title}
                  </span>
                  <code className="feedback-history-id">{item.id}</code>
                  <span className="feedback-history-time">
                    {formatRelativeTime(Math.round(item.createdAt * 1000), isKo)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
