# Changelog

All notable changes to **Kosmorph** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.4.0] - 2026-12-02

### Added
- Structured logging module (`kosmorph/core/logging.py`) with idempotent `setup_logging()`, `default_log_file()`, and thread-safe `TkQueueLogHandler` for GUI log forwarding.
- CLI `-v` / `--verbose` flag (before or after subcommands) keeping intentional CLI output on `stdout` and diagnostics on `stderr`.
- Configurable, validated `max_workers` setting in `ConfigManager` (`get_max_workers()`) and atomic config saves.
- Injectable, thread-safe `UndoJournal` via `TaskContext.get_journal()` and `TaskRunner.submit(..., undo_journal=...)` / `run_sync(..., undo_journal=...)`.
- 11 focused regression test modules (`test_runner`, `test_registry`, `test_safety`, `test_plugins`, `test_duplicates`, `test_image_tools`, `test_cli`, `test_converters`, `test_pdf_tools`, `test_organizer`, `test_config`, `test_ui`) with CI package coverage gate (`>= 70%`).

### Changed
- Hardened `TaskRunner` with lock-protected job IDs, bounded job history (`deque(maxlen=100)`), `clear_history()`, callback error logging, context-manager support, and shutdown lifecycle guards.
- Hardened `load_external_plugins()` and `ActionRegistry` to isolate failing plugins, reject duplicate action IDs, and roll back partial registrations on import failure.
- Renamed `kosmorph/modules/file_ops/analyzer.py` to `kosmorph/modules/file_ops/duplicates.py` and switched confirmed duplicate deletion exclusively to OS Trash via required runtime dependency `send2trash` (never permanently unlinking on Trash failure).
- Fixed image EXIF/metadata stripping in `kosmorph/modules/image_tools/editor.py` to strip metadata during serialization without per-pixel Python lists or duplicate full-size image buffers while preserving ICC profiles and image format.

## [0.3.0] - 2026-11-29

### Added
- Centralized XDG/Windows platform path resolution in `kosmorph/core/paths.py` (`app_data_dir`, `app_config_dir`, `plugins_dir`, `ensure_dir`) with `$KOSMORPH_HOME` override.
- `tests/conftest.py` with automatic `$KOSMORPH_HOME` test isolation and expanded core tests in `tests/test_core.py`.
- GitHub Actions CI pipeline (`.github/workflows/ci.yml`) running `pytest`, `ruff`, and `mypy` across Linux, Windows, and macOS (Python 3.10–3.13).
- Pre-commit configuration (`.pre-commit-config.yaml`) and `[tool.ruff]`, `[tool.mypy]`, and `[tool.pytest.ini_options]` settings in `pyproject.toml`.

### Changed
- Completed full rebrand to **Kosmorph** across `pyproject.toml`, `kosmorph/`, CLI, Tkinter GUI (`KosmorphApp`), Linux `.desktop` entry (`packaging/linux/kosmorph.desktop`), Arch `PKGBUILD`, and `README.md`.
- Fully integrated the adapted organizer, ignore, TOML config, watcher, duplicate detection, and empty-directory modules as native Kosmorph components (`.kosmorphignore`, `[kosmorph]` TOML config, `.kosmorph_` atomic temp files), while retaining MIT third-party attribution.
- Simplified `.github/workflows/release.yml` to build standard Python sdist and wheel packages until Phase 4 native packaging is added.

### Removed
- Legacy `kosmos` script alias, hardcoded `~/.kosmos` directory references, `.kosmosignore` / `.foldrignore` legacy fallbacks, and redundant `requirements.txt`.

## [0.2.0] - 2026-11-23

### Added
- Initial Kosmorph beta with 20 registered actions, Tkinter desktop GUI, CLI subcommands, and modular backend architecture.
