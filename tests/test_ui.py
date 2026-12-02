import logging
import sys
from pathlib import Path
from types import SimpleNamespace

from kosmorph.ui import app as ui_app
from kosmorph.ui import theme as ui_theme


class _DummyVar:
    def __init__(self, value=None):
        self.value = value
        self._traces = []

    def get(self):
        return self.value

    def set(self, value):
        self.value = value

    def trace_add(self, _mode, cb):
        self._traces.append(cb)


class _DummyStringVar(_DummyVar):
    def __init__(self, value=""):
        super().__init__(value=value)


class _DummyBoolVar(_DummyVar):
    def __init__(self, value=False):
        super().__init__(value=value)


class _DummyWidget:
    def __init__(self, *args, **kwargs):
        self.config = dict(kwargs)
        self.items = []
        self.text_buf = ""
        self._sel = ()
        self._commands = {}

    def grid(self, *args, **kwargs):
        return None

    def grid_forget(self):
        return None

    def grid_propagate(self, _val):
        return None

    def pack(self, *args, **kwargs):
        return None

    def columnconfigure(self, *args, **kwargs):
        return None

    def rowconfigure(self, *args, **kwargs):
        return None

    def configure(self, **kwargs):
        self.config.update(kwargs)

    def bind(self, *args, **kwargs):
        return None

    def delete(self, start, end=None):
        if start == 0 and end == "end":
            self.items.clear()
        else:
            self.text_buf = ""

    def insert(self, _idx, text):
        self.items.append(text)
        self.text_buf += str(text)

    def see(self, _idx):
        return None

    def curselection(self):
        return self._sel

    def __setitem__(self, k, v):
        self.config[k] = v


class _DummyRoot(_DummyWidget):
    def title(self, _t):
        return None

    def geometry(self, _g):
        return None

    def minsize(self, _w, _h):
        return None

    def protocol(self, name, fn):
        self._commands[name] = fn

    def after(self, _ms, fn):
        return "after-1"

    def after_cancel(self, _aid):
        return None

    def destroy(self):
        return None


class _DummyStyle:
    def theme_use(self, _name):
        return None

    def configure(self, *args, **kwargs):
        return None

    def map(self, *args, **kwargs):
        return None


def test_theme_palette_and_detection(monkeypatch):
    assert ui_theme.get_palette(True)["bg"] == "#0f172a"
    assert ui_theme.get_palette(False)["bg"] == "#f1f5f9"

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("GTK_THEME", "Adwaita-dark")
    assert ui_theme.detect_system_dark_mode() is True

    monkeypatch.delenv("GTK_THEME", raising=False)
    monkeypatch.delenv("COLORFGBG", raising=False)
    monkeypatch.setattr(ui_theme.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="'prefer-dark'"))
    assert ui_theme.detect_system_dark_mode() is True

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(ui_theme.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="Dark"))
    assert ui_theme.detect_system_dark_mode() is True

    palette = ui_theme.apply_styles(_DummyRoot(), _DummyStyle(), dark_mode=True)
    assert palette["accent"] == "#3b82f6"


def test_kosmorph_app_headless_lifecycle_and_queue_logs(tmp_path, monkeypatch):
    fake_tk = SimpleNamespace(
        Tk=_DummyRoot,
        Label=_DummyWidget,
        Button=_DummyWidget,
        Text=_DummyWidget,
        Listbox=_DummyWidget,
        StringVar=_DummyStringVar,
        BooleanVar=_DummyBoolVar,
        END="end",
        TclError=RuntimeError,
    )
    fake_ttk = SimpleNamespace(
        Style=_DummyStyle,
        Frame=_DummyWidget,
        Label=_DummyWidget,
        Button=_DummyWidget,
        Entry=_DummyWidget,
        Radiobutton=_DummyWidget,
        Checkbutton=_DummyWidget,
        Combobox=_DummyWidget,
        Progressbar=_DummyWidget,
    )
    prompts = []
    fake_msgbox = SimpleNamespace(
        showerror=lambda *a: prompts.append(("error", a)),
        showinfo=lambda *a: prompts.append(("info", a)),
        askyesno=lambda *a: prompts.append(("yesno", a)) or False,
    )
    fake_dialog = SimpleNamespace(
        askdirectory=lambda **_k: str(tmp_path),
        askopenfilenames=lambda **_k: [str(tmp_path / "a.png")],
    )

    monkeypatch.setattr(ui_app, "tk", fake_tk)
    monkeypatch.setattr(ui_app, "ttk", fake_ttk)
    monkeypatch.setattr(ui_app, "messagebox", fake_msgbox)
    monkeypatch.setattr(ui_app, "filedialog", fake_dialog)
    monkeypatch.setattr(ui_app, "apply_styles", lambda *a, **k: ui_theme.get_palette(False))
    monkeypatch.setattr(ui_app, "detect_system_dark_mode", lambda: False)

    # Immediate inline thread start in _populate_diagnostics avoided via dummy Thread
    monkeypatch.setattr(ui_app.threading, "Thread", lambda target, daemon=True: SimpleNamespace(start=lambda: None))

    root = _DummyRoot()
    app = ui_app.KosmorphApp(root)
    assert app._log_handler in logging.getLogger("kosmorph").handlers
    assert app.runner.max_workers == app.config.get_max_workers()

    # Worker log enters queue and drains on Tk thread
    logging.getLogger("kosmorph.ui_test").warning("worker-warning")
    app._drain_log_queue()
    assert "worker-warning" in app.log_text.text_buf

    app._toggle_theme()
    assert app.config.get("theme") in {"dark", "light"}

    app._select_view("history")
    app.clean_dir_var.set(str(tmp_path))
    app._run_dedup(delete=True)
    assert prompts[-1][0] == "yesno"
    assert "Trash" in prompts[-1][1][1]

    # Exercise workbench action selection + dispatch without executing worker
    submitted = []
    monkeypatch.setattr(app, "_submit_job", lambda aid, **kw: submitted.append((aid, kw)))
    app.selected_files = [Path(tmp_path / "a.png")]
    app._auto_match_actions()
    app.wb_action_list._sel = (0,)
    app._on_action_selected()
    app._execute_workbench_action()
    assert len(submitted) == 1

    app._on_close()
    assert app._log_handler not in logging.getLogger("kosmorph").handlers
