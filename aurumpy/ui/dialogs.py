"""Dialogs: Command Palette, Quick Open, Refactor Preview, Local History, Settings, New Project Wizard, References, Shortcuts."""

from __future__ import annotations

import difflib
import os
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..config import IDEConfig, get_snippet_manager, list_local_history
from ..core.intellisense import SKIP_DIRS, ReferenceHit
from ..core.refactor import FileEditPreview
from ..theme import THEMES, get_fonts


def _modal_header(win: tk.Toplevel, title: str, p: Dict[str, str]) -> None:
    win.configure(bg=p["bg_gold_light"])
    hdr = tk.Frame(win, bg=p["blue_header"], padx=10, pady=8)
    hdr.pack(fill="x")
    tk.Label(hdr, text=title, bg=p["blue_header"], fg=p["fg_black"], font=get_fonts()["ui_title"]).pack(side="left")


class CommandPaletteDialog(tk.Toplevel):
    """Fuzzy-searchable Command Palette (Ctrl+Shift+P) for all IDE features."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], commands: List[Tuple[str, str, Callable[[], None]]]) -> None:
        super().__init__(master)
        self.title("Command Palette")
        self.geometry("620x400")
        self.transient(master)
        self.grab_set()
        self.p = palette
        self.commands = commands
        self.filtered = list(commands)
        self.fonts = get_fonts()

        _modal_header(self, "Command Palette — Type any action or feature", palette)
        self.query_var = tk.StringVar()
        ent = ttk.Entry(self, textvariable=self.query_var)
        ent.pack(fill="x", padx=10, pady=8)
        ent.focus_set()
        ent.bind("<KeyRelease>", lambda _e: self._filter())
        ent.bind("<Return>", lambda _e: self._run_selected())
        ent.bind("<Down>", lambda _e: self._move(1))
        ent.bind("<Up>", lambda _e: self._move(-1))
        ent.bind("<Escape>", lambda _e: self.destroy())

        self.listbox = tk.Listbox(self, bg=palette["bg_white"], fg=palette["fg_black"], font=self.fonts["ui"], selectbackground=palette["blue_tab_active"], selectforeground=palette["fg_black"])
        self.listbox.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.listbox.bind("<Double-Button-1>", lambda _e: self._run_selected())
        self._filter()

    def _filter(self) -> None:
        q = self.query_var.get().lower().strip()
        self.filtered = [c for c in self.commands if q in c[0].lower() or q in c[1].lower()]
        self.listbox.delete(0, "end")
        for label, shortcut, _ in self.filtered:
            sc = f"   [{shortcut}]" if shortcut else ""
            self.listbox.insert("end", f"{label}{sc}")
        if self.filtered:
            self.listbox.selection_set(0)

    def _move(self, delta: int) -> None:
        if not self.filtered:
            return
        sel = self.listbox.curselection()
        idx = sel[0] if sel else 0
        nxt = max(0, min(len(self.filtered) - 1, idx + delta))
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(nxt)
        self.listbox.see(nxt)

    def _run_selected(self) -> None:
        sel = self.listbox.curselection()
        idx = sel[0] if sel else 0
        if 0 <= idx < len(self.filtered):
            cb = self.filtered[idx][2]
            self.destroy()
            cb()


class QuickOpenDialog(tk.Toplevel):
    """Instant Quick Open File picker (Ctrl+P) scanning workspace files."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], workspace: str, on_open: Callable[[str], None]) -> None:
        super().__init__(master)
        self.title("Quick Open File")
        self.geometry("600x400")
        self.transient(master)
        self.grab_set()
        self.on_open = on_open
        self.fonts = get_fonts()

        _modal_header(self, "Quick Open File (Ctrl+P)", palette)
        self.all_files: List[Tuple[str, str]] = []
        if workspace and os.path.isdir(workspace):
            root = Path(workspace).resolve()
            for dp, dns, fns in os.walk(root):
                dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith(".")]
                for fn in fns:
                    fp = Path(dp) / fn
                    self.all_files.append((str(fp.relative_to(root)), str(fp)))
        self.filtered = list(self.all_files)

        self.q_var = tk.StringVar()
        ent = ttk.Entry(self, textvariable=self.q_var)
        ent.pack(fill="x", padx=10, pady=8)
        ent.focus_set()
        ent.bind("<KeyRelease>", lambda _e: self._filter())
        ent.bind("<Return>", lambda _e: self._accept())
        ent.bind("<Escape>", lambda _e: self.destroy())

        self.listbox = tk.Listbox(self, bg=palette["bg_white"], fg=palette["fg_black"], font=self.fonts["ui"], selectbackground=palette["blue_tab_active"], selectforeground=palette["fg_black"])
        self.listbox.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.listbox.bind("<Double-Button-1>", lambda _e: self._accept())
        self._filter()

    def _filter(self) -> None:
        q = self.q_var.get().lower().strip()
        self.filtered = [f for f in self.all_files if q in f[0].lower()]
        self.listbox.delete(0, "end")
        for rel, _ in self.filtered[:200]:
            self.listbox.insert("end", rel)
        if self.filtered:
            self.listbox.selection_set(0)

    def _accept(self) -> None:
        sel = self.listbox.curselection()
        idx = sel[0] if sel else 0
        if 0 <= idx < len(self.filtered):
            fp = self.filtered[idx][1]
            self.destroy()
            self.on_open(fp)


class RefactorPreviewDialog(tk.Toplevel):
    """Unified Diff preview before applying AST-safe Rename Refactoring."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], title: str, previews: List[FileEditPreview], on_apply: Callable[[], None]) -> None:
        super().__init__(master)
        self.title(title)
        self.geometry("820x520")
        self.transient(master)
        self.grab_set()
        _modal_header(self, f"{title} — {sum(p.occurrences for p in previews)} change(s) in {len(previews)} file(s)", palette)

        txt = tk.Text(self, bg=palette["bg_white"], fg=palette["fg_black"], font=get_fonts()["code_small"])
        txt.tag_configure("add", background=palette["diff_add_bg"], foreground="#14532D")
        txt.tag_configure("del", background=palette["diff_del_bg"], foreground="#991B1B")
        txt.tag_configure("hdr", background=palette["bg_gold_medium"], foreground="#1E40AF")

        for pv in previews:
            txt.insert("end", f"=== {pv.file_path} ({pv.occurrences} edits) ===\n", "hdr")
            for ln in pv.diff.splitlines(keepends=True):
                tag = "add" if ln.startswith("+") else ("del" if ln.startswith("-") else "")
                txt.insert("end", ln, tag)
            txt.insert("end", "\n")
        txt.config(state="disabled")
        txt.pack(fill="both", expand=True, padx=10, pady=8)

        btns = tk.Frame(self, bg=palette["bg_gold_light"], padx=10, pady=8)
        btns.pack(fill="x")
        ttk.Button(btns, text="Apply Refactoring", style="Gold.TButton", command=lambda: [on_apply(), self.destroy()]).pack(side="right", padx=4)
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right")


class LocalHistoryDialog(tk.Toplevel):
    """PyCharm-style Local History snapshot browser with diff & restore."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], file_path: str, current_text: str, on_restore: Callable[[str], None]) -> None:
        super().__init__(master)
        self.title(f"Local History — {Path(file_path).name}")
        self.geometry("860x540")
        self.transient(master)
        self.snaps = list_local_history(file_path)
        self.current_text = current_text
        self.on_restore = on_restore
        self.p = palette
        _modal_header(self, f"Local History Snapshots — {Path(file_path).name}", palette)

        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10, pady=8)

        self.listbox = tk.Listbox(paned, bg=palette["bg_white"], fg=palette["fg_black"], font=get_fonts()["ui"], selectbackground=palette["blue_soft"], selectforeground=palette["fg_black"])
        for s in self.snaps:
            self.listbox.insert("end", s["label"])
        self.listbox.bind("<<ListboxSelect>>", self._show_snap)
        paned.add(self.listbox, weight=1)

        self.diff_box = tk.Text(paned, bg=palette["bg_white"], fg=palette["fg_black"], font=get_fonts()["code_small"])
        self.diff_box.tag_configure("add", background=palette["diff_add_bg"], foreground="#14532D")
        self.diff_box.tag_configure("del", background=palette["diff_del_bg"], foreground="#991B1B")
        paned.add(self.diff_box, weight=3)

        btns = tk.Frame(self, bg=palette["bg_gold_light"], padx=10, pady=6)
        btns.pack(fill="x")
        ttk.Button(btns, text="Restore Selected Snapshot", style="Gold.TButton", command=self._restore).pack(side="right", padx=4)
        ttk.Button(btns, text="Close", command=self.destroy).pack(side="right")

        if self.snaps:
            self.listbox.selection_set(0)
            self._show_snap()
        else:
            self.diff_box.insert("1.0", "No saved snapshots yet for this file. Save the file to create snapshots.")

    def _show_snap(self, _e=None) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        snap_text = Path(self.snaps[sel[0]]["snapshot_path"]).read_text(encoding="utf-8", errors="replace")
        diff = "".join(difflib.unified_diff(snap_text.splitlines(keepends=True), self.current_text.splitlines(keepends=True), fromfile="snapshot", tofile="current"))
        self.diff_box.config(state="normal")
        self.diff_box.delete("1.0", "end")
        for ln in (diff or "Identical to current buffer.").splitlines(keepends=True):
            tag = "add" if ln.startswith("+") else ("del" if ln.startswith("-") else "")
            self.diff_box.insert("end", ln, tag)
        self.diff_box.config(state="disabled")

    def _restore(self) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        snap_text = Path(self.snaps[sel[0]]["snapshot_path"]).read_text(encoding="utf-8", errors="replace")
        self.on_restore(snap_text)
        self.destroy()


class ReferencesDialog(tk.Toplevel):
    """Find All References (Shift+F12) results window."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], symbol: str, hits: List[ReferenceHit], on_jump: Callable[[str, int], None]) -> None:
        super().__init__(master)
        self.title(f"References to '{symbol}'")
        self.geometry("760x440")
        self.hits = hits
        self.on_jump = on_jump
        _modal_header(self, f"References to '{symbol}' ({len(hits)} found)", palette)

        tree = ttk.Treeview(self, columns=("file", "line", "preview"), show="headings")
        for c, w, title in [("file", 220, "File"), ("line", 65, "Line"), ("preview", 420, "Code")]:
            tree.heading(c, text=title)
            tree.column(c, width=w, anchor="w")
        for idx, h in enumerate(hits):
            tree.insert("", "end", iid=str(idx), values=(Path(h.file_path).name, h.line, h.preview))
        tree.pack(fill="both", expand=True, padx=10, pady=8)

        def _go(_e=None) -> None:
            iid = tree.focus()
            if iid.isdigit():
                hit = hits[int(iid)]
                on_jump(hit.file_path, hit.line)

        tree.bind("<Double-Button-1>", _go)


class SettingsDialog(tk.Toplevel):
    """IDE Settings & Theme Customizer."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], config: IDEConfig, on_save: Callable[[], None]) -> None:
        super().__init__(master)
        self.title("Anmol Python Studio — Settings")
        self.geometry("540x520")
        self.transient(master)
        self.grab_set()
        self.cfg = config
        self.on_save = on_save
        _modal_header(self, "IDE Preferences & Appearance", palette)

        body = tk.Frame(self, bg=palette["bg_gold_light"], padx=14, pady=10)
        body.pack(fill="both", expand=True)

        self.theme_var = tk.StringVar(value=config.theme)
        self.font_var = tk.IntVar(value=config.editor_font_size)
        self.tab_var = tk.IntVar(value=config.tab_size)
        self.wrap_var = tk.BooleanVar(value=config.word_wrap)
        self.minimap_var = tk.BooleanVar(value=config.show_minimap)
        self.err_lens_var = tk.BooleanVar(value=config.show_error_lens)
        self.brackets_var = tk.BooleanVar(value=config.auto_close_brackets)
        self.fmt_save_var = tk.BooleanVar(value=config.format_on_save)
        self.ai_base_var = tk.StringVar(value=config.ai_api_base)
        self.ai_key_var = tk.StringVar(value=config.ai_api_key)
        self.ai_model_var = tk.StringVar(value=config.ai_model)

        ttk.Label(body, text="Color Theme (VS Code Light Modern & getdesign.md Light Themes):").pack(anchor="w")
        ttk.Combobox(body, textvariable=self.theme_var, values=list(THEMES.keys()), state="readonly").pack(fill="x", pady=(2, 8))

        row = tk.Frame(body, bg=palette["bg_gold_light"])
        row.pack(fill="x", pady=4)
        ttk.Label(row, text="Editor Font Size:").pack(side="left")
        ttk.Spinbox(row, from_=8, to=24, textvariable=self.font_var, width=6).pack(side="left", padx=8)
        ttk.Label(row, text="Tab Width:").pack(side="left", padx=(16, 0))
        ttk.Spinbox(row, from_=2, to=8, textvariable=self.tab_var, width=6).pack(side="left", padx=8)

        for text, var in [
            ("Show Code Minimap", self.minimap_var),
            ("Show Inline Error Lens Bar", self.err_lens_var),
            ("Auto-Close Brackets & Quotes", self.brackets_var),
            ("Word Wrap in Editor", self.wrap_var),
            ("Format PEP 8 on Save", self.fmt_save_var),
        ]:
            ttk.Checkbutton(body, text=text, variable=var).pack(anchor="w", pady=2)

        ai_box = ttk.LabelFrame(body, text="Optional External AI Endpoint (Leave empty for 100% Offline AST Mode)")
        ai_box.pack(fill="x", pady=10, ipadx=6, ipady=4)
        ttk.Label(ai_box, text="API Base URL (OpenAI-compatible):").pack(anchor="w", padx=6)
        ttk.Entry(ai_box, textvariable=self.ai_base_var).pack(fill="x", padx=6, pady=2)
        ttk.Label(ai_box, text="API Key:").pack(anchor="w", padx=6)
        ttk.Entry(ai_box, textvariable=self.ai_key_var, show="*").pack(fill="x", padx=6, pady=2)
        ttk.Label(ai_box, text="Model Name:").pack(anchor="w", padx=6)
        ttk.Entry(ai_box, textvariable=self.ai_model_var).pack(fill="x", padx=6, pady=2)

        btns = tk.Frame(self, bg=palette["bg_gold_light"], padx=14, pady=8)
        btns.pack(fill="x")
        ttk.Button(btns, text="Save & Apply", style="Gold.TButton", command=self._apply).pack(side="right", padx=4)
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right")

    def _apply(self) -> None:
        self.cfg.theme = self.theme_var.get()
        self.cfg.editor_font_size = self.font_var.get()
        self.cfg.tab_size = self.tab_var.get()
        self.cfg.word_wrap = self.wrap_var.get()
        self.cfg.show_minimap = self.minimap_var.get()
        self.cfg.show_error_lens = self.err_lens_var.get()
        self.cfg.auto_close_brackets = self.brackets_var.get()
        self.cfg.format_on_save = self.fmt_save_var.get()
        self.cfg.ai_api_base = self.ai_base_var.get().strip()
        self.cfg.ai_api_key = self.ai_key_var.get().strip()
        self.cfg.ai_model = self.ai_model_var.get().strip()
        self.cfg.save()
        self.on_save()
        self.destroy()


class NewProjectDialog(tk.Toplevel):
    """Project scaffolding wizard for instant Python projects."""

    TEMPLATES = {
        "Python CLI Application": {
            "main.py": '"""CLI Application entry point."""\n\nimport argparse\n\n\ndef main() -> None:\n    parser = argparse.ArgumentParser(description="My Python CLI")\n    parser.add_argument("--name", default="World", help="Name to greet")\n    args = parser.parse_args()\n    print(f"Hello, {args.name}!")\n\n\nif __name__ == "__main__":\n    main()\n',
            "README.md": "# Python CLI Project\n\nRun with `python main.py --name Anmol`.\n",
        },
        "Python Package + Unit Tests": {
            "app/__init__.py": '"""Application package."""\n\nfrom .calculator import add, multiply\n\n__all__ = ["add", "multiply"]\n',
            "app/calculator.py": '"""Core module."""\n\n\ndef add(a: float, b: float) -> float:\n    return a + b\n\n\ndef multiply(a: float, b: float) -> float:\n    return a * b\n',
            "tests/test_calculator.py": 'import unittest\nfrom app.calculator import add, multiply\n\n\nclass TestCalculator(unittest.TestCase):\n    def test_add(self) -> None:\n        self.assertEqual(add(2, 3), 5)\n\n    def test_multiply(self) -> None:\n        self.assertEqual(multiply(4, 5), 20)\n\n\nif __name__ == "__main__":\n    unittest.main()\n',
        },
        "Tkinter Desktop App": {
            "app.py": '"""Desktop GUI application."""\n\nimport tkinter as tk\nfrom tkinter import ttk\n\n\nclass App(tk.Tk):\n    def __init__(self) -> None:\n        super().__init__()\n        self.title("My Desktop App")\n        self.geometry("420x260")\n        ttk.Label(self, text="Welcome to Tkinter!", font=("Segoe UI", 14, "bold")).pack(pady=30)\n        ttk.Button(self, text="Click Me", command=lambda: print("Clicked!")).pack()\n\n\nif __name__ == "__main__":\n    App().mainloop()\n',
        },
        "HTTP JSON API Server": {
            "server.py": '"""Zero-dependency HTTP JSON API server."""\n\nimport json\nfrom http.server import BaseHTTPRequestHandler, HTTPServer\n\n\nclass Handler(BaseHTTPRequestHandler):\n    def do_GET(self) -> None:\n        payload = {"status": "ok", "path": self.path}\n        body = json.dumps(payload).encode("utf-8")\n        self.send_response(200)\n        self.send_header("Content-Type", "application/json")\n        self.end_headers()\n        self.wfile.write(body)\n\n\nif __name__ == "__main__":\n    print("Serving on http://127.0.0.1:8000")\n    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()\n',
        },
    }

    def __init__(self, master: tk.Widget, palette: Dict[str, str], on_created: Callable[[str], None]) -> None:
        super().__init__(master)
        self.title("New Python Project Wizard")
        self.geometry("500x340")
        self.transient(master)
        self.grab_set()
        self.on_created = on_created
        _modal_header(self, "Create New Python Project", palette)

        body = tk.Frame(self, bg=palette["bg_gold_light"], padx=14, pady=12)
        body.pack(fill="both", expand=True)

        self.name_var = tk.StringVar(value="my_python_project")
        self.dir_var = tk.StringVar(value=str(Path.home() / "Documents"))
        self.tmpl_var = tk.StringVar(value="Python Package + Unit Tests")

        ttk.Label(body, text="Project Name:").pack(anchor="w")
        ttk.Entry(body, textvariable=self.name_var).pack(fill="x", pady=(2, 8))

        ttk.Label(body, text="Parent Directory:").pack(anchor="w")
        drow = tk.Frame(body, bg=palette["bg_gold_light"])
        drow.pack(fill="x", pady=(2, 8))
        ttk.Entry(drow, textvariable=self.dir_var).pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(drow, text="Browse...", command=self._browse).pack(side="right")

        ttk.Label(body, text="Project Template:").pack(anchor="w")
        ttk.Combobox(body, textvariable=self.tmpl_var, values=list(self.TEMPLATES.keys()), state="readonly").pack(fill="x", pady=(2, 12))

        ttk.Button(body, text="Create & Open Project", style="Gold.TButton", command=self._create).pack(fill="x", pady=6)

    def _browse(self) -> None:
        d = filedialog.askdirectory(parent=self)
        if d:
            self.dir_var.set(d)

    def _create(self) -> None:
        name = self.name_var.get().strip()
        parent = Path(self.dir_var.get().strip())
        if not name:
            return
        proj = parent / name
        proj.mkdir(parents=True, exist_ok=True)
        for rel, content in self.TEMPLATES[self.tmpl_var.get()].items():
            fp = proj / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            if not fp.exists():
                fp.write_text(content, encoding="utf-8")
        self.destroy()
        self.on_created(str(proj))


class ShortcutsDialog(tk.Toplevel):
    """Comprehensive keyboard shortcuts and features reference."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str]) -> None:
        super().__init__(master)
        self.title("Anmol Python Studio — Shortcuts & Pro Features")
        self.geometry("660x500")
        _modal_header(self, "Anmol Python Studio Pro Features & Keyboard Shortcuts", palette)

        txt = tk.Text(self, bg=palette["bg_white"], fg=palette["fg_black"], font=get_fonts()["code_small"], padx=14, pady=10)
        guide = """
FILES & NAVIGATION
  Ctrl+N           New Python File
  Ctrl+O           Open File
  Ctrl+S           Save File (creates Local History snapshot)
  Ctrl+W           Close Active Tab
  Ctrl+Shift+T     Reopen Last Closed Tab
  Ctrl+P           Quick Open File in Workspace
  Ctrl+Shift+P     Command Palette (All Commands)
  Ctrl+\\           Toggle Split Editor (Side-by-Side)

EDITING & INTELLISENSE
  Ctrl+Space       Trigger IntelliSense Autocomplete
  Ctrl+Q           Show Hover Signature & Documentation
  Ctrl+F / Ctrl+H  Inline Find / Replace (Regex, Case, Whole Word)
  Ctrl+/           Toggle Line Comments
  Ctrl+D           Duplicate Current Line
  Alt+Up / Down    Move Line Up / Down
  Alt+Enter        Apply Diagnostic Quick Fix

REFACTORING & CODE QUALITY
  F12 / Ctrl+Click Go to Definition (Workspace & Stdlib)
  Shift+F12        Find All References Across Workspace
  Shift+F6         AST-Safe Rename Symbol with Diff Preview
  Ctrl+Alt+L       Format Python Code (PEP 8)
  Ctrl+Alt+O       Organize & Group Imports

RUN, DEBUG, PROFILE & TEST
  Ctrl+F5          Run Active Python Script
  F5               Start Visual Debugger / Continue
  F9               Toggle Breakpoint (Right-click Gutter for Conditional)
  F10 / F11        Step Over / Step Into
  Ctrl+F2          Toggle Bookmark on Line
"""
        txt.insert("1.0", guide.strip())
        txt.config(state="disabled")
        txt.pack(fill="both", expand=True, padx=10, pady=8)


class SnippetManagerDialog(tk.Toplevel):
    """Side-by-side Snippet Studio: snippet list on the left, description and Tab-stop body editor on the right."""

    def __init__(
        self,
        master: tk.Widget,
        palette: Dict[str, str],
        on_insert: Callable[[str], None],
        on_changed: Callable[[], None],
    ) -> None:
        super().__init__(master)
        self.title("Snippet Studio — Python Snippets & Tab-Stops")
        self.geometry("880x560")
        self.transient(master)
        self.p = palette
        self.on_insert = on_insert
        self.on_changed = on_changed
        self.mgr = get_snippet_manager()
        self.fonts = get_fonts()
        self.all_snips = self.mgr.get_all()
        self.filtered_keys: List[str] = []

        _modal_header(self, "Snippet Studio (Type prefix + Tab in editor to expand)", palette)

        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10, pady=8)

        # Left pane: Search + Snippet List
        left = tk.Frame(paned, bg=palette["bg_gold_light"])
        self.search_var = tk.StringVar()
        se = ttk.Entry(left, textvariable=self.search_var)
        se.pack(fill="x", padx=4, pady=(0, 6))
        se.bind("<KeyRelease>", lambda _e: self._filter())

        self.listbox = tk.Listbox(
            left,
            width=26,
            bg=palette["bg_white"],
            fg=palette["fg_black"],
            font=self.fonts["ui"],
            selectbackground=palette["blue_soft"],
            selectforeground=palette["fg_black"],
        )
        self.listbox.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        self.listbox.bind("<<ListboxSelect>>", lambda _e: self._load_selected())
        paned.add(left, weight=1)

        # Right side pane: Key, Prefix, Description, Tab-Stop Body Editor
        right = tk.Frame(paned, bg=palette["bg_gold_light"], padx=8)
        self.key_var = tk.StringVar()
        self.prefix_var = tk.StringVar()
        self.desc_var = tk.StringVar()

        top_row = tk.Frame(right, bg=palette["bg_gold_light"])
        top_row.pack(fill="x", pady=(0, 6))
        ttk.Label(top_row, text="Snippet Name:").pack(side="left")
        ttk.Entry(top_row, textvariable=self.key_var, width=18).pack(side="left", padx=(4, 12))
        ttk.Label(top_row, text="Tab Prefix:").pack(side="left")
        ttk.Entry(top_row, textvariable=self.prefix_var, width=14).pack(side="left", padx=4)

        ttk.Label(right, text="Description (shown on the side during Autocomplete):").pack(anchor="w")
        ttk.Entry(right, textvariable=self.desc_var).pack(fill="x", pady=(2, 8))

        ttk.Label(right, text="Body (supports ${1:default}, ${2:next}, $0 final cursor, $TM_FILENAME):").pack(anchor="w")
        self.body_txt = tk.Text(right, bg=palette["bg_white"], fg=palette["fg_black"], font=self.fonts["code_small"], height=15)
        self.body_txt.pack(fill="both", expand=True, pady=(2, 8))

        btns = tk.Frame(right, bg=palette["bg_gold_light"])
        btns.pack(fill="x")
        ttk.Button(btns, text="New Blank", command=self._new_blank).pack(side="left", padx=2)
        ttk.Button(btns, text="Save / Update", style="Gold.TButton", command=self._save).pack(side="left", padx=2)
        ttk.Button(btns, text="Delete Custom", command=self._delete).pack(side="left", padx=2)
        ttk.Button(btns, text="Insert in Editor", command=self._insert).pack(side="right", padx=2)
        ttk.Button(btns, text="Export JSON", command=self._export).pack(side="right", padx=2)
        ttk.Button(btns, text="Import VS Code JSON", command=self._import).pack(side="right", padx=2)
        paned.add(right, weight=3)

        self._filter()

    def _filter(self) -> None:
        self.all_snips = self.mgr.get_all()
        q = self.search_var.get().lower().strip()
        self.filtered_keys = [
            k for k, s in self.all_snips.items()
            if q in k.lower() or q in s.prefix.lower() or q in s.description.lower()
        ]
        self.listbox.delete(0, "end")
        for k in self.filtered_keys:
            s = self.all_snips[k]
            tag = "built-in" if s.builtin else "custom"
            self.listbox.insert("end", f"{s.prefix}  [{tag}]")
        if self.filtered_keys:
            self.listbox.selection_set(0)
            self._load_selected()

    def _load_selected(self) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        k = self.filtered_keys[sel[0]]
        s = self.all_snips[k]
        self.key_var.set(s.key)
        self.prefix_var.set(s.prefix)
        self.desc_var.set(s.description)
        self.body_txt.delete("1.0", "end")
        self.body_txt.insert("1.0", s.body)

    def _new_blank(self) -> None:
        self.key_var.set("")
        self.prefix_var.set("")
        self.desc_var.set("")
        self.body_txt.delete("1.0", "end")
        self.body_txt.insert("1.0", "${1:var} = ${2:value}\n$0")

    def _save(self) -> None:
        key = self.key_var.get().strip() or self.prefix_var.get().strip()
        prefix = self.prefix_var.get().strip() or key
        desc = self.desc_var.get().strip() or prefix
        body = self.body_txt.get("1.0", "end-1c")
        if not key or not body:
            messagebox.showwarning("Snippet Studio", "Snippet Name, Prefix, and Body are required.", parent=self)
            return
        self.mgr.save_user_snippet(key, prefix, desc, body)
        self._filter()
        self.on_changed()

    def _delete(self) -> None:
        key = self.key_var.get().strip()
        if self.mgr.delete_user_snippet(key):
            self._filter()
            self.on_changed()
        else:
            messagebox.showinfo("Snippet Studio", "Only custom snippets can be deleted (built-ins can be overridden by saving with the same key).", parent=self)

    def _insert(self) -> None:
        body = self.body_txt.get("1.0", "end-1c")
        if body:
            self.destroy()
            self.on_insert(body)

    def _import(self) -> None:
        fp = filedialog.askopenfilename(title="Import VS Code Snippets JSON", filetypes=[("JSON / Snippets", "*.json *.code-snippets")], parent=self)
        if not fp:
            return
        try:
            n = self.mgr.import_vscode_json(Path(fp).read_text(encoding="utf-8"))
            self._filter()
            self.on_changed()
            messagebox.showinfo("Imported", f"Imported {n} snippet(s).", parent=self)
        except Exception as exc:
            messagebox.showerror("Import Error", str(exc), parent=self)

    def _export(self) -> None:
        fp = filedialog.asksaveasfilename(title="Export Snippets JSON", defaultextension=".code-snippets", initialfile="python.code-snippets", parent=self)
        if fp:
            Path(fp).write_text(self.mgr.export_vscode_json(), encoding="utf-8")
            messagebox.showinfo("Exported", f"Saved snippets to {fp}", parent=self)
