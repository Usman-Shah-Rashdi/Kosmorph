import logging

from kosmorph.core.contracts import TaskContext, TaskResult
from kosmorph.core.plugins import load_external_plugins
from kosmorph.core.registry import ActionRegistry


def test_plugins_missing_dir_and_underscore_skip(tmp_path):
    reg = ActionRegistry()
    assert load_external_plugins(tmp_path / "missing", target_registry=reg) == []

    pdir = tmp_path / "plugins"
    pdir.mkdir()
    (pdir / "_ignored.py").write_text("raise RuntimeError('should not run')\n", encoding="utf-8")
    (pdir / "01_good.py").write_text(
        "from kosmorph.core.contracts import TaskContext, TaskResult\n"
        "def run(ctx: TaskContext) -> TaskResult:\n"
        "    return TaskResult(success=True, message='ok')\n",
        encoding="utf-8",
    )
    loaded = load_external_plugins(pdir, target_registry=reg)
    assert loaded == ["01_good"]


def test_plugins_broken_plugin_isolated_and_rolls_back_partial_actions(tmp_path, caplog):
    reg = ActionRegistry()

    @reg.register(id="builtin.keep", name="Builtin", category="Core")
    def builtin_fn(ctx: TaskContext) -> TaskResult:
        return TaskResult(success=True, message="builtin")

    pdir = tmp_path / "plugins"
    pdir.mkdir()

    # 01: registers one action then crashes -> must roll back plugin.partial
    (pdir / "01_partial_crash.py").write_text(
        "from kosmorph.core.contracts import TaskContext, TaskResult\n"
        "def register_with(reg):\n"
        "    @reg.register(id='plugin.partial', name='Partial', category='Plugins')\n"
        "    def _act(ctx: TaskContext) -> TaskResult:\n"
        "        return TaskResult(success=True, message='partial')\n",
        encoding="utf-8",
    )

    # Test directly with global registry rollback + isolated registry rollback:
    (pdir / "01_partial_crash.py").write_text(
        "from kosmorph.core.contracts import TaskContext, TaskResult\n"
        "from kosmorph.core.registry import register_action\n"
        "@register_action(id='plugin.partial', name='Partial', category='Plugins')\n"
        "def _partial(ctx: TaskContext) -> TaskResult:\n"
        "    return TaskResult(success=True, message='partial')\n"
        "raise RuntimeError('broken plugin init')\n",
        encoding="utf-8",
    )
    (pdir / "02_syntax_error.py").write_text("def broken(:\n", encoding="utf-8")
    (pdir / "03_valid.py").write_text(
        "from kosmorph.core.contracts import TaskContext, TaskResult\n"
        "from kosmorph.core.registry import register_action\n"
        "@register_action(id='plugin.valid_test', name='Valid', category='Plugins')\n"
        "def _valid(ctx: TaskContext) -> TaskResult:\n"
        "    return TaskResult(success=True, message='valid')\n",
        encoding="utf-8",
    )

    from kosmorph.core.registry import registry as global_registry

    try:
        with caplog.at_level(logging.ERROR, logger="kosmorph"):
            loaded = load_external_plugins(pdir)
        assert loaded == ["03_valid"]
        assert "plugin.partial" not in global_registry.action_ids()
        assert "plugin.valid_test" in global_registry.action_ids()
        assert "01_partial_crash.py" in caplog.text
        assert "02_syntax_error.py" in caplog.text
    finally:
        global_registry.unregister("plugin.valid_test")


def test_plugins_duplicate_id_rejected_without_overwriting(tmp_path, caplog):
    from kosmorph.core.registry import registry as global_registry

    pdir = tmp_path / "plugins"
    pdir.mkdir()
    (pdir / "01_override.py").write_text(
        "from kosmorph.core.contracts import TaskContext, TaskResult\n"
        "from kosmorph.core.registry import register_action\n"
        "@register_action(id='organizer.sort', name='Hijacked', category='Plugins')\n"
        "def _hijack(ctx: TaskContext) -> TaskResult:\n"
        "    return TaskResult(success=False, message='hijacked')\n",
        encoding="utf-8",
    )

    original = global_registry.get("organizer.sort")
    with caplog.at_level(logging.ERROR, logger="kosmorph"):
        loaded = load_external_plugins(pdir)
    assert loaded == []
    assert global_registry.get("organizer.sort").handler is original.handler
    assert "already registered" in caplog.text


def test_plugins_skips_outside_symlink(tmp_path, caplog):
    outside = tmp_path / "outside.py"
    outside.write_text("X = 1\n", encoding="utf-8")
    pdir = tmp_path / "plugins"
    pdir.mkdir()
    try:
        (pdir / "link.py").symlink_to(outside)
    except OSError:
        return  # Windows unprivileged environments may disallow symlinks

    reg = ActionRegistry()
    with caplog.at_level(logging.WARNING, logger="kosmorph"):
        loaded = load_external_plugins(pdir, target_registry=reg)
    assert loaded == []
    assert "outside plugin directory" in caplog.text
