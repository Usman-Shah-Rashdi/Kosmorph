"""Structured logging setup and thread-safe GUI forwarding for Kosmorph."""

from __future__ import annotations

import logging
import queue
import sys
from pathlib import Path

from .paths import app_data_dir, ensure_dir

DEFAULT_LOG_FORMAT = "%(asctime)s [%(levelname)-7s] %(name)s: %(message)s"
_MANAGED_ATTR = "_kosmorph_managed"


def default_log_file() -> Path:
    """Return the default application log file path inside app data."""
    return app_data_dir() / "logs" / "kosmorph.log"


def _parse_level(level: str | int) -> int:
    if isinstance(level, int) and not isinstance(level, bool):
        return level
    if isinstance(level, str):
        resolved = logging.getLevelName(level.strip().upper())
        if isinstance(resolved, int):
            return resolved
    raise ValueError(f"Invalid log level: {level!r}")


def setup_logging(
    level: str | int = "WARNING",
    log_file: str | Path | bool | None = None,
) -> logging.Logger:
    """Configure the ``kosmorph`` package logger idempotently.

    - Logs go to ``stderr`` so ``stdout`` remains clean for CLI output.
    - Repeating ``setup_logging()`` updates the level and replaces only
      Kosmorph-managed handlers without duplicating records.
    - Propagation stays enabled so test harnesses such as ``pytest`` ``caplog``
      continue to receive log records.
    """
    numeric_level = _parse_level(level)
    pkg_logger = logging.getLogger("kosmorph")
    pkg_logger.setLevel(numeric_level)

    for existing in list(pkg_logger.handlers):
        if getattr(existing, _MANAGED_ATTR, False):
            pkg_logger.removeHandler(existing)
            existing.close()

    formatter = logging.Formatter(DEFAULT_LOG_FORMAT)

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setFormatter(formatter)
    setattr(stream_handler, _MANAGED_ATTR, True)
    pkg_logger.addHandler(stream_handler)

    if log_file:
        target = default_log_file() if log_file is True else Path(log_file)
        ensure_dir(target.parent)
        file_handler = logging.FileHandler(target, encoding="utf-8")
        file_handler.setFormatter(formatter)
        setattr(file_handler, _MANAGED_ATTR, True)
        pkg_logger.addHandler(file_handler)

    return pkg_logger


class TkQueueLogHandler(logging.Handler):
    """Thread-safe logging handler that forwards formatted lines via a queue."""

    def __init__(self, log_queue: queue.SimpleQueue[str] | None = None) -> None:
        super().__init__()
        self.queue: queue.SimpleQueue[str] = log_queue if log_queue is not None else queue.SimpleQueue()
        self.setFormatter(logging.Formatter("[%(levelname)s] %(name)s: %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.queue.put_nowait(self.format(record))
        except Exception:  # noqa: BLE001 - logging handler boundary must never crash worker threads
            self.handleError(record)
