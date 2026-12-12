// Google OAuth 계정 버튼 및 "내 빌드(My Builds)" 관리 드로어 컴포넌트

import React, { useMemo, useState } from "react";
import {
  Check,
  Cloud,
  FolderOpen,
  Link2,
  Loader2,
  LogOut,
  Pencil,
  RefreshCw,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { api, formatApiError } from "../api";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import { copyTextToClipboard, formatRelativeTime } from "../sessionStorage";
import type { AccountBuildEntry, AuthStatus, GameId } from "../types";

const GoogleGIcon: React.FC<{ size?: number }> = ({ size = 14 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
    <path
      fill="#EA4335"
      d="M12 10.2v3.9h5.4c-.2 1.4-1.6 4.1-5.4 4.1-3.3 0-6-2.7-6-6.2s2.7-6.2 6-6.2c1.9 0 3.1.8 3.9 1.5l2.7-2.6C16.9 3 14.7 2 12 2 6.5 2 2 6.5 2 12s4.5 10 10 10c5.8 0 9.6-4.1 9.6-9.8 0-.7-.1-1.3-.2-2H12z"
    />
    <path
      fill="#34A853"
      d="M3.2 7.3l3.2 2.4C7.3 7.6 9.5 6 12 6c1.9 0 3.1.8 3.9 1.5l2.7-2.6C16.9 3 14.7 2 12 2 8.1 2 4.8 4.2 3.2 7.3z"
    />
    <path
      fill="#FBBC05"
      d="M12 22c2.6 0 4.9-.9 6.5-2.4l-3-2.5c-.8.6-2 1.1-3.5 1.1-2.7 0-5-1.8-5.8-4.3l-3.2 2.5C4.6 19.7 8 22 12 22z"
    />
    <path
      fill="#4285F4"
      d="M21.6 12.2c0-.7-.1-1.3-.2-2H12v3.9h5.4c-.3 1.4-1.1 2.5-2.3 3.2l3 2.5c1.8-1.6 3.5-4.1 3.5-7.6z"
    />
  </svg>
);

function fmtCompactStat(val: number | undefined): string | null {
  if (typeof val !== "number" || !Number.isFinite(val) || val <= 0) return null;
  if (val >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (val >= 10_000) return `${(val / 1_000).toFixed(1)}K`;
  return Math.round(val).toLocaleString();
}

export interface AccountControlProps {
  auth: AuthStatus | null;
  buildCount?: number;
  compact?: boolean;
  onOpenBuilds: () => void;
}

export const AccountControl: React.FC<AccountControlProps> = ({
  auth,
  buildCount,
  compact = false,
  onOpenBuilds,
}) => {
  const { t } = useI18n();
  if (!auth || (!auth.enabled && !auth.user)) return null;

  if (!auth.user) {
    const nextPath =
      typeof window !== "undefined" ? window.location.pathname + window.location.search : "/";
    return (
      <a
        href={api.googleLoginUrl(nextPath)}
        className={`account-login-btn ${compact ? "is-compact" : ""}`}
        title={t(
          "Google 계정으로 로그인해 내 빌드를 저장하고 어디서든 이어서 편집하세요",
          "Sign in with Google to save and edit your builds across devices",
        )}
      >
        <GoogleGIcon size={14} />
        <span>{compact ? t("로그인", "Sign in") : t("Google 로그인", "Sign in with Google")}</span>
      </a>
    );
  }

  const count = buildCount ?? auth.buildCount;
  const initial = (auth.user.name || auth.user.email || "U").trim().charAt(0).toUpperCase();

  return (
    <button
      type="button"
      className={`account-user-btn ${compact ? "is-compact" : ""}`}
      onClick={onOpenBuilds}
      title={t(
        `${auth.user.name} · 내 계정 빌드 (${count}/${auth.buildLimit}) 열기`,
        `${auth.user.name} · Open My Builds (${count}/${auth.buildLimit})`,
      )}
    >
      {auth.user.avatarUrl ? (
        <img
          src={auth.user.avatarUrl}
          alt=""
          className="account-avatar"
          referrerPolicy="no-referrer"
        />
      ) : (
        <span className="account-avatar-fallback" aria-hidden="true">
          {initial}
        </span>
      )}
      <span className="account-user-label">
        {compact ? t("내 빌드", "My Builds") : auth.user.name}
      </span>
      <span className="account-build-pill">{count}</span>
    </button>
  );
};

export interface MyBuildsDrawerProps {
  open: boolean;
  auth: AuthStatus;
  builds: AccountBuildEntry[];
  loading: boolean;
  busy: boolean;
  currentSessionId?: string | null;
  onClose: () => void;
  onRefresh: () => void;
  onOpenBuild: (entry: AccountBuildEntry) => void;
  onDeleteBuild: (sessionId: string) => Promise<void>;
  onUpdateNickname: (name: string) => Promise<void>;
  onLogout: () => Promise<void>;
}

export const MyBuildsDrawer: React.FC<MyBuildsDrawerProps> = ({
  open,
  auth,
  builds,
  loading,
  busy,
  currentSessionId = null,
  onClose,
  onRefresh,
  onOpenBuild,
  onDeleteBuild,
  onUpdateNickname,
  onLogout,
}) => {
  const { isKo, t } = useI18n();
  const { translateClass } = useGameI18n();
  const [query, setQuery] = useState("");
  const [gameFilter, setGameFilter] = useState<"all" | GameId>("all");
  const [confirmDeleteSid, setConfirmDeleteSid] = useState<string | null>(null);
  const [deletingSid, setDeletingSid] = useState<string | null>(null);
  const [copiedSid, setCopiedSid] = useState<string | null>(null);
  const [loggingOut, setLoggingOut] = useState(false);
  const [editingNickname, setEditingNickname] = useState(false);
  const [nicknameDraft, setNicknameDraft] = useState("");
  const [savingNickname, setSavingNickname] = useState(false);
  const [nicknameError, setNicknameError] = useState<string | null>(null);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return builds.filter((b) => {
      if (gameFilter !== "all" && b.game !== gameFilter) return false;
      if (!q) return true;
      const hay = [
        b.name,
        b.summary?.className ?? "",
        b.summary?.ascendClassName ?? "",
      ]
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }, [builds, gameFilter, query]);

  if (!open || !auth.user) return null;

  const handleCopyLink = async (sid: string) => {
    const url = `${window.location.origin}/b/${encodeURIComponent(sid)}`;
    const ok = await copyTextToClipboard(url);
    if (ok) {
      setCopiedSid(sid);
      window.setTimeout(() => setCopiedSid((prev) => (prev === sid ? null : prev)), 1800);
    }
  };

  const handleConfirmDelete = async (sid: string) => {
    setDeletingSid(sid);
    try {
      await onDeleteBuild(sid);
      setConfirmDeleteSid(null);
    } finally {
      setDeletingSid(null);
    }
  };

  const handleLogoutClick = async () => {
    setLoggingOut(true);
    try {
      await onLogout();
    } finally {
      setLoggingOut(false);
    }
  };

  const startNicknameEdit = () => {
    setNicknameDraft(auth.user?.name ?? "");
    setNicknameError(null);
    setEditingNickname(true);
  };

  const handleSaveNickname = async () => {
    const trimmed = nicknameDraft.replace(/\s+/g, " ").trim();
    if (!trimmed) {
      setNicknameError(t("닉네임을 입력해 주세요.", "Please enter a nickname."));
      return;
    }
    if (trimmed === auth.user?.name) {
      setEditingNickname(false);
      setNicknameError(null);
      return;
    }
    setSavingNickname(true);
    setNicknameError(null);
    try {
      await onUpdateNickname(trimmed);
      setEditingNickname(false);
    } catch (err) {
      setNicknameError(formatApiError(err, isKo));
    } finally {
      setSavingNickname(false);
    }
  };

  const initial = (auth.user.name || auth.user.email || "U").trim().charAt(0).toUpperCase();

  return (
    <div
      className="mybuilds-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t("내 계정 빌드", "My Account Builds")}
      onClick={onClose}
    >
      <aside className="mybuilds-drawer" onClick={(e) => e.stopPropagation()}>
        <header className="mybuilds-head">
          <div className="mybuilds-profile">
            {auth.user.avatarUrl ? (
              <img
                src={auth.user.avatarUrl}
                alt=""
                className="account-avatar is-lg"
                referrerPolicy="no-referrer"
              />
            ) : (
              <span className="account-avatar-fallback is-lg" aria-hidden="true">
                {initial}
              </span>
            )}
            <div className="mybuilds-profile-text">
              {editingNickname ? (
                <div className="mybuilds-nickname-edit">
                  <input
                    type="text"
                    className="input-field mybuilds-nickname-input"
                    value={nicknameDraft}
                    maxLength={30}
                    autoFocus
                    disabled={savingNickname}
                    aria-label={t("새 닉네임", "New nickname")}
                    onChange={(e) => {
                      setNicknameDraft(e.target.value);
                      if (nicknameError) setNicknameError(null);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") void handleSaveNickname();
                      if (e.key === "Escape") {
                        setEditingNickname(false);
                        setNicknameError(null);
                      }
                    }}
                  />
                  <button
                    type="button"
                    className="btn btn-sm btn-gold"
                    disabled={savingNickname}
                    onClick={() => void handleSaveNickname()}
                    title={t("닉네임 저장", "Save nickname")}
                  >
                    {savingNickname ? <Loader2 size={11} className="spin" /> : <Check size={12} />}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={savingNickname}
                    onClick={() => {
                      setEditingNickname(false);
                      setNicknameError(null);
                    }}
                    title={t("취소", "Cancel")}
                  >
                    <X size={12} />
                  </button>
                </div>
              ) : (
                <div className="mybuilds-name-row">
                  <strong>{auth.user.name}</strong>
                  <button
                    type="button"
                    className="mybuilds-name-edit-btn"
                    onClick={startNicknameEdit}
                    title={t("닉네임 변경", "Edit nickname")}
                    aria-label={t("닉네임 변경", "Edit nickname")}
                  >
                    <Pencil size={11} />
                    <span>{t("변경", "Edit")}</span>
                  </button>
                </div>
              )}
              <span>{auth.user.email}</span>
              {nicknameError && <div className="mybuilds-nickname-error">{nicknameError}</div>}
            </div>
          </div>
          <div className="mybuilds-head-actions">
            <button
              type="button"
              className="btn btn-sm"
              disabled={loggingOut}
              onClick={() => void handleLogoutClick()}
              title={t("로그아웃", "Sign out")}
            >
              {loggingOut ? <Loader2 size={12} className="spin" /> : <LogOut size={12} />}
              <span>{t("로그아웃", "Sign out")}</span>
            </button>
            <button
              type="button"
              className="topbar-icon-btn"
              onClick={onClose}
              aria-label={t("닫기", "Close")}
            >
              <X size={15} />
            </button>
          </div>
        </header>

        <div className="mybuilds-subhead">
          <div className="mybuilds-quota">
            <Cloud size={13} color="var(--gold)" />
            <strong>{t("내 계정 빌드", "My Saved Builds")}</strong>
            <span className="pill">
              {builds.length} / {auth.buildLimit}
            </span>
          </div>
          <button
            type="button"
            className="topbar-icon-btn"
            disabled={loading}
            onClick={onRefresh}
            title={t("목록 새로고침", "Refresh list")}
            aria-label={t("목록 새로고침", "Refresh list")}
          >
            <RefreshCw size={13} className={loading ? "spin" : undefined} />
          </button>
        </div>

        <div className="mybuilds-filters">
          <div className="mybuilds-search">
            <Search size={13} />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t("빌드 이름·전직 검색", "Search build name or ascendancy")}
            />
          </div>
          <div className="mybuilds-game-tabs" role="tablist">
            {(["all", "poe2", "poe1"] as const).map((g) => (
              <button
                key={g}
                type="button"
                role="tab"
                aria-selected={gameFilter === g}
                className={`btn btn-sm ${gameFilter === g ? "btn-gold" : ""}`}
                onClick={() => setGameFilter(g)}
              >
                {g === "all" ? t("전체", "All") : g === "poe2" ? "PoE 2" : "PoE 1"}
              </button>
            ))}
          </div>
        </div>

        <div className="mybuilds-list">
          {loading && builds.length === 0 ? (
            <div className="mybuilds-empty">
              <Loader2 size={20} className="spin" color="var(--gold)" />
              <span>{t("저장된 빌드를 불러오는 중...", "Loading your saved builds...")}</span>
            </div>
          ) : filtered.length === 0 ? (
            <div className="mybuilds-empty">
              <FolderOpen size={22} color="var(--text-muted)" />
              <strong>
                {builds.length === 0
                  ? t("아직 계정에 저장된 빌드가 없습니다", "No builds saved to your account yet")
                  : t("조건에 맞는 빌드가 없습니다", "No matching builds")}
              </strong>
              <span>
                {builds.length === 0
                  ? t(
                      "새 빌드를 만들거나 PoB 코드를 가져오면 계정에 자동 저장되어 PC·모바일 어디서든 이어서 편집할 수 있습니다.",
                      "Create or import any build while signed in to save it permanently and keep editing from any device.",
                    )
                  : t("검색어나 게임 필터를 변경해 보세요.", "Try a different search query or game filter.")}
              </span>
            </div>
          ) : (
            filtered.map((entry) => {
              const isCurrent = entry.sessionId === currentSessionId;
              const roleRaw =
                entry.summary?.ascendClassName && entry.summary.ascendClassName !== "None"
                  ? entry.summary.ascendClassName
                  : entry.summary?.className ?? "";
              const roleLabel = roleRaw ? translateClass(entry.game, roleRaw).text : "";
              const dps = fmtCompactStat(entry.summary?.shareStats?.CombinedDPS);
              const ehp = fmtCompactStat(entry.summary?.shareStats?.TotalEHP);
              const confirming = confirmDeleteSid === entry.sessionId;
              const isDeleting = deletingSid === entry.sessionId;

              return (
                <div
                  key={entry.sessionId}
                  className={`mybuilds-item ${isCurrent ? "is-current" : ""}`}
                >
                  <button
                    type="button"
                    className="mybuilds-item-main"
                    disabled={busy || isDeleting}
                    onClick={() => onOpenBuild(entry)}
                  >
                    <div className="mybuilds-item-top">
                      <span className={`game-badge ${entry.game}`}>
                        {entry.game === "poe2" ? "PoE 2" : "PoE 1"}
                      </span>
                      <span className="mybuilds-item-name">{entry.name}</span>
                      {isCurrent && (
                        <span className="pill ok">{t("현재 열림", "Active")}</span>
                      )}
                    </div>
                    <div className="mybuilds-item-meta">
                      <span>
                        Lv.{entry.summary?.level ?? 90}
                        {roleLabel ? ` · ${roleLabel}` : ""}
                      </span>
                      {dps && <span>DPS {dps}</span>}
                      {ehp && <span>EHP {ehp}</span>}
                      <span className="mybuilds-item-time">
                        {formatRelativeTime(entry.updatedAt * 1000, isKo)}
                      </span>
                    </div>
                  </button>
                  <div className="mybuilds-item-actions">
                    <button
                      type="button"
                      className="topbar-icon-btn"
                      title={
                        copiedSid === entry.sessionId
                          ? t("링크 복사됨", "Link copied")
                          : t("빌드 URL 복사", "Copy build URL")
                      }
                      aria-label={t("빌드 URL 복사", "Copy build URL")}
                      onClick={() => void handleCopyLink(entry.sessionId)}
                    >
                      {copiedSid === entry.sessionId ? <Check size={13} /> : <Link2 size={13} />}
                    </button>
                    {confirming ? (
                      <div className="mybuilds-confirm-del">
                        <button
                          type="button"
                          className="btn btn-sm mybuilds-del-yes"
                          disabled={isDeleting}
                          onClick={() => void handleConfirmDelete(entry.sessionId)}
                        >
                          {isDeleting ? <Loader2 size={11} className="spin" /> : t("삭제", "Delete")}
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={isDeleting}
                          onClick={() => setConfirmDeleteSid(null)}
                        >
                          {t("취소", "Cancel")}
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="topbar-icon-btn"
                        disabled={isDeleting}
                        title={t("내 계정에서 빌드 삭제", "Delete build from account")}
                        aria-label={t("내 계정에서 빌드 삭제", "Delete build from account")}
                        onClick={() => setConfirmDeleteSid(entry.sessionId)}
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
      </aside>
    </div>
  );
};
