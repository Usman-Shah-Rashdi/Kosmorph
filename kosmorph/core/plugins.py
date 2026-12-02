import importlib.util
import logging
from pathlib import Path

from .paths import plugins_dir
from .registry import ActionRegistry, registry

logger = logging.getLogger(__name__)


def load_external_plugins(
    plugin_dir: Path | None = None,
    *,
    target_registry: ActionRegistry | None = None,
) -> list[str]:
    """Dynamically load external .py plugin files that call @register_action."""
    if plugin_dir is None:
        plugin_dir = plugins_dir()
    if not plugin_dir.is_dir():
        return []

    resolved_dir = plugin_dir.resolve()
    active_registry = target_registry if target_registry is not None else registry
    loaded: list[str] = []

    for file in sorted(plugin_dir.glob("*.py")):
        if file.name.startswith("_"):
            continue
        try:
            resolved_file = file.resolve()
            if not resolved_file.is_file() or resolved_file.parent != resolved_dir:
                logger.warning("Skipping plugin outside plugin directory: %s", file.name)
                continue
        except OSError as exc:
            logger.warning("Could not resolve plugin path '%s' — skipping: %s", file.name, exc)
            continue

        before_ids = active_registry.action_ids()
        try:
            spec = importlib.util.spec_from_file_location(f"kosmorph_plugin_{file.stem}", resolved_file)
            if spec is None or spec.loader is None:
                raise ImportError(f"Could not create module spec for '{file.name}'")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            loaded.append(file.stem)
            logger.info("Loaded plugin: %s", file.stem)
        except Exception:  # noqa: BLE001 - plugin isolation boundary: bad plugins must not crash startup
            for added_id in active_registry.action_ids() - before_ids:
                active_registry.unregister(added_id)
            logger.exception("Failed to load plugin '%s' — skipping", file.name)

    return loaded
