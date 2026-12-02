import logging
import subprocess
from types import SimpleNamespace

from kosmorph.core import backends
from kosmorph.core.config import ConfigManager, default_max_workers
from kosmorph.core.contracts import TaskContext
from kosmorph.core.paths import app_config_dir
from kosmorph.modules.file_ops import archives, security


def test_config_manager_roundtrip_and_invalid_handling(caplog):
    cfg = ConfigManager()
    assert cfg.config_path == app_config_dir() / "config.json"
    assert cfg.get("theme") == "system"
    assert cfg.get_max_workers() == default_max_workers()

    cfg.set("max_workers", 6)
    assert ConfigManager().get_max_workers() == 6

    for bad in (0, -3, True, "fast"):
        cfg.set("max_workers", bad)
        with caplog.at_level(logging.WARNING, logger="kosmorph"):
            assert cfg.get_max_workers() == default_max_workers()

    cfg.config_path.write_text("{invalid json", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="kosmorph"):
        reloaded = ConfigManager()
    assert reloaded.get("theme") == "system"
    assert "Failed to load config" in caplog.text

    cfg.config_path.write_text("[]", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="kosmorph"):
        ConfigManager()
    assert "Ignoring non-object config" in caplog.text


def test_backends_probe_cli_and_errors(monkeypatch):
    backends.detect_backends.cache_clear()
    monkeypatch.setattr(backends.shutil, "which", lambda b: "/usr/bin/soffice" if b == "soffice" else None)
    monkeypatch.setattr(
        backends.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(stdout="LibreOffice 24.8\n", stderr=""),
    )
    statuses = backends.detect_backends()
    assert statuses["libreoffice"].available is True
    assert statuses["libreoffice"].version == "LibreOffice 24.8"
    assert statuses["tesseract"].available is False

    def _boom(*_a, **_k):
        raise subprocess.SubprocessError("timeout")

    monkeypatch.setattr(backends.subprocess, "run", _boom)
    assert backends._probe_version("/usr/bin/soffice", ["--version"]) is None
    backends.detect_backends.cache_clear()


def test_archives_and_checksums(tmp_path):
    folder = tmp_path / "bundle"
    folder.mkdir()
    f1 = folder / "a.txt"
    f1.write_text("hello", encoding="utf-8")
    f2 = tmp_path / "b.txt"
    f2.write_text("world", encoding="utf-8")

    out_zip = tmp_path / "pack.zip"
    zip_res = archives.create_zip(TaskContext(), paths=[f2, folder], output_path=out_zip)
    assert zip_res.success
    assert out_zip.exists()

    hash_res = security.compute_checksums(TaskContext(), paths=[f1, f2, tmp_path / "missing"], algorithm="sha256")
    assert hash_res.success
    assert len(hash_res.metadata["checksums"]) == 2
