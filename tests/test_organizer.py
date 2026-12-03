import os
import subprocess

import pytest

from kosmorph.core.contracts import TaskContext
from kosmorph.modules.organizer import config_loader, engine, watcher
from kosmorph.modules.organizer.ignore import IgnoreRules


def test_organizer_strategies_and_smart_mime(tmp_path):
    date_dir = tmp_path / "by_date"
    date_dir.mkdir()
    doc = date_dir / "file.txt"
    doc.write_text("hello", encoding="utf-8")

    date_res = engine.organize_folder(TaskContext(), target_dir=date_dir, strategy="date")
    assert date_res.success
    assert len(date_res.outputs) == 1

    size_dir = tmp_path / "by_size"
    size_dir.mkdir()
    (size_dir / "tiny.txt").write_bytes(b"x")
    (size_dir / "mid.bin").write_bytes(b"x" * (120 * 1024))
    size_res = engine.organize_folder(TaskContext(), target_dir=size_dir, strategy="size")
    assert size_res.success
    assert (size_dir / "Small (under 100KB)" / "tiny.txt").exists()
    assert (size_dir / "Medium (100KB-10MB)" / "mid.bin").exists()

    # Smart MIME detects PNG magic bytes even with .bin extension
    mime_dir = tmp_path / "mime"
    mime_dir.mkdir()
    (mime_dir / "disguised.bin").write_bytes(b"\x89PNG\r\n\x1a\nrest")
    mime_res = engine.organize_folder(TaskContext(), target_dir=mime_dir, smart_mime=True)
    assert mime_res.success
    assert (mime_dir / "Images" / "disguised.bin").exists()


def test_organizer_recursion_ignore_and_errors(tmp_path):
    with pytest.raises(NotADirectoryError):
        engine.plan_organization(tmp_path / "missing")

    sub = tmp_path / "sub" / "deep"
    sub.mkdir(parents=True)
    (sub / "a.py").write_text("print(1)", encoding="utf-8")
    (tmp_path / "sub" / "b.py").write_text("print(2)", encoding="utf-8")
    skip_dir = tmp_path / "build"
    skip_dir.mkdir()
    (skip_dir / "out.o").write_bytes(b"obj")
    (tmp_path / ".kosmorphignore").write_text("build/\n", encoding="utf-8")

    plan, _ = engine.plan_organization(tmp_path, recursive=True, max_depth=1, extra_ignore=["*.tmp"])
    assert len(plan) == 1
    assert plan[0].source.name == "b.py"

    rules = IgnoreRules(tmp_path, extra_patterns=["*.tmp"])
    assert rules.matches_dir(skip_dir)
    assert rules.matches_file(tmp_path / "a.tmp")
    no_rules = IgnoreRules(tmp_path, disabled=True)
    assert not no_rules.matches_file(tmp_path / "a.tmp")


def test_config_loader_merge_replace_and_invalid(tmp_path):
    created = config_loader.ensure_categories_toml()
    assert created.exists()

    replace_toml = tmp_path / "replace.toml"
    replace_toml.write_text(
        '[kosmorph]\nmerge = false\n\n[Custom]\nfolder = "CustomOut"\nextensions = [".xyz"]\n',
        encoding="utf-8",
    )
    tpl, path_str = config_loader.load_category_template(replace_toml)
    assert path_str == str(replace_toml)
    assert list(tpl.keys()) == ["Custom"]

    bad_toml = tmp_path / "broken.toml"
    bad_toml.write_text("[kosmorph\n", encoding="utf-8")
    fallback, loaded_from = config_loader.load_category_template(bad_toml)
    assert loaded_from is None
    assert "Documents" in fallback

    with pytest.raises(FileNotFoundError):
        config_loader.load_category_template(tmp_path / "absent.toml")


def test_watcher_registry_and_daemon_helpers(tmp_path, monkeypatch):
    target = tmp_path / "watched"
    target.mkdir()

    watcher.add_watch(target, pid=os.getpid(), dry_run=True, recursive=False)
    watches = watcher.get_watches()
    assert str(target.resolve()) in watches

    watcher._increment_count(target, 3)
    assert watcher.get_watches()[str(target.resolve())]["total"] == 3

    # Dead PID gets cleaned automatically
    watcher.add_watch(target, pid=999_999_999)
    monkeypatch.setattr(watcher, "_is_alive", lambda pid: pid == os.getpid())
    assert watcher.get_watches() == {}

    class _DummyProc:
        pid = 54321

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _DummyProc())
    pid = watcher.spawn_daemon(target, dry_run=True, recursive=True)
    assert pid == 54321

    monkeypatch.setattr(watcher, "_is_alive", lambda p: True)
    monkeypatch.setattr(os, "kill", lambda p, sig: None)
    ok, msg = watcher.kill_watch(target)
    assert ok
    assert "54321" in msg
    assert watcher.remove_watch(target) is False

    stable = target / "stable.txt"
    stable.write_text("ok", encoding="utf-8")
    monkeypatch.setattr(watcher.time, "sleep", lambda _s: None)
    assert watcher._file_stable(stable) is True
    assert watcher._file_stable(target / "missing.txt") is False
