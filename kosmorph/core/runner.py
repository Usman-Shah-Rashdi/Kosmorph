from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from .config import ConfigManager
from .contracts import ConflictPolicy, TaskContext, TaskResult
from .registry import registry
from .safety import UndoJournal

logger = logging.getLogger(__name__)


@dataclass
class JobHandle:
    job_id: str
    action_id: str
    kwargs: dict[str, Any]
    cancel_event: threading.Event
    future: Future | None = None

    def cancel(self) -> None:
        self.cancel_event.set()


class TaskRunner:
    def __init__(self, max_workers: int | None = None, config: ConfigManager | None = None):
        if max_workers is not None:
            if isinstance(max_workers, bool) or not isinstance(max_workers, int) or max_workers < 1:
                raise ValueError(f"max_workers must be a positive integer, got {max_workers!r}")
            workers = max_workers
        elif config is not None:
            workers = config.get_max_workers()
        else:
            workers = ConfigManager().get_max_workers()

        self._max_workers = workers
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="kosmorph")
        self._history: deque[JobHandle] = deque(maxlen=100)
        self._lock = threading.RLock()
        self._counter = 0
        self._shutdown = False

    @property
    def max_workers(self) -> int:
        return self._max_workers

    def history(self) -> list[JobHandle]:
        with self._lock:
            return list(self._history)

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()

    def submit(
        self,
        action_id: str,
        *,
        on_progress: Callable[[int, int, str], None] | None = None,
        on_complete: Callable[[TaskResult], None] | None = None,
        conflict_policy: ConflictPolicy = ConflictPolicy.RENAME,
        dry_run: bool = False,
        undo_journal: UndoJournal | None = None,
        **kwargs: Any,
    ) -> JobHandle:
        cancel_event = threading.Event()

        with self._lock:
            # Validate lifecycle state before touching the registry so that a
            # submit-after-shutdown always raises the same, actionable error.
            if self._shutdown:
                raise RuntimeError("TaskRunner has been shut down.")
            spec = registry.get(action_id)
            self._counter += 1
            job = JobHandle(
                job_id=f"job-{self._counter}",
                action_id=action_id,
                kwargs=kwargs,
                cancel_event=cancel_event,
            )

            ctx = TaskContext(
                on_progress=on_progress,
                is_cancelled=cancel_event.is_set,
                conflict_policy=conflict_policy,
                dry_run=dry_run,
                undo_journal=undo_journal,
            )

            def _worker() -> TaskResult:
                try:
                    result = spec.handler(ctx=ctx, **kwargs)
                except Exception as exc:  # noqa: BLE001 - worker boundary: surface any action failure as a TaskResult
                    logger.exception("Action '%s' (%s) failed", action_id, job.job_id)
                    result = TaskResult(success=False, message=str(exc), errors=[str(exc)])
                if on_complete:
                    try:
                        on_complete(result)
                    except Exception:  # noqa: BLE001 - log callback errors so they are not swallowed inside Future
                        logger.exception("on_complete callback failed for '%s' (%s)", action_id, job.job_id)
                return result

            job.future = self._executor.submit(_worker)
            self._history.append(job)
            return job

    def run_sync(
        self,
        action_id: str,
        *,
        conflict_policy: ConflictPolicy = ConflictPolicy.RENAME,
        dry_run: bool = False,
        on_progress: Callable[[int, int, str], None] | None = None,
        undo_journal: UndoJournal | None = None,
        **kwargs: Any,
    ) -> TaskResult:
        with self._lock:
            if self._shutdown:
                raise RuntimeError("TaskRunner has been shut down.")
            spec = registry.get(action_id)
        ctx = TaskContext(
            on_progress=on_progress,
            conflict_policy=conflict_policy,
            dry_run=dry_run,
            undo_journal=undo_journal,
        )
        return spec.handler(ctx=ctx, **kwargs)

    def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
        with self._lock:
            if self._shutdown:
                return
            self._shutdown = True
        self._executor.shutdown(wait=wait, cancel_futures=cancel_futures)

    def __enter__(self) -> TaskRunner:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.shutdown(wait=True, cancel_futures=False)
