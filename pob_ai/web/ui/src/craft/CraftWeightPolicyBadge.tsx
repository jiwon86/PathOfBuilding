// PoE 2 균등 가중치 가정 정책 배지 — 마우스 호버 및 클릭 시 친절한 설명 툴팁 팝오버를 표시한다.
import React, { useEffect, useRef, useState } from "react";
import { Info, X } from "lucide-react";
import type { LocaleId } from "../locales/registry";

export interface CraftWeightPolicyBadgeProps {
  weightModel: "binary_equal" | "client_exact";
  lang: LocaleId;
}

export const CraftWeightPolicyBadge: React.FC<CraftWeightPolicyBadgeProps> = ({
  weightModel,
  lang,
}) => {
  const isKo = lang === "ko";
  const t = (ko: string, en: string, ja?: string) => {
    if (lang === "ja") return ja ?? en;
    return isKo ? ko : en;
  };

  const [hovered, setHovered] = useState(false);
  const [pinned, setPinned] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const open = hovered || pinned;

  // 팝오버가 클릭으로 고정되었을 때 바깥 클릭 또는 Esc 키로 닫는다.
  useEffect(() => {
    if (!pinned) return;
    const onPointerDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setPinned(false);
        setHovered(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setPinned(false);
        setHovered(false);
      }
    };
    window.addEventListener("mousedown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [pinned]);

  const badgeText =
    weightModel === "binary_equal"
      ? t(
          "PoE 2 1.0 · 균등 가중치 가정 (서버 가중치 비공개)",
          "PoE 2 1.0 · Equal-weight assumption (server weights undisclosed)",
          "PoE 2 1.0 · 均等な重みを仮定 (サーバー重み非公開)",
        )
      : t("PoE 1 · 클라이언트 실측 가중치", "PoE 1 · Client exact weights", "PoE 1 · クライアント実測重み");

  return (
    <div
      ref={wrapRef}
      className="craft-policy-wrap"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <button
        type="button"
        className={`craft-sim-policy-badge ${open ? "is-open" : ""}`}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setPinned((prev) => !prev)}
      >
        <Info size={12} aria-hidden="true" />
        <span>{badgeText}</span>
      </button>

      {open && (
        <div
          className="craft-policy-popover"
          role="dialog"
          aria-label={t("가중치 및 확률 계산 안내", "Weight & probability policy")}
        >
          <div className="craft-policy-popover-head">
            <strong>
              {weightModel === "binary_equal"
                ? t("PoE 2 가중치(등장 확률) 안내", "How PoE 2 Mod Weights Work", "PoE 2 出現重みのご案内")
                : t("PoE 1 가중치(등장 확률) 안내", "How PoE 1 Mod Weights Work")}
            </strong>
            {pinned && (
              <button
                type="button"
                className="craft-policy-close"
                aria-label={t("안내 닫기", "Close")}
                onClick={() => {
                  setPinned(false);
                  setHovered(false);
                }}
              >
                <X size={13} />
              </button>
            )}
          </div>

          {weightModel === "binary_equal" ? (
            <div className="craft-policy-popover-body">
              <div className="craft-policy-point">
                <strong>
                  {t(
                    "1. 왜 '균등 가중치 가정'인가요?",
                    "1. Why equal-weight assumption?",
                    "1. なぜ「均等な重みを仮定」しているのですか？",
                  )}
                </strong>
                <p>
                  {isKo ? (
                    <>
                      PoE 2는 1편과 달리 게임 클라이언트에{" "}
                      <span className="craft-policy-hl-red">
                        옵션별 실제 등장 확률(숫자 가중치)이 없고
                      </span>{" "}
                      &apos;등장 가능 여부(0 또는 1)&apos;만 포함되어 있습니다. 세부 확률은{" "}
                      <span className="craft-policy-hl-red">GGG 서버 비공개 영역</span>이라,{" "}
                      <span className="craft-policy-hl-red">
                        등장 가능한 후보들이 같은 확률로 뜬다고 가정
                      </span>
                      해 시뮬레이션합니다.
                    </>
                  ) : lang === "ja" ? (
                    <>
                      PoE 2 は前作と異なり、クライアントデータに
                      <span className="craft-policy-hl-red">
                        モッド別の実際の出現確率（数値の重み）が含まれておらず
                      </span>
                      、出現可否（0 または 1）のみが存在します。詳細な確率は
                      <span className="craft-policy-hl-red">GGG サーバー側の非公開領域</span>
                      のため、
                      <span className="craft-policy-hl-red">
                        出現可能な候補が均等な確率で抽選されると仮定
                      </span>
                      してシミュレートしています。
                    </>
                  ) : (
                    <>
                      Unlike PoE 1, the PoE 2 client{" "}
                      <span className="craft-policy-hl-red">
                        contains no numeric mod spawn weights
                      </span>
                      —only binary 0/1 eligibility. Exact probabilities are{" "}
                      <span className="craft-policy-hl-red">GGG server-side only</span>, so{" "}
                      <span className="craft-policy-hl-red">
                        all eligible candidates are rolled with equal weight
                      </span>
                      .
                    </>
                  )}
                </p>
              </div>
              <div className="craft-policy-point">
                <strong>
                  {t(
                    "2. 인게임과 100% 동일한 항목",
                    "2. 100% identical to in-game",
                    "2. インゲームと 100% 同一の項目",
                  )}
                </strong>
                <p>
                  {isKo ? (
                    <>
                      장비 부위·아이템 레벨별 등장 가능한 옵션 후보 풀과 티어, 상급·완벽 화폐의 최소 레벨
                      컷오프(Lv.35/50 · Lv.44/70), 절사(휘틀링)·좌/우측 등 징조 발동 규칙, 에센스 보장
                      옵션 및 룬 소켓 규칙은{" "}
                      <span className="craft-policy-hl-red">PoE 2 1.0 실데이터와 동일</span>합니다.
                    </>
                  ) : lang === "ja" ? (
                    <>
                      装備部位・アイテムレベル別の出現候補プールとティア、上級・完璧カレンシーの最低レベル制限
                      (Lv.35/50 · Lv.44/70)、お告げ発動ルール、エッセンス確定モッドおよびルーンソケット規則は{" "}
                      <span className="craft-policy-hl-red">PoE 2 1.0 実データと同一</span>です。
                    </>
                  ) : (
                    <>
                      Item-class &amp; iLvl modifier pools, local tiers, Greater/Perfect orb minimum level
                      cutoffs (Lv.35/50 &amp; Lv.44/70), Omen rules (Whittling, Sinistral/Dextral, etc.),
                      Essences, and Rune rules{" "}
                      <span className="craft-policy-hl-red">match PoE 2 1.0 data exactly</span>.
                    </>
                  )}
                </p>
              </div>
              <div className="craft-policy-point">
                <strong>{t("3. 활용 팁", "3. How to use this", "3. 活用のヒント")}</strong>
                <p>
                  {isKo ? (
                    <>
                      어떤 옵션과 티어가 붙을 수 있는지 확인하고 화폐·징조 적용 순서를 실전처럼 연습하는
                      용도로는 인게임과 똑같이 활용할 수 있습니다.{" "}
                      <span className="craft-policy-hl-red">
                        자동 굴림·기대 비용 수치는 균등 확률 가정하의 참고 지표
                      </span>
                      로 봐주세요.
                    </>
                  ) : lang === "ja" ? (
                    <>
                      付与可能なモッドやティアの確認、カレンシーとお告げの使用順の練習にはインゲーム同様に活用できます。
                      <span className="craft-policy-hl-red">
                        自動ロールや期待コストは均等確率を仮定した参考指標
                      </span>
                      としてご覧ください。
                    </>
                  ) : (
                    <>
                      Use this freely to verify possible mods/tiers and practice exact orb &amp; Omen
                      sequences.{" "}
                      <span className="craft-policy-hl-red">
                        Treat auto-roll and Monte Carlo cost estimates as equal-weight reference benchmarks
                      </span>
                      .
                    </>
                  )}
                </p>
              </div>
            </div>
          ) : (
            <div className="craft-policy-popover-body">
              <p>
                {t(
                  "PoE 1 클라이언트 데이터에 포함된 정확한 수치 가중치(SpawnWeight)를 그대로 사용해 등장 확률을 계산합니다.",
                  "Uses exact numeric SpawnWeight values extracted from PoE 1 client data.",
                )}
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default CraftWeightPolicyBadge;
