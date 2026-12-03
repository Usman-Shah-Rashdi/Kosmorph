from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .safety import UndoJournal


class ConflictPolicy(str, Enum):
    RENAME = "rename"
    OVERWRITE = "overwrite"
    SKIP = "skip"


@dataclass(slots=True)
class MoveOperation:
    source: Path
    destination: Path
    reason: str = ""
    category: str = ""


def _never_cancelled() -> bool:
    return False


@dataclass(slots=True)
class TaskContext:
    """Execution context passed to every backend action."""

    on_progress: Callable[[int, int, str], None] | None = None
    is_cancelled: Callable[[], bool] = _never_cancelled
    conflict_policy: ConflictPolicy = ConflictPolicy.RENAME
    dry_run: bool = False
    undo_journal: UndoJournal | None = None

    def report(self, current: int, total: int, message: str = "") -> None:
        if self.on_progress:
            self.on_progress(current, total, message)

    def get_journal(self) -> UndoJournal:
        if self.undo_journal is None:
            from .safety import UndoJournal

            self.undo_journal = UndoJournal()
        return self.undo_journal


@dataclass(slots=True)
class TaskResult:
    """Standardized response returned by every backend action."""

    success: bool
    message: str
    outputs: list[Path] = field(default_factory=list)
    operations: list[MoveOperation] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
