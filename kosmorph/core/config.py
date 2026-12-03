import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, ClassVar

from .paths import app_config_dir

logger = logging.getLogger(__name__)


def default_max_workers() -> int:
    """Return the default thread-pool worker count for background tasks."""
    return min(4, os.cpu_count() or 2)


class ConfigManager:
    """Manages persistent user settings and presets in ``app_config_dir()/config.json``."""

    DEFAULTS: ClassVar[dict[str, Any]] = {
        "theme": "system",
        "conflict_policy": "rename",
        "preferred_office_backend": "auto",
        "recent_directories": [],
        "max_workers": None,
    }

    def __init__(self, config_path: Path | None = None):
        if config_path is None:
            config_path = app_config_dir() / "config.json"
        self.config_path = config_path
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self._data = dict(self.DEFAULTS)
        self.load()

    def load(self) -> dict[str, Any]:
        if self.config_path.exists():
            try:
                loaded = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._data.update(loaded)
                else:
                    logger.warning("Ignoring non-object config in %s", self.config_path)
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("Failed to load config from %s: %s", self.config_path, exc)
        return self._data

    def save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=self.config_path.parent, prefix=".config_")
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            tmp_path.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            os.replace(tmp_path, self.config_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self.save()

    def get_max_workers(self) -> int:
        """Return a validated positive worker count, falling back to default if invalid."""
        fallback = default_max_workers()
        raw = self.get("max_workers")
        if raw is None:
            return fallback
        if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 1:
            return raw
        logger.warning("Invalid configured max_workers=%r; using default %d", raw, fallback)
        return fallback
