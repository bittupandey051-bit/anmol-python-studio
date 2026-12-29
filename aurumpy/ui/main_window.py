"""Main IDE Shell: Blue Interface with Black Text and White & Golden Workspace."""

from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Callable, Dict, List, Optional, Tuple

import psutil

from .. import __app_name__, __version__
from ..config import IDEConfig, load_session, save_session
from ..core.analyzer import (
    Diagnostic,
    apply_quick_fix,
    format_python_code,
    organize_imports,
)
from ..core.debugger_engine import DebuggerController
from ..core.git_service import GitService
from ..core.intellisense import ProjectIndex, find_references, go_to_definition
from ..core.refactor import (
    SmartAssistant,
    extract_function,
    extract_variable,
    rename_symbol_preview,
)
from ..core.runner import ScriptRunner, run_cprofile, run_unittest_suite
from ..icons import IconRegistry
from ..theme import THEMES, apply_ttk_theme, get_fonts, get_theme, retheme_widget_tree
from .bottom_panels import BottomPanelHost
from .dialogs import (
    CommandPaletteDialog,
    LocalHistoryDialog,
    NewProjectDialog,
    QuickOpenDialog,
    RefactorPreviewDialog,
    ReferencesDialog,
    SettingsDialog,
    ShortcutsDialog,
    SnippetManagerDialog,
)
from .editor_tabs import EditorWorkspace
from .editor_widget import CodeEditor
from .pro_tools_panels import (
    DataViewerWindow,
    DiffViewerWindow,
    MarkdownPreviewWindow,
    NotebookRunnerWindow,
    RightProPanelHost,
)
from .sidebar_panels import (
    BookmarksTodosPanel,
    ExplorerPanel,
    GitPanel,
    OutlinePanel,
    SearchInFilesPanel,
    SnippetsPanel,
)


class AurumPyWindow(tk.Tk):
    """Top-level AurumPy IDE Application Window."""

    def __init__(self, initial_workspace: str = "") -> None:
        super().__init__()
        self.cfg = IDEConfig.load()
        self.session = load_session()
        self.p = get_theme(self.cfg.theme)
        self.fonts = get_fonts(editor_size=self.cfg.editor_font_size, ui_size=self.cfg.ui_font_size)
        self.icons = IconRegistry(self.p)

        self.title(f"{__app_name__} v{__version__}")
        self.geometry("1460x880")
        self.minsize(1024, 640)
        self.configure(bg=self.p["blue_chrome"])
        try:
            use_generic = bool(os.environ.get("AURUMPY_GENERIC_ICON"))
            root_dir = Path(__file__).resolve().parents[2]
            custom_png = root_dir / "anmol_icon.png"
            if not use_generic and custom_png.exists():
                self._app_icon_img = tk.PhotoImage(file=str(custom_png))
                self.iconphoto(True, self._app_icon_img)
            else:
                self.iconphoto(True, self.icons.get("logo", 32))
            ico_path = (root_dir / "aurumpy.ico") if use_generic else (root_dir / "anmol_studio.ico")
            if os.name == "nt" and ico_path.exists():
                self.iconbitmap(default=str(ico_path))
        except Exception:
            pass

        apply_ttk_theme(self, self.p, self.cfg.ui_font_size)

        # Core Services
        self.workspace_root: str = initial_workspace or self.session.get("workspace", "") or os.getcwd()
        self.project_index = ProjectIndex(self.workspace_root)
        self.git_service = GitService()
        self.script_runner = ScriptRunner()
        self.dbg_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self.debugger = DebuggerController(self.dbg_queue)

        self.saved_breakpoints: Dict[str, List[Dict[str, Any]]] = self.session.get("breakpoints", {})
        self.saved_bookmarks: Dict[str, List[int]] = self.session.get("bookmarks", {})

        self._build_menu_bar()
        self._build_toolbar()
        self._build_status_bar()
        self._build_main_layout()
        self._bind_global_shortcuts()

        # Load workspace and restore previous session
        self.open_workspace(self.workspace_root, restore_tabs=True)

        # Start non-blocking background pollers & set balanced sash proportions
        self._ui_q: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._after_ids: Dict[str, str] = {}
        self._after_ids["sashes"] = self.after(60, self._apply_initial_sashes)
        self._after_ids["ui_q"] = self.after(25, self._poll_ui_queue)
        self._after_ids["dbg"] = self.after(40, self._poll_debugger_events)
        self._after_ids["sys"] = self.after(1500, self._poll_system_metrics)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _poll_ui_queue(self) -> None:
        try:
            while True:
                self._ui_q.get_nowait()()
        except queue.Empty:
            pass
        if self.winfo_exists():
            self._after_ids["ui_q"] = self.after(25, self._poll_ui_queue)

    def _apply_initial_sashes(self) -> None:
        try:
            self.update_idletasks()
            w = self.h_paned.winfo_width()
            h = self.v_paned.winfo_height()
            if w > 600:
                self.h_paned.sashpos(0, 250)
                if self.right_drawer_visible:
                    self.h_paned.sashpos(1, w - 310)
            if h > 350 and self.bottom_visible:
                self.v_paned.sashpos(0, int(h * 0.68))
        except Exception:
            pass

    # ------------------------------------------------------------------ UI Chrome
    def _build_menu_bar(self) -> None:
        """Custom styled Blue menu bar so Windows renders Blue chrome + Black text cleanly."""
        self.menubar = tk.Frame(self, bg=self.p["blue_chrome"], height=28, highlightbackground=self.p["blue_border"], highlightthickness=1)
        self.menubar.pack(side="top", fill="x")

        menus_spec = [
            ("File", [
                ("New Python File", "Ctrl+N", self.new_file),
                ("New Project Wizard...", "", self.show_new_project_wizard),
                ("Open File...", "Ctrl+O", self.open_file_dialog),
                ("Open Folder / Workspace...", "", self.open_folder_dialog),
                None,
                ("Save", "Ctrl+S", self.save_current_file),
                ("Save As...", "Ctrl+Shift+S", self.save_as_file),
                ("Save All", "", self.save_all_files),
                None,
                ("Local History & Restore...", "", self.show_local_history_current),
                ("Close Tab", "Ctrl+W", lambda: self.workspace.close_active_tab()),
                ("Reopen Closed Tab", "Ctrl+Shift+T", lambda: self.workspace.reopen_last_closed()),
                None,
                ("Settings & Theme...", "Ctrl+,", self.show_settings),
                ("Exit", "Alt+F4", self._on_close),
            ]),
            ("Edit", [
                ("Undo", "Ctrl+Z", lambda: self._editor_event("<<Undo>>")),
                ("Redo", "Ctrl+Y", lambda: self._editor_event("<<Redo>>")),
                None,
                ("Find in File", "Ctrl+F", lambda: self._with_editor(lambda ed: ed.show_find_bar(False))),
                ("Replace in File", "Ctrl+H", lambda: self._with_editor(lambda ed: ed.show_find_bar(True))),
                ("Find & Replace in Project", "Ctrl+Shift+F", lambda: self._show_left_panel("search")),
                None,
                ("Toggle Comment", "Ctrl+/", lambda: self._with_editor(lambda ed: ed.toggle_comment())),
                ("Duplicate Line", "Ctrl+D", lambda: self._with_editor(lambda ed: ed.duplicate_or_select_line())),
                ("Fold All Regions", "", lambda: self._with_editor(lambda ed: ed.fold_all())),
                ("Unfold All Regions", "", lambda: self._with_editor(lambda ed: ed.unfold_all())),
            ]),
            ("View", [
                ("Quick Open File...", "Ctrl+P", self.show_quick_open),
                ("Command Palette...", "Ctrl+Shift+P", self.show_command_palette),
                ("Toggle Split Editor (Side-by-Side)", "Ctrl+\\", self.toggle_split_editor),
                ("Toggle Minimap", "", self.toggle_minimap),
                ("Toggle Left Sidebar", "Ctrl+B", self.toggle_left_sidebar),
                ("Toggle Right Pro Drawer", "", self.toggle_right_drawer),
                ("Toggle Bottom Panel", "Ctrl+J", self.toggle_bottom_panel),
                None,
                ("Zoom In Font", "Ctrl+=", lambda: self._change_font_size(1)),
                ("Zoom Out Font", "Ctrl+-", lambda: self._change_font_size(-1)),
                None,
                *[("Theme: " + tname, "", lambda tn=tname: self.switch_theme(tn)) for tname in THEMES],
            ]),
            ("Code", [
                ("Trigger IntelliSense", "Ctrl+Space", lambda: self._with_editor(lambda ed: ed._trigger_autocomplete(True))),
                ("Quick Documentation", "Ctrl+Q", lambda: self._with_editor(lambda ed: ed._show_hover_at_cursor())),
                ("Go to Definition", "F12", self.action_go_to_definition),
                ("Find All References", "Shift+F12", self.action_find_references),
                None,
                ("Format Python Code (PEP 8)", "Ctrl+Alt+L", self.action_format_code),
                ("Organize & Sort Imports", "Ctrl+Alt+O", self.action_organize_imports),
                ("Apply Quick Fix", "Alt+Enter", self.action_quick_fix),
                ("Toggle Bookmark", "Ctrl+F2", lambda: self._with_editor(lambda ed: ed.toggle_bookmark())),
            ]),
            ("Refactor", [
                ("Rename Symbol Across Project...", "Shift+F6", self.action_rename_symbol),
                ("Extract Function...", "", self.action_extract_function),
                ("Extract Variable...", "", self.action_extract_variable),
                None,
                ("Generate Docstring at Cursor", "", self.action_generate_docstring),
                ("Generate Unit Tests for File", "", self.action_generate_unit_tests),
            ]),
            ("Run", [
                ("Run Active Python File", "Ctrl+F5", self.action_run_active),
                ("Run Active File in Terminal (Interactive)", "Ctrl+Alt+R", self.action_run_in_terminal),
                ("Stop Running Script", "", self.action_stop_run),
                ("Profile Active Script (cProfile)", "", self.action_profile_active),
                ("Run All Workspace Unit Tests", "", self.action_run_all_tests),
                ("Run Active File Unit Tests", "", self.action_run_file_tests),
                ("Run Selection in Python Console", "Shift+Enter", self.action_run_selection_repl),
            ]),
            ("Debug", [
                ("Start Debugging / Continue", "F5", self.action_debug_start_or_continue),
                ("Toggle Breakpoint", "F9", lambda: self._with_editor(lambda ed: ed.toggle_breakpoint())),
                ("Conditional Breakpoint...", "", lambda: self._with_editor(lambda ed: ed.set_conditional_breakpoint())),
                ("Step Over", "F10", self.debugger.step_over),
                ("Step Into", "F11", self.debugger.step_into),
                ("Step Out", "Shift+F11", self.debugger.step_out),
                ("Stop Debugger", "", self.action_stop_debug),
            ]),
            ("Tools", [
                ("Smart Code Assistant", "", lambda: self._show_right_panel("assistant")),
                ("SQLite Database Explorer", "", lambda: self._show_right_panel("database")),
                ("REST / HTTP API Client", "", lambda: self._show_right_panel("api")),
                ("Python Environments & Pip Packages", "", lambda: self._show_right_panel("packages")),
                None,
                ("Preview Active Markdown File", "", self.action_preview_active_markdown),
                ("View Active CSV/JSON as Table", "", self.action_view_active_table),
                None,
                ("Snippet Studio (Manage & Edit Snippets)...", "", self.show_snippet_studio),
            ]),
            ("Git", [
                ("Open Source Control Panel", "", lambda: self._show_left_panel("git")),
                ("Refresh Git Status", "", lambda: self.git_panel.refresh()),
                ("Stage All Changes", "", lambda: [self.git_service.stage_all(self.workspace_root), self.git_panel.refresh()]),
                ("Initialize Git Repository", "", lambda: [self.git_service.init_repo(self.workspace_root), self.git_panel.refresh()]),
            ]),
            ("Help", [
                ("Keyboard Shortcuts & Features Guide", "", lambda: ShortcutsDialog(self, self.p)),
                ("About Anmol Python Studio", "", lambda: messagebox.showinfo(__app_name__, f"{__app_name__} v{__version__}\nProfessional VS Code Light Modern Python IDE.", parent=self)),
            ]),
        ]

        for label, entries in menus_spec:
            mb = tk.Menubutton(
                self.menubar,
                text=label,
                bg=self.p["blue_chrome"],
                fg=self.p["fg_black"],
                activebackground=self.p["blue_tab_active"],
                activeforeground=self.p["fg_black"],
                font=self.fonts["ui_bold"],
                padx=9,
                pady=3,
                relief="flat",
            )
            mb.pack(side="left")
            menu = tk.Menu(
                mb,
                tearoff=0,
                bg=self.p["bg_gold_light"],
                fg=self.p["fg_black"],
                activebackground=self.p["blue_tab_active"],
                activeforeground=self.p["fg_black"],
                font=self.fonts["ui"],
            )
            for item in entries:
                if item is None:
                    menu.add_separator()
                else:
                    text, accel, cmd = item
                    menu.add_command(label=text, accelerator=accel, command=cmd)
            mb["menu"] = menu

        # Right-side quick badge in menu bar
        tk.Label(
            self.menubar,
            text="  Anmol Python Studio  ",
            bg=self.p["bg_gold_rich"],
            fg=self.p["fg_black"],
            font=self.fonts["ui_small_bold"],
        ).pack(side="right", padx=6, pady=2)

    def _build_toolbar(self) -> None:
        self.toolbar = tk.Frame(self, bg=self.p["blue_header"], height=36, highlightbackground=self.p["gold_border"], highlightthickness=1)
        self.toolbar.pack(side="top", fill="x")

        actions = [
            ("New", "new_file", self.new_file),
            ("Open", "folder", self.open_folder_dialog),
            ("Save", "save", self.save_current_file),
            None,
            ("Run", "run", self.action_run_active),
            ("Debug", "debug", self.action_debug_start_or_continue),
            ("Stop", "stop", self.action_stop_all),
            ("Profile", "profiler", self.action_profile_active),
            ("Tests", "test", self.action_run_all_tests),
            None,
            ("Format", "format", self.action_format_code),
            ("Split", "split", self.toggle_split_editor),
            ("Term", "terminal", lambda: self.bottom_host.focus_tab(self.bottom_host.terminal_tab)),
            ("Settings", "settings", self.show_settings),
        ]
        for item in actions:
            if item is None:
                ttk.Separator(self.toolbar, orient="vertical").pack(side="left", fill="y", padx=3, pady=4)
                continue
            text, icon_key, cmd = item
            btn = tk.Button(
                self.toolbar,
                text=f" {text}",
                image=self.icons.get(icon_key, 16),
                compound="left",
                bg=self.p["blue_header"],
                fg=self.p["fg_black"],
                activebackground=self.p["blue_tab_active"],
                activeforeground=self.p["fg_black"],
                font=self.fonts["ui_small_bold"],
                relief="flat",
                bd=0,
                padx=6,
                pady=4,
                cursor="hand2",
                command=cmd,
            )
            btn.pack(side="left", padx=1, pady=2)

        tk.Button(
            self.toolbar,
            text="Palette (Ctrl+Shift+P)",
            bg=self.p["bg_gold_rich"],
            fg=self.p["fg_black"],
            activebackground=self.p["bg_gold_medium"],
            activeforeground=self.p["fg_black"],
            font=self.fonts["ui_small_bold"],
            relief="solid",
            bd=1,
            padx=8,
            pady=3,
            cursor="hand2",
            command=self.show_command_palette,
        ).pack(side="right", padx=6, pady=3)

    def _build_main_layout(self) -> None:
        self.outer_row = tk.Frame(self, bg=self.p["blue_chrome"])
        self.outer_row.pack(fill="both", expand=True)

        # Left Blue Activity Rail
        self.left_rail = tk.Frame(self.outer_row, bg=self.p["blue_chrome"], width=44, highlightbackground=self.p["blue_border"], highlightthickness=1)
        self.left_rail.pack(side="left", fill="y")

        # Right Blue Pro Tools Rail
        self.right_rail = tk.Frame(self.outer_row, bg=self.p["blue_chrome"], width=44, highlightbackground=self.p["blue_border"], highlightthickness=1)
        self.right_rail.pack(side="right", fill="y")

        # Horizontal Main Panes: Left Sidebar | Center (Editor + Bottom) | Right Pro Drawer
        self.h_paned = ttk.PanedWindow(self.outer_row, orient="horizontal")
        self.h_paned.pack(fill="both", expand=True)

        # Left Sidebar Host
        self.left_sidebar_host = tk.Frame(self.h_paned, bg=self.p["bg_gold_light"], width=250)
        cb_sidebar = {
            "open_file": lambda p, line=1: self.open_file(p, line=line),
            "open_split": lambda p: self.workspace.open_in_right_split(p),
            "run_file": self.run_specific_file,
            "open_db": self._open_db_file,
            "open_data_viewer": lambda p: DataViewerWindow(self, p, self.p),
            "open_markdown_preview": self._open_markdown_file,
            "open_notebook": lambda p: NotebookRunnerWindow(self, p, self.p),
            "refresh_open_files": self.reload_open_files_from_disk,
            "goto_line": lambda ln: self._with_editor(lambda ed: ed.goto_line(ln)),
            "show_diff": lambda title, diff: DiffViewerWindow(self, title, diff, self.p),
            "status_msg": self.set_status_message,
            "on_git_updated": self._refresh_git_markers_for_active,
            "refresh_bookmarks": self._refresh_bookmarks_todos,
            "insert_text": lambda txt: self._with_editor(lambda ed: ed.text.insert("insert", txt)),
            "insert_snippet": lambda raw: self._with_editor(lambda ed: ed.insert_snippet(raw)),
            "open_snippet_studio": self.show_snippet_studio,
            "get_selection_or_buffer": self._get_selection_or_buffer,
        }
        self.explorer_panel = ExplorerPanel(self.left_sidebar_host, self.p, self.icons, cb_sidebar)
        self.search_panel = SearchInFilesPanel(self.left_sidebar_host, self.p, cb_sidebar)
        self.outline_panel = OutlinePanel(self.left_sidebar_host, self.p, cb_sidebar)
        self.git_panel = GitPanel(self.left_sidebar_host, self.p, self.git_service, cb_sidebar)
        self.bookmarks_panel = BookmarksTodosPanel(self.left_sidebar_host, self.p, cb_sidebar)
        self.snippets_panel = SnippetsPanel(self.left_sidebar_host, self.p, cb_sidebar)

        self.left_panels = {
            "explorer": self.explorer_panel,
            "search": self.search_panel,
            "outline": self.outline_panel,
            "git": self.git_panel,
            "bookmarks": self.bookmarks_panel,
            "snippets": self.snippets_panel,
        }
        self.active_left_panel = "explorer"
        self.left_sidebar_visible = True
        self.explorer_panel.pack(fill="both", expand=True)
        self.h_paned.add(self.left_sidebar_host, weight=0)

        # Center Vertical PanedWindow: Editor Workspace + Bottom Workbench
        self.v_paned = ttk.PanedWindow(self.h_paned, orient="vertical")
        self.h_paned.add(self.v_paned, weight=4)

        ed_callbacks = {
            "new_file": self.new_file,
            "open_folder": self.open_folder_dialog,
            "command_palette": self.show_command_palette,
            "ask_save_path": self._ask_save_path,
            "on_file_saved": self._on_file_saved,
            "on_tab_activated": self._on_tab_activated,
            "on_status_update": self._update_status_from_editor,
            "on_analysis_refresh": self._on_analysis_refresh,
            "on_breakpoints_changed": self._on_breakpoints_changed,
            "on_bookmarks_changed": lambda _ed: self._refresh_bookmarks_todos(),
            "go_to_definition": self.action_go_to_definition,
            "find_references": self.action_find_references,
            "rename_symbol": self.action_rename_symbol,
            "extract_function": self.action_extract_function,
            "extract_variable": self.action_extract_variable,
            "generate_docstring": self.action_generate_docstring,
            "format_code": self.action_format_code,
            "organize_imports": self.action_organize_imports,
            "run_selection_repl": self.action_run_selection_repl,
            "explain_selection": self.action_explain_active,
            "show_local_history": self._show_local_history_for_path,
        }
        self.workspace = EditorWorkspace(
            self.v_paned,
            self.p,
            self.project_index,
            ed_callbacks,
            editor_font_size=self.cfg.editor_font_size,
            show_minimap=self.cfg.show_minimap,
            show_error_lens=self.cfg.show_error_lens,
        )
        self.v_paned.add(self.workspace, weight=3)

        bottom_callbacks = {
            "open_file": lambda p, line=1: self.open_file(p, line=line),
            "stop_run": self.action_stop_run,
            "send_stdin": self._send_stdin_to_active,
            "run_in_terminal": self.action_run_in_terminal,
            "stop_debug": self.action_stop_debug,
            "apply_diag_fix": self._apply_diag_fix_for_file,
            "profile_active": self.action_profile_active,
            "run_all_tests": self.action_run_all_tests,
            "run_file_tests": self.action_run_file_tests,
        }
        self.bottom_host = BottomPanelHost(self.v_paned, self.p, self.icons, self.debugger, bottom_callbacks)
        self.bottom_visible = True
        self.v_paned.add(self.bottom_host, weight=1)

        # Right Pro Tools Drawer
        right_callbacks = {
            "get_active_code": lambda: (self.workspace.current_editor().get_text() if self.workspace.current_editor() else ""),
            "get_active_module_name": lambda: (Path(self.workspace.current_editor().file_path).stem if self.workspace.current_editor() and self.workspace.current_editor().file_path else "my_module"),
            "generate_docstring": self.action_generate_docstring,
            "open_new_with_content": lambda c: self.workspace.open_file(None, initial_content=c),
            "open_file": lambda p: self.open_file(p),
            "status_msg": self.set_status_message,
            "on_interpreter_changed": self._update_interpreter_label,
        }
        self.right_drawer = RightProPanelHost(self.h_paned, self.p, self.cfg, right_callbacks)
        self.right_drawer_visible = True
        self.h_paned.add(self.right_drawer, weight=0)

        # Populate Rail Buttons
        self.left_rail_btns: Dict[str, tk.Button] = {}
        for key, icon, tip in [
            ("explorer", "explorer", "Explorer"),
            ("search", "search", "Search in Files"),
            ("outline", "outline", "Symbol Outline"),
            ("git", "git", "Git Source Control"),
            ("bookmarks", "bookmarks", "Bookmarks & TODOs"),
            ("snippets", "snippets", "Code Snippets"),
        ]:
            b = tk.Button(
                self.left_rail,
                image=self.icons.get(icon, 20),
                bg=self.p["blue_tab_active"] if key == "explorer" else self.p["blue_chrome"],
                activebackground=self.p["bg_gold_rich"],
                relief="flat",
                bd=0,
                padx=8,
                pady=10,
                cursor="hand2",
                command=lambda k=key: self._show_left_panel(k),
            )
            b.pack(fill="x", pady=1)
            b.bind("<Enter>", lambda _e, m=tip: self.set_status_message(f"Panel: {m}"))
            self.left_rail_btns[key] = b

        self.right_rail_btns: Dict[str, tk.Button] = {}
        for key, icon, tip in [
            ("assistant", "assistant", "Smart Code Assistant"),
            ("database", "database", "SQLite Database Explorer"),
            ("api", "api", "REST / HTTP API Client"),
            ("packages", "packages", "Python Env & Pip Manager"),
        ]:
            b = tk.Button(
                self.right_rail,
                image=self.icons.get(icon, 20),
                bg=self.p["blue_tab_active"] if key == "assistant" else self.p["blue_chrome"],
                activebackground=self.p["bg_gold_rich"],
                relief="flat",
                bd=0,
                padx=8,
                pady=10,
                cursor="hand2",
                command=lambda k=key: self._show_right_panel(k),
            )
            b.pack(fill="x", pady=1)
            b.bind("<Enter>", lambda _e, m=tip: self.set_status_message(f"Pro Tool: {m}"))
            self.right_rail_btns[key] = b

    def _build_status_bar(self) -> None:
        self.statusbar = tk.Frame(self, bg=self.p["blue_chrome"], height=24, highlightbackground=self.p["blue_border"], highlightthickness=1)
        self.statusbar.pack(side="bottom", fill="x")

        self.st_msg = tk.StringVar(value="Ready")
        self.st_branch = tk.StringVar(value="Git: -")
        self.st_diag = tk.StringVar(value="E: 0  W: 0")
        self.st_cursor = tk.StringVar(value="Ln 1, Col 1")
        self.st_interp = tk.StringVar(value=f"Python {sys.version.split()[0]}")
        self.st_sys = tk.StringVar(value="CPU: --  RAM: --")

        def _lbl(var: tk.StringVar, side: str = "left", bg: Optional[str] = None) -> None:
            tk.Label(
                self.statusbar,
                textvariable=var,
                bg=bg or self.p["blue_chrome"],
                fg=self.p["fg_black"],
                font=self.fonts["ui_small_bold"],
                padx=8,
                pady=2,
            ).pack(side=side)

        _lbl(self.st_branch, "left", self.p["bg_gold_rich"])
        _lbl(self.st_diag, "left", self.p["blue_soft"])
        _lbl(self.st_msg, "left")

        _lbl(self.st_sys, "right", self.p["bg_gold_medium"])
        _lbl(self.st_interp, "right", self.p["blue_soft"])
        _lbl(self.st_cursor, "right")

    def _bind_global_shortcuts(self) -> None:
        self.bind_all("<Control-n>", lambda _e: self.new_file() or "break")
        self.bind_all("<Control-o>", lambda _e: self.open_file_dialog() or "break")
        self.bind_all("<Control-s>", lambda _e: self.save_current_file() or "break")
        self.bind_all("<Control-Shift-S>", lambda _e: self.save_as_file() or "break")
        self.bind_all("<Control-w>", lambda _e: self.workspace.close_active_tab() or "break")
        self.bind_all("<Control-Shift-T>", lambda _e: self.workspace.reopen_last_closed() or "break")
        self.bind_all("<Control-p>", lambda _e: self.show_quick_open() or "break")
        self.bind_all("<Control-Shift-P>", lambda _e: self.show_command_palette() or "break")
        self.bind_all("<Control-Shift-F>", lambda _e: self._show_left_panel("search") or "break")
        self.bind_all("<Control-b>", lambda _e: self.toggle_left_sidebar() or "break")
        self.bind_all("<Control-j>", lambda _e: self.toggle_bottom_panel() or "break")
        self.bind_all("<Control-backslash>", lambda _e: self.toggle_split_editor() or "break")
        self.bind_all("<Control-F5>", lambda _e: self.action_run_active() or "break")
        self.bind_all("<Control-Alt-r>", lambda _e: self.action_run_in_terminal() or "break")
        self.bind_all("<F5>", lambda _e: self.action_debug_start_or_continue() or "break")
        self.bind_all("<F10>", lambda _e: self.debugger.step_over() or "break")
        self.bind_all("<F11>", lambda _e: self.debugger.step_into() or "break")
        self.bind_all("<Shift-F11>", lambda _e: self.debugger.step_out() or "break")
        self.bind_all("<Shift-F6>", lambda _e: self.action_rename_symbol() or "break")
        self.bind_all("<Control-Alt-l>", lambda _e: self.action_format_code() or "break")
        self.bind_all("<Control-Alt-o>", lambda _e: self.action_organize_imports() or "break")
        self.bind_all("<Shift-Return>", lambda _e: self.action_run_selection_repl() or "break")
        self.bind_all("<Control-comma>", lambda _e: self.show_settings() or "break")

    # ------------------------------------------------------------------ Helpers
    def _with_editor(self, fn: Callable[[CodeEditor], Any]) -> None:
        ed = self.workspace.current_editor()
        if ed:
            fn(ed)

    def _editor_event(self, seq: str) -> None:
        ed = self.workspace.current_editor()
        if ed:
            ed.text.event_generate(seq)

    def set_status_message(self, msg: str) -> None:
        self.st_msg.set(msg)

    def _show_left_panel(self, name: str) -> None:
        if not self.left_sidebar_visible:
            self.h_paned.insert(0, self.left_sidebar_host, weight=0)
            self.left_sidebar_visible = True
        elif self.active_left_panel == name:
            self.toggle_left_sidebar()
            return
        for k, pnl in self.left_panels.items():
            pnl.pack_forget()
            self.left_rail_btns[k].config(bg=self.p["blue_chrome"])
        self.left_panels[name].pack(fill="both", expand=True)
        self.left_rail_btns[name].config(bg=self.p["blue_tab_active"])
        self.active_left_panel = name
        if name == "bookmarks":
            self._refresh_bookmarks_todos()

    def _show_right_panel(self, name: str) -> None:
        if not self.right_drawer_visible:
            self.h_paned.add(self.right_drawer, weight=0)
            self.right_drawer_visible = True
        elif self.right_drawer.active_name == name:
            self.toggle_right_drawer()
            return
        self.right_drawer.show_panel(name)
        for k, btn in self.right_rail_btns.items():
            btn.config(bg=self.p["blue_tab_active"] if k == name else self.p["blue_chrome"])

    def toggle_left_sidebar(self) -> None:
        if self.left_sidebar_visible:
            self.h_paned.forget(self.left_sidebar_host)
            self.left_sidebar_visible = False
        else:
            self.h_paned.insert(0, self.left_sidebar_host, weight=0)
            self.left_sidebar_visible = True

    def toggle_right_drawer(self) -> None:
        if self.right_drawer_visible:
            self.h_paned.forget(self.right_drawer)
            self.right_drawer_visible = False
        else:
            self.h_paned.add(self.right_drawer, weight=0)
            self.right_drawer_visible = True

    def toggle_bottom_panel(self) -> None:
        if self.bottom_visible:
            self.v_paned.forget(self.bottom_host)
            self.bottom_visible = False
        else:
            self.v_paned.add(self.bottom_host, weight=1)
            self.bottom_visible = True

    def toggle_split_editor(self) -> None:
        self.workspace.toggle_split()

    def toggle_minimap(self) -> None:
        self.cfg.show_minimap = not self.cfg.show_minimap
        self.cfg.save()
        self.workspace.set_minimap(self.cfg.show_minimap)

    def _change_font_size(self, delta: int) -> None:
        self.cfg.editor_font_size = max(8, min(24, self.cfg.editor_font_size + delta))
        self.cfg.save()
        self.workspace.set_font_size(self.cfg.editor_font_size)

    # ------------------------------------------------------------------ Workspace & Files
    def open_workspace(self, folder: str, restore_tabs: bool = False) -> None:
        if not folder or not os.path.isdir(folder):
            return
        self.workspace_root = str(Path(folder).resolve())
        self.cfg.add_recent_project(self.workspace_root)
        self.project_index.set_root(self.workspace_root)
        self.explorer_panel.set_root(self.workspace_root)
        self.search_panel.set_root(self.workspace_root)
        self.git_panel.set_root(self.workspace_root)
        self.right_drawer.packages.set_workspace(self.workspace_root)
        self.bottom_host.terminal_tab.set_cwd(self.workspace_root)
        self._update_branch_label()

        if restore_tabs:
            opened = 0
            for fp in self.session.get("open_files", []):
                if os.path.isfile(fp):
                    self.open_file(fp)
                    opened += 1
            active = self.session.get("active_file", "")
            if active and active in self.workspace.left_pane.tabs:
                self.workspace.left_pane.activate_tab(active)
            if opened == 0:
                self.set_status_message(f"Workspace loaded: {Path(self.workspace_root).name}")

    def new_file(self) -> None:
        self.workspace.open_file(None, initial_content="")

    def open_file_dialog(self) -> None:
        fp = filedialog.askopenfilename(
            title="Open File",
            initialdir=self.workspace_root,
            filetypes=[("Python & Code", "*.py *.pyw *.json *.md *.txt *.sql *.csv *.ipynb *.yaml *.yml *.toml"), ("All Files", "*.*")],
            parent=self,
        )
        if fp:
            self.open_file(fp)

    def open_folder_dialog(self) -> None:
        d = filedialog.askdirectory(title="Open Project Folder", initialdir=self.workspace_root, parent=self)
        if d:
            self.open_workspace(d, restore_tabs=False)

    def open_file(self, file_path: str, line: int = 1) -> None:
        if not file_path:
            return
        ed = self.workspace.open_file(file_path, line=line)
        norm = ed.file_path
        if norm in self.saved_breakpoints:
            ed.breakpoints = {int(b["line"]): b.get("condition", "") for b in self.saved_breakpoints[norm]}
        if norm in self.saved_bookmarks:
            ed.bookmarks = set(self.saved_bookmarks[norm])
        ed.git_markers = self.git_service.get_gutter_markers(self.workspace_root, norm)
        ed._redraw_gutter()
        self.cfg.add_recent_file(norm)
        self._on_tab_activated(self.workspace.active_pane, ed)

    def _ask_save_path(self) -> Optional[str]:
        return filedialog.asksaveasfilename(
            title="Save File As",
            initialdir=self.workspace_root,
            defaultextension=".py",
            filetypes=[("Python File", "*.py"), ("All Files", "*.*")],
            parent=self,
        ) or None

    def save_current_file(self) -> None:
        ed = self.workspace.current_editor()
        if not ed:
            return
        if self.cfg.format_on_save and ed._is_python_file():
            ed.replace_all_text(format_python_code(ed.get_text(), self.cfg.tab_size))
        self.workspace.active_pane.save_tab()

    def save_as_file(self) -> None:
        fp = self._ask_save_path()
        if fp:
            self.workspace.active_pane.save_tab(save_as_path=fp)

    def save_all_files(self) -> None:
        for pane in [self.workspace.left_pane, self.workspace.right_pane]:
            if pane:
                for k in list(pane.tab_order):
                    if pane.tabs[k].dirty and pane.tabs[k].file_path:
                        pane.save_tab(k)

    def _on_file_saved(self, path: str) -> None:
        self.explorer_panel.refresh()
        self.git_panel.refresh()
        self._update_branch_label()
        self._refresh_git_markers_for_active()
        self.set_status_message(f"Saved: {Path(path).name}")

    def reload_open_files_from_disk(self) -> None:
        for ed in self.workspace.all_editors():
            if ed.file_path and os.path.exists(ed.file_path) and not ed.dirty:
                ed.set_text(Path(ed.file_path).read_text(encoding="utf-8", errors="replace"), mark_clean=True)

    # ------------------------------------------------------------------ Editor Events & Diagnostics
    def _on_tab_activated(self, _pane, ed: Optional[CodeEditor]) -> None:
        if ed is None:
            self.outline_panel.update_symbols([])
            self.bottom_host.problems_tab.update_diagnostics([])
            self.st_diag.set("E: 0  W: 0")
            return
        self.outline_panel.update_symbols(ed.analysis.symbols)
        self._update_problems_from_editor(ed)
        self._update_status_from_editor(ed)

    def _on_analysis_refresh(self, ed: CodeEditor) -> None:
        if ed is self.workspace.current_editor():
            self.outline_panel.update_symbols(ed.analysis.symbols)
            self._update_problems_from_editor(ed)

    def _update_problems_from_editor(self, ed: CodeEditor) -> None:
        items: List[Tuple[str, Diagnostic]] = []
        for open_ed in self.workspace.all_editors():
            for d in open_ed.analysis.diagnostics:
                items.append((open_ed.file_path, d))
        self.bottom_host.problems_tab.update_diagnostics(items)
        errs = sum(1 for _, d in items if d.severity == "error")
        warns = sum(1 for _, d in items if d.severity == "warning")
        self.st_diag.set(f"E: {errs}  W: {warns}")

    def _update_status_from_editor(self, ed: CodeEditor) -> None:
        ln, col = ed.get_cursor_pos()
        self.st_cursor.set(f"Ln {ln}, Col {col + 1}   UTF-8")
        if ed.file_path:
            blame = self.git_service.get_line_blame(self.workspace_root, ed.file_path, ln)
            if blame:
                self.set_status_message(blame)

    def _refresh_git_markers_for_active(self) -> None:
        ed = self.workspace.current_editor()
        if ed and ed.file_path:
            ed.git_markers = self.git_service.get_gutter_markers(self.workspace_root, ed.file_path)
            ed._redraw_gutter()

    def _on_breakpoints_changed(self, ed: CodeEditor) -> None:
        if ed.file_path:
            self.saved_breakpoints[ed.file_path] = [{"line": ln, "condition": cond} for ln, cond in sorted(ed.breakpoints.items())]
            self.debugger.sync_breakpoints(self.saved_breakpoints)
        self._refresh_bookmarks_todos()

    def _refresh_bookmarks_todos(self) -> None:
        bms: List[Tuple[str, int]] = []
        bps: List[Tuple[str, int, str]] = []
        todos: List[Tuple[str, int, str, str]] = []
        for ed in self.workspace.all_editors():
            fp = ed.file_path or "Untitled.py"
            for ln in sorted(ed.bookmarks):
                bms.append((fp, ln))
            for ln, cond in sorted(ed.breakpoints.items()):
                bps.append((fp, ln, cond))
            for ln, tag, msg in ed.analysis.todos:
                todos.append((fp, ln, tag, msg))
        self.bookmarks_panel.populate(bms, bps, todos)

    # ------------------------------------------------------------------ Code Actions & Refactoring
    def action_go_to_definition(self) -> None:
        ed = self.workspace.current_editor()
        if not ed:
            return
        word = ed.get_word_at("insert")
        ln, _ = ed.get_cursor_pos()
        loc = go_to_definition(ed.get_text(), ed.file_path, ln, word, self.project_index)
        if loc:
            if loc.file_path == ed.file_path or not loc.file_path:
                ed.goto_line(loc.line, loc.col)
            else:
                self.open_file(loc.file_path, line=loc.line)
        else:
            self.set_status_message(f"No definition found for '{word}'")

    def action_find_references(self) -> None:
        ed = self.workspace.current_editor()
        if not ed:
            return
        word = ed.get_word_at("insert")
        if not word:
            return
        hits = find_references(word, ed.file_path, ed.get_text(), self.project_index)
        ReferencesDialog(self, self.p, word, hits, lambda fp, ln: self.open_file(fp, line=ln))

    def action_rename_symbol(self) -> None:
        ed = self.workspace.current_editor()
        if not ed:
            return
        old_name = ed.get_word_at("insert")
        if not old_name:
            messagebox.showinfo("Rename Symbol", "Place cursor on a symbol to rename.", parent=self)
            return
        new_name = simpledialog.askstring("Rename Symbol (Project-Wide)", f"Rename '{old_name}' to:", initialvalue=old_name, parent=self)
        if not new_name:
            return
        err, previews = rename_symbol_preview(old_name, new_name.strip(), ed.file_path, ed.get_text(), self.project_index, project_wide=True)
        if err:
            messagebox.showwarning("Rename Error", err, parent=self)
            return
        if not previews:
            messagebox.showinfo("Rename Symbol", "No references found to rename.", parent=self)
            return

        def _apply() -> None:
            open_map = {e.file_path: e for e in self.workspace.all_editors() if e.file_path}
            for pv in previews:
                if pv.file_path in open_map:
                    open_map[pv.file_path].replace_all_text(pv.new_text)
                elif pv.file_path == ed.file_path:
                    ed.replace_all_text(pv.new_text)
                else:
                    Path(pv.file_path).write_text(pv.new_text, encoding="utf-8")
            self.project_index.rebuild()
            self.set_status_message(f"Renamed '{old_name}' -> '{new_name}' across {len(previews)} file(s).")

        RefactorPreviewDialog(self, self.p, f"Rename '{old_name}' -> '{new_name}'", previews, _apply)

    def action_extract_function(self) -> None:
        ed = self.workspace.current_editor()
        if not ed:
            return
        try:
            s_ln = int(ed.text.index("sel.first").split(".")[0])
            e_ln = int(ed.text.index("sel.last").split(".")[0])
        except tk.TclError:
            messagebox.showinfo("Extract Function", "Select one or more statements in the editor first.", parent=self)
            return
        fname = simpledialog.askstring("Extract Function", "New function name:", initialvalue="extracted_helper", parent=self)
        if not fname:
            return
        err, updated = extract_function(ed.get_text(), s_ln, e_ln, fname.strip())
        if err:
            messagebox.showwarning("Extract Function", err, parent=self)
        else:
            ed.replace_all_text(updated)
            self.set_status_message(f"Extracted function '{fname}'.")

    def action_extract_variable(self) -> None:
        ed = self.workspace.current_editor()
        if not ed:
            return
        try:
            s = ed.text.index("sel.first")
            e = ed.text.index("sel.last")
        except tk.TclError:
            messagebox.showinfo("Extract Variable", "Select an inline expression first.", parent=self)
            return
        ln1, c1 = map(int, s.split("."))
        ln2, c2 = map(int, e.split("."))
        if ln1 != ln2:
            messagebox.showwarning("Extract Variable", "Select a single-line expression.", parent=self)
            return
        vname = simpledialog.askstring("Extract Variable", "Variable name:", initialvalue="extracted_val", parent=self)
        if not vname:
            return
        err, updated = extract_variable(ed.get_text(), ln1, c1, c2, vname.strip())
        if err:
            messagebox.showwarning("Extract Variable", err, parent=self)
        else:
            ed.replace_all_text(updated)

    def action_format_code(self) -> None:
        ed = self.workspace.current_editor()
        if ed and ed._is_python_file():
            formatted = format_python_code(ed.get_text(), self.cfg.tab_size)
            if formatted != ed.get_text():
                ed.replace_all_text(formatted)
                self.set_status_message("Formatted Python code (PEP 8).")

    def action_organize_imports(self) -> None:
        ed = self.workspace.current_editor()
        if ed and ed._is_python_file():
            updated = organize_imports(ed.get_text(), self.project_index.get_workspace_top_modules())
            if updated != ed.get_text():
                ed.replace_all_text(updated)
                self.set_status_message("Organized imports.")

    def action_quick_fix(self) -> None:
        ed = self.workspace.current_editor()
        if not ed:
            return
        diag = ed.get_line_diagnostic()
        if diag and diag.fix_kind:
            ed.replace_all_text(apply_quick_fix(ed.get_text(), diag))
        else:
            self.set_status_message("No automated quick fix available on current line.")

    def _apply_diag_fix_for_file(self, fp: str, diag: Diagnostic) -> None:
        if not diag.fix_kind:
            return
        for ed in self.workspace.all_editors():
            if ed.file_path == fp:
                ed.replace_all_text(apply_quick_fix(ed.get_text(), diag))
                return

    def action_generate_docstring(self) -> None:
        ed = self.workspace.current_editor()
        if not ed:
            return
        ln, _ = ed.get_cursor_pos()
        err, updated = SmartAssistant.generate_docstring(ed.get_text(), ln)
        if err:
            messagebox.showinfo("Generate Docstring", err, parent=self)
        else:
            ed.replace_all_text(updated)
            self.set_status_message("Generated Google docstring.")

    def action_generate_unit_tests(self) -> None:
        ed = self.workspace.current_editor()
        if not ed:
            return
        mod = Path(ed.file_path).stem if ed.file_path else "my_module"
        tests = SmartAssistant.generate_unit_tests(ed.get_text(), mod)
        self.workspace.open_file(None, initial_content=tests)

    def action_explain_active(self) -> None:
        self._show_right_panel("assistant")
        self.right_drawer.assistant.explain_active()

    # ------------------------------------------------------------------ Run, Debug, Profile, Test
    def _ensure_saved_for_exec(self) -> Optional[str]:
        ed = self.workspace.current_editor()
        if not ed:
            return None
        if ed.dirty or not ed.file_path:
            if not self.workspace.active_pane.save_tab():
                return None
        return ed.file_path

    def action_run_active(self) -> None:
        fp = self._ensure_saved_for_exec()
        if fp:
            self.run_specific_file(fp)

    def action_run_in_terminal(self) -> None:
        fp = self._ensure_saved_for_exec()
        if not fp:
            return
        if not self.bottom_visible:
            self.toggle_bottom_panel()
        term = self.bottom_host.terminal_tab
        self.bottom_host.focus_tab(term)
        term.run_command(f'& "{self.cfg.python_interpreter}" "{fp}"')

    def run_specific_file(self, fp: str) -> None:
        if not self.bottom_visible:
            self.toggle_bottom_panel()
        out = self.bottom_host.output_tab
        self.bottom_host.focus_tab(out)
        out.clear()
        out.set_status(f"Running {Path(fp).name}...")
        out.append(f"[{self.cfg.python_interpreter}] {fp}\n", "info")

        self.script_runner.run(
            self.cfg.python_interpreter,
            fp,
            self.workspace_root,
            lambda stream, txt: out.enqueue(txt, stream),
            lambda code, elapsed: out.enqueue_exit(code, elapsed),
        )

    def action_stop_run(self) -> None:
        self.script_runner.stop()
        self.bottom_host.output_tab.set_status("Stopped")

    def _send_stdin_to_active(self, text: str) -> None:
        if self.script_runner.running:
            self.script_runner.send_stdin(text)
        elif self.debugger.running:
            self.debugger.send_stdin(text)

    def action_debug_start_or_continue(self) -> None:
        if self.debugger.running:
            if self.debugger.paused:
                self.debugger.continue_exec()
            return
        fp = self._ensure_saved_for_exec()
        if not fp:
            return
        if not self.bottom_visible:
            self.toggle_bottom_panel()
        self.bottom_host.focus_tab(self.bottom_host.debugger_tab)
        self.bottom_host.output_tab.clear()
        # Collect live breakpoints from all open tabs
        for ed in self.workspace.all_editors():
            if ed.file_path:
                self.saved_breakpoints[ed.file_path] = [{"line": ln, "condition": cond} for ln, cond in sorted(ed.breakpoints.items())]
        self.debugger.start(self.cfg.python_interpreter, fp, self.workspace_root, self.saved_breakpoints)

    def action_stop_debug(self) -> None:
        self.debugger.stop()
        for ed in self.workspace.all_editors():
            ed.set_debug_line(None)

    def action_stop_all(self) -> None:
        self.action_stop_run()
        self.action_stop_debug()

    def _poll_debugger_events(self) -> None:
        try:
            while True:
                evt = self.dbg_queue.get_nowait()
                kind = evt.get("event")
                if kind == "output":
                    self.bottom_host.output_tab.append(evt.get("text", ""), evt.get("stream", "stdout"))
                else:
                    self.bottom_host.debugger_tab.handle_event(evt)
                    if kind == "stopped":
                        fp = evt.get("file", "")
                        ln = evt.get("line", 1)
                        if fp and os.path.exists(fp):
                            self.open_file(fp, line=ln)
                            for ed in self.workspace.all_editors():
                                is_same = bool(ed.file_path) and os.path.exists(ed.file_path) and Path(ed.file_path).resolve() == Path(fp).resolve()
                                ed.set_debug_line(ln if is_same else None)
                    elif kind in ("resumed", "exited"):
                        for ed in self.workspace.all_editors():
                            ed.set_debug_line(None)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self._after_ids["dbg"] = self.after(40, self._poll_debugger_events)

    def action_profile_active(self) -> None:
        fp = self._ensure_saved_for_exec()
        if not fp:
            return
        if not self.bottom_visible:
            self.toggle_bottom_panel()
        self.bottom_host.focus_tab(self.bottom_host.profiler_tab)
        self.set_status_message(f"Profiling {Path(fp).name}...")

        def _worker() -> None:
            ok, out, rows, elapsed = run_cprofile(self.cfg.python_interpreter, fp, self.workspace_root)
            def _ui() -> None:
                self.bottom_host.profiler_tab.show_results(rows, elapsed)
                if out:
                    self.bottom_host.output_tab.append(out, "stdout" if ok else "stderr")
                self.set_status_message(f"Profile complete ({elapsed:.2f}s)")
            self._ui_q.put(_ui)

        threading.Thread(target=_worker, daemon=True).start()

    def action_run_all_tests(self) -> None:
        self.save_all_files()
        if not self.bottom_visible:
            self.toggle_bottom_panel()
        self.bottom_host.focus_tab(self.bottom_host.tests_tab)
        self.set_status_message("Running workspace unit tests...")

        def _worker() -> None:
            items, raw = run_unittest_suite(self.cfg.python_interpreter, self.workspace_root, "test*.py")
            self._ui_q.put(lambda: [self.bottom_host.tests_tab.show_results(items, raw), self.set_status_message("Tests completed.")])

        threading.Thread(target=_worker, daemon=True).start()

    def action_run_file_tests(self) -> None:
        fp = self._ensure_saved_for_exec()
        if not fp:
            return
        if not self.bottom_visible:
            self.toggle_bottom_panel()
        self.bottom_host.focus_tab(self.bottom_host.tests_tab)
        p = Path(fp)

        def _worker() -> None:
            items, raw = run_unittest_suite(self.cfg.python_interpreter, str(p.parent), p.name)
            self._ui_q.put(lambda: self.bottom_host.tests_tab.show_results(items, raw))

        threading.Thread(target=_worker, daemon=True).start()

    def action_run_selection_repl(self) -> None:
        ed = self.workspace.current_editor()
        if not ed:
            return
        try:
            code_txt = ed.text.get("sel.first", "sel.last")
        except tk.TclError:
            ln, _ = ed.get_cursor_pos()
            code_txt = ed.text.get(f"{ln}.0", f"{ln}.end")
        if code_txt.strip():
            if not self.bottom_visible:
                self.toggle_bottom_panel()
            self.bottom_host.focus_tab(self.bottom_host.repl_tab)
            self.bottom_host.repl_tab.execute(code_txt)

    # ------------------------------------------------------------------ Dialogs & Viewers
    def show_command_palette(self) -> None:
        commands = [
            ("File: New Python File", "Ctrl+N", self.new_file),
            ("File: New Project Wizard", "", self.show_new_project_wizard),
            ("File: Open File", "Ctrl+O", self.open_file_dialog),
            ("File: Open Folder / Workspace", "", self.open_folder_dialog),
            ("File: Save", "Ctrl+S", self.save_current_file),
            ("File: Local History & Restore", "", self.show_local_history_current),
            ("View: Quick Open File", "Ctrl+P", self.show_quick_open),
            ("View: Toggle Split Editor", "Ctrl+\\", self.toggle_split_editor),
            ("View: Toggle Minimap", "", self.toggle_minimap),
            ("Code: Go to Definition", "F12", self.action_go_to_definition),
            ("Code: Find All References", "Shift+F12", self.action_find_references),
            ("Code: Format Python Code (PEP 8)", "Ctrl+Alt+L", self.action_format_code),
            ("Code: Organize Imports", "Ctrl+Alt+O", self.action_organize_imports),
            ("Code: Apply Quick Fix", "Alt+Enter", self.action_quick_fix),
            ("Refactor: Rename Symbol Across Project", "Shift+F6", self.action_rename_symbol),
            ("Refactor: Extract Function", "", self.action_extract_function),
            ("Refactor: Extract Variable", "", self.action_extract_variable),
            ("Assistant: Explain Active Code", "", self.action_explain_active),
            ("Assistant: Generate Docstring", "", self.action_generate_docstring),
            ("Assistant: Generate Unit Tests", "", self.action_generate_unit_tests),
            ("Run: Run Active Python File", "Ctrl+F5", self.action_run_active),
            ("Run: Run Active File in Terminal", "Ctrl+Alt+R", self.action_run_in_terminal),
            ("Run: Profile Script (cProfile)", "", self.action_profile_active),
            ("Run: Run All Workspace Tests", "", self.action_run_all_tests),
            ("Debug: Start / Continue Debugging", "F5", self.action_debug_start_or_continue),
            ("Tools: Snippet Studio (Manage Snippets)", "", self.show_snippet_studio),
            ("Tools: Open SQLite Database Explorer", "", lambda: self._show_right_panel("database")),
            ("Tools: Open REST / HTTP API Client", "", lambda: self._show_right_panel("api")),
            ("Tools: Python Environments & Pip Manager", "", lambda: self._show_right_panel("packages")),
            ("Tools: Preview Markdown File", "", self.action_preview_active_markdown),
            ("Tools: View CSV / JSON Data Table", "", self.action_view_active_table),
            ("Preferences: Settings & Theme", "Ctrl+,", self.show_settings),
            *[("Theme: " + tn, "", lambda t=tn: self.switch_theme(t)) for tn in THEMES],
            ("Help: Keyboard Shortcuts", "", lambda: ShortcutsDialog(self, self.p)),
        ]
        CommandPaletteDialog(self, self.p, commands)

    def show_quick_open(self) -> None:
        QuickOpenDialog(self, self.p, self.workspace_root, lambda fp: self.open_file(fp))

    def show_local_history_current(self) -> None:
        ed = self.workspace.current_editor()
        if ed and ed.file_path:
            self._show_local_history_for_path(ed.file_path)

    def _show_local_history_for_path(self, fp: str) -> None:
        ed = self.workspace.current_editor()
        cur = ed.get_text() if ed and ed.file_path == fp else Path(fp).read_text(encoding="utf-8", errors="replace")
        LocalHistoryDialog(self, self.p, fp, cur, lambda restored: ed.replace_all_text(restored) if ed else None)

    def show_settings(self) -> None:
        SettingsDialog(self, self.p, self.cfg, self._apply_updated_settings)

    def show_snippet_studio(self) -> None:
        def _refresh_all() -> None:
            self.snippets_panel.refresh()
            for ed in self.workspace.all_editors():
                ed.refresh_snippets()

        SnippetManagerDialog(
            self,
            self.p,
            on_insert=lambda raw: self._with_editor(lambda ed: ed.insert_snippet(raw)),
            on_changed=_refresh_all,
        )

    def switch_theme(self, theme_name: str) -> None:
        if theme_name not in THEMES:
            return
        self.cfg.theme = theme_name
        self.cfg.save()
        self._apply_updated_settings()

    def _apply_updated_settings(self) -> None:
        old_p = self.p
        new_p = get_theme(self.cfg.theme)
        self.p = new_p
        apply_ttk_theme(self, new_p, self.cfg.ui_font_size)
        retheme_widget_tree(self, old_p, new_p)
        self.workspace.set_font_size(self.cfg.editor_font_size)
        self.workspace.set_minimap(self.cfg.show_minimap)
        for pane in [self.workspace.left_pane, self.workspace.right_pane]:
            if pane:
                pane.show_error_lens = self.cfg.show_error_lens
                for ed in pane.tabs.values():
                    ed.tab_size = self.cfg.tab_size
                    ed.auto_close_brackets = self.cfg.auto_close_brackets
                    ed.set_word_wrap(self.cfg.word_wrap)
        self.set_status_message(f"Theme applied: {self.cfg.theme}")

    def show_new_project_wizard(self) -> None:
        NewProjectDialog(self, self.p, lambda proj: self.open_workspace(proj, restore_tabs=False))

    def _open_db_file(self, path: str) -> None:
        self._show_right_panel("database")
        self.right_drawer.database.open_db(path)

    def _open_markdown_file(self, path: str) -> None:
        txt = Path(path).read_text(encoding="utf-8", errors="replace")
        MarkdownPreviewWindow(self, Path(path).name, txt, self.p)

    def action_preview_active_markdown(self) -> None:
        ed = self.workspace.current_editor()
        if ed:
            name = Path(ed.file_path).name if ed.file_path else "Markdown"
            MarkdownPreviewWindow(self, name, ed.get_text(), self.p)

    def action_view_active_table(self) -> None:
        ed = self.workspace.current_editor()
        if ed and ed.file_path:
            DataViewerWindow(self, ed.file_path, self.p)

    def _get_selection_or_buffer(self) -> str:
        ed = self.workspace.current_editor()
        if not ed:
            return ""
        try:
            return ed.text.get("sel.first", "sel.last")
        except tk.TclError:
            return ed.get_text()

    def _update_branch_label(self) -> None:
        br = self.git_service.get_branch(self.workspace_root)
        self.st_branch.set(f"Git: {br}")

    def _update_interpreter_label(self) -> None:
        self.st_interp.set(f"Python ({Path(self.cfg.python_interpreter).parent.parent.name})")

    def _poll_system_metrics(self) -> None:
        try:
            cpu = psutil.cpu_percent(interval=None)
            ram = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
            self.st_sys.set(f"CPU: {cpu:.0f}%  RAM: {ram:.0f} MB")
        except Exception:
            pass
        if self.winfo_exists():
            self._after_ids["sys"] = self.after(2500, self._poll_system_metrics)

    def _on_close(self) -> None:
        # Prompt unsaved changes across both split panes
        for pane in [self.workspace.left_pane, self.workspace.right_pane]:
            if not pane:
                continue
            for key, ed in list(pane.tabs.items()):
                if ed.dirty:
                    name = Path(ed.file_path).name if ed.file_path else "Untitled.py"
                    ans = messagebox.askyesnocancel("Exit Anmol Python Studio", f"Save changes to '{name}' before exiting?", parent=self)
                    if ans is None:
                        return
                    if ans is True:
                        if not pane.save_tab(key):
                            return

        open_files = [e.file_path for e in self.workspace.left_pane.tabs.values() if e.file_path]
        cur = self.workspace.left_pane.current_editor()
        for ed in self.workspace.all_editors():
            if ed.file_path:
                self.saved_breakpoints[ed.file_path] = [{"line": ln, "condition": cond} for ln, cond in sorted(ed.breakpoints.items())]
                self.saved_bookmarks[ed.file_path] = sorted(ed.bookmarks)

        save_session({
            "workspace": self.workspace_root,
            "open_files": open_files,
            "active_file": cur.file_path if cur and cur.file_path else "",
            "breakpoints": self.saved_breakpoints,
            "bookmarks": self.saved_bookmarks,
            "watches": self.bottom_host.debugger_tab.watches,
        })
        self.action_stop_all()
        self.bottom_host.terminal_tab.shutdown()
        self.destroy()

    def destroy(self) -> None:
        for aid in list(getattr(self, "_after_ids", {}).values()):
            try:
                self.after_cancel(aid)
            except Exception:
                pass
        try:
            self.action_stop_all()
            self.bottom_host.terminal_tab.shutdown()
        except Exception:
            pass
        super().destroy()
