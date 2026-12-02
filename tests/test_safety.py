import logging
import threading
from pathlib import Path

import pytest

from kosmorph.core.contracts import ConflictPolicy, MoveOperation, TaskContext, TaskResult
from kosmorph.core.paths import app_data_dir
from kosmorph.core.registry import registry
from kosmorph.core.runner import TaskRunner
from kosmorph.core.safety import UndoJournal, atomic_output, resolve_destination


def test_resolve_destination_policies(tmp_path):
    existing = tmp_path / "doc.txt"
    existing.write_text("first", encoding="utf-8")

    assert resolve_destination(tmp_path / "fresh.txt", ConflictPolicy.RENAME) == tmp_path / "fresh.txt"
    assert resolve_destination(existing, ConflictPolicy.OVERWRITE) == existing
    assert resolve_destination(existing, ConflictPolicy.SKIP) is None

    renamed_1 = resolve_destination(existing, ConflictPolicy.RENAME)
    assert renamed_1 == tmp_path / "doc (1).txt"
    renamed_1.write_text("second", encoding="utf-8")
    assert resolve_destination(existing, ConflictPolicy.RENAME) == tmp_path / "doc (2).txt"


def test_atomic_output_success_and_cleanup(tmp_path):
    target = tmp_path / "nested" / "out.txt"
    with atomic_output(target) as tmp:
        tmp.write_text("payload", encoding="utf-8")
    assert target.read_text(encoding="utf-8") == "payload"

    empty_target = tmp_path / "empty.txt"
    with pytest.raises(RuntimeError, match="empty output"):
        with atomic_output(empty_target):
            pass
    assert not empty_target.exists()
    assert list(tmp_path.glob(".kosmorph_*")) == []


def test_undo_journal_crud_and_corrupt_recovery(tmp_path, caplog):
    journal = UndoJournal()
    assert journal.journal_path == app_data_dir() / "history.json"
    assert journal.record("noop", []) is None
    assert journal.undo() == (0, 0, ["No operations available to undo."])

    src = tmp_path / "a.txt"
    dst = tmp_path / "Moved" / "a.txt"
    dst.parent.mkdir(parents=True)
    dst.write_text("moved", encoding="utf-8")

    op_id = journal.record(
        "test.move",
        [MoveOperation(source=src, destination=dst, category="Text")],
        base_dir=tmp_path,
        created_directories=[dst.parent],
    )
    assert op_id is not None
    assert len(journal.list_entries()) == 1
    assert journal.undo(operation_id="nonexistent")[0] == 0

    preview_count, _, logs = journal.undo(operation_id=op_id[:4], dry_run=True)
    assert preview_count == 1
    assert "Preview restore" in logs[0]

    # Collision on restore creates _restored(1)
    src.write_text("existing", encoding="utf-8")
    restored, skipped, _ = journal.undo(operation_id=op_id)
    assert restored == 1
    assert skipped == 0
    assert (tmp_path / "a_restored(1).txt").exists()
    assert not dst.parent.exists()

    journal.journal_path.write_text("{corrupt", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="kosmorph"):
        assert journal.list_entries() == []
    assert "Failed to read undo journal" in caplog.text


def test_undo_journal_injection_and_concurrency(tmp_path):
    injected = UndoJournal(journal_path=tmp_path / "custom_journal.json")
    default_journal_path = app_data_dir() / "history.json"

    work_dir = tmp_path / "work"
    work_dir.mkdir()
    (work_dir / "photo.png").write_bytes(b"img")

    with TaskRunner(max_workers=2) as runner:
        res = runner.run_sync("organizer.sort", target_dir=work_dir, undo_journal=injected)
        assert res.success
        assert not default_journal_path.exists()
        assert len(injected.list_entries()) == 1

    # Batch rename also respects injected journal via submit()
    rename_target = tmp_path / "note.txt"
    rename_target.write_text("hi", encoding="utf-8")
    with TaskRunner(max_workers=2) as runner:
        job = runner.submit("files.batch_rename", paths=[rename_target], template="{name}_v2{ext}", undo_journal=injected)
        rename_res = job.future.result(timeout=5)
        assert rename_res.success
        assert len(injected.list_entries()) == 2

    # Concurrent shared-journal writes preserve every record
    shared = UndoJournal(journal_path=tmp_path / "shared.json")
    barrier = threading.Barrier(6)

    def _writer(worker_id: int) -> None:
        barrier.wait()
        for idx in range(5):
            shared.record(
                f"act-{worker_id}-{idx}",
                [MoveOperation(source=Path(f"/s/{worker_id}/{idx}"), destination=Path(f"/d/{worker_id}/{idx}"))],
            )

    threads = [threading.Thread(target=_writer, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(shared.list_entries(limit=50)) == 30


def test_task_context_lazy_journal_and_action_injection(tmp_path):
    ctx = TaskContext()
    j = ctx.get_journal()
    assert j is ctx.get_journal()
    assert j.journal_path == app_data_dir() / "history.json"

    def custom(ctx: TaskContext) -> TaskResult:
        op_id = ctx.get_journal().record("custom", [MoveOperation(source=tmp_path / "a", destination=tmp_path / "b")])
        return TaskResult(success=True, message="ok", metadata={"op_id": op_id})

    registry.register(id="test.safety.custom", name="Custom", category="Test")(custom)
    try:
        inj = UndoJournal(journal_path=tmp_path / "inj.json")
        with TaskRunner(max_workers=1) as runner:
            res = runner.run_sync("test.safety.custom", undo_journal=inj)
        assert res.metadata["op_id"] is not None
        assert len(inj.list_entries()) == 1
    finally:
        registry.unregister("test.safety.custom")
