import logging
import os
import threading
import time

import pytest

from kosmorph.core.config import ConfigManager
from kosmorph.core.contracts import TaskContext, TaskResult
from kosmorph.core.registry import registry
from kosmorph.core.runner import TaskRunner


@pytest.fixture
def temp_action():
    created_ids: list[str] = []

    def _register(action_id: str, fn):
        registry.register(id=action_id, name=action_id, category="Test")(fn)
        created_ids.append(action_id)
        return action_id

    yield _register

    for action_id in created_ids:
        registry.unregister(action_id)


def test_runner_concurrent_submissions_have_unique_ids(temp_action):
    def echo(ctx: TaskContext, value: int) -> TaskResult:
        return TaskResult(success=True, message=f"ok-{value}", metadata={"value": value})

    action_id = temp_action("test.runner.echo", echo)
    handles = []
    lock = threading.Lock()
    barrier = threading.Barrier(6)

    with TaskRunner(max_workers=4) as runner:
        def _submit_batch(start: int) -> None:
            barrier.wait()
            for idx in range(10):
                job = runner.submit(action_id, value=start + idx)
                with lock:
                    handles.append(job)

        threads = [threading.Thread(target=_submit_batch, args=(i * 10,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        results = [job.future.result(timeout=5) for job in handles]
        job_ids = [job.job_id for job in handles]

    assert len(handles) == 60
    assert len(set(job_ids)) == 60
    assert sorted(r.metadata["value"] for r in results) == list(range(60))


def test_runner_bounded_and_clearable_history(temp_action):
    def noop(ctx: TaskContext, n: int) -> TaskResult:
        return TaskResult(success=True, message=str(n))

    action_id = temp_action("test.runner.noop", noop)
    with TaskRunner(max_workers=2) as runner:
        jobs = [runner.submit(action_id, n=i) for i in range(120)]
        for j in jobs:
            j.future.result(timeout=5)

        hist = runner.history()
        assert len(hist) == 100
        assert hist[0].job_id == "job-21"
        assert hist[-1].job_id == "job-120"

        runner.clear_history()
        assert runner.history() == []


def test_runner_worker_count_validation_and_config(caplog):
    default_expected = min(4, os.cpu_count() or 2)
    with TaskRunner() as default_runner:
        assert default_runner.max_workers == default_expected

    with TaskRunner(max_workers=3) as explicit_runner:
        assert explicit_runner.max_workers == 3

    cfg = ConfigManager()
    cfg.set("max_workers", 5)
    with TaskRunner(config=cfg) as configured_runner:
        assert configured_runner.max_workers == 5

    cfg.set("max_workers", -2)
    with caplog.at_level(logging.WARNING, logger="kosmorph"):
        with TaskRunner(config=cfg) as fallback_runner:
            assert fallback_runner.max_workers == default_expected
    assert "Invalid configured max_workers" in caplog.text

    for invalid in (0, -1, True, "2"):
        with pytest.raises(ValueError, match="positive integer"):
            TaskRunner(max_workers=invalid)  # type: ignore[arg-type]


def test_runner_logs_action_and_callback_failures(temp_action, caplog):
    def failing(ctx: TaskContext) -> TaskResult:
        raise RuntimeError("boom-action")

    def ok(ctx: TaskContext) -> TaskResult:
        return TaskResult(success=True, message="done")

    fail_id = temp_action("test.runner.fail", failing)
    ok_id = temp_action("test.runner.ok", ok)

    def bad_callback(_res: TaskResult) -> None:
        raise ValueError("boom-callback")

    with caplog.at_level(logging.ERROR, logger="kosmorph"):
        with TaskRunner(max_workers=1) as runner:
            j1 = runner.submit(fail_id)
            r1 = j1.future.result(timeout=5)
            assert not r1.success
            assert "boom-action" in r1.message

            j2 = runner.submit(ok_id, on_complete=bad_callback)
            r2 = j2.future.result(timeout=5)
            assert r2.success

    assert "boom-action" in caplog.text
    assert "boom-callback" in caplog.text


def test_runner_lifecycle_and_cancellation(temp_action):
    started = threading.Event()
    finished = threading.Event()

    def slow_cancellable(ctx: TaskContext) -> TaskResult:
        started.set()
        for _ in range(50):
            if ctx.is_cancelled():
                finished.set()
                return TaskResult(success=False, message="cancelled")
            time.sleep(0.01)
        finished.set()
        return TaskResult(success=True, message="completed")

    action_id = temp_action("test.runner.cancel", slow_cancellable)
    runner = TaskRunner(max_workers=1)
    with runner as entered:
        assert entered is runner
        job = runner.submit(action_id)
        assert started.wait(timeout=2)
        job.cancel()

    assert finished.is_set()
    assert job.future is not None
    assert job.future.result(timeout=2).message == "cancelled"

    # Calling shutdown repeatedly is safe; submitting afterward fails clearly.
    runner.shutdown()
    with pytest.raises(RuntimeError, match="shut down"):
        runner.submit(action_id)
    with pytest.raises(RuntimeError, match="shut down"):
        runner.run_sync(action_id)
