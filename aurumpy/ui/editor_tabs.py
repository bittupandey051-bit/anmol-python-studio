"""Multi-tab and Dual Split-Pane editor workspace with breadcrumbs, Error Lens bar, and Local History."""

from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable, Dict, List, Optional

from ..config import save_local_history
from ..core.analyzer import apply_quick_fix
from ..core.intellisense import ProjectIndex
from ..theme import PALETTE, get_fonts
from .editor_widget import CodeEditor


class EditorPane(tk.Frame):
    """Single tabbed editor pane with Blue/Gold tab strip, Breadcrumbs, and inline Error Lens bar."""

    def __init__(
        self,
        master: tk.Widget,
        pane_id: int,
        palette: Dict[str, str],
        project_index: ProjectIndex,
        on_focus_pane: Callable[["EditorPane"], None],
        callbacks: Dict[str, Callable[..., Any]],
        editor_font_size: int = 11,
        show_minimap: bool = True,
        show_error_lens: bool = True,
    ) -> None:
        super().__init__(master, bg=palette["bg_white"], highlightbackground=palette["gold_border"], highlightthickness=1)
        self.pane_id = pane_id
        self.p = palette
        self.fonts = get_fonts()
        self.project_index = project_index
        self.on_focus_pane = on_focus_pane
        self.cb = callbacks
        self.editor_font_size = editor_font_size
        self.show_minimap = show_minimap
        self.show_error_lens = show_error_lens

        self.tabs: Dict[str, CodeEditor] = {}  # key -> CodeEditor
        self.tab_order: List[str] = []
        self.active_key: Optional[str] = None
        self._untitled_counter = 1

        self._build_ui()

    def _build_ui(self) -> None:
        # Blue Tab Bar
        self.tab_bar = tk.Frame(self, bg=self.p["blue_chrome"], height=32)
        self.tab_bar.pack(side="top", fill="x")
        self.tab_scroll_frame = tk.Frame(self.tab_bar, bg=self.p["blue_chrome"])
        self.tab_scroll_frame.pack(side="left", fill="x", expand=True)

        # Breadcrumb Bar (Soft Blue with Black text)
        self.breadcrumb_bar = tk.Frame(self, bg=self.p["blue_soft"], height=22)
        self.breadcrumb_bar.pack(side="top", fill="x")
        self.breadcrumb_label = tk.Label(
            self.breadcrumb_bar,
            text="No file open",
            anchor="w",
            bg=self.p["blue_soft"],
            fg=self.p["fg_black"],
            font=self.fonts["ui_small"],
            padx=8,
        )
        self.breadcrumb_label.pack(side="left", fill="x", expand=True)

        # Error Lens Bar (hidden unless diagnostic exists on current line)
        self.error_lens_bar = tk.Frame(self, bg=self.p["diag_warn_bg"])
        self.error_lens_label = tk.Label(
            self.error_lens_bar,
            text="",
            anchor="w",
            bg=self.p["diag_warn_bg"],
            fg=self.p["fg_black"],
            font=self.fonts["ui_small_bold"],
            padx=8,
            pady=2,
        )
        self.error_lens_label.pack(side="left", fill="x", expand=True)
        self.quick_fix_btn = ttk.Button(
            self.error_lens_bar,
            text="Quick Fix",
            style="Gold.TButton",
            command=self._apply_current_quick_fix,
        )

        # Stack container holding active CodeEditor + empty welcome frame
        self.editor_host = tk.Frame(self, bg=self.p["bg_white"])
        self.editor_host.pack(fill="both", expand=True)

        self.welcome = tk.Frame(self.editor_host, bg=self.p["bg_white"])
        self._build_welcome()
        self.welcome.pack(fill="both", expand=True)

    def _build_welcome(self) -> None:
        card = tk.Frame(
            self.welcome,
            bg=self.p["bg_gold_light"],
            highlightbackground=self.p["gold_border"],
            highlightthickness=2,
            padx=28,
            pady=24,
        )
        card.place(relx=0.5, rely=0.48, anchor="center")
        tk.Label(card, text="Anmol Python Studio", bg=self.p["bg_gold_light"], fg=self.p["fg_black"], font=("Segoe UI", 20, "bold")).pack(pady=(0, 4))
        tk.Label(
            card,
            text="Professional Python Development Suite — VS Code Light Modern Edition",
            bg=self.p["bg_gold_light"],
            fg=self.p["fg_charcoal"],
            font=self.fonts["ui"],
        ).pack(pady=(0, 14))
        btns = tk.Frame(card, bg=self.p["bg_gold_light"])
        btns.pack(pady=6)
        ttk.Button(btns, text="New Python File (Ctrl+N)", command=lambda: self.cb.get("new_file", lambda: None)()).pack(side="left", padx=4)
        ttk.Button(btns, text="Open Folder (Ctrl+K Ctrl+O)", command=lambda: self.cb.get("open_folder", lambda: None)()).pack(side="left", padx=4)
        ttk.Button(btns, text="Command Palette (Ctrl+Shift+P)", style="Gold.TButton", command=lambda: self.cb.get("command_palette", lambda: None)()).pack(side="left", padx=4)

        tips = (
            "Quick Shortcuts:\n"
            "• Ctrl+P: Quick Open File   • Ctrl+Shift+P: Command Palette   • F5: Visual Debugger\n"
            "• Ctrl+F5: Run Script      • F12: Go to Definition           • Shift+F6: Rename Symbol\n"
            "• Ctrl+Alt+L: Format PEP8  • Ctrl+Alt+O: Organize Imports    • Ctrl+Space: IntelliSense"
        )
        tk.Label(card, text=tips, justify="left", bg=self.p["bg_gold_medium"], fg=self.p["fg_black"], font=self.fonts["ui_small"], padx=12, pady=8).pack(pady=(12, 0), fill="x")

    def open_file(self, file_path: Optional[str] = None, initial_content: Optional[str] = None, line: int = 1) -> CodeEditor:
        self.on_focus_pane(self)
        if file_path:
            key = str(Path(file_path).resolve()) if os.path.exists(file_path) else file_path
        else:
            key = f"untitled:{self.pane_id}:{self._untitled_counter}"
            self._untitled_counter += 1

        if key in self.tabs:
            self.activate_tab(key)
            ed = self.tabs[key]
            if line > 1:
                ed.goto_line(line)
            return ed

        content = initial_content if initial_content is not None else ""
        if file_path and initial_content is None and Path(key).exists():
            content = Path(key).read_text(encoding="utf-8", errors="replace")

        ed_callbacks = {
            **self.cb,
            "on_dirty_change": lambda _ed: self._on_editor_dirty(key),
            "on_cursor_change": lambda _ed: self._on_editor_cursor(key),
            "on_analysis_done": lambda _ed: self._on_editor_analysis(key),
            "quick_fix": self._apply_current_quick_fix,
        }
        ed = CodeEditor(
            self.editor_host,
            file_path=key if not key.startswith("untitled:") else "",
            palette=self.p,
            project_index=self.project_index,
            editor_font_size=self.editor_font_size,
            show_minimap=self.show_minimap,
            show_error_lens=self.show_error_lens,
            callbacks=ed_callbacks,
        )
        ed.text.bind("<FocusIn>", lambda _e: self.on_focus_pane(self), add="+")
        ed.set_text(content, mark_clean=(initial_content is None))

        self.tabs[key] = ed
        self.tab_order.append(key)
        self.activate_tab(key)
        if line > 1:
            ed.goto_line(line)
        return ed

    def activate_tab(self, key: str) -> None:
        if key not in self.tabs:
            return
        self.welcome.pack_forget()
        if self.active_key and self.active_key in self.tabs:
            self.tabs[self.active_key].pack_forget()
        self.active_key = key
        ed = self.tabs[key]
        ed.pack(fill="both", expand=True)
        ed.text.focus_set()
        self._render_tabs()
        self._update_breadcrumbs(ed)
        self._update_error_lens(ed)
        if "on_tab_activated" in self.cb:
            self.cb["on_tab_activated"](self, ed)

    def current_editor(self) -> Optional[CodeEditor]:
        if self.active_key and self.active_key in self.tabs:
            return self.tabs[self.active_key]
        return None

    def close_tab(self, key: str) -> Optional[str]:
        if key not in self.tabs:
            return None
        ed = self.tabs[key]
        if ed.dirty:
            name = Path(ed.file_path).name if ed.file_path else "Untitled"
            ans = messagebox.askyesnocancel("Unsaved Changes", f"Save changes to '{name}' before closing?", parent=self)
            if ans is None:
                return None
            if ans is True:
                if not self.save_tab(key):
                    return None

        closed_path = ed.file_path
        idx = self.tab_order.index(key)
        self.tab_order.remove(key)
        ed.destroy()
        del self.tabs[key]

        if self.tab_order:
            nxt = self.tab_order[min(idx, len(self.tab_order) - 1)]
            self.activate_tab(nxt)
        else:
            self.active_key = None
            self.breadcrumb_label.config(text="No file open")
            self.error_lens_bar.pack_forget()
            self.welcome.pack(fill="both", expand=True)
            self._render_tabs()
            if "on_tab_activated" in self.cb:
                self.cb["on_tab_activated"](self, None)
        return closed_path

    def save_tab(self, key: Optional[str] = None, save_as_path: Optional[str] = None) -> bool:
        k = key or self.active_key
        if not k or k not in self.tabs:
            return False
        ed = self.tabs[k]
        target = save_as_path or ed.file_path
        if not target:
            if "ask_save_path" in self.cb:
                target = self.cb["ask_save_path"]()
            if not target:
                return False

        target = str(Path(target).resolve())
        content = ed.get_text()
        Path(target).write_text(content, encoding="utf-8")
        save_local_history(target, content)
        ed.dirty = False
        ed.text.edit_modified(False)

        if target != k:
            old_idx = self.tab_order.index(k)
            self.tab_order[old_idx] = target
            self.tabs[target] = self.tabs.pop(k)
            ed.file_path = target
            if self.active_key == k:
                self.active_key = target

        self.project_index.index_file(target, content)
        self._render_tabs()
        self._update_breadcrumbs(ed)
        if "on_file_saved" in self.cb:
            self.cb["on_file_saved"](target)
        return True

    def _render_tabs(self) -> None:
        for w in self.tab_scroll_frame.winfo_children():
            w.destroy()
        for key in self.tab_order:
            ed = self.tabs[key]
            name = Path(ed.file_path).name if ed.file_path else "Untitled.py"
            if ed.dirty:
                name += " ●"
            is_active = key == self.active_key
            bg = self.p["blue_tab_active"] if is_active else self.p["bg_gold_medium"]
            border = self.p["blue_border"] if is_active else self.p["gold_border"]

            tab = tk.Frame(self.tab_scroll_frame, bg=bg, highlightbackground=border, highlightthickness=1)
            tab.pack(side="left", padx=(2, 0), pady=(3, 0))

            lbl = tk.Label(
                tab,
                text=name,
                bg=bg,
                fg=self.p["fg_black"],
                font=self.fonts["ui_small_bold"] if is_active else self.fonts["ui_small"],
                padx=9,
                pady=4,
                cursor="hand2",
            )
            lbl.pack(side="left")
            lbl.bind("<Button-1>", lambda _e, k=key: self.activate_tab(k))
            lbl.bind("<Button-2>", lambda _e, k=key: self.close_tab(k))
            lbl.bind("<Button-3>", lambda e, k=key: self._tab_context_menu(e, k))

            close_lbl = tk.Label(tab, text="×", bg=bg, fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], padx=5, cursor="hand2")
            close_lbl.pack(side="left")
            close_lbl.bind("<Button-1>", lambda _e, k=key: self.close_tab(k))

    def _tab_context_menu(self, event: tk.Event, key: str) -> None:
        ed = self.tabs.get(key)
        if not ed:
            return
        m = tk.Menu(self, tearoff=0, bg=self.p["bg_gold_light"], fg=self.p["fg_black"], activebackground=self.p["blue_tab_active"], activeforeground=self.p["fg_black"])
        m.add_command(label="Close Tab", command=lambda: self.close_tab(key))
        m.add_command(label="Close Other Tabs", command=lambda: [self.close_tab(k) for k in list(self.tab_order) if k != key])
        if ed.file_path:
            m.add_separator()
            m.add_command(label="Open in Split Pane", command=lambda: self.cb.get("open_in_split", lambda _p: None)(ed.file_path))
            m.add_command(label="Local History & Restore...", command=lambda: self.cb.get("show_local_history", lambda _p: None)(ed.file_path))
            m.add_command(label="Copy File Path", command=lambda: self._copy_path(ed.file_path))
        m.tk_popup(event.x_root, event.y_root)

    def _copy_path(self, path: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(path)

    def _on_editor_dirty(self, key: str) -> None:
        self._render_tabs()

    def _on_editor_cursor(self, key: str) -> None:
        if key == self.active_key and key in self.tabs:
            ed = self.tabs[key]
            self._update_breadcrumbs(ed)
            self._update_error_lens(ed)
            if "on_status_update" in self.cb:
                self.cb["on_status_update"](ed)

    def _on_editor_analysis(self, key: str) -> None:
        if key == self.active_key and key in self.tabs:
            ed = self.tabs[key]
            self._update_breadcrumbs(ed)
            self._update_error_lens(ed)
            if "on_analysis_refresh" in self.cb:
                self.cb["on_analysis_refresh"](ed)

    def _update_breadcrumbs(self, ed: CodeEditor) -> None:
        name = Path(ed.file_path).name if ed.file_path else "Untitled.py"
        crumbs = [name] + ed.get_current_breadcrumbs()
        self.breadcrumb_label.config(text="  ›  ".join(crumbs))

    def _update_error_lens(self, ed: CodeEditor) -> None:
        if not self.show_error_lens:
            self.error_lens_bar.pack_forget()
            return
        diag = ed.get_line_diagnostic()
        if diag:
            bg = self.p["diag_error_bg"] if diag.severity == "error" else (self.p["diag_warn_bg"] if diag.severity == "warning" else self.p["diag_info_bg"])
            self.error_lens_bar.config(bg=bg)
            self.error_lens_label.config(bg=bg, text=f"● [{diag.code}] Line {diag.line}: {diag.message}")
            if diag.fix_kind:
                self.quick_fix_btn.pack(side="right", padx=6, pady=2)
            else:
                self.quick_fix_btn.pack_forget()
            if not self.error_lens_bar.winfo_ismapped():
                self.error_lens_bar.pack(side="top", fill="x", before=self.editor_host)
        else:
            self.error_lens_bar.pack_forget()

    def _apply_current_quick_fix(self) -> None:
        ed = self.current_editor()
        if not ed:
            return
        diag = ed.get_line_diagnostic()
        if not diag or not diag.fix_kind:
            return
        fixed = apply_quick_fix(ed.get_text(), diag)
        if fixed != ed.get_text():
            ed.replace_all_text(fixed)


class EditorWorkspace(tk.Frame):
    """Manages primary and optional side-by-side split EditorPanes."""

    def __init__(
        self,
        master: tk.Widget,
        palette: Dict[str, str],
        project_index: ProjectIndex,
        callbacks: Dict[str, Callable[..., Any]],
        editor_font_size: int = 11,
        show_minimap: bool = True,
        show_error_lens: bool = True,
    ) -> None:
        super().__init__(master, bg=palette["blue_chrome"])
        self.p = palette
        self.project_index = project_index
        self.cb = callbacks
        self.editor_font_size = editor_font_size
        self.show_minimap = show_minimap
        self.show_error_lens = show_error_lens
        self.closed_history: List[str] = []

        self.paned = ttk.PanedWindow(self, orient="horizontal")
        self.paned.pack(fill="both", expand=True)

        pane_callbacks = {
            **self.cb,
            "open_in_split": self.open_in_right_split,
        }
        self.left_pane = EditorPane(
            self.paned, 1, self.p, self.project_index, self._set_active_pane,
            pane_callbacks, editor_font_size, show_minimap, show_error_lens
        )
        self.right_pane: Optional[EditorPane] = None
        self.active_pane: EditorPane = self.left_pane
        self.paned.add(self.left_pane, weight=1)

    def _set_active_pane(self, pane: EditorPane) -> None:
        self.active_pane = pane

    def toggle_split(self) -> bool:
        if self.right_pane is not None:
            # Close right pane if no unsaved changes cancelled
            for k in list(self.right_pane.tab_order):
                if self.right_pane.tabs[k].dirty:
                    res = self.right_pane.close_tab(k)
                    if res is None and k in self.right_pane.tabs:
                        return True
            self.paned.forget(self.right_pane)
            self.right_pane.destroy()
            self.right_pane = None
            self.active_pane = self.left_pane
            return False

        pane_callbacks = {**self.cb, "open_in_split": self.open_in_right_split}
        self.right_pane = EditorPane(
            self.paned, 2, self.p, self.project_index, self._set_active_pane,
            pane_callbacks, self.editor_font_size, self.show_minimap, self.show_error_lens
        )
        self.paned.add(self.right_pane, weight=1)
        cur = self.left_pane.current_editor()
        if cur and cur.file_path:
            self.right_pane.open_file(cur.file_path)
        self.active_pane = self.right_pane
        return True

    def open_in_right_split(self, file_path: str, line: int = 1) -> None:
        if self.right_pane is None:
            self.toggle_split()
        assert self.right_pane is not None
        self.right_pane.open_file(file_path, line=line)

    def open_file(self, file_path: Optional[str] = None, initial_content: Optional[str] = None, line: int = 1) -> CodeEditor:
        return self.active_pane.open_file(file_path, initial_content, line=line)

    def current_editor(self) -> Optional[CodeEditor]:
        return self.active_pane.current_editor() or self.left_pane.current_editor()

    def all_editors(self) -> List[CodeEditor]:
        eds = list(self.left_pane.tabs.values())
        if self.right_pane:
            eds.extend(self.right_pane.tabs.values())
        return eds

    def close_active_tab(self) -> None:
        pane = self.active_pane
        if pane.active_key:
            closed = pane.close_tab(pane.active_key)
            if closed:
                self.closed_history.append(closed)

    def reopen_last_closed(self) -> None:
        while self.closed_history:
            fp = self.closed_history.pop()
            if os.path.exists(fp):
                self.open_file(fp)
                return

    def set_font_size(self, size: int) -> None:
        self.editor_font_size = size
        for pane in [self.left_pane, self.right_pane]:
            if pane:
                pane.editor_font_size = size
                for ed in pane.tabs.values():
                    ed.set_font_size(size)

    def set_minimap(self, visible: bool) -> None:
        self.show_minimap = visible
        for pane in [self.left_pane, self.right_pane]:
            if pane:
                pane.show_minimap = visible
                for ed in pane.tabs.values():
                    ed.set_minimap_visible(visible)
