// PoB 공유코드 · pobb.in URL · XML 파일 첨부 및 새 빌드 시작 모달/패널

import React, { useMemo, useRef, useState } from "react";
import { FileUp, Link2, Plus, Upload } from "lucide-react";
import { api, formatApiError } from "../api";
import { useI18n } from "../i18n";
import {
  BUILD_FILE_ACCEPT,
  detectBuildInputWarning,
  resolveBuildImportPayload,
} from "../buildInput";
import type { BuildState, GameId, GameSelection } from "../types";

interface Props {
  gamesAvailable: { poe1: boolean; poe2: boolean };
  onLoaded: (state: BuildState, autoRecommend?: boolean) => void;
  onClose?: () => void;
  inline?: boolean;
  initialMode?: "code" | "url" | "file" | "new";
}

export const ImportPanel: React.FC<Props> = ({
  gamesAvailable,
  onLoaded,
  onClose,
  inline = false,
  initialMode = "code",
}) => {
  const { lang, isKo, tKey } = useI18n();
  const [mode, setMode] = useState<"code" | "url" | "file" | "new">(initialMode);
  const [game, setGame] = useState<GameSelection>("auto");
  const [codeText, setCodeText] = useState("");
  const [urlText, setUrlText] = useState("");
  const [buildName, setBuildName] = useState("");
  const [dragging, setDragging] = useState(false);
  const [autoRecommend, setAutoRecommend] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  // poe.ninja 캐릭터·목록 URL처럼 직접 열 수 없는 링크는 제출 전 즉시 안내한다.
  const inputWarning = useMemo(() => {
    if (mode === "url") return detectBuildInputWarning(urlText, { isKo, lang });
    if (mode === "code") return detectBuildInputWarning(codeText, { isKo, lang });
    return null;
  }, [mode, urlText, codeText, isKo, lang]);

  // 새 빌드 퀵 시작 상태
  const [newGame, setNewGame] = useState<GameId>(gamesAvailable.poe2 ? "poe2" : "poe1");
  const [newClass, setNewClass] = useState(gamesAvailable.poe2 ? "Sorceress" : "Witch");
  const [newAsc, setNewAsc] = useState(gamesAvailable.poe2 ? "Stormweaver" : "Elementalist");
  const [newLevel, setNewLevel] = useState(90);
  const [newSkill, setNewSkill] = useState("Spark");

  const handleFile = async (file: File) => {
    setLoading(true);
    setError(null);
    try {
      const state = await api.importFile(file, game, buildName.trim() || undefined);
      onLoaded(state, autoRecommend);
    } catch (err) {
      setError(formatApiError(err, isKo));
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      if (mode === "code") {
        const trimmed = codeText.trim();
        if (!trimmed) {
          throw new Error(
            tKey("import.emptyCodeError", "Paste a PoB share code, XML, or .build JSON."),
          );
        }
        const state = await api.importBuild(
          resolveBuildImportPayload(trimmed, {
            game,
            name: buildName,
            mode: "code",
            isKo,
            lang,
          }),
        );
        onLoaded(state, autoRecommend);
      } else if (mode === "url") {
        const trimmedUrl = urlText.trim();
        if (!trimmedUrl) {
          throw new Error(
            tKey(
              "import.emptyUrlError",
              "Enter a pobb.in, Maxroll (/poe2/pob), poe.ninja (/pob/), pob.codes, or share URL.",
            ),
          );
        }
        const state = await api.importBuild(
          resolveBuildImportPayload(trimmedUrl, {
            game,
            name: buildName,
            mode: "url",
            isKo,
            lang,
          }),
        );
        onLoaded(state, autoRecommend);
      } else if (mode === "new") {
        const state = await api.newBuild({
          game: newGame,
          className: newClass,
          ascendancy: newAsc,
          level: newLevel,
          mainSkill: {
            gems: [{ name: newSkill, level: 20, quality: 0 }],
            ...(newGame === "poe1" ? { slot: "Body Armour" } : {}),
          },
          name: buildName.trim() || `${newAsc} ${newSkill}`,
        });
        onLoaded(state, false);
      }
    } catch (err) {
      setError(formatApiError(err, isKo));
    } finally {
      setLoading(false);
    }
  };

  const content = (
    <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <div style={{ fontWeight: 700, fontSize: 16, color: "var(--gold)" }}>
          {tKey("import.title", "Import PoB Build (Auto PoE 1 & PoE 2)")}
        </div>
        {onClose && (
          <button type="button" className="btn btn-sm" onClick={onClose}>
            {tKey("common.close", "Close")}
          </button>
        )}
      </div>

      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        <button
          type="button"
          className={`btn btn-sm ${mode === "code" ? "btn-gold" : ""}`}
          onClick={() => setMode("code")}
        >
          <Upload size={14} /> {tKey("import.mode.code", "Share Code / XML")}
        </button>
        <button
          type="button"
          className={`btn btn-sm ${mode === "url" ? "btn-gold" : ""}`}
          onClick={() => setMode("url")}
        >
          <Link2 size={14} /> {tKey("import.mode.url", "External URL")}
        </button>
        <button
          type="button"
          className={`btn btn-sm ${mode === "file" ? "btn-gold" : ""}`}
          onClick={() => setMode("file")}
        >
          <FileUp size={14} /> {tKey("hero.attachFile", "Attach .xml / .txt / .build")}
        </button>
        <button
          type="button"
          className={`btn btn-sm ${mode === "new" ? "btn-gold" : ""}`}
          onClick={() => setMode("new")}
        >
          <Plus size={14} /> {tKey("import.mode.new", "New Build")}
        </button>
      </div>

      {mode !== "new" && (
        <div className="grid-2">
          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
              {tKey("import.gameDetection", "Game Detection")}
            </span>
            <select
              className="select-field"
              value={game}
              onChange={(e) => setGame(e.target.value as GameSelection)}
            >
              <option value="auto">
                {tKey("import.gameAuto", "Auto-detect (by XML root tag)")}
              </option>
              <option value="poe1">Path of Exile 1</option>
              {gamesAvailable.poe2 && <option value="poe2">Path of Exile 2</option>}
            </select>
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
              {tKey("import.buildNameOptional", "Build Name (Optional)")}
            </span>
            <input
              className="input-field"
              placeholder={tKey("import.buildNameExample", "e.g. My Spark Stormweaver")}
              value={buildName}
              onChange={(e) => setBuildName(e.target.value)}
            />
          </label>
        </div>
      )}

      {mode === "code" && (
        <textarea
          className="textarea-field"
          placeholder={tKey(
            "import.codePlaceholder",
            "Paste PoB share code (eNr...), raw XML, or PoE 2 .build JSON here...",
          )}
          value={codeText}
          onChange={(e) => {
            setCodeText(e.target.value);
            if (error) setError(null);
          }}
        />
      )}

      {mode === "url" && (
        <input
          className="input-field"
          placeholder="https://pobb.in/... | https://maxroll.gg/poe2/pob/... | https://poe.ninja/poe2/pob/..."
          value={urlText}
          onChange={(e) => {
            setUrlText(e.target.value);
            if (error) setError(null);
          }}
        />
      )}

      {mode === "file" && (
        <div
          className={`dropzone ${dragging ? "dragging" : ""}`}
          onClick={() => fileRef.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            const f = e.dataTransfer.files?.[0];
            if (f) void handleFile(f);
          }}
        >
          <FileUp size={28} style={{ color: "var(--gold)", marginBottom: 6 }} />
          <div style={{ fontWeight: 600 }}>
            {tKey(
              "import.dropzoneTitle",
              "Drag & drop or click to choose a PoB .xml, .txt, or .build file",
            )}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            {tKey(
              "import.dropzoneHint",
              "Automatically detects PoE 1 (<PathOfBuilding>), PoE 2 (<PathOfBuilding2>), and PoE 2 in-game .build JSON.",
            )}
          </div>
          <input
            ref={fileRef}
            type="file"
            accept={BUILD_FILE_ACCEPT}
            style={{ display: "none" }}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handleFile(f);
            }}
          />
        </div>
      )}

      {mode === "new" && (
        <div className="grid-2">
          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>{tKey("db.game.aria", "Game")}</span>
            <select
              className="select-field"
              value={newGame}
              onChange={(e) => {
                const g = e.target.value as GameId;
                setNewGame(g);
                if (g === "poe2") {
                  setNewClass("Sorceress");
                  setNewAsc("Stormweaver");
                  setNewSkill("Spark");
                } else {
                  setNewClass("Witch");
                  setNewAsc("Elementalist");
                  setNewSkill("Arc");
                }
              }}
            >
              <option value="poe1">Path of Exile 1</option>
              {gamesAvailable.poe2 && <option value="poe2">Path of Exile 2</option>}
            </select>
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>{tKey("import.level", "Level")}</span>
            <input
              type="number"
              min={1}
              max={100}
              className="input-field"
              value={newLevel}
              onChange={(e) => setNewLevel(Number(e.target.value))}
            />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>{tKey("db.actions.class", "Class")}</span>
            <input
              className="input-field"
              value={newClass}
              onChange={(e) => setNewClass(e.target.value)}
            />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>{tKey("import.ascendancy", "Ascendancy")}</span>
            <input
              className="input-field"
              value={newAsc}
              onChange={(e) => setNewAsc(e.target.value)}
            />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
              {tKey("import.mainSkillGem", "Main Skill Gem")}
            </span>
            <input
              className="input-field"
              value={newSkill}
              onChange={(e) => setNewSkill(e.target.value)}
            />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
              {tKey("import.buildName", "Build Name")}
            </span>
            <input
              className="input-field"
              placeholder={tKey("import.optional", "Optional")}
              value={buildName}
              onChange={(e) => setBuildName(e.target.value)}
            />
          </label>
        </div>
      )}

      {mode !== "new" && (
        <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
          <input
            type="checkbox"
            checked={autoRecommend}
            onChange={(e) => setAutoRecommend(e.target.checked)}
          />
          <span style={{ fontSize: 12.5 }}>
            {tKey("import.autoRecommendPrefix", "Automatically run ")}
            <strong>
              {tKey(
                "import.autoRecommendStrong",
                "fast PoB-measured 1-variant upgrade & directions",
              )}
            </strong>
            {tKey("import.autoRecommendSuffix", " after import")}
          </span>
        </label>
      )}

      {(error || inputWarning) && (
        <div className="error-banner" role="alert">
          {error ?? inputWarning?.message}
        </div>
      )}

      {mode !== "file" && (
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <button type="submit" className="btn btn-gold" disabled={loading}>
            {loading
              ? tKey("common.loading", "Loading…")
              : mode === "new"
                ? tKey("import.submitNew", "Create Build")
                : tKey("import.submitImport", "Import PoB")}
          </button>
        </div>
      )}
    </form>
  );

  if (inline) {
    return <div className="stat-card" style={{ padding: 20 }}>{content}</div>;
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        {content}
      </div>
    </div>
  );
};
