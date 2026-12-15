"""언어별 클립보드 표본을 ItemClipboardNormalizer로 채점하는 공용 하네스.

표본 폴더(`ko/`, `ja/`, `zh_tw/`, `ru/`, `en/`)마다 `manifest.json`이 표본을
나열한다. 형식과 실물 표본을 더하는 방법은 같은 폴더의 README.md에 있다.

채점 기준(계획서 6장 출시 품질 게이트):
- 조용한 오판: 차단돼야 할 표본이 통과했거나, 통과한 결과가 기대한 영문과
  다른 경우. 0건이어야 한다.
- 정확 일치율: 통과를 기대한 표본 중 영문 대응문과 정확히 같은 비율.
- 미지원 언어 차단: 미지원 언어 표본은 모두 `unsupported_language`로 막혀야 한다.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Literal, cast

from pob_ai.games import GameId

LOCALES_DIR = Path(__file__).resolve().parent
SAMPLE_FOLDERS = ("en", "ko", "ja", "zh_tw", "ru")
RELEASE_MIN_EXACT = 0.95

Status = Literal["ok", "partial", "blocked"]
Source = Literal["constructed", "ingame"]
Verdict = Literal[
    "exact",
    "blocked_as_expected",
    "silent_misjudgement",
    "false_block",
    "degraded",
    "wrong_block",
    "skipped",
]
Normalize = Callable[[GameId, str], Mapping[str, Any]]


@dataclass(frozen=True)
class Expectation:
    detected_lang: str
    status: Status
    block_category: str | None = None
    reason_code: str | None = None


@dataclass(frozen=True)
class Sample:
    folder: str
    id: str
    game: GameId
    source: Source
    raw: str
    expect: Expectation
    english: str | None = None
    requires_db: bool = False

    @property
    def unsupported(self) -> bool:
        return self.expect.block_category == "unsupported_language"


@dataclass(frozen=True)
class Outcome:
    sample: Sample
    verdict: Verdict
    detail: str = ""


@dataclass
class Score:
    outcomes: list[Outcome] = field(default_factory=list)

    def _count(self, verdict: Verdict) -> int:
        return sum(o.verdict == verdict for o in self.outcomes)

    @property
    def scored(self) -> list[Outcome]:
        return [o for o in self.outcomes if o.verdict != "skipped"]

    @property
    def silent(self) -> list[Outcome]:
        return [o for o in self.outcomes if o.verdict == "silent_misjudgement"]

    @property
    def passing_expected(self) -> list[Outcome]:
        return [o for o in self.scored if o.sample.expect.status != "blocked"]

    @property
    def exact_rate(self) -> float | None:
        expected = self.passing_expected
        if not expected:
            return None
        return sum(o.verdict == "exact" for o in expected) / len(expected)

    @property
    def unsupported(self) -> list[Outcome]:
        return [o for o in self.scored if o.sample.unsupported]

    @property
    def unsupported_blocked(self) -> int:
        return sum(o.verdict == "blocked_as_expected" for o in self.unsupported)

    def gate_failures(self, *, min_exact: float = RELEASE_MIN_EXACT) -> list[str]:
        """출시 게이트를 어긴 항목. 빈 목록이면 통과다."""
        failures = [
            f"{o.sample.folder}/{o.sample.id}: {o.verdict} {o.detail}".rstrip()
            for o in self.scored
            if o.verdict in ("silent_misjudgement", "wrong_block")
        ]
        rate = self.exact_rate
        if rate is not None and rate < min_exact:
            misses = [o for o in self.passing_expected if o.verdict != "exact"]
            failures.append(
                f"exact match {rate:.1%} < {min_exact:.0%}: "
                + ", ".join(f"{o.sample.folder}/{o.sample.id}" for o in misses)
            )
        return failures

    def summary(self) -> dict[str, Any]:
        rate = self.exact_rate
        return {
            "samples": len(self.outcomes),
            "skipped": self._count("skipped"),
            "silentMisjudgements": len(self.silent),
            "exactRate": None if rate is None else round(rate, 4),
            "unsupported": len(self.unsupported),
            "unsupportedBlocked": self.unsupported_blocked,
            "falseBlocks": self._count("false_block"),
            "wrongBlocks": self._count("wrong_block"),
        }


def canonical_text(text: str) -> str:
    """줄바꿈 방식, 줄 끝 공백, 앞뒤 빈 줄만 무시하고 비교한다."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    return "\n".join(lines).strip("\n")


def _require(entry: Mapping[str, Any], key: str, where: str) -> Any:
    if key not in entry:
        raise ValueError(f"{where}: '{key}' 항목이 없습니다")
    return entry[key]


def _read_text(path: Path) -> str:
    # 실물 표본의 CRLF·공백을 그대로 둔다.
    with path.open(encoding="utf-8", newline="") as handle:
        return handle.read()


def load_samples(folder: str, root: Path = LOCALES_DIR) -> list[Sample]:
    """`<root>/<folder>/manifest.json`의 표본을 읽는다. 형식 오류는 바로 실패한다."""
    base = root / folder
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("folder") != folder:
        raise ValueError(f"{base}: manifest folder가 '{folder}'가 아닙니다")
    samples: list[Sample] = []
    seen: set[str] = set()
    for entry in _require(manifest, "samples", str(base)):
        sample_id = _require(entry, "id", str(base))
        where = f"{folder}/{sample_id}"
        if sample_id in seen:
            raise ValueError(f"{where}: 같은 id가 두 번 있습니다")
        seen.add(sample_id)
        game = _require(entry, "game", where)
        source = _require(entry, "source", where)
        expect = _require(entry, "expect", where)
        status = _require(expect, "status", where)
        if game not in ("poe1", "poe2"):
            raise ValueError(f"{where}: game은 poe1 또는 poe2입니다")
        if source not in ("constructed", "ingame"):
            raise ValueError(f"{where}: source는 constructed 또는 ingame입니다")
        if status not in ("ok", "partial", "blocked"):
            raise ValueError(f"{where}: expect.status가 잘못됐습니다")
        if (status == "blocked") != ("blockCategory" in expect):
            raise ValueError(f"{where}: 차단 표본에만 blockCategory를 적습니다")
        english_file = entry.get("english")
        if status != "blocked" and not english_file:
            raise ValueError(
                f"{where}: 통과를 기대하는 표본에는 english 대응문이 필요합니다"
            )
        samples.append(
            Sample(
                folder=folder,
                id=sample_id,
                game=cast(GameId, game),
                source=cast(Source, source),
                raw=_read_text(base / _require(entry, "clipboard", where)),
                expect=Expectation(
                    detected_lang=_require(expect, "detectedLang", where),
                    status=cast(Status, status),
                    block_category=expect.get("blockCategory"),
                    reason_code=expect.get("reasonCode"),
                ),
                english=_read_text(base / english_file) if english_file else None,
                requires_db=bool(entry.get("requiresDb", False)),
            )
        )
    if not samples:
        raise ValueError(f"{base}: 표본이 없습니다")
    return samples


def _judge_blocked(sample: Sample, result: Mapping[str, Any]) -> Outcome:
    expect = sample.expect
    if result["status"] != "blocked" or result["normalizedRaw"] is not None:
        return Outcome(sample, "silent_misjudgement", f"status={result['status']}")
    got = (
        result["detectedLang"],
        result.get("blockCategory"),
        result.get("reasonCode"),
    )
    wanted = (expect.detected_lang, expect.block_category, expect.reason_code)
    if got != wanted:
        return Outcome(sample, "wrong_block", f"got={got} want={wanted}")
    return Outcome(sample, "blocked_as_expected")


def _judge_passing(sample: Sample, result: Mapping[str, Any]) -> Outcome:
    expect = sample.expect
    if result["status"] == "blocked":
        return Outcome(
            sample, "false_block", f"blockCategory={result.get('blockCategory')}"
        )
    if result["status"] == "partial" and expect.status == "ok":
        # 미해석 줄을 사용자에게 알리므로 조용한 오판이 아니라 정확 일치 실패다.
        return Outcome(
            sample, "degraded", f"unresolved={len(result['unresolvedLines'])}"
        )
    assert sample.english is not None
    if canonical_text(result["normalizedRaw"]) != canonical_text(sample.english):
        return Outcome(sample, "silent_misjudgement", "normalizedRaw differs")
    if (result["detectedLang"], result["status"]) != (
        expect.detected_lang,
        expect.status,
    ):
        return Outcome(
            sample,
            "silent_misjudgement",
            f"lang/status={result['detectedLang']}/{result['status']}",
        )
    return Outcome(sample, "exact")


def judge(sample: Sample, result: Mapping[str, Any]) -> Outcome:
    if sample.expect.status == "blocked":
        return _judge_blocked(sample, result)
    return _judge_passing(sample, result)


def score(
    samples: Iterable[Sample],
    normalize: Normalize,
    *,
    has_db: Callable[[GameId], bool] = lambda game: True,
) -> Score:
    """표본마다 정규화기를 실제로 돌려 채점한다."""
    result = Score()
    for sample in samples:
        if sample.requires_db and not has_db(sample.game):
            result.outcomes.append(Outcome(sample, "skipped", "DB bundle missing"))
            continue
        result.outcomes.append(judge(sample, normalize(sample.game, sample.raw)))
    return result
