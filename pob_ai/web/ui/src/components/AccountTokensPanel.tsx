// 내 계정 드로어의 "API 토큰" 탭: 개인 접근 토큰(PAT) 발급·목록·폐기.
// 평문 토큰은 이 컴포넌트의 로컬 state에만 둔다. 탭 전환이나 드로어 닫기로 언마운트되면 사라지고,
// URL·localStorage·텔레메트리·console에는 남기지 않는다.

import React, { useCallback, useEffect, useState } from "react";
import { Check, Copy, KeyRound, Loader2, Plus, RefreshCw, Trash2, TriangleAlert } from "lucide-react";
import { ApiError, api, formatApiError } from "../api";
import { useI18n, type Lang } from "../i18n";
import { copyTextToClipboard } from "../sessionStorage";
import type { AuthTokenEntry } from "../types";
import {
  API_TOKEN_DEFAULT_EXPIRY_DAYS,
  API_TOKEN_EXPIRY_CHOICES,
  API_TOKEN_NAME_MAX,
  apiTokenErrorText,
  apiTokenExpiryLabel,
  apiTokenLimitReached,
  apiTokenNameProblemText,
  apiTokenScopeLabel,
  apiTokenState,
  checkApiTokenName,
  countActiveApiTokens,
  formatApiTokenDate,
  mcpEnvSnippet,
} from "./accountTokens";

export interface CreatedApiToken {
  token: string;
  meta: AuthTokenEntry;
}

export type ApiTokenCopyState = "token" | "env" | "failed" | null;

export interface AccountTokensViewProps {
  lang: Lang;
  /** 만료 판정 기준 시각(ms). */
  now: number;
  /** MCP 환경변수 예시에 넣을 사이트 origin. */
  origin: string;
  tokens: AuthTokenEntry[];
  /** 목록을 아직 못 불러왔으면 null. */
  maxTokens: number | null;
  loading: boolean;
  loadError: string | null;
  nameDraft: string;
  expiryDays: number | null;
  creating: boolean;
  createError: string | null;
  created: CreatedApiToken | null;
  copied: ApiTokenCopyState;
  confirmRevokeId: string | null;
  revokingId: string | null;
  revokeError: string | null;
  onNameChange: (value: string) => void;
  onExpiryChange: (days: number | null) => void;
  onCreate: () => void;
  onCopy: (kind: "token" | "env") => void;
  onDismissCreated: () => void;
  onRefresh: () => void;
  onAskRevoke: (tokenId: string | null) => void;
  onRevoke: (tokenId: string) => void;
}

const NO_EXPIRY_VALUE = "never";

/** 상태를 모두 props로 받는 표시 전용 뷰. 발급 직후·한도·폐기 확인 같은 상태를 그대로 렌더링해 검증할 수 있다. */
export const AccountTokensView: React.FC<AccountTokensViewProps> = ({
  lang,
  now,
  origin,
  tokens,
  maxTokens,
  loading,
  loadError,
  nameDraft,
  expiryDays,
  creating,
  createError,
  created,
  copied,
  confirmRevokeId,
  revokingId,
  revokeError,
  onNameChange,
  onExpiryChange,
  onCreate,
  onCopy,
  onDismissCreated,
  onRefresh,
  onAskRevoke,
  onRevoke,
}) => {
  const tr = (ko: string, en: string, ja: string) => (lang === "ko" ? ko : lang === "ja" ? ja : en);
  const activeCount = countActiveApiTokens(tokens, now);
  const limitReached = maxTokens !== null && apiTokenLimitReached(tokens, maxTokens, now);
  const nameCheck = checkApiTokenName(nameDraft);
  // 빈 입력은 버튼 비활성화로만 알리고, 내용이 있는데 규칙에 어긋날 때만 문구를 보인다.
  const nameProblem =
    !nameCheck.ok && nameCheck.reason !== "empty" ? apiTokenNameProblemText(nameCheck.reason, lang) : null;
  const canCreate = maxTokens !== null && !limitReached && nameCheck.ok && !creating;

  return (
    <div className="account-tokens">
      <div className="account-tokens-head">
        <div className="mybuilds-quota">
          <KeyRound size={13} color="var(--gold)" />
          <strong>{tr("API 토큰", "API Tokens", "APIトークン")}</strong>
          <span className="pill" title={tr("활성 토큰 / 최대", "Active tokens / limit", "有効なトークン / 上限")}>
            {activeCount} / {maxTokens ?? "-"}
          </span>
        </div>
        <button
          type="button"
          className="topbar-icon-btn"
          disabled={loading}
          onClick={onRefresh}
          title={tr("목록 새로고침", "Refresh list", "一覧を更新")}
          aria-label={tr("목록 새로고침", "Refresh list", "一覧を更新")}
        >
          <RefreshCw size={13} className={loading ? "spin" : undefined} />
        </button>
      </div>

      <p className="account-tokens-intro">
        {tr(
          "MCP 클라이언트(Claude 등)가 내 계정으로 빌드 가이드를 작성·발행할 때 쓰는 개인 접근 토큰입니다. 비밀번호처럼 다루고 다른 사람과 공유하지 마세요.",
          "Personal access tokens let an MCP client (such as Claude) write and publish build guides as you. Treat them like passwords and never share them.",
          "MCPクライアント(Claudeなど)があなたのアカウントでビルドガイドを作成・公開するための個人アクセストークンです。パスワードと同様に扱い、他人と共有しないでください。",
        )}
      </p>

      {created && (
        <section
          className="account-tokens-reveal"
          aria-label={tr("새로 발급된 토큰", "New token", "新しく発行したトークン")}
        >
          <div className="account-tokens-reveal-head">
            <TriangleAlert size={14} />
            <strong>
              {tr(
                `"${created.meta.name}" 토큰이 발급되었습니다`,
                `Token "${created.meta.name}" created`,
                `トークン「${created.meta.name}」を発行しました`,
              )}
            </strong>
          </div>
          <p className="account-tokens-warning">
            {tr(
              "이 토큰은 지금 한 번만 표시됩니다. 닫으면 다시 볼 수 없으니 지금 복사해 안전한 곳에 보관하세요.",
              "This token is shown only once. You cannot see it again after closing, so copy it now and keep it somewhere safe.",
              "このトークンは今回だけ表示されます。閉じると二度と表示できないため、今すぐコピーして安全な場所に保管してください。",
            )}
          </p>
          <div className="account-tokens-secret-row">
            <input
              type="text"
              readOnly
              className="input-field account-tokens-secret"
              value={created.token}
              autoComplete="off"
              spellCheck={false}
              aria-label={tr("발급된 토큰", "Issued token", "発行されたトークン")}
              onFocus={(e) => e.currentTarget.select()}
            />
            <button type="button" className="btn btn-sm btn-gold" onClick={() => onCopy("token")}>
              {copied === "token" ? <Check size={12} /> : <Copy size={12} />}
              <span>{copied === "token" ? tr("복사됨", "Copied", "コピー済み") : tr("복사", "Copy", "コピー")}</span>
            </button>
          </div>
          <div className="account-tokens-env-head">
            <span>{tr("MCP 서버 환경변수", "MCP server environment", "MCPサーバーの環境変数")}</span>
            <button type="button" className="btn btn-sm" onClick={() => onCopy("env")}>
              {copied === "env" ? <Check size={12} /> : <Copy size={12} />}
              <span>{copied === "env" ? tr("복사됨", "Copied", "コピー済み") : tr("복사", "Copy", "コピー")}</span>
            </button>
          </div>
          <pre className="account-tokens-env">{mcpEnvSnippet(origin, created.token)}</pre>
          {copied === "failed" && (
            <div className="account-tokens-error" role="alert">
              {tr(
                "클립보드에 복사하지 못했습니다. 위 칸을 직접 선택해 복사해 주세요.",
                "Could not copy to the clipboard. Select the text above and copy it manually.",
                "クリップボードにコピーできませんでした。上の欄を選択して手動でコピーしてください。",
              )}
            </div>
          )}
          <button type="button" className="btn btn-sm account-tokens-dismiss" onClick={onDismissCreated}>
            {tr("보관했습니다, 닫기", "I saved it, close", "保管しました。閉じる")}
          </button>
        </section>
      )}

      <form
        className="account-tokens-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (canCreate) onCreate();
        }}
      >
        <div className="account-tokens-form-row">
          <input
            type="text"
            className="input-field account-tokens-name"
            value={nameDraft}
            maxLength={API_TOKEN_NAME_MAX}
            disabled={creating}
            placeholder={tr("토큰 이름 (예: Claude Desktop)", "Token name (e.g. Claude Desktop)", "トークン名(例: Claude Desktop)")}
            aria-label={tr("토큰 이름", "Token name", "トークン名")}
            onChange={(e) => onNameChange(e.target.value)}
          />
          <select
            className="select-field account-tokens-expiry"
            value={expiryDays === null ? NO_EXPIRY_VALUE : String(expiryDays)}
            disabled={creating}
            aria-label={tr("만료 기간", "Expires in", "有効期限")}
            onChange={(e) =>
              onExpiryChange(e.target.value === NO_EXPIRY_VALUE ? null : Number(e.target.value))
            }
          >
            {API_TOKEN_EXPIRY_CHOICES.map((days) => (
              <option key={days ?? NO_EXPIRY_VALUE} value={days === null ? NO_EXPIRY_VALUE : String(days)}>
                {apiTokenExpiryLabel(days, lang)}
              </option>
            ))}
          </select>
          <button type="submit" className="btn btn-sm btn-gold" disabled={!canCreate}>
            {creating ? <Loader2 size={12} className="spin" /> : <Plus size={12} />}
            <span>{tr("토큰 발급", "Create token", "トークン発行")}</span>
          </button>
        </div>
        {limitReached && (
          <div className="account-tokens-note">
            {tr(
              `활성 토큰은 최대 ${maxTokens}개입니다. 쓰지 않는 토큰을 폐기하면 새로 발급할 수 있습니다.`,
              `You can have at most ${maxTokens} active tokens. Revoke one you no longer use to create another.`,
              `有効なトークンは最大${maxTokens}個です。使っていないトークンを無効化すると新しく発行できます。`,
            )}
          </div>
        )}
        {nameProblem && <div className="account-tokens-error">{nameProblem}</div>}
        {createError && (
          <div className="account-tokens-error" role="alert">
            {createError}
          </div>
        )}
      </form>

      {revokeError && (
        <div className="account-tokens-error" role="alert">
          {revokeError}
        </div>
      )}

      {loading && tokens.length === 0 ? (
        <div className="mybuilds-empty">
          <Loader2 size={20} className="spin" color="var(--gold)" />
          <span>{tr("토큰 목록을 불러오는 중...", "Loading your tokens...", "トークン一覧を読み込み中...")}</span>
        </div>
      ) : loadError && tokens.length === 0 ? (
        <div className="mybuilds-empty" role="alert">
          <strong>{tr("토큰 목록을 불러오지 못했습니다", "Could not load your tokens", "トークン一覧を読み込めませんでした")}</strong>
          <span>{loadError}</span>
          <button type="button" className="btn btn-sm btn-gold" onClick={onRefresh}>
            {tr("다시 시도", "Retry", "再試行")}
          </button>
        </div>
      ) : tokens.length === 0 ? (
        <div className="mybuilds-empty">
          <KeyRound size={22} color="var(--text-muted)" />
          <strong>{tr("아직 발급한 토큰이 없습니다", "No tokens yet", "まだトークンがありません")}</strong>
        </div>
      ) : (
        tokens.map((entry) => {
          const state = apiTokenState(entry, now);
          const confirming = confirmRevokeId === entry.tokenId;
          const isRevoking = revokingId === entry.tokenId;
          return (
            <div key={entry.tokenId} className={`mybuilds-item account-tokens-item is-${state}`}>
              <div className="account-tokens-item-main">
                <div className="mybuilds-item-top">
                  <span className="mybuilds-item-name">{entry.name}</span>
                  <span className={`account-tokens-state is-${state}`}>
                    {state === "expired" ? tr("만료됨", "Expired", "期限切れ") : tr("활성", "Active", "有効")}
                  </span>
                </div>
                <code className="account-tokens-prefix">{entry.prefix}…</code>
                <div className="account-tokens-scopes">
                  {entry.scopes.map((scope) => (
                    <span key={scope} className="account-tokens-scope">
                      {apiTokenScopeLabel(scope, lang)}
                    </span>
                  ))}
                </div>
                <div className="mybuilds-item-meta">
                  <span>
                    {tr("생성", "Created", "作成")} {formatApiTokenDate(entry.createdAt)}
                  </span>
                  <span>
                    {entry.lastUsedAt === null
                      ? tr("사용 기록 없음", "Never used", "未使用")
                      : `${tr("마지막 사용", "Last used", "最終使用")} ${formatApiTokenDate(entry.lastUsedAt)}`}
                  </span>
                  <span>
                    {entry.expiresAt === null
                      ? tr("만료 없음", "No expiry", "無期限")
                      : `${tr("만료", "Expires", "期限")} ${formatApiTokenDate(entry.expiresAt)}`}
                  </span>
                </div>
              </div>
              <div className="mybuilds-item-actions">
                {confirming ? (
                  <div className="mybuilds-confirm-del">
                    <button
                      type="button"
                      className="btn btn-sm mybuilds-del-yes"
                      disabled={isRevoking}
                      title={tr(
                        "이 토큰을 쓰는 MCP 연결은 즉시 끊깁니다",
                        "MCP clients using this token stop working immediately",
                        "このトークンを使うMCP接続はすぐに切断されます",
                      )}
                      onClick={() => onRevoke(entry.tokenId)}
                    >
                      {isRevoking ? <Loader2 size={11} className="spin" /> : tr("폐기", "Revoke", "無効化")}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={isRevoking}
                      onClick={() => onAskRevoke(null)}
                    >
                      {tr("취소", "Cancel", "キャンセル")}
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="topbar-icon-btn"
                    disabled={revokingId !== null}
                    title={tr("토큰 폐기", "Revoke token", "トークンを無効化")}
                    aria-label={tr(`${entry.name} 토큰 폐기`, `Revoke token ${entry.name}`, `トークン${entry.name}を無効化`)}
                    onClick={() => onAskRevoke(entry.tokenId)}
                  >
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            </div>
          );
        })
      )}
    </div>
  );
};

export interface AccountTokensPanelProps {
  /** 평문 토큰이 화면에 떠 있는지 알린다. 드로어는 그동안 배경 클릭으로 닫히지 않게 한다. */
  onRevealChange?: (visible: boolean) => void;
}

/** 토큰 API를 호출하고 상태를 관리하는 컨테이너. 탭을 열 때 목록을 지연 로드한다. */
export const AccountTokensPanel: React.FC<AccountTokensPanelProps> = ({ onRevealChange }) => {
  const { lang, isKo } = useI18n();
  const [tokens, setTokens] = useState<AuthTokenEntry[]>([]);
  const [maxTokens, setMaxTokens] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  // 오류는 원본을 보관하고 렌더링 때 현재 언어로 문구를 만든다(언어 전환 시에도 맞는 문구).
  const [loadError, setLoadError] = useState<unknown>(null);
  const [nameDraft, setNameDraft] = useState("");
  const [expiryDays, setExpiryDays] = useState<number | null>(API_TOKEN_DEFAULT_EXPIRY_DAYS);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<unknown>(null);
  const [created, setCreated] = useState<CreatedApiToken | null>(null);
  const [copied, setCopied] = useState<ApiTokenCopyState>(null);
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [revokeError, setRevokeError] = useState<unknown>(null);

  const describeError = (err: unknown): string | null => {
    if (err === null) return null;
    const code = err instanceof ApiError ? err.code : undefined;
    return apiTokenErrorText(code, lang, maxTokens) ?? formatApiError(err, isKo);
  };

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await api.myApiTokens();
      setTokens(res.tokens);
      setMaxTokens(res.maxTokens);
    } catch (err) {
      setLoadError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    onRevealChange?.(created !== null);
  }, [created, onRevealChange]);

  useEffect(() => () => onRevealChange?.(false), [onRevealChange]);

  const handleCreate = async () => {
    const check = checkApiTokenName(nameDraft);
    if (!check.ok || creating) return;
    setCreating(true);
    setCreateError(null);
    try {
      const res = await api.createApiToken({ name: check.name, expiresInDays: expiryDays });
      setCreated({ token: res.token, meta: res.meta });
      setCopied(null);
      setNameDraft("");
      setTokens((prev) => [res.meta, ...prev.filter((entry) => entry.tokenId !== res.meta.tokenId)]);
    } catch (err) {
      setCreateError(err);
      // 다른 기기에서 발급해 한도에 닿았을 수 있으니 목록을 서버 기준으로 다시 맞춘다.
      if (err instanceof ApiError && err.code === "token_limit_reached") void load();
    } finally {
      setCreating(false);
    }
  };

  const handleRevoke = async (tokenId: string) => {
    if (revokingId) return;
    setRevokingId(tokenId);
    setRevokeError(null);
    try {
      await api.revokeApiToken(tokenId);
      setTokens((prev) => prev.filter((entry) => entry.tokenId !== tokenId));
      setCreated((prev) => (prev?.meta.tokenId === tokenId ? null : prev));
      setConfirmRevokeId(null);
    } catch (err) {
      setRevokeError(err);
      if (err instanceof ApiError && err.code === "token_not_found") {
        setConfirmRevokeId(null);
        setCreated((prev) => (prev?.meta.tokenId === tokenId ? null : prev));
        void load();
      }
    } finally {
      setRevokingId(null);
    }
  };

  const handleCopy = async (kind: "token" | "env") => {
    if (!created) return;
    const text = kind === "token" ? created.token : mcpEnvSnippet(window.location.origin, created.token);
    const ok = await copyTextToClipboard(text);
    if (!ok) {
      setCopied("failed");
      return;
    }
    setCopied(kind);
    window.setTimeout(() => setCopied((prev) => (prev === kind ? null : prev)), 1800);
  };

  return (
    <AccountTokensView
      lang={lang}
      now={Date.now()}
      origin={typeof window !== "undefined" ? window.location.origin : ""}
      tokens={tokens}
      maxTokens={maxTokens}
      loading={loading}
      loadError={describeError(loadError)}
      nameDraft={nameDraft}
      expiryDays={expiryDays}
      creating={creating}
      createError={describeError(createError)}
      created={created}
      copied={copied}
      confirmRevokeId={confirmRevokeId}
      revokingId={revokingId}
      revokeError={describeError(revokeError)}
      onNameChange={(value) => {
        setNameDraft(value);
        if (createError) setCreateError(null);
      }}
      onExpiryChange={setExpiryDays}
      onCreate={() => void handleCreate()}
      onCopy={(kind) => void handleCopy(kind)}
      onDismissCreated={() => {
        setCreated(null);
        setCopied(null);
      }}
      onRefresh={() => void load()}
      onAskRevoke={(tokenId) => {
        setRevokeError(null);
        setConfirmRevokeId(tokenId);
      }}
      onRevoke={(tokenId) => void handleRevoke(tokenId)}
    />
  );
};
