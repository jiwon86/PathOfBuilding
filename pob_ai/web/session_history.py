"""Bounded undo and redo history for one web build and its native tree data."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Literal, cast


LegacyFileStamp = tuple[int, int, int, int]
TreeStamp = tuple[str | LegacyFileStamp | None, ...]
HistoryDirection = Literal["undo", "redo"]
HISTORY_LIMIT = 40


class HistoryConflict(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def stored_stamp(value: list[Any]) -> TreeStamp:
    return tuple(
        file
        if file is None or isinstance(file, str)
        else cast(LegacyFileStamp, tuple(file))
        for file in value
    )


@dataclass(frozen=True)
class BuildSnapshot:
    xml: str
    name: str
    tree_version: str
    stamp: TreeStamp


@dataclass(frozen=True)
class HistoryStep:
    action: str
    build: BuildSnapshot

    def record(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "xml": self.build.xml,
            "name": self.build.name,
            "treeVersion": self.build.tree_version,
            "treeStamp": self.build.stamp,
        }

    @classmethod
    def from_record(cls, row: dict[str, Any]) -> HistoryStep:
        return cls(
            row["action"],
            BuildSnapshot(
                row["xml"],
                row["name"],
                row["treeVersion"],
                stored_stamp(row["treeStamp"]),
            ),
        )


@dataclass(frozen=True)
class SessionHistory:
    revision: int = 0
    past: tuple[HistoryStep, ...] = ()
    future: tuple[HistoryStep, ...] = ()

    def record_edit(self, action: str, previous: BuildSnapshot) -> SessionHistory:
        return SessionHistory(
            self.revision + 1,
            (*self.past, HistoryStep(action, previous))[-HISTORY_LIMIT:],
        )

    def move(
        self, direction: HistoryDirection, current: BuildSnapshot
    ) -> tuple[BuildSnapshot, SessionHistory]:
        steps = self.past if direction == "undo" else self.future
        if not steps:
            raise HistoryConflict(
                "history_empty",
                "실행 취소할 변경이 없습니다"
                if direction == "undo"
                else "다시 실행할 변경이 없습니다",
            )
        step = steps[-1]
        inverse = HistoryStep(step.action, current)
        if direction == "undo":
            history = SessionHistory(
                self.revision + 1, self.past[:-1], (*self.future, inverse)
            )
        else:
            history = SessionHistory(
                self.revision + 1, (*self.past, inverse), self.future[:-1]
            )
        return step.build, history

    def replace_tree_stamp(
        self, version: str, legacy: TreeStamp, content: TreeStamp
    ) -> SessionHistory:
        """Migrate only snapshots verified against the same installed tree files."""

        def updated(step: HistoryStep) -> HistoryStep:
            build = step.build
            if build.tree_version == version and build.stamp == legacy:
                return replace(step, build=replace(build, stamp=content))
            return step

        return SessionHistory(
            self.revision,
            tuple(map(updated, self.past)),
            tuple(map(updated, self.future)),
        )

    def view(self) -> dict[str, Any]:
        return {
            "revision": self.revision,
            "canUndo": bool(self.past),
            "canRedo": bool(self.future),
            "undoCount": len(self.past),
            "redoCount": len(self.future),
            "undoAction": self.past[-1].action if self.past else None,
            "redoAction": self.future[-1].action if self.future else None,
        }

    def record(self) -> dict[str, Any]:
        return {
            "past": [s.record() for s in self.past],
            "future": [s.record() for s in self.future],
        }

    @classmethod
    def from_record(cls, revision: int, record: dict[str, Any]) -> SessionHistory:
        return cls(
            revision,
            tuple(map(HistoryStep.from_record, record["past"])),
            tuple(map(HistoryStep.from_record, record["future"])),
        )
