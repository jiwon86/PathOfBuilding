// Google OAuth 계정 버튼 및 "내 빌드(My Builds)" 관리 드로어 컴포넌트

import React, { useEffect, useMemo, useState } from "react";
import {
  Camera,
  Check,
  CheckSquare,
  Cloud,
  FolderOpen,
  KeyRound,
  Link2,
  Loader2,
  LogOut,
  Pencil,
  RefreshCw,
  ScrollText,
  Search,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { api, formatApiError } from "../api";
import { useGameI18n } from "../gameI18n";
import { guideDetailPath } from "../guides/route";
import type { MyGuideSummary } from "../guides/types";
import { useI18n } from "../i18n";
import { copyTextToClipboard, formatRelativeTime } from "../sessionStorage";
import type { AccountBuildEntry, AuthStatus, GameId } from "../types";
import { AccountTokensPanel } from "./AccountTokensPanel";
import { AscendancyPortraitBackdrop } from "./AscendancyPortraitBackdrop";
import { GameBadge } from "./BrandPrimitives";
import { ProfileAvatarModal } from "./ProfileAvatarModal";

export const GoogleGIcon: React.FC<{ size?: number }> = ({ size = 14 }) => (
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
  const { tKey } = useI18n();
  if (!auth || (!auth.enabled && !auth.user)) return null;

  if (!auth.user) {
    const nextPath =
      typeof window !== "undefined" ? window.location.pathname + window.location.search : "/";
    return (
      <a
        href={api.googleLoginUrl(nextPath)}
        className={`account-login-btn ${compact ? "is-compact" : ""}`}
        title={tKey(
          "account.signInTitle",
          "Sign in with Google to save and edit your builds across devices",
        )}
      >
        <GoogleGIcon size={14} />
        <span>
          {compact
            ? tKey("account.signIn", "Sign in")
            : tKey("account.signInGoogle", "Sign in with Google")}
        </span>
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
      title={tKey("account.openMyBuildsTitle", "{name} · Open My Builds ({count}/{limit})", {
        name: auth.user.name,
        count,
        limit: auth.buildLimit,
      })}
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
        {compact ? tKey("account.myBuilds", "My Builds") : auth.user.name}
      </span>
      <span className="account-build-pill">{count}</span>
    </button>
  );
};

export interface BulkDeleteResult {
  deletedIds: string[];
  failedIds: string[];
  errorMessage?: string | null;
}

export interface MyBuildsDrawerProps {
  open: boolean;
  auth: AuthStatus;
  builds: AccountBuildEntry[];
  guides?: MyGuideSummary[];
  loading: boolean;
  guidesLoading?: boolean;
  buildsError?: string | null;
  guidesError?: string | null;
  busy: boolean;
  currentSessionId?: string | null;
  onClose: () => void;
  onRefresh: () => void;
  onRefreshGuides?: () => void;
  onOpenBuild: (entry: AccountBuildEntry) => void;
  onDeleteBuild: (sessionId: string) => Promise<void>;
  onDeleteBuilds?: (
    sessionIds: string[],
    onProgress?: (done: number, total: number) => void,
  ) => Promise<BulkDeleteResult>;
  onOpenGuide?: (guide: MyGuideSummary) => void;
  onEditGuide?: (guide: MyGuideSummary) => void;
  onDeleteGuide?: (guideId: string) => Promise<void>;
  onDeleteGuides?: (
    guideIds: string[],
    onProgress?: (done: number, total: number) => void,
  ) => Promise<BulkDeleteResult>;
  onUpdateNickname: (name: string) => Promise<void>;
  onUploadAvatar?: (file: Blob | File, filename?: string) => Promise<void>;
  onResetAvatar?: () => Promise<void>;
  onLogout: () => Promise<void>;
}

export const MyBuildsDrawer: React.FC<MyBuildsDrawerProps> = ({
  open,
  auth,
  builds,
  guides = [],
  loading,
  guidesLoading = false,
  buildsError = null,
  guidesError = null,
  busy,
  currentSessionId = null,
  onClose,
  onRefresh,
  onRefreshGuides,
  onOpenBuild,
  onDeleteBuild,
  onDeleteBuilds,
  onOpenGuide,
  onEditGuide,
  onDeleteGuide,
  onDeleteGuides,
  onUpdateNickname,
  onUploadAvatar,
  onResetAvatar,
  onLogout,
}) => {
  const { isKo, lang, t } = useI18n();
  const isJa = lang === "ja";
  const tr = (ko: string, en: string, ja: string) => (isKo ? ko : isJa ? ja : en);
  const { translateClass } = useGameI18n();
  const [drawerTab, setDrawerTab] = useState<"builds" | "guides" | "tokens">("builds");
  // API 토큰 탭에 방금 발급한 평문 토큰이 떠 있는 동안에는 배경 클릭·닫기·탭 전환 전에 확인 경고를 표시한다.
  const [tokenRevealPending, setTokenRevealPending] = useState(false);
  const [pendingTokenLeave, setPendingTokenLeave] = useState<
    { kind: "close" } | { kind: "tab"; tab: "builds" | "guides" } | null
  >(null);
  const [query, setQuery] = useState("");
  const [gameFilter, setGameFilter] = useState<"all" | GameId>("all");
  const [confirmDeleteSid, setConfirmDeleteSid] = useState<string | null>(null);
  const [deletingSid, setDeletingSid] = useState<string | null>(null);
  const [confirmDeleteGuideId, setConfirmDeleteGuideId] = useState<string | null>(null);
  const [deletingGuideId, setDeletingGuideId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  // 다건 선택 삭제 상태 (활성 탭·현재 필터에 표시된 항목만 대상으로 동작한다)
  const [selectMode, setSelectMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [confirmBulkDelete, setConfirmBulkDelete] = useState(false);
  const [bulkDeleting, setBulkDeleting] = useState(false);
  const [bulkProgress, setBulkProgress] = useState<{ done: number; total: number } | null>(null);
  const [bulkError, setBulkError] = useState<string | null>(null);
  const [copiedSid, setCopiedSid] = useState<string | null>(null);
  const [loggingOut, setLoggingOut] = useState(false);
  const [editingNickname, setEditingNickname] = useState(false);
  const [nicknameDraft, setNicknameDraft] = useState("");
  const [savingNickname, setSavingNickname] = useState(false);
  const [nicknameError, setNicknameError] = useState<string | null>(null);
  const [avatarModalOpen, setAvatarModalOpen] = useState(false);

  // 드로어가 닫히거나 탭이 전환되면 다건 선택 상태, 삭제 오류 및 아바타 모달을 초기화한다.
  useEffect(() => {
    if (!open) {
      setSelectMode(false);
      setSelectedIds([]);
      setConfirmBulkDelete(false);
      setBulkError(null);
      setBulkProgress(null);
      setDeleteError(null);
      setPendingTokenLeave(null);
      setAvatarModalOpen(false);
    }
  }, [open]);

  useEffect(() => {
    setSelectMode(false);
    setSelectedIds([]);
    setConfirmBulkDelete(false);
    setBulkError(null);
    setBulkProgress(null);
    setDeleteError(null);
  }, [drawerTab]);

  useEffect(() => {
    if (!tokenRevealPending || drawerTab !== "tokens") {
      setPendingTokenLeave(null);
    }
  }, [tokenRevealPending, drawerTab]);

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

  const filteredGuides = useMemo(() => {
    const q = query.trim().toLowerCase();
    return guides.filter((g) => {
      if (gameFilter !== "all" && g.game !== gameFilter) return false;
      if (!q) return true;
      const hay = [g.title, g.subtitle, g.className, g.ascendancy, g.mainSkill]
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }, [guides, gameFilter, query]);

  const visibleIds = useMemo(
    () =>
      drawerTab === "builds"
        ? filtered.map((b) => b.sessionId)
        : drawerTab === "guides"
          ? filteredGuides.map((g) => g.guideId)
          : [],
    [drawerTab, filtered, filteredGuides],
  );
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  // 현재 필터/검색에 노출된 항목만 선택 집계 및 일괄 삭제 대상으로 제한해 숨겨진 항목 오삭제를 방지한다.
  const selectedVisibleIds = useMemo(
    () => visibleIds.filter((id) => selectedSet.has(id)),
    [visibleIds, selectedSet],
  );
  const allVisibleSelected =
    visibleIds.length > 0 && selectedVisibleIds.length === visibleIds.length;
  const canBulkDeleteCurrentTab =
    drawerTab === "builds"
      ? builds.length > 0
      : drawerTab === "guides" && Boolean(onDeleteGuide) && guides.length > 0;

  if (!open || !auth.user) return null;

  const exitSelectMode = () => {
    if (bulkDeleting) return;
    setSelectMode(false);
    setSelectedIds([]);
    setConfirmBulkDelete(false);
    setBulkError(null);
    setBulkProgress(null);
  };

  const toggleSelectMode = () => {
    if (bulkDeleting) return;
    if (selectMode) {
      exitSelectMode();
    } else {
      setConfirmDeleteSid(null);
      setConfirmDeleteGuideId(null);
      setSelectedIds([]);
      setConfirmBulkDelete(false);
      setBulkError(null);
      setDeleteError(null);
      setSelectMode(true);
    }
  };

  const toggleItemSelection = (id: string) => {
    if (bulkDeleting) return;
    setConfirmBulkDelete(false);
    setBulkError(null);
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  };

  const toggleSelectAllVisible = () => {
    if (bulkDeleting || visibleIds.length === 0) return;
    setConfirmBulkDelete(false);
    setBulkError(null);
    if (allVisibleSelected) {
      const visibleSet = new Set(visibleIds);
      setSelectedIds((prev) => prev.filter((id) => !visibleSet.has(id)));
    } else {
      setSelectedIds((prev) => {
        const merged = new Set(prev);
        for (const id of visibleIds) merged.add(id);
        return Array.from(merged);
      });
    }
  };

  const handleConfirmBulkDelete = async () => {
    const targets = selectedVisibleIds;
    if (targets.length === 0 || bulkDeleting) return;
    setBulkDeleting(true);
    setBulkError(null);
    setBulkProgress({ done: 0, total: targets.length });
    try {
      let result: BulkDeleteResult;
      const reportProgress = (done: number, total: number) => {
        setBulkProgress({ done, total });
      };
      if (drawerTab === "builds") {
        if (onDeleteBuilds) {
          result = await onDeleteBuilds(targets, reportProgress);
        } else {
          const deletedIds: string[] = [];
          const failedIds: string[] = [];
          let firstError: string | null = null;
          for (let i = 0; i < targets.length; i += 1) {
            const sid = targets[i];
            try {
              await onDeleteBuild(sid);
              deletedIds.push(sid);
            } catch (err) {
              failedIds.push(sid);
              if (!firstError) firstError = formatApiError(err, isKo);
            }
            reportProgress(i + 1, targets.length);
          }
          result = { deletedIds, failedIds, errorMessage: firstError };
        }
      } else {
        if (!onDeleteGuide && !onDeleteGuides) {
          return;
        }
        if (onDeleteGuides) {
          result = await onDeleteGuides(targets, reportProgress);
        } else {
          const deletedIds: string[] = [];
          const failedIds: string[] = [];
          let firstError: string | null = null;
          for (let i = 0; i < targets.length; i += 1) {
            const gid = targets[i];
            try {
              await onDeleteGuide!(gid);
              deletedIds.push(gid);
            } catch (err) {
              failedIds.push(gid);
              if (!firstError) firstError = formatApiError(err, isKo);
            }
            reportProgress(i + 1, targets.length);
          }
          result = { deletedIds, failedIds, errorMessage: firstError };
        }
      }

      if (result.failedIds.length === 0) {
        setSelectedIds([]);
        setConfirmBulkDelete(false);
        setSelectMode(false);
        setBulkError(null);
      } else {
        // 일부 실패 시 실패한 항목만 체크 상태로 남겨 재시도할 수 있게 한다.
        setSelectedIds(result.failedIds);
        setConfirmBulkDelete(false);
        setBulkError(
          result.errorMessage ||
            tr(
              `${result.deletedIds.length}개 삭제 완료, ${result.failedIds.length}개 삭제에 실패했습니다.`,
              `Deleted ${result.deletedIds.length}, failed to delete ${result.failedIds.length}.`,
              `${result.deletedIds.length}件削除、${result.failedIds.length}件の削除に失敗しました。`,
            ),
        );
      }
    } finally {
      setBulkDeleting(false);
      setBulkProgress(null);
    }
  };

  const handleCopyGuideLink = async (guideId: string) => {
    const url = `${window.location.origin}${guideDetailPath(guideId)}`;
    const ok = await copyTextToClipboard(url);
    if (ok) {
      setCopiedSid(`guide:${guideId}`);
      window.setTimeout(
        () => setCopiedSid((prev) => (prev === `guide:${guideId}` ? null : prev)),
        1800,
      );
    }
  };

  const handleConfirmDeleteGuide = async (guideId: string) => {
    if (!onDeleteGuide) return;
    setDeletingGuideId(guideId);
    setDeleteError(null);
    try {
      await onDeleteGuide(guideId);
      setConfirmDeleteGuideId(null);
    } catch (err) {
      setDeleteError(formatApiError(err, isKo));
    } finally {
      setDeletingGuideId(null);
    }
  };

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
    setDeleteError(null);
    try {
      await onDeleteBuild(sid);
      setConfirmDeleteSid(null);
    } catch (err) {
      setDeleteError(formatApiError(err, isKo));
    } finally {
      setDeletingSid(null);
    }
  };

  const requestCloseDrawer = () => {
    if (bulkDeleting || avatarModalOpen) return;
    if (drawerTab === "tokens" && tokenRevealPending) {
      setPendingTokenLeave({ kind: "close" });
      return;
    }
    onClose();
  };

  const requestSwitchTab = (nextTab: "builds" | "guides" | "tokens") => {
    if (bulkDeleting || nextTab === drawerTab) return;
    if (drawerTab === "tokens" && tokenRevealPending && nextTab !== "tokens") {
      setPendingTokenLeave({ kind: "tab", tab: nextTab });
      return;
    }
    setDrawerTab(nextTab);
  };

  const confirmTokenLeave = () => {
    const action = pendingTokenLeave;
    setPendingTokenLeave(null);
    setTokenRevealPending(false);
    if (!action) return;
    if (action.kind === "close") {
      onClose();
    } else {
      setDrawerTab(action.tab);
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
      onClick={requestCloseDrawer}
    >
      <aside className="mybuilds-drawer" onClick={(e) => e.stopPropagation()}>
        <header className="mybuilds-head">
          <div className="mybuilds-profile">
            {onUploadAvatar && onResetAvatar ? (
              <button
                type="button"
                className="mybuilds-avatar-btn"
                onClick={() => setAvatarModalOpen(true)}
                title={tr("프로필 이미지 변경", "Change profile picture", "プロフィール画像を変更")}
                aria-label={tr("프로필 이미지 변경", "Change profile picture", "プロフィール画像を変更")}
              >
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
                <span className="mybuilds-avatar-edit-badge" aria-hidden="true">
                  <Camera size={10} />
                </span>
              </button>
            ) : auth.user.avatarUrl ? (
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
              disabled={bulkDeleting}
              onClick={requestCloseDrawer}
              aria-label={t("닫기", "Close")}
            >
              <X size={15} />
            </button>
          </div>
        </header>

        <div className="mybuilds-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={drawerTab === "builds"}
            className={`mybuilds-tab-btn ${drawerTab === "builds" ? "is-active" : ""}`}
            onClick={() => requestSwitchTab("builds")}
          >
            <Cloud size={13} />
            <span>{t("내 빌드", "My Builds")}</span>
            <span className="pill">{builds.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={drawerTab === "guides"}
            className={`mybuilds-tab-btn ${drawerTab === "guides" ? "is-active" : ""}`}
            onClick={() => requestSwitchTab("guides")}
          >
            <ScrollText size={13} />
            <span>{t("내 가이드", "My Guides")}</span>
            <span className="pill">{guides.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={drawerTab === "tokens"}
            className={`mybuilds-tab-btn ${drawerTab === "tokens" ? "is-active" : ""}`}
            onClick={() => requestSwitchTab("tokens")}
          >
            <KeyRound size={13} />
            <span>{tr("API 토큰", "API Tokens", "APIトークン")}</span>
          </button>
        </div>

        {pendingTokenLeave && drawerTab === "tokens" && tokenRevealPending && (
          <div className="mybuilds-token-leave-banner" role="alert">
            <span>
              {tr(
                "방금 발급한 API 토큰은 지금만 확인할 수 있습니다. 복사하지 않고 이동하면 다시 볼 수 없습니다.",
                "Your newly created API token is shown only once. If you leave before copying it, you cannot view it again.",
                "新しく発行したAPIトークンは今回しか表示されません。コピーせずに移動すると二度と確認できません。",
              )}
            </span>
            <div className="mybuilds-token-leave-actions">
              <button
                type="button"
                className="btn btn-sm btn-gold"
                onClick={() => setPendingTokenLeave(null)}
              >
                {tr("계속 보관하기", "Stay & copy", "戻ってコピー")}
              </button>
              <button
                type="button"
                className="btn btn-sm mybuilds-del-yes"
                onClick={confirmTokenLeave}
              >
                {pendingTokenLeave.kind === "close"
                  ? tr("복사했음 · 닫기", "Leave & close", "破棄して閉じる")
                  : tr("복사했음 · 탭 이동", "Leave tab", "破棄して移動")}
              </button>
            </div>
          </div>
        )}

        {drawerTab !== "tokens" && (
          <>
            <div className="mybuilds-subhead">
              <div className="mybuilds-quota">
                {drawerTab === "builds" ? (
                  <>
                    <Cloud size={13} color="var(--gold)" />
                    <strong>{t("내 계정 빌드", "My Saved Builds")}</strong>
                    <span className="pill">
                      {builds.length} / {auth.buildLimit}
                    </span>
                  </>
                ) : (
                  <>
                    <ScrollText size={13} color="var(--gold)" />
                    <strong>{t("내 빌드 가이드", "My Build Guides")}</strong>
                    <span className="pill">{guides.length}</span>
                  </>
                )}
              </div>
              <button
                type="button"
                className="topbar-icon-btn"
                disabled={drawerTab === "builds" ? loading : guidesLoading}
                onClick={drawerTab === "builds" ? onRefresh : onRefreshGuides ?? onRefresh}
                title={t("목록 새로고침", "Refresh list")}
                aria-label={t("목록 새로고침", "Refresh list")}
              >
                <RefreshCw
                  size={13}
                  className={(drawerTab === "builds" ? loading : guidesLoading) ? "spin" : undefined}
                />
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
                {canBulkDeleteCurrentTab && (
                  <button
                    type="button"
                    className={`btn btn-sm mybuilds-select-toggle ${selectMode ? "is-active" : ""}`}
                    disabled={bulkDeleting}
                    aria-pressed={selectMode}
                    onClick={toggleSelectMode}
                  >
                    {selectMode ? <X size={12} /> : <CheckSquare size={12} />}
                    <span>
                      {selectMode
                        ? tr("선택 취소", "Cancel", "選択解除")
                        : tr("선택 삭제", "Select", "複数削除")}
                    </span>
                  </button>
                )}
              </div>
              {selectMode && (
                <div className="mybuilds-bulk-bar" role="region" aria-label={tr("다건 선택 삭제", "Bulk delete", "複数選択削除")}>
                  <button
                    type="button"
                    className="btn btn-sm mybuilds-bulk-all-btn"
                    disabled={bulkDeleting || visibleIds.length === 0}
                    onClick={toggleSelectAllVisible}
                  >
                    {allVisibleSelected ? <CheckSquare size={12} /> : <Square size={12} />}
                    <span>
                      {allVisibleSelected
                        ? tr("전체 해제", "Unselect all", "すべて解除")
                        : tr("전체 선택", "Select all", "すべて選択")}
                    </span>
                    <span className="mybuilds-bulk-count">
                      {selectedVisibleIds.length}/{visibleIds.length}
                    </span>
                  </button>
                  <div className="mybuilds-bulk-actions">
                    {bulkDeleting ? (
                      <span className="mybuilds-bulk-progress">
                        <Loader2 size={12} className="spin" />
                        <span>
                          {tr(
                            `삭제 중 (${bulkProgress?.done ?? 0}/${bulkProgress?.total ?? 0})…`,
                            `Deleting (${bulkProgress?.done ?? 0}/${bulkProgress?.total ?? 0})…`,
                            `削除中 (${bulkProgress?.done ?? 0}/${bulkProgress?.total ?? 0})…`,
                          )}
                        </span>
                      </span>
                    ) : confirmBulkDelete ? (
                      <div className="mybuilds-confirm-del">
                        <button
                          type="button"
                          className="btn btn-sm mybuilds-del-yes"
                          disabled={selectedVisibleIds.length === 0}
                          onClick={() => void handleConfirmBulkDelete()}
                        >
                          {tr(
                            `${selectedVisibleIds.length}개 정말 삭제`,
                            `Delete ${selectedVisibleIds.length}`,
                            `${selectedVisibleIds.length}件を削除`,
                          )}
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setConfirmBulkDelete(false)}
                        >
                          {tr("취소", "Cancel", "キャンセル")}
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-sm mybuilds-del-yes"
                        disabled={selectedVisibleIds.length === 0}
                        onClick={() => setConfirmBulkDelete(true)}
                      >
                        <Trash2 size={12} />
                        <span>
                          {selectedVisibleIds.length > 0
                            ? tr(
                                `${selectedVisibleIds.length}개 삭제`,
                                `Delete (${selectedVisibleIds.length})`,
                                `${selectedVisibleIds.length}件削除`,
                              )
                            : tr("삭제", "Delete", "削除")}
                        </span>
                      </button>
                    )}
                  </div>
                </div>
              )}
              {selectMode && bulkError && (
                <div className="mybuilds-bulk-error" role="alert">
                  {bulkError}
                </div>
              )}
              {deleteError && (
                <div className="mybuilds-bulk-error" role="alert">
                  {deleteError}
                </div>
              )}
            </div>
          </>
        )}

        <div className="mybuilds-list">
          {drawerTab === "tokens" ? (
            <AccountTokensPanel onRevealChange={setTokenRevealPending} />
          ) : drawerTab === "guides" ? (
            guidesLoading && guides.length === 0 ? (
              <div className="mybuilds-empty">
                <Loader2 size={20} className="spin" color="var(--gold)" />
                <span>{t("내 가이드를 불러오는 중...", "Loading your guides...")}</span>
              </div>
            ) : guidesError && guides.length === 0 ? (
              <div className="mybuilds-empty" role="alert">
                <strong>{t("내 가이드 목록을 불러오지 못했습니다", "Could not load your guides")}</strong>
                <span>{guidesError}</span>
                {onRefreshGuides && (
                  <button
                    type="button"
                    className="btn btn-sm btn-gold"
                    onClick={onRefreshGuides}
                  >
                    {t("다시 시도", "Retry")}
                  </button>
                )}
              </div>
            ) : filteredGuides.length === 0 ? (
              <div className="mybuilds-empty">
                <ScrollText size={22} color="var(--text-muted)" />
                <strong>
                  {guides.length === 0
                    ? t("아직 작성한 가이드가 없습니다", "No build guides yet")
                    : t("조건에 맞는 가이드가 없습니다", "No matching guides")}
                </strong>
                <span>
                  {t(
                    "빌드 워크스페이스 상단의 [가이드 쓰기] 버튼으로 단계별 가이드를 작성하고 공유해 보세요.",
                    "Click [Write Guide] in any build workspace to author and publish stage-by-stage guides.",
                  )}
                </span>
              </div>
            ) : (
              filteredGuides.map((g) => {
                const roleRaw = g.ascendancy || g.className || "";
                const roleLabel = roleRaw ? translateClass(g.game, roleRaw).text : "";
                const confirming = confirmDeleteGuideId === g.guideId;
                const isDeleting = deletingGuideId === g.guideId;
                const statusLabel =
                  g.visibility === "public"
                    ? t("공개", "Public")
                    : g.visibility === "unlisted"
                      ? t("링크 공유", "Unlisted")
                      : t("초안", "Draft");
                const isSelected = selectMode && selectedSet.has(g.guideId);
                return (
                  <div
                    key={g.guideId}
                    className={`mybuilds-item ${selectMode ? "is-selectable" : ""} ${isSelected ? "is-selected" : ""}`}
                  >
                    <AscendancyPortraitBackdrop
                      game={g.game}
                      className={g.className}
                      ascendancy={g.ascendancy}
                      variant="compact"
                    />
                    {selectMode && (
                      <button
                        type="button"
                        role="checkbox"
                        aria-checked={isSelected}
                        aria-label={tr(`${g.title} 선택`, `Select ${g.title}`, `${g.title}を選択`)}
                        className={`mybuilds-select-check ${isSelected ? "is-checked" : ""}`}
                        disabled={bulkDeleting}
                        onClick={() => toggleItemSelection(g.guideId)}
                      >
                        {isSelected ? <CheckSquare size={15} /> : <Square size={15} />}
                      </button>
                    )}
                    <button
                      type="button"
                      className="mybuilds-item-main"
                      disabled={selectMode ? bulkDeleting : busy || isDeleting}
                      onClick={() =>
                        selectMode ? toggleItemSelection(g.guideId) : onOpenGuide?.(g)
                      }
                    >
                      <div className="mybuilds-item-top">
                        <GameBadge game={g.game} />
                        <span className="mybuilds-item-name">{g.title}</span>
                        <span className={`mybuilds-guide-status is-${g.visibility}`}>
                          {statusLabel}
                        </span>
                      </div>
                      <div className="mybuilds-item-meta">
                        {roleLabel && <span>{roleLabel}</span>}
                        <span>{t(`${g.stageCount}단계`, `${g.stageCount} stages`)}</span>
                        {g.hasUnpublishedChanges && (
                          <span style={{ color: "#f3d284" }}>
                            {t("미발행 수정 있음", "Unpublished edits")}
                          </span>
                        )}
                        <span className="mybuilds-item-time">
                          {formatRelativeTime(g.updatedAt, isKo)}
                        </span>
                      </div>
                    </button>
                    {!selectMode && (
                      <div className="mybuilds-item-actions">
                      {onEditGuide && (
                        <button
                          type="button"
                          className="topbar-icon-btn"
                          title={t("가이드 편집", "Edit guide")}
                          aria-label={t("가이드 편집", "Edit guide")}
                          onClick={() => onEditGuide(g)}
                        >
                          <Pencil size={13} />
                        </button>
                      )}
                      {g.visibility !== "draft" && (
                        <button
                          type="button"
                          className="topbar-icon-btn"
                          title={t("가이드 링크 복사", "Copy guide link")}
                          aria-label={t("가이드 링크 복사", "Copy guide link")}
                          onClick={() => void handleCopyGuideLink(g.guideId)}
                        >
                          {copiedSid === `guide:${g.guideId}` ? (
                            <Check size={13} />
                          ) : (
                            <Link2 size={13} />
                          )}
                        </button>
                      )}
                      {onDeleteGuide &&
                        (confirming ? (
                          <div className="mybuilds-confirm-del">
                            <button
                              type="button"
                              className="btn btn-sm mybuilds-del-yes"
                              disabled={isDeleting}
                              onClick={() => void handleConfirmDeleteGuide(g.guideId)}
                            >
                              {isDeleting ? (
                                <Loader2 size={11} className="spin" />
                              ) : (
                                t("삭제", "Delete")
                              )}
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={isDeleting}
                              onClick={() => {
                                setConfirmDeleteGuideId(null);
                                setDeleteError(null);
                              }}
                            >
                              {t("취소", "Cancel")}
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            className="topbar-icon-btn"
                            disabled={isDeleting}
                            title={t("가이드 삭제", "Delete guide")}
                            aria-label={t("가이드 삭제", "Delete guide")}
                            onClick={() => {
                              setDeleteError(null);
                              setConfirmDeleteGuideId(g.guideId);
                            }}
                          >
                            <Trash2 size={13} />
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })
            )
          ) : loading && builds.length === 0 ? (
            <div className="mybuilds-empty">
              <Loader2 size={20} className="spin" color="var(--gold)" />
              <span>{t("저장된 빌드를 불러오는 중...", "Loading your saved builds...")}</span>
            </div>
          ) : buildsError && builds.length === 0 ? (
            <div className="mybuilds-empty" role="alert">
              <strong>{t("저장된 빌드 목록을 불러오지 못했습니다", "Could not load saved builds")}</strong>
              <span>{buildsError}</span>
              <button type="button" className="btn btn-sm btn-gold" onClick={onRefresh}>
                {t("다시 시도", "Retry")}
              </button>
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
              const isSelected = selectMode && selectedSet.has(entry.sessionId);

              return (
                <div
                  key={entry.sessionId}
                  className={`mybuilds-item ${isCurrent ? "is-current" : ""} ${selectMode ? "is-selectable" : ""} ${isSelected ? "is-selected" : ""}`}
                >
                  <AscendancyPortraitBackdrop
                    game={entry.game}
                    className={entry.summary?.className}
                    ascendancy={entry.summary?.ascendClassName}
                    variant="compact"
                  />
                  {selectMode && (
                    <button
                      type="button"
                      role="checkbox"
                      aria-checked={isSelected}
                      aria-label={tr(
                        `${entry.name} 선택`,
                        `Select ${entry.name}`,
                        `${entry.name}を選択`,
                      )}
                      className={`mybuilds-select-check ${isSelected ? "is-checked" : ""}`}
                      disabled={bulkDeleting}
                      onClick={() => toggleItemSelection(entry.sessionId)}
                    >
                      {isSelected ? <CheckSquare size={15} /> : <Square size={15} />}
                    </button>
                  )}
                  <button
                    type="button"
                    className="mybuilds-item-main"
                    disabled={selectMode ? bulkDeleting : busy || isDeleting}
                    onClick={() =>
                      selectMode ? toggleItemSelection(entry.sessionId) : onOpenBuild(entry)
                    }
                  >
                    <div className="mybuilds-item-top">
                      <GameBadge game={entry.game} />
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
                  {!selectMode && (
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
                          onClick={() => {
                            setConfirmDeleteSid(null);
                            setDeleteError(null);
                          }}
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
                        onClick={() => {
                          setDeleteError(null);
                          setConfirmDeleteSid(entry.sessionId);
                        }}
                      >
                        <Trash2 size={13} />
                      </button>
                    )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </aside>
      {onUploadAvatar && onResetAvatar && (
        <ProfileAvatarModal
          open={avatarModalOpen}
          user={auth.user}
          onClose={() => setAvatarModalOpen(false)}
          onUploadAvatar={onUploadAvatar}
          onResetAvatar={onResetAvatar}
        />
      )}
    </div>
  );
};
