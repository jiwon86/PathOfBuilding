// 운영자 대시보드 전용 유저 관리 페이지 (/admin/users)
// Google 로그인 계정 조회 · 검색 · 닉네임/메모 수정 · 정지/해제 · 강제 로그아웃 · 소유 빌드 및 계정 삭제

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Crown,
  ExternalLink,
  FolderOpen,
  Loader2,
  LogOut,
  Save,
  Search,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import { ApiError, api } from "../api";
import { formatRelativeTime } from "../sessionStorage";
import type {
  AccountBuildEntry,
  AdminUserDetail,
  AdminUserRow,
  AdminUserStatus,
  AdminUserSummary,
} from "../types";

interface Props {
  refreshSeq: number;
  currentAdminUserId?: string | null;
  onUnauthorized: () => void;
  onForbidden: () => void;
  onError: (err: unknown) => void;
  onSummaryChange?: (summary: AdminUserSummary) => void;
}

const PAGE_LIMIT = 40;

function toEpochMs(ts: number): number {
  return ts < 1_000_000_000_000 ? ts * 1000 : ts;
}

function fmtDateTime(ts: number | null | undefined): string {
  if (typeof ts !== "number" || !Number.isFinite(ts)) return "-";
  return new Date(toEpochMs(ts)).toLocaleString("ko-KR");
}

function fmtCompactNum(v: number | undefined): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "0";
  return Math.round(v).toLocaleString();
}

export const AdminUsersPanel: React.FC<Props> = ({
  refreshSeq,
  currentAdminUserId,
  onUnauthorized,
  onForbidden,
  onError,
  onSummaryChange,
}) => {
  const [summary, setSummary] = useState<AdminUserSummary | null>(null);
  const [users, setUsers] = useState<AdminUserRow[]>([]);
  const [total, setTotal] = useState(0);
  const [buildLimit, setBuildLimit] = useState(50);

  const [queryInput, setQueryInput] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | AdminUserStatus>("all");
  const [sortBy, setSortBy] = useState<"last_login" | "created" | "name">("last_login");
  const [offset, setOffset] = useState(0);

  const [loadingList, setLoadingList] = useState(false);
  const [selectedUserId, setSelectedUserId] = useState<string | null>(null);
  const [detailUser, setDetailUser] = useState<AdminUserDetail | null>(null);
  const [detailBuilds, setDetailBuilds] = useState<AccountBuildEntry[]>([]);
  const [loadingDetail, setLoadingDetail] = useState(false);

  // 우측 상세 편집 상태
  const [editName, setEditName] = useState("");
  const [editNote, setEditNote] = useState("");
  const [savingProfile, setSavingProfile] = useState(false);

  // 정지/해제/로그아웃/삭제 제어 상태
  const [suspendOpen, setSuspendOpen] = useState(false);
  const [suspendReason, setSuspendReason] = useState("");
  const [actionBusy, setActionBusy] = useState(false);
  const [confirmDeleteUser, setConfirmDeleteUser] = useState(false);
  const [deleteEmailConfirm, setDeleteEmailConfirm] = useState("");
  const [confirmBuildId, setConfirmBuildId] = useState<string | null>(null);
  const [deletingBuildId, setDeletingBuildId] = useState<string | null>(null);

  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [copiedUserId, setCopiedUserId] = useState(false);

  // 콜백 props와 선택 사용자 ID를 ref로 참조해 부모 리렌더·선택 변경 시 불필요한 재요청 루프를 차단한다.
  const callbacksRef = useRef({ onUnauthorized, onForbidden, onError, onSummaryChange });
  callbacksRef.current = { onUnauthorized, onForbidden, onError, onSummaryChange };
  const selectedUserIdRef = useRef<string | null>(null);
  selectedUserIdRef.current = selectedUserId;
  const listReqSeqRef = useRef(0);

  const handleApiFailure = useCallback((err: unknown) => {
    if (err instanceof ApiError) {
      if (err.status === 401) {
        callbacksRef.current.onUnauthorized();
        return;
      }
      if (err.status === 403 && err.code === "admin_forbidden") {
        callbacksRef.current.onForbidden();
        return;
      }
      setNotice({ kind: "err", text: `${err.message} (HTTP ${err.status})` });
      return;
    }
    callbacksRef.current.onError(err);
  }, []);

  // 검색 입력 디바운스 (300ms)
  useEffect(() => {
    const timer = window.setTimeout(() => {
      const next = queryInput.trim();
      setAppliedQuery((prev) => {
        if (prev !== next) setOffset(0);
        return next;
      });
    }, 300);
    return () => window.clearTimeout(timer);
  }, [queryInput]);

  const loadList = useCallback(
    async (silent = false) => {
      const reqSeq = ++listReqSeqRef.current;
      if (!silent) setLoadingList(true);
      try {
        const res = await api.adminUsersList({
          q: appliedQuery,
          status: statusFilter,
          sort: sortBy,
          limit: PAGE_LIMIT,
          offset,
        });
        if (reqSeq !== listReqSeqRef.current) return;
        setSummary(res.summary);
        setUsers(res.items);
        setTotal(res.total);
        setBuildLimit(res.buildLimit);
        callbacksRef.current.onSummaryChange?.(res.summary);
      } catch (err) {
        if (reqSeq !== listReqSeqRef.current) return;
        handleApiFailure(err);
      } finally {
        if (!silent && reqSeq === listReqSeqRef.current) setLoadingList(false);
      }
    },
    [appliedQuery, statusFilter, sortBy, offset, handleApiFailure],
  );

  const loadDetail = useCallback(
    async (userId: string, silent = false) => {
      if (!silent) setLoadingDetail(true);
      try {
        const res = await api.adminUserDetail(userId);
        setDetailUser(res.user);
        setDetailBuilds(res.builds);
        setBuildLimit(res.buildLimit);
        setEditName(res.user.displayName);
        setEditNote(res.user.adminNote ?? "");
        setSuspendReason(res.user.suspendedReason ?? "");
        setSuspendOpen(false);
        setConfirmDeleteUser(false);
        setDeleteEmailConfirm("");
        setConfirmBuildId(null);
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          setSelectedUserId(null);
          setDetailUser(null);
          setDetailBuilds([]);
        }
        handleApiFailure(err);
      } finally {
        if (!silent) setLoadingDetail(false);
      }
    },
    [handleApiFailure],
  );

  useEffect(() => {
    void loadList(false);
  }, [loadList]);

  useEffect(() => {
    if (refreshSeq <= 0) return;
    void loadList(true);
    if (selectedUserIdRef.current) {
      void loadDetail(selectedUserIdRef.current, true);
    }
  }, [refreshSeq, loadList, loadDetail]);

  const handleSelectUser = (userId: string) => {
    setNotice(null);
    setCopiedUserId(false);
    setSelectedUserId(userId);
    void loadDetail(userId, false);
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detailUser) return;
    setSavingProfile(true);
    setNotice(null);
    try {
      const payload: { displayName?: string; adminNote: string | null } = {
        adminNote: editNote.trim() ? editNote : null,
      };
      const trimmedName = editName.trim();
      if (trimmedName !== detailUser.displayName) {
        payload.displayName = trimmedName;
      }
      const res = await api.adminUserUpdate(detailUser.userId, payload);
      setDetailUser(res.user);
      setDetailBuilds(res.builds);
      setEditName(res.user.displayName);
      setEditNote(res.user.adminNote ?? "");
      setNotice({ kind: "ok", text: "닉네임 및 관리자 메모를 저장했습니다." });
      await loadList(true);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setSavingProfile(false);
    }
  };

  const handleToggleAdmin = async (nextAdmin: boolean) => {
    if (!detailUser) return;
    setActionBusy(true);
    setNotice(null);
    try {
      const res = await api.adminUserUpdate(detailUser.userId, { isAdmin: nextAdmin });
      setDetailUser(res.user);
      setDetailBuilds(res.builds);
      setNotice({
        kind: "ok",
        text: nextAdmin
          ? `${detailUser.email} 계정에 관리자 권한을 부여했습니다.`
          : `${detailUser.email} 계정의 관리자 권한을 해제했습니다.`,
      });
      await loadList(true);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setActionBusy(false);
    }
  };

  const handleToggleSuspend = async (targetStatus: AdminUserStatus) => {
    if (!detailUser) return;
    setActionBusy(true);
    setNotice(null);
    try {
      const res = await api.adminUserUpdate(detailUser.userId, {
        status: targetStatus,
        suspendedReason: targetStatus === "suspended" ? suspendReason.trim() || null : null,
      });
      setDetailUser(res.user);
      setDetailBuilds(res.builds);
      setSuspendOpen(false);
      setSuspendReason(res.user.suspendedReason ?? "");
      setNotice({
        kind: "ok",
        text:
          targetStatus === "suspended"
            ? "계정을 정지하고 활성 로그인 세션을 모두 만료했습니다."
            : "계정 정지를 해제해 정상 로그인할 수 있도록 복구했습니다.",
      });
      await loadList(true);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setActionBusy(false);
    }
  };

  const handleRevokeSessions = async () => {
    if (!detailUser) return;
    setActionBusy(true);
    setNotice(null);
    try {
      const res = await api.adminUserRevokeSessions(detailUser.userId);
      setDetailUser(res.user);
      setNotice({
        kind: "ok",
        text: `활성 로그인 세션 ${res.revoked}개를 모두 강제 로그아웃했습니다.`,
      });
      await loadList(true);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setActionBusy(false);
    }
  };

  const handleDeleteBuild = async (sid: string) => {
    if (!detailUser) return;
    setDeletingBuildId(sid);
    setNotice(null);
    try {
      await api.adminUserDeleteBuild(detailUser.userId, sid);
      setConfirmBuildId(null);
      setNotice({ kind: "ok", text: `빌드(${sid})를 삭제했습니다.` });
      await Promise.all([loadDetail(detailUser.userId, true), loadList(true)]);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setDeletingBuildId(null);
    }
  };

  const handleDeleteUser = async () => {
    if (!detailUser) return;
    if (deleteEmailConfirm.trim().toLowerCase() !== detailUser.email.toLowerCase()) {
      setNotice({ kind: "err", text: "확인용 이메일 주소가 일치하지 않습니다." });
      return;
    }
    setActionBusy(true);
    setNotice(null);
    try {
      const deletedEmail = detailUser.email;
      const res = await api.adminUserDelete(detailUser.userId);
      setSelectedUserId(null);
      setDetailUser(null);
      setDetailBuilds([]);
      setConfirmDeleteUser(false);
      setDeleteEmailConfirm("");
      setNotice({
        kind: "ok",
        text: `${deletedEmail} 계정과 귀속 빌드 ${res.deletedBuilds}개를 영구 삭제했습니다.`,
      });
      await loadList(true);
    } catch (err) {
      handleApiFailure(err);
    } finally {
      setActionBusy(false);
    }
  };

  const pageStart = total === 0 ? 0 : offset + 1;
  const pageEnd = Math.min(total, offset + users.length);
  const canPrev = offset > 0;
  const canNext = offset + PAGE_LIMIT < total;

  return (
    <div className="admin-users-page">
      {/* 1. 유저 요약 KPI 4카드 */}
      <section className="admin-kpi-grid admin-users-kpi-grid">
        <div className="admin-kpi-card is-accent">
          <div className="admin-kpi-head">
            <span>전체 가입 유저</span>
            <Users size={15} />
          </div>
          <strong className="admin-kpi-val gold">{fmtCompactNum(summary?.total)}</strong>
          <span className="admin-kpi-sub">
            정상 {fmtCompactNum(summary?.active)} ·{" "}
            <span className={summary && summary.suspended > 0 ? "tone-err" : undefined}>
              정지 {fmtCompactNum(summary?.suspended)}
            </span>
          </span>
        </div>

        <div className="admin-kpi-card">
          <div className="admin-kpi-head">
            <span>신규 가입 (24h / 7d)</span>
            <UserPlus size={15} />
          </div>
          <strong className="admin-kpi-val">
            {fmtCompactNum(summary?.new24h)} <small>/ 7일 {fmtCompactNum(summary?.new7d)}</small>
          </strong>
          <span className="admin-kpi-sub">Google OAuth 최초 로그인 기준</span>
        </div>

        <div className="admin-kpi-card">
          <div className="admin-kpi-head">
            <span>활성 로그인 세션</span>
            <Activity size={15} />
          </div>
          <strong className="admin-kpi-val">{fmtCompactNum(summary?.activeSessions)}</strong>
          <span className="admin-kpi-sub">
            24h 로그인 유저 {fmtCompactNum(summary?.activeLogin24h)}명
          </span>
        </div>

        <div className="admin-kpi-card">
          <div className="admin-kpi-head">
            <span>계정 귀속 빌드 총수</span>
            <FolderOpen size={15} />
          </div>
          <strong className="admin-kpi-val">{fmtCompactNum(summary?.accountBuilds)}</strong>
          <span className="admin-kpi-sub">계정당 최대 {buildLimit}개 영구 보관</span>
        </div>
      </section>

      {notice && (
        <div className={notice.kind === "err" ? "admin-err-banner" : "admin-ok-banner"} role="status">
          <span>{notice.text}</span>
        </div>
      )}

      {/* 2. 검색 · 상태 필터 · 정렬 툴바 + 마스터-디테일 목록/상세 */}
      <section className="admin-panel">
        <div className="admin-panel-head">
          <div className="admin-fb-title">
            <Users size={15} color="var(--gold)" />
            <h3>회원 계정 관리 ({fmtCompactNum(total)}명)</h3>
          </div>
          <div className="admin-users-toolbar">
            <form
              className="admin-users-search"
              onSubmit={(e) => {
                e.preventDefault();
                setOffset(0);
                setAppliedQuery(queryInput.trim());
              }}
            >
              <Search size={13} className="admin-users-search-icon" />
              <input
                type="search"
                className="input-field"
                value={queryInput}
                onChange={(e) => setQueryInput(e.target.value)}
                placeholder="닉네임 · 이메일 · User ID 검색"
                aria-label="유저 검색"
              />
            </form>

            <div className="admin-seg">
              {(["all", "active", "suspended"] as const).map((s) => (
                <button
                  key={s}
                  type="button"
                  className={statusFilter === s ? "active" : ""}
                  onClick={() => {
                    setOffset(0);
                    setStatusFilter(s);
                  }}
                >
                  {s === "all" ? "전체" : s === "active" ? "정상" : "정지"}
                </button>
              ))}
            </div>

            <select
              className="input-field admin-users-sort"
              value={sortBy}
              aria-label="정렬 기준"
              onChange={(e) => {
                setOffset(0);
                setSortBy(e.target.value as "last_login" | "created" | "name");
              }}
            >
              <option value="last_login">최근 로그인순</option>
              <option value="created">가입일순</option>
              <option value="name">닉네임순</option>
            </select>
          </div>
        </div>

        <div className="admin-users-split">
          {/* 좌측: 유저 목록 */}
          <div className="admin-users-list-wrap">
            <div className="admin-users-list">
              {loadingList && users.length === 0 ? (
                <div className="admin-empty-box">
                  <Loader2 size={16} className="spin" /> 유저 목록을 불러오는 중...
                </div>
              ) : users.length === 0 ? (
                <div className="admin-empty-box">조건에 맞는 가입 유저가 없습니다.</div>
              ) : (
                users.map((u) => {
                  const isSel = selectedUserId === u.userId;
                  const initial = (u.displayName || u.email || "U").trim().charAt(0).toUpperCase();
                  return (
                    <div
                      key={u.userId}
                      className={`admin-user-row ${isSel ? "is-selected" : ""} ${u.status === "suspended" ? "is-suspended" : ""}`}
                      role="button"
                      tabIndex={0}
                      onClick={() => handleSelectUser(u.userId)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          handleSelectUser(u.userId);
                        }
                      }}
                    >
                      <div className="admin-user-row-main">
                        {u.avatarUrl ? (
                          <img
                            src={u.avatarUrl}
                            alt=""
                            className="admin-user-avatar"
                            referrerPolicy="no-referrer"
                          />
                        ) : (
                          <span className="admin-user-avatar-fallback" aria-hidden="true">
                            {initial}
                          </span>
                        )}
                        <div className="admin-user-row-meta">
                          <div className="admin-user-row-top">
                            <strong className="admin-user-name">{u.displayName}</strong>
                            {u.isDefaultAdmin ? (
                              <span className="admin-pill is-admin">최고 관리자</span>
                            ) : u.isAdmin ? (
                              <span className="admin-pill is-admin">관리자</span>
                            ) : null}
                            {u.customName && <span className="admin-pill">커스텀</span>}
                            <span
                              className={`admin-pill ${u.status === "suspended" ? "tone-err" : "tone-good"}`}
                            >
                              {u.status === "suspended" ? "정지" : "정상"}
                            </span>
                          </div>
                          <span className="admin-user-email">{u.email}</span>
                        </div>
                      </div>
                      <div className="admin-user-row-foot">
                        <span>
                          빌드 <b>{u.buildCount}</b>/{buildLimit} · 세션 {u.activeSessions}
                        </span>
                        <span>최근 로그인 {formatRelativeTime(toEpochMs(u.lastLoginAt), true)}</span>
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            {total > 0 && (
              <div className="admin-users-pager">
                <span>
                  {pageStart}–{pageEnd} / {fmtCompactNum(total)}명
                </span>
                <div className="admin-users-pager-btns">
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!canPrev || loadingList}
                    onClick={() => setOffset(Math.max(0, offset - PAGE_LIMIT))}
                  >
                    <ChevronLeft size={13} />
                    <span>이전</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!canNext || loadingList}
                    onClick={() => setOffset(offset + PAGE_LIMIT)}
                  >
                    <span>다음</span>
                    <ChevronRight size={13} />
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* 우측: 선택 유저 상세 및 제어 패널 */}
          <div className="admin-user-detail">
            {loadingDetail ? (
              <div className="admin-empty-box">
                <Loader2 size={18} className="spin" /> 유저 상세 정보를 불러오는 중...
              </div>
            ) : !detailUser ? (
              <div className="admin-empty-box">
                좌측 목록에서 유저를 선택하면 프로필·로그인 세션·보유 빌드를 조회하고 관리할 수 있습니다.
              </div>
            ) : (
              <div className="admin-user-detail-card">
                <div className="admin-user-detail-head">
                  <div className="admin-user-detail-ident">
                    {detailUser.avatarUrl ? (
                      <img
                        src={detailUser.avatarUrl}
                        alt=""
                        className="admin-user-avatar is-lg"
                        referrerPolicy="no-referrer"
                      />
                    ) : (
                      <span className="admin-user-avatar-fallback is-lg" aria-hidden="true">
                        {(detailUser.displayName || detailUser.email || "U")
                          .trim()
                          .charAt(0)
                          .toUpperCase()}
                      </span>
                    )}
                    <div>
                      <div className="admin-user-row-top">
                        <h4>{detailUser.displayName}</h4>
                        {detailUser.isDefaultAdmin ? (
                          <span className="admin-pill is-admin">최고 관리자</span>
                        ) : detailUser.isAdmin ? (
                          <span className="admin-pill is-admin">관리자</span>
                        ) : null}
                        <span
                          className={`admin-pill ${detailUser.status === "suspended" ? "tone-err" : "tone-good"}`}
                        >
                          {detailUser.status === "suspended" ? "정지된 계정" : "정상 계정"}
                        </span>
                      </div>
                      <div className="admin-user-email">{detailUser.email}</div>
                      <div className="admin-user-id-line">
                        <code>{detailUser.userId}</code>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={async () => {
                            try {
                              await navigator.clipboard.writeText(detailUser.userId);
                              setCopiedUserId(true);
                            } catch {
                              // 클립보드 권한이 없으면 무시
                            }
                          }}
                        >
                          {copiedUserId ? <Check size={11} /> : <Copy size={11} />}
                          <span>{copiedUserId ? "복사됨" : "ID 복사"}</span>
                        </button>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="admin-user-dates">
                  <span>가입일: {fmtDateTime(detailUser.createdAt)}</span>
                  <span>최근 로그인: {fmtDateTime(detailUser.lastLoginAt)}</span>
                  <span>최근 활동: {fmtDateTime(detailUser.lastSeenAt)}</span>
                </div>

                {detailUser.status === "suspended" && (
                  <div className="admin-user-suspended-box">
                    <ShieldAlert size={15} color="#f87171" />
                    <div>
                      <strong>계정 정지 중</strong>
                      <p>
                        정지 시각: {fmtDateTime(detailUser.suspendedAt)} · 사유:{" "}
                        {detailUser.suspendedReason || "(사유 미입력)"}
                      </p>
                    </div>
                  </div>
                )}

                {/* 닉네임 & 운영자 메모 편집 */}
                <form className="admin-user-form" onSubmit={handleSaveProfile}>
                  <label className="admin-field-label">
                    <span>닉네임 (최대 30자 · Google 재로그인 시에도 유지)</span>
                    <input
                      type="text"
                      className="input-field"
                      maxLength={30}
                      value={editName}
                      disabled={savingProfile || actionBusy}
                      onChange={(e) => setEditName(e.target.value)}
                    />
                  </label>
                  <label className="admin-field-label">
                    <span>운영자 메모 (비공개 · 최대 500자)</span>
                    <textarea
                      className="input-field admin-user-note"
                      rows={2}
                      maxLength={500}
                      value={editNote}
                      disabled={savingProfile || actionBusy}
                      placeholder="제재 이력, 문의 사항 등 내부 참고 메모"
                      onChange={(e) => setEditNote(e.target.value)}
                    />
                  </label>
                  <div className="admin-user-form-actions">
                    <button
                      type="submit"
                      className="btn btn-sm btn-gold"
                      disabled={savingProfile || actionBusy}
                    >
                      {savingProfile ? <Loader2 size={13} className="spin" /> : <Save size={13} />}
                      <span>프로필/메모 저장</span>
                    </button>
                  </div>
                </form>

                {/* 계정 상태, 관리자 권한 및 세션 제어 */}
                {(() => {
                  const isSelfAccount = Boolean(
                    currentAdminUserId && detailUser.userId === currentAdminUserId,
                  );
                  const isProtectedAccount = Boolean(detailUser.isDefaultAdmin || isSelfAccount);
                  const protectReason = detailUser.isDefaultAdmin
                    ? "기본 최고 관리자 계정은 보호됩니다"
                    : "현재 로그인한 본인 계정은 보호됩니다";
                  return (
                <div className="admin-user-controls">
                  <div className="admin-user-control-btns">
                    {detailUser.isAdmin ? (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={actionBusy || isProtectedAccount}
                        title={isProtectedAccount ? protectReason : undefined}
                        onClick={() => void handleToggleAdmin(false)}
                      >
                        <ShieldOff size={13} />
                        <span>관리자 권한 해제</span>
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-sm btn-gold"
                        disabled={actionBusy}
                        onClick={() => void handleToggleAdmin(true)}
                      >
                        <Crown size={13} />
                        <span>관리자 권한 부여</span>
                      </button>
                    )}

                    {detailUser.status === "active" ? (
                      <button
                        type="button"
                        className="btn btn-sm btn-danger"
                        disabled={actionBusy || isProtectedAccount}
                        title={isProtectedAccount ? protectReason : undefined}
                        onClick={() => setSuspendOpen((v) => !v)}
                      >
                        <ShieldAlert size={13} />
                        <span>계정 정지</span>
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-sm btn-gold"
                        disabled={actionBusy}
                        onClick={() => void handleToggleSuspend("active")}
                      >
                        <ShieldCheck size={13} />
                        <span>정지 해제</span>
                      </button>
                    )}

                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={actionBusy || detailUser.activeSessions === 0}
                      onClick={() => void handleRevokeSessions()}
                    >
                      <LogOut size={13} />
                      <span>모든 기기 로그아웃 ({detailUser.activeSessions})</span>
                    </button>

                    <button
                      type="button"
                      className="btn btn-sm btn-danger"
                      disabled={actionBusy || isProtectedAccount}
                      title={isProtectedAccount ? protectReason : undefined}
                      onClick={() => {
                        setConfirmDeleteUser((v) => !v);
                        setDeleteEmailConfirm("");
                      }}
                    >
                      <Trash2 size={13} />
                      <span>계정 영구 삭제</span>
                    </button>
                  </div>

                  {suspendOpen && detailUser.status === "active" && (
                    <div className="admin-user-inline-confirm">
                      <label className="admin-field-label">
                        <span>정지 사유 (선택, 최대 300자 · 정지 시 기존 로그인 세션이 즉시 만료됩니다)</span>
                        <input
                          type="text"
                          className="input-field"
                          maxLength={300}
                          value={suspendReason}
                          placeholder="예: 비정상 트래픽 또는 운영 정책 위반"
                          onChange={(e) => setSuspendReason(e.target.value)}
                        />
                      </label>
                      <div className="admin-user-inline-confirm-btns">
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          disabled={actionBusy}
                          onClick={() => void handleToggleSuspend("suspended")}
                        >
                          정지 확정
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={actionBusy}
                          onClick={() => setSuspendOpen(false)}
                        >
                          취소
                        </button>
                      </div>
                    </div>
                  )}

                  {confirmDeleteUser && (
                    <div className="admin-user-danger-box">
                      <strong>주의: 계정과 소유 빌드 {detailBuilds.length}개가 모두 영구 삭제됩니다</strong>
                      <p>
                        계속하려면 아래 입력란에 사용자 이메일(<code>{detailUser.email}</code>)을 정확히 입력한 뒤 삭제를 누르세요.
                      </p>
                      <input
                        type="email"
                        className="input-field"
                        value={deleteEmailConfirm}
                        placeholder={detailUser.email}
                        onChange={(e) => setDeleteEmailConfirm(e.target.value)}
                      />
                      <div className="admin-user-inline-confirm-btns">
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          disabled={
                            actionBusy ||
                            deleteEmailConfirm.trim().toLowerCase() !==
                              detailUser.email.toLowerCase()
                          }
                          onClick={() => void handleDeleteUser()}
                        >
                          계정 및 빌드 영구 삭제
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={actionBusy}
                          onClick={() => {
                            setConfirmDeleteUser(false);
                            setDeleteEmailConfirm("");
                          }}
                        >
                          취소
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                  );
                })()}

                {/* 활성 로그인 세션 목록 */}
                <div className="admin-user-subsection">
                  <div className="admin-subpanel-head">
                    <h4>활성 로그인 세션 ({detailUser.activeSessions})</h4>
                    <span className="admin-subpanel-note">최근 활동순 (최대 20건)</span>
                  </div>
                  {detailUser.sessions.length === 0 ? (
                    <div className="admin-empty-box is-compact">현재 유효한 로그인 세션이 없습니다.</div>
                  ) : (
                    <div className="admin-user-sessions">
                      {detailUser.sessions.map((s, idx) => (
                        <div key={`${s.createdAt}-${idx}`} className="admin-user-session-row">
                          <span>발급: {fmtDateTime(s.createdAt)}</span>
                          <span>최근 활동: {fmtDateTime(s.lastSeenAt)}</span>
                          <span>만료: {fmtDateTime(s.expiresAt)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* 소유 빌드 목록 */}
                <div className="admin-user-subsection">
                  <div className="admin-subpanel-head">
                    <h4>
                      소유 빌드 ({detailBuilds.length} / {buildLimit})
                    </h4>
                    <span className="admin-subpanel-note">최근 수정순</span>
                  </div>
                  {detailBuilds.length === 0 ? (
                    <div className="admin-empty-box is-compact">이 계정에 저장된 빌드가 없습니다.</div>
                  ) : (
                    <div className="admin-user-builds">
                      {detailBuilds.map((b) => {
                        const cls = b.summary?.className ?? "";
                        const asc =
                          b.summary?.ascendClassName && b.summary.ascendClassName !== "None"
                            ? b.summary.ascendClassName
                            : cls;
                        const lvl = b.summary?.level ? `Lv.${b.summary.level}` : "";
                        const isConfirm = confirmBuildId === b.sessionId;
                        const isDeleting = deletingBuildId === b.sessionId;
                        return (
                          <div key={b.sessionId} className="admin-user-build-row">
                            <div className="admin-user-build-info">
                              <div className="admin-user-build-top">
                                <span className={`pill game-${b.game}`}>
                                  {b.game === "poe2" ? "PoE2" : "PoE1"}
                                </span>
                                <strong className="admin-user-build-name">{b.name}</strong>
                              </div>
                              <div className="admin-user-build-sub">
                                <span>{[asc || cls, lvl].filter(Boolean).join(" · ") || "-"}</span>
                                <span>· 수정: {formatRelativeTime(toEpochMs(b.updatedAt), true)}</span>
                                <code>{b.sessionId}</code>
                              </div>
                            </div>
                            <div className="admin-user-build-actions">
                              <a
                                href={`/b/${encodeURIComponent(b.sessionId)}`}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="btn btn-sm"
                                title="새 탭에서 빌드 열기"
                              >
                                <ExternalLink size={12} />
                                <span>열기</span>
                              </a>
                              {isConfirm ? (
                                <>
                                  <button
                                    type="button"
                                    className="btn btn-sm btn-danger"
                                    disabled={isDeleting}
                                    onClick={() => void handleDeleteBuild(b.sessionId)}
                                  >
                                    {isDeleting ? (
                                      <Loader2 size={12} className="spin" />
                                    ) : (
                                      <Trash2 size={12} />
                                    )}
                                    <span>삭제 확정</span>
                                  </button>
                                  <button
                                    type="button"
                                    className="btn btn-sm"
                                    disabled={isDeleting}
                                    onClick={() => setConfirmBuildId(null)}
                                  >
                                    취소
                                  </button>
                                </>
                              ) : (
                                <button
                                  type="button"
                                  className="btn btn-sm btn-danger"
                                  onClick={() => setConfirmBuildId(b.sessionId)}
                                >
                                  <Trash2 size={12} />
                                  <span>삭제</span>
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
};
