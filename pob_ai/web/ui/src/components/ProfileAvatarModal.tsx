// 사용자 프로필 이미지 변경 모달: 직접 이미지 업로드(PNG/JPG/WebP/GIF) 또는 PoE 공식 초상화 프리셋 선택 및 기본 이미지 복원 지원

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Camera,
  Check,
  Image as ImageIcon,
  Loader2,
  RotateCcw,
  Search,
  Upload,
  X,
} from "lucide-react";
import { formatApiError } from "../api";
import portraitsManifest from "../assets/sprites/class-portraits-manifest.json";
import poe1PortraitsUrl from "../assets/sprites/poe1-class-portraits.webp";
import poe2PortraitsUrl from "../assets/sprites/poe2-class-portraits.webp";
import { getClassAccentRgb } from "../classEmblems";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import type { AuthUser, GameId } from "../types";

interface PortraitsManifest {
  cellWidth: number;
  cellHeight: number;
  poe1: Record<string, readonly number[]>;
  poe2: Record<string, readonly number[]>;
}

const MANIFEST = portraitsManifest as PortraitsManifest;
const MAX_AVATAR_BYTES = 2 * 1024 * 1024;
const ALLOWED_MIME_TYPES = new Set([
  "image/png",
  "image/jpeg",
  "image/webp",
  "image/gif",
]);
const ALLOWED_EXT_RE = /\.(png|jpe?g|webp|gif)$/i;

interface PortraitPreset {
  game: GameId;
  key: string;
  label: string;
  sheetUrl: string;
  x: number;
  y: number;
  accentRgb: string;
}

/** 스프라이트 시트에서 선택한 정사각형 초상화 영역을 256x256 이미지 Blob으로 변환한다. */
async function renderPortraitPresetBlob(preset: PortraitPreset): Promise<{
  blob: Blob;
  ext: string;
}> {
  const img = await new Promise<HTMLImageElement>((resolve, reject) => {
    const el = new Image();
    el.onload = () => resolve(el);
    el.onerror = () => reject(new Error("초상화 시트를 불러오지 못했습니다"));
    el.src = preset.sheetUrl;
  });

  const { cellWidth, cellHeight } = MANIFEST;
  const square = Math.min(cellWidth, cellHeight);
  const offsetX = Math.round((cellWidth - square) / 2);

  const canvas = document.createElement("canvas");
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    throw new Error("브라우저 캔버스 컨텍스트를 초기화하지 못했습니다");
  }
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(
    img,
    preset.x + offsetX,
    preset.y,
    square,
    square,
    0,
    0,
    256,
    256,
  );

  const webpBlob = await new Promise<Blob | null>((resolve) =>
    canvas.toBlob((b) => resolve(b), "image/webp", 0.92),
  );
  if (webpBlob && webpBlob.size > 0) {
    return { blob: webpBlob, ext: "webp" };
  }
  const pngBlob = await new Promise<Blob | null>((resolve) =>
    canvas.toBlob((b) => resolve(b), "image/png"),
  );
  if (!pngBlob || pngBlob.size <= 0) {
    throw new Error("초상화 이미지를 생성하지 못했습니다");
  }
  return { blob: pngBlob, ext: "png" };
}

export interface ProfileAvatarModalProps {
  open: boolean;
  user: AuthUser;
  onClose: () => void;
  onUploadAvatar: (file: Blob | File, filename?: string) => Promise<void>;
  onResetAvatar: () => Promise<void>;
}

export const ProfileAvatarModal: React.FC<ProfileAvatarModalProps> = ({
  open,
  user,
  onClose,
  onUploadAvatar,
  onResetAvatar,
}) => {
  const { isKo, lang } = useI18n();
  const isJa = lang === "ja";
  const tr = (ko: string, en: string, ja: string) =>
    isKo ? ko : isJa ? ja : en;
  const { translateClass } = useGameI18n();

  const [tab, setTab] = useState<"upload" | "presets">("upload");
  const [presetGame, setPresetGame] = useState<GameId>("poe2");
  const [presetQuery, setPresetQuery] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [selectedPreset, setSelectedPreset] = useState<PortraitPreset | null>(
    null,
  );
  const [dragOver, setDragOver] = useState(false);
  const [saving, setSaving] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const busy = saving || resetting;

  // 모달이 새로 열릴 때 임시 선택 상태를 초기화한다.
  useEffect(() => {
    if (!open) return;
    setSelectedFile(null);
    setSelectedPreset(null);
    setPresetQuery("");
    setDragOver(false);
    setSaving(false);
    setResetting(false);
    setError(null);
  }, [open]);

  // 선택한 로컬 파일의 미리보기 ObjectURL을 안전하게 생성·해제한다.
  const filePreviewUrl = useMemo(() => {
    if (!selectedFile) return null;
    return URL.createObjectURL(selectedFile);
  }, [selectedFile]);

  useEffect(() => {
    return () => {
      if (filePreviewUrl) {
        URL.revokeObjectURL(filePreviewUrl);
      }
    };
  }, [filePreviewUrl]);

  // Escape 키로 모달 닫기 (저장 중에는 차단)
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [open, busy, onClose]);

  const presets = useMemo(() => {
    const table = presetGame === "poe1" ? MANIFEST.poe1 : MANIFEST.poe2;
    const sheetUrl = presetGame === "poe1" ? poe1PortraitsUrl : poe2PortraitsUrl;
    const q = presetQuery.trim().toLowerCase();
    const list: PortraitPreset[] = [];
    for (const [key, coord] of Object.entries(table)) {
      const label = translateClass(presetGame, key).text || key;
      if (
        q &&
        !key.toLowerCase().includes(q) &&
        !label.toLowerCase().includes(q)
      ) {
        continue;
      }
      list.push({
        game: presetGame,
        key,
        label,
        sheetUrl,
        x: coord[0],
        y: coord[1],
        accentRgb: getClassAccentRgb(key),
      });
    }
    return list;
  }, [presetGame, presetQuery, translateClass]);

  if (!open) return null;

  const { cellWidth, cellHeight } = MANIFEST;
  const square = Math.min(cellWidth, cellHeight);
  const offsetX = Math.round((cellWidth - square) / 2);

  const acceptLocalFile = (file: File | null | undefined) => {
    if (!file) return;
    const typeOk =
      (file.type && ALLOWED_MIME_TYPES.has(file.type.toLowerCase())) ||
      ALLOWED_EXT_RE.test(file.name);
    if (!typeOk) {
      setError(
        tr(
          "PNG, JPG, WebP 또는 GIF 이미지 파일만 업로드할 수 있습니다.",
          "Only PNG, JPG, WebP, or GIF image files are supported.",
          "PNG・JPG・WebP・GIF形式の画像ファイルのみアップロードできます。",
        ),
      );
      return;
    }
    if (file.size <= 0) {
      setError(
        tr(
          "선택한 파일이 비어 있습니다.",
          "Selected file is empty.",
          "選択したファイルが空です。",
        ),
      );
      return;
    }
    if (file.size > MAX_AVATAR_BYTES) {
      setError(
        tr(
          "프로필 이미지는 최대 2MB까지 업로드할 수 있습니다.",
          "Profile image size must be 2MB or smaller.",
          "プロフィール画像は最大2MBまでアップロードできます。",
        ),
      );
      return;
    }
    setError(null);
    setSelectedPreset(null);
    setSelectedFile(file);
  };

  const handleSave = async () => {
    if (busy) return;
    if (!selectedFile && !selectedPreset) return;
    setSaving(true);
    setError(null);
    try {
      if (selectedFile) {
        await onUploadAvatar(selectedFile, selectedFile.name);
      } else if (selectedPreset) {
        const { blob, ext } = await renderPortraitPresetBlob(selectedPreset);
        const safeSlug = selectedPreset.key
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-");
        await onUploadAvatar(blob, `${selectedPreset.game}-${safeSlug}.${ext}`);
      }
      onClose();
    } catch (err) {
      setError(formatApiError(err, isKo));
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    if (busy) return;
    setResetting(true);
    setError(null);
    try {
      await onResetAvatar();
      onClose();
    } catch (err) {
      setError(formatApiError(err, isKo));
    } finally {
      setResetting(false);
    }
  };

  const initial = (user.name || user.email || "U")
    .trim()
    .charAt(0)
    .toUpperCase();
  const canSave = Boolean(selectedFile || selectedPreset) && !busy;

  return (
    <div
      className="profile-avatar-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={tr(
        "프로필 이미지 변경",
        "Change Profile Picture",
        "プロフィール画像を変更",
      )}
      onClick={(e) => {
        e.stopPropagation();
        if (!busy) onClose();
      }}
    >
      <div
        className="profile-avatar-modal"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="profile-avatar-head">
          <div className="profile-avatar-title">
            <Camera size={16} aria-hidden="true" />
            <span>
              {tr(
                "프로필 이미지 변경",
                "Change Profile Picture",
                "プロフィール画像を変更",
              )}
            </span>
          </div>
          <button
            type="button"
            className="topbar-icon-btn"
            disabled={busy}
            onClick={onClose}
            aria-label={tr("닫기", "Close", "閉じる")}
          >
            <X size={15} />
          </button>
        </header>

        <div className="profile-avatar-body">
          {/* 현재 적용 중이거나 새로 선택한 프로필 이미지 원형 미리보기 */}
          <div className="profile-avatar-preview-row">
            <div className="profile-avatar-preview-ring">
              {filePreviewUrl ? (
                <img src={filePreviewUrl} alt="" className="profile-avatar-preview-img" />
              ) : selectedPreset ? (
                <svg
                  viewBox={`${selectedPreset.x + offsetX} ${selectedPreset.y} ${square} ${square}`}
                  className="profile-avatar-preview-img"
                  preserveAspectRatio="xMidYMid slice"
                  aria-hidden="true"
                >
                  <image href={selectedPreset.sheetUrl} />
                </svg>
              ) : user.avatarUrl ? (
                <img
                  src={user.avatarUrl}
                  alt=""
                  className="profile-avatar-preview-img"
                  referrerPolicy="no-referrer"
                />
              ) : (
                <span className="profile-avatar-preview-fallback" aria-hidden="true">
                  {initial}
                </span>
              )}
            </div>
            <div className="profile-avatar-preview-meta">
              <strong>{user.name}</strong>
              <p>
                {selectedFile
                  ? `${selectedFile.name} · ${(selectedFile.size / 1024).toFixed(0)} KB`
                  : selectedPreset
                    ? `${selectedPreset.game.toUpperCase()} · ${selectedPreset.label}`
                    : tr(
                        "256×256 정사각형 WebP로 자동 최적화되어 프로필·가이드 작성자 배지에 반영됩니다.",
                        "Automatically cropped to 256×256 WebP and updated across your profile and guide author badges.",
                        "256×256の正方形WebPに最適化され、プロフィールとガイド作成者バッジに反映されます。",
                      )}
              </p>
              <span className="profile-avatar-spec">
                {tr(
                  "PNG · JPG · WebP · GIF · 최대 2MB",
                  "PNG · JPG · WebP · GIF · Max 2MB",
                  "PNG・JPG・WebP・GIF・最大2MB",
                )}
              </span>
            </div>
          </div>

          <div className="profile-avatar-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "upload"}
              className={`profile-avatar-tab ${tab === "upload" ? "is-active" : ""}`}
              onClick={() => setTab("upload")}
            >
              <Upload size={13} aria-hidden="true" />
              <span>{tr("이미지 업로드", "Upload Image", "画像をアップロード")}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "presets"}
              className={`profile-avatar-tab ${tab === "presets" ? "is-active" : ""}`}
              onClick={() => setTab("presets")}
            >
              <ImageIcon size={13} aria-hidden="true" />
              <span>{tr("PoE 초상화", "PoE Portraits", "PoE肖像画")}</span>
            </button>
          </div>

          {tab === "upload" ? (
            <div
              className={`profile-avatar-dropzone ${dragOver ? "is-dragover" : ""} ${selectedFile ? "has-file" : ""}`}
              role="button"
              tabIndex={0}
              onClick={() => {
                if (!busy) fileInputRef.current?.click();
              }}
              onKeyDown={(e) => {
                if ((e.key === "Enter" || e.key === " ") && !busy) {
                  e.preventDefault();
                  fileInputRef.current?.click();
                }
              }}
              onDragOver={(e) => {
                e.preventDefault();
                if (!busy) setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                if (!busy) acceptLocalFile(e.dataTransfer.files?.[0]);
              }}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp,image/gif"
                className="profile-avatar-file-input"
                onChange={(e) => {
                  acceptLocalFile(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
              <Upload size={24} className="profile-avatar-drop-icon" aria-hidden="true" />
              <strong>
                {selectedFile
                  ? tr(
                      "다른 이미지를 선택하려면 클릭하거나 드래그하세요",
                      "Click or drop another image to replace",
                      "別の画像を選択するにはクリックまたはドロップしてください",
                    )
                  : tr(
                      "이미지를 여기에 끌어다 놓거나 클릭해 선택하세요",
                      "Drag & drop an image here, or click to browse",
                      "ここに画像をドラッグ＆ドロップするか、クリックして選択してください",
                    )}
              </strong>
              <span>
                {tr(
                  "가로/세로 비율이 다른 이미지는 중앙 기준으로 자동 크롭됩니다",
                  "Non-square images are automatically center-cropped",
                  "縦横比が異なる画像は中央を基準に自動トリミングされます",
                )}
              </span>
            </div>
          ) : (
            <div className="profile-avatar-presets">
              <div className="profile-avatar-preset-toolbar">
                <div className="mybuilds-filter-pills">
                  <button
                    type="button"
                    className={`mybuilds-pill ${presetGame === "poe2" ? "is-active" : ""}`}
                    onClick={() => setPresetGame("poe2")}
                  >
                    PoE 2
                  </button>
                  <button
                    type="button"
                    className={`mybuilds-pill ${presetGame === "poe1" ? "is-active" : ""}`}
                    onClick={() => setPresetGame("poe1")}
                  >
                    PoE 1
                  </button>
                </div>
                <label className="profile-avatar-search">
                  <Search size={13} aria-hidden="true" />
                  <input
                    type="text"
                    value={presetQuery}
                    onChange={(e) => setPresetQuery(e.target.value)}
                    placeholder={tr(
                      "직업 · 전직 검색...",
                      "Filter classes...",
                      "クラス・アセンダンシー検索...",
                    )}
                    aria-label={tr(
                      "직업 · 전직 검색",
                      "Filter classes",
                      "クラス検索",
                    )}
                  />
                </label>
              </div>
              <div className="profile-avatar-preset-grid" role="listbox">
                {presets.map((preset) => {
                  const isSelected =
                    selectedPreset?.game === preset.game &&
                    selectedPreset?.key === preset.key;
                  return (
                    <button
                      key={`${preset.game}:${preset.key}`}
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      className={`profile-avatar-preset-card ${isSelected ? "is-selected" : ""}`}
                      style={
                        {
                          "--asc-accent-rgb": preset.accentRgb,
                        } as React.CSSProperties
                      }
                      onClick={() => {
                        setError(null);
                        setSelectedFile(null);
                        setSelectedPreset(preset);
                      }}
                      title={preset.label}
                    >
                      <span className="profile-avatar-preset-thumb">
                        <svg
                          viewBox={`${preset.x + offsetX} ${preset.y} ${square} ${square}`}
                          preserveAspectRatio="xMidYMid slice"
                          aria-hidden="true"
                        >
                          <image href={preset.sheetUrl} />
                        </svg>
                      </span>
                      <span className="profile-avatar-preset-label">
                        {preset.label}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {error && (
            <div className="profile-avatar-error" role="alert">
              {error}
            </div>
          )}
        </div>

        <footer className="profile-avatar-footer">
          <div className="profile-avatar-footer-left">
            {user.customAvatar && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={() => void handleReset()}
              >
                {resetting ? (
                  <Loader2 size={12} className="spin" />
                ) : (
                  <RotateCcw size={12} />
                )}
                <span>
                  {user.hasGoogleAvatar
                    ? tr(
                        "Google 기본 이미지로 복원",
                        "Reset to Google Default",
                        "Googleデフォルト画像に戻す",
                      )
                    : tr(
                        "기본 이미지로 복원",
                        "Reset to Default",
                        "デフォルト画像に戻す",
                      )}
                </span>
              </button>
            )}
          </div>
          <div className="profile-avatar-footer-right">
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy}
              onClick={onClose}
            >
              {tr("취소", "Cancel", "キャンセル")}
            </button>
            <button
              type="button"
              className="btn btn-sm btn-gold"
              disabled={!canSave}
              onClick={() => void handleSave()}
            >
              {saving ? (
                <Loader2 size={12} className="spin" />
              ) : (
                <Check size={12} />
              )}
              <span>{tr("저장", "Save", "保存")}</span>
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
};
