import importlib
import os
from pathlib import Path

import pytest

import kosmorph.modules  # noqa: F401
from kosmorph.core.contracts import TaskContext
from kosmorph.core.registry import registry
from kosmorph.modules.file_ops import duplicates


def test_duplicates_module_renamed_and_registered():
    assert "files.find_duplicates" in registry.action_ids()
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("kosmorph.modules.file_ops.analyzer")


def test_duplicate_strategies_and_dry_run(tmp_path, monkeypatch):
    old_file = tmp_path / "old.txt"
    new_file = tmp_path / "new.txt"
    sub_dir = tmp_path / "nested"
    sub_dir.mkdir()
    nested_dup = sub_dir / "nested.txt"

    old_file.write_bytes(b"duplicate-bytes")
    new_file.write_bytes(b"duplicate-bytes")
    nested_dup.write_bytes(b"duplicate-bytes")
    os.utime(old_file, (1_000_000, 1_000_000))
    os.utime(new_file, (2_000_000, 2_000_000))
    os.utime(nested_dup, (1_500_000, 1_500_000))

    trashed: list[Path] = []
    monkeypatch.setattr(duplicates, "_move_to_trash", lambda p: trashed.append(p))

    dry_res = duplicates.find_duplicates(
        TaskContext(dry_run=True),
        target_dir=tmp_path,
        strategy="keep-newest",
        delete_duplicates=True,
    )
    assert dry_res.success
    assert len(dry_res.metadata["removable"]) == 2
    assert trashed == []

    # Non-recursive only sees old.txt and new.txt
    non_rec = duplicates.find_duplicates(
        TaskContext(),
        target_dir=tmp_path,
        recursive=False,
        strategy="keep-oldest",
        delete_duplicates=False,
    )
    assert non_rec.metadata["removable"] == [str(new_file)]

    # Successful deletion moves to Trash and leaves newest intact
    del_res = duplicates.find_duplicates(
        TaskContext(),
        target_dir=tmp_path,
        strategy="keep-newest",
        delete_duplicates=True,
    )
    assert del_res.success
    assert del_res.metadata["deleted_count"] == 2
    assert set(trashed) == {old_file, nested_dup}


def test_duplicate_trash_failure_never_unlinks(tmp_path, monkeypatch):
    a = tmp_path / "a.bin"
    b = tmp_path / "b.bin"
    a.write_bytes(b"same")
    b.write_bytes(b"same")

    unlink_called = False

    def _forbidden_unlink(self, missing_ok: bool = False) -> None:
        nonlocal unlink_called
        unlink_called = True
        raise AssertionError("Permanent unlink must never be used")

    def _broken_trash(path: Path) -> None:
        raise OSError("Trash unavailable")

    monkeypatch.setattr(Path, "unlink", _forbidden_unlink)
    monkeypatch.setattr(duplicates, "_move_to_trash", _broken_trash)

    res = duplicates.find_duplicates(TaskContext(), target_dir=tmp_path, delete_duplicates=True)
    assert not res.success
    assert res.metadata["deleted_count"] == 0
    assert len(res.errors) == 1
    assert "Trash unavailable" in res.errors[0]
    assert unlink_called is False
    assert a.exists() and b.exists()
