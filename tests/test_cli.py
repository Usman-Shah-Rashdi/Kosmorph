import json
import logging
import sys
from types import SimpleNamespace

import pytest

import kosmorph.__main__ as entrypoint
import kosmorph.modules  # noqa: F401
from kosmorph.cli.commands import build_parser, run_cli
from kosmorph.core.contracts import MoveOperation, TaskResult
from kosmorph.core.logging import TkQueueLogHandler, default_log_file, setup_logging
from kosmorph.core.registry import registry


def test_setup_logging_idempotent_and_queue_handler(tmp_path, capsys):
    log_path = tmp_path / "logs" / "app.log"
    pkg_logger = setup_logging(level="DEBUG", log_file=log_path)
    first_count = len([h for h in pkg_logger.handlers if getattr(h, "_kosmorph_managed", False)])
    assert first_count == 2

    # Repeated calls replace managed handlers without duplicating them
    pkg_logger = setup_logging(level="INFO", log_file=True)
    second_count = len([h for h in pkg_logger.handlers if getattr(h, "_kosmorph_managed", False)])
    assert second_count == 2
    assert default_log_file().parent.exists()

    q_handler = TkQueueLogHandler()
    pkg_logger.addHandler(q_handler)
    try:
        test_logger = logging.getLogger("kosmorph.test_cli")
        test_logger.info("hello-from-worker")
        assert "hello-from-worker" in q_handler.queue.get_nowait()
    finally:
        pkg_logger.removeHandler(q_handler)
        q_handler.close()

    setup_logging(level="WARNING")
    with pytest.raises(ValueError, match="Invalid log level"):
        setup_logging(level="NOT_A_LEVEL")


def test_cli_verbose_flag_both_positions():
    parser = build_parser()
    args_before = parser.parse_args(["-v", "list"])
    args_after = parser.parse_args(["list", "--verbose"])
    args_default = parser.parse_args(["list"])

    assert args_before.verbose is True
    assert args_after.verbose is True
    assert args_default.verbose is False


def test_cli_runs_registered_action_with_json_parameters(capsys):
    action_id = "test.cli.generic_action"

    def handler(ctx, paths, label):
        return TaskResult(
            success=True,
            message="Action completed",
            outputs=[paths[0]],
            operations=[MoveOperation(paths[0], paths[1], reason=label)],
            metadata={"dry_run": ctx.dry_run, "conflict_policy": ctx.conflict_policy.value},
        )

    registry.register(
        id=action_id,
        name="Generic CLI test",
        category="test",
        supports_dry_run=True,
    )(handler)
    try:
        assert run_cli(
            [
                "action",
                action_id,
                "--params",
                '{"paths":["input.txt","output.txt"],"label":"test"}',
                "--dry-run",
                "--conflict",
                "skip",
            ]
        ) == 0

        result = json.loads(capsys.readouterr().out)
        assert result["success"] is True
        assert result["outputs"] == ["input.txt"]
        assert result["operations"][0] == {
            "source": "input.txt",
            "destination": "output.txt",
            "reason": "test",
            "category": "",
        }
        assert result["metadata"] == {"dry_run": True, "conflict_policy": "skip"}
    finally:
        registry.unregister(action_id)


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ("not-json", "--params is not valid JSON"),
        ("[]", "--params must be a JSON object"),
        ('{"dry_run":true}', "Runner-managed arguments cannot be set in --params"),
    ],
)
def test_cli_rejects_invalid_action_parameters(params, message, capsys):
    with pytest.raises(SystemExit) as exc_info:
        run_cli(["action", "organizer.sort", "--params", params])

    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err


def test_cli_rejects_unknown_action(capsys):
    with pytest.raises(SystemExit) as exc_info:
        run_cli(["action", "missing.action"])

    assert exc_info.value.code == 2
    assert "Unknown action ID: missing.action" in capsys.readouterr().err


def test_cli_rejects_dry_run_for_unsupported_action(capsys):
    action_id = "test.cli.no_dry_run"

    def handler(ctx):
        return TaskResult(success=True, message=f"Action completed (dry-run: {ctx.dry_run})")

    registry.register(id=action_id, name="No dry run", category="test")(handler)
    try:
        with pytest.raises(SystemExit) as exc_info:
            run_cli(["action", action_id, "--dry-run"])

        assert exc_info.value.code == 2
        assert "does not support --dry-run" in capsys.readouterr().err
    finally:
        registry.unregister(action_id)


def test_cli_commands_and_stdout_stderr_separation(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")

    with pytest.raises(SystemExit) as exc_info:
        run_cli(["--version"])
    assert exc_info.value.code == 0
    assert "kosmorph" in capsys.readouterr().out

    assert run_cli(["list"]) == 0
    assert "organizer.sort" in capsys.readouterr().out

    assert run_cli(["search", "pdf"]) == 0
    assert "pdf.merge" in capsys.readouterr().out

    # Diagnostics prints valid JSON on stdout even when --verbose logs to stderr
    assert run_cli(["-v", "diagnostics"]) == 0
    captured = capsys.readouterr()
    json_start = captured.out.index("{")
    parsed = json.loads(captured.out[json_start:])
    assert "libreoffice" in parsed
    assert "Parsed CLI command: diagnostics" in captured.err

    # Organize -> history -> undo workflow
    work = tmp_path / "inbox"
    work.mkdir()
    (work / "notes.md").write_text("# test", encoding="utf-8")

    assert run_cli(["organize", str(work), "--dry-run"]) == 0
    assert "Preview:" in capsys.readouterr().out
    assert run_cli(["organize", str(work)]) == 0
    assert "Organized 1" in capsys.readouterr().out

    assert run_cli(["history"]) == 0
    assert "organizer.sort" in capsys.readouterr().out

    assert run_cli(["undo"]) == 0
    assert "Restored 1 file(s)" in capsys.readouterr().out
    assert (work / "notes.md").exists()

    # Watches & convert subcommands
    assert run_cli(["watches"]) == 0
    assert "No active watchers" in capsys.readouterr().out
    assert run_cli(["unwatch", str(work)]) == 1
    capsys.readouterr()

    md_file = tmp_path / "doc.md"
    md_file.write_text("# Title", encoding="utf-8")
    assert run_cli(["convert", str(md_file), "--to", "html"]) == 0
    assert (tmp_path / "doc.html").exists()

    data_file = tmp_path / "items.json"
    data_file.write_text('[{"a": 1}]', encoding="utf-8")
    assert run_cli(["convert", str(data_file), "--to", "csv"]) == 0
    assert (tmp_path / "items.csv").exists()


def test_entrypoint_main(monkeypatch):
    monkeypatch.setattr(entrypoint, "load_external_plugins", lambda: [])
    monkeypatch.setattr(entrypoint, "run_cli", lambda: 0)
    monkeypatch.setattr(sys, "argv", ["kosmorph", "list"])
    with pytest.raises(SystemExit) as exc:
        entrypoint.main()
    assert exc.value.code == 0


def test_cli_gui_and_watch_dispatch(tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr("kosmorph.ui.app.launch_gui", lambda: launched.append(True))
    assert run_cli(["gui"]) == 0
    assert launched == [True]

    monkeypatch.setattr("kosmorph.modules.organizer.watcher.spawn_daemon", lambda *a, **k: 4321)
    assert run_cli(["watch", str(tmp_path)]) == 0

    monkeypatch.setattr(
        "kosmorph.modules.organizer.watcher.run_watch",
        lambda *a, **k: (False, "watchdog missing"),
    )
    assert run_cli(["_watch-daemon", str(tmp_path)]) == 1

    # Missing input file on convert produces non-zero exit status
    assert run_cli(["convert", str(tmp_path / "missing.png"), "--to", "webp"]) == 1
    assert isinstance(SimpleNamespace(), SimpleNamespace)
