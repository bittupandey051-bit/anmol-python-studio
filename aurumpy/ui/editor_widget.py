"""High-craft CodeEditor widget with gutter, breakpoints, folding, minimap, autocomplete, calltips, Error Lens, and Find/Replace."""

from __future__ import annotations

import re
import tkinter as tk
from tkinter import simpledialog, ttk
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from pathlib import Path
from ..config import load_snippets
from ..core.snippets import expand_snippet_body
from ..core.analyzer import (
    AnalysisResult,
    Diagnostic,
    FoldRegion,
    analyze_python,
    get_breadcrumbs,
    tokenize_generic,
    tokenize_python,
)
from ..core.intellisense import (
    CompletionItem,
    ProjectIndex,
    get_call_tip,
    get_completions,
    get_hover_doc,
)
from ..theme import PALETTE, get_fonts


AUTO_CLOSE_PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
DEDENT_WORDS = ("return", "pass", "break", "continue", "raise")


class AutocompletePopup(tk.Toplevel):
    """Floating IntelliSense popup with completions on the left and clean side description panel on the right."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], on_accept: Callable[[CompletionItem], None]) -> None:
        super().__init__(master)
        self.p = palette
        self.on_accept = on_accept
        self.items: List[CompletionItem] = []
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)

        outer = tk.Frame(self, bg=self.p["blue_border"], bd=1)
        outer.pack(fill="both", expand=True)

        body = tk.Frame(outer, bg=self.p["bg_gold_light"])
        body.pack(fill="both", expand=True, padx=1, pady=1)

        # Left: compact symbol list
        self.listbox = tk.Listbox(
            body,
            width=26,
            height=10,
            bg=self.p["bg_white"],
            fg=self.p["fg_black"],
            selectbackground=self.p["blue_tab_active"],
            selectforeground=self.p["fg_black"],
            activestyle="none",
            relief="flat",
            bd=0,
            font=("Consolas", 10),
        )
        self.listbox.pack(side="left", fill="both")
        self.listbox.bind("<<ListboxSelect>>", self._on_select)
        self.listbox.bind("<Double-Button-1>", lambda _e: self.accept_selected())

        # Crisp vertical separator
        tk.Frame(body, bg=self.p["gold_border"], width=1).pack(side="left", fill="y")

        # Right side: dedicated side description & preview panel
        side = tk.Frame(body, bg=self.p["bg_gold_light"], width=300)
        side.pack(side="right", fill="both", expand=True)
        self.side_header = tk.Label(
            side,
            text="",
            anchor="w",
            bg=self.p["blue_soft"],
            fg=self.p["fg_black"],
            font=("Consolas", 9, "bold"),
            padx=8,
            pady=4,
        )
        self.side_header.pack(fill="x")
        self.doc_panel = tk.Text(
            side,
            width=36,
            height=9,
            wrap="word",
            bg=self.p["bg_gold_light"],
            fg=self.p["fg_black"],
            font=("Segoe UI", 9),
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
            state="disabled",
            takefocus=0,
        )
        self.doc_panel.pack(fill="both", expand=True)

    def show_items(self, items: List[CompletionItem], x: int, y: int, line_height: int = 18) -> None:
        self.items = items
        self.listbox.delete(0, "end")
        badge = {"fn": "fn ", "cls": "cls", "var": "var", "mod": "mod", "kw": "kw ", "snip": "snp", "prop": "atr"}
        for it in items:
            tag = badge.get(it.kind, "   ")
            self.listbox.insert("end", f"[{tag}] {it.label}")
        if items:
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(0)
            self.listbox.activate(0)
            self._update_doc(0)
            self.update_idletasks()
            w = max(460, self.winfo_reqwidth())
            h = max(180, self.winfo_reqheight())
            sw = self.winfo_screenwidth()
            sh = self.winfo_screenheight()
            px = max(8, min(x, sw - w - 12))
            py = y if y + h <= sh - 16 else max(12, y - line_height - h - 8)
            self.geometry(f"+{px}+{py}")
            self.deiconify()
        else:
            self.hide()

    def _on_select(self, _e=None) -> None:
        sel = self.listbox.curselection()
        if sel:
            self._update_doc(sel[0])

    def _update_doc(self, idx: int) -> None:
        if 0 <= idx < len(self.items):
            it = self.items[idx]
            self.side_header.config(text=f"{it.label}  ({it.kind})")
            lines = []
            if it.detail:
                lines.append(it.detail)
            if it.doc:
                lines.append(it.doc[:420])
            self.doc_panel.config(state="normal")
            self.doc_panel.delete("1.0", "end")
            self.doc_panel.insert("1.0", "\n\n".join(lines).strip())
            self.doc_panel.config(state="disabled")

    def move(self, delta: int) -> None:
        if not self.items:
            return
        sel = self.listbox.curselection()
        cur = sel[0] if sel else 0
        nxt = max(0, min(len(self.items) - 1, cur + delta))
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(nxt)
        self.listbox.activate(nxt)
        self.listbox.see(nxt)
        self._update_doc(nxt)

    def accept_selected(self) -> bool:
        if not self.winfo_viewable() or not self.items:
            return False
        sel = self.listbox.curselection()
        idx = sel[0] if sel else 0
        if 0 <= idx < len(self.items):
            item = self.items[idx]
            self.hide()
            self.on_accept(item)
            return True
        return False

    def hide(self) -> None:
        self.withdraw()


class FloatingTip(tk.Toplevel):
    """Floating calltip and side-anchored hover documentation card."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str]) -> None:
        super().__init__(master)
        self.p = palette
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        border = tk.Frame(self, bg=self.p["blue_border"], bd=1)
        border.pack(fill="both", expand=True)
        self.label = tk.Label(
            border,
            bg=self.p["bg_gold_light"],
            fg=self.p["fg_black"],
            font=("Consolas", 9),
            justify="left",
            wraplength=360,
            padx=8,
            pady=5,
        )
        self.label.pack(fill="both", expand=True)

    def show_tip(self, text: str, x: int, y: int, place_above: bool = False, anchor_side: bool = False) -> None:
        if not text:
            self.hide()
            return
        self.label.config(text=text)
        self.update_idletasks()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()

        if anchor_side:
            px = x + 24 if x + 24 + w <= sw - 10 else max(8, x - w - 16)
            py = max(10, min(y - 6, sh - h - 12))
        elif place_above:
            px = max(8, min(x, sw - w - 12))
            py = y - h - 6 if y - h - 6 >= 10 else y + 22
        else:
            px = max(8, min(x, sw - w - 12))
            py = max(10, min(y, sh - h - 12))

        self.geometry(f"+{px}+{py}")
        self.deiconify()

    def hide(self) -> None:
        self.withdraw()


class CodeEditor(tk.Frame):
    """Full-featured code editor widget with gutter, minimap, syntax highlighting, folding, IntelliSense, and Error Lens."""

    def __init__(
        self,
        master: tk.Widget,
        file_path: str = "",
        palette: Optional[Dict[str, str]] = None,
        project_index: Optional[ProjectIndex] = None,
        editor_font_size: int = 11,
        tab_size: int = 4,
        show_minimap: bool = True,
        show_error_lens: bool = True,
        auto_close_brackets: bool = True,
        callbacks: Optional[Dict[str, Callable[..., Any]]] = None,
    ) -> None:
        super().__init__(master, bg=(palette or PALETTE)["bg_white"])
        self.p = palette or PALETTE
        self.fonts = get_fonts(editor_size=editor_font_size)
        self.file_path = file_path
        self.project_index = project_index or ProjectIndex()
        self.tab_size = tab_size
        self.show_minimap = show_minimap
        self.show_error_lens = show_error_lens
        self.auto_close_brackets = auto_close_brackets
        self.cb = callbacks or {}

        self.dirty = False
        self.analysis = AnalysisResult()
        self.breakpoints: Dict[int, str] = {}  # line -> optional condition
        self.bookmarks: Set[int] = set()
        self.git_markers: Dict[int, str] = {}
        self.folded_starts: Set[int] = set()
        self._debug_line: Optional[int] = None
        self._highlight_job: Optional[str] = None
        self._analyze_job: Optional[str] = None
        self._hover_job: Optional[str] = None
        self._snippets = load_snippets()
        self._snippet_stops: List[Tuple[str, str, int]] = []
        self._snippet_idx: int = -1

        self._build_ui()
        self._configure_tags()
        self._bind_events()

    def _build_ui(self) -> None:
        # Inline Find & Replace bar (hidden initially)
        self.find_bar = tk.Frame(self, bg=self.p["blue_soft"], bd=1, relief="solid")
        self._build_find_bar()

        # Editor body container
        self.body_frame = tk.Frame(self, bg=self.p["bg_white"])
        self.body_frame.pack(fill="both", expand=True)

        # Left golden gutter (Breakpoints | Line numbers | Git diff | Fold arrows)
        self.gutter = tk.Canvas(
            self.body_frame,
            width=72,
            bg=self.p["bg_gold_medium"],
            highlightthickness=1,
            highlightbackground=self.p["gold_border"],
            bd=0,
        )
        self.gutter.pack(side="left", fill="y")

        # Main White Text editor
        self.text = tk.Text(
            self.body_frame,
            bg=self.p["bg_white"],
            fg=self.p["fg_black"],
            insertbackground=self.p["fg_black"],
            insertwidth=2,
            selectbackground=self.p["syn_selection"],
            selectforeground=self.p["fg_black"],
            font=self.fonts["code"],
            undo=True,
            maxundo=-1,
            autoseparators=True,
            wrap="none",
            relief="flat",
            bd=0,
            padx=8,
            pady=4,
            tabs=(f"{self.tab_size * 8}",),
        )
        self.text.pack(side="left", fill="both", expand=True)

        # Right-side Golden Minimap
        self.minimap_frame = tk.Frame(self.body_frame, bg=self.p["bg_gold_minimap"], bd=0)
        self.minimap = tk.Text(
            self.minimap_frame,
            width=26,
            bg=self.p["bg_gold_minimap"],
            fg=self.p["fg_charcoal"],
            font=self.fonts["minimap"],
            wrap="none",
            relief="flat",
            bd=0,
            cursor="hand2",
            takefocus=0,
            state="disabled",
        )
        self.minimap.pack(fill="both", expand=True)
        if self.show_minimap:
            self.minimap_frame.pack(side="right", fill="y")

        self.v_scroll = ttk.Scrollbar(self.body_frame, orient="vertical", command=self._on_vscroll)
        self.v_scroll.pack(side="right", fill="y")
        self.h_scroll = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
        self.h_scroll.pack(side="bottom", fill="x")

        self.text.config(yscrollcommand=self._on_text_yscroll, xscrollcommand=self.h_scroll.set)

        # Popups
        self.ac_popup = AutocompletePopup(self, self.p, self._insert_completion)
        self.calltip = FloatingTip(self, self.p)
        self.hovertip = FloatingTip(self, self.p)

    def _build_find_bar(self) -> None:
        self.find_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        self.case_var = tk.BooleanVar(value=False)
        self.regex_var = tk.BooleanVar(value=False)
        self.word_var = tk.BooleanVar(value=False)
        self.find_status_var = tk.StringVar(value="")

        row1 = tk.Frame(self.find_bar, bg=self.p["blue_soft"])
        row1.pack(fill="x", padx=6, pady=3)
        tk.Label(row1, text="Find:", bg=self.p["blue_soft"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"]).pack(side="left")
        self.find_entry = ttk.Entry(row1, textvariable=self.find_var, width=26)
        self.find_entry.pack(side="left", padx=4)
        self.find_entry.bind("<Return>", lambda _e: self.find_next())
        self.find_entry.bind("<KeyRelease>", lambda _e: self._highlight_search())
        self.find_entry.bind("<Escape>", lambda _e: self.hide_find_bar())

        ttk.Checkbutton(row1, text="Aa", variable=self.case_var, command=self._highlight_search).pack(side="left", padx=2)
        ttk.Checkbutton(row1, text=".*", variable=self.regex_var, command=self._highlight_search).pack(side="left", padx=2)
        ttk.Checkbutton(row1, text="Word", variable=self.word_var, command=self._highlight_search).pack(side="left", padx=2)
        ttk.Button(row1, text="Prev", command=lambda: self.find_next(backwards=True), style="Tool.TButton").pack(side="left", padx=2)
        ttk.Button(row1, text="Next", command=self.find_next, style="Tool.TButton").pack(side="left", padx=2)
        tk.Label(row1, textvariable=self.find_status_var, bg=self.p["blue_soft"], fg=self.p["fg_black"], font=self.fonts["ui_small"]).pack(side="left", padx=6)
        ttk.Button(row1, text="×", width=3, command=self.hide_find_bar, style="Tool.TButton").pack(side="right")

        row2 = tk.Frame(self.find_bar, bg=self.p["blue_soft"])
        row2.pack(fill="x", padx=6, pady=(0, 3))
        tk.Label(row2, text="Replace:", bg=self.p["blue_soft"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"]).pack(side="left")
        self.replace_entry = ttk.Entry(row2, textvariable=self.replace_var, width=26)
        self.replace_entry.pack(side="left", padx=4)
        ttk.Button(row2, text="Replace", command=self.replace_one, style="Tool.TButton").pack(side="left", padx=2)
        ttk.Button(row2, text="Replace All", command=self.replace_all, style="Gold.TButton").pack(side="left", padx=2)

    def _configure_tags(self) -> None:
        t = self.text
        t.tag_configure("current_line", background=self.p["bg_gold_line"])
        t.tag_configure("debug_line", background=self.p["bg_gold_rich"])
        t.tag_configure("keyword", foreground=self.p["syn_keyword"], font=self.fonts["code_bold"])
        t.tag_configure("builtin", foreground=self.p["syn_builtin"])
        t.tag_configure("definition", foreground=self.p["syn_definition"], font=self.fonts["code_bold"])
        t.tag_configure("decorator", foreground=self.p["syn_decorator"], font=self.fonts["code_bold"])
        t.tag_configure("string", foreground=self.p["syn_string"])
        t.tag_configure("number", foreground=self.p["syn_number"])
        t.tag_configure("comment", foreground=self.p["syn_comment"], font=self.fonts["code_italic"])
        t.tag_configure("todo", background=self.p["syn_todo_bg"], foreground=self.p["fg_black"], font=self.fonts["code_bold"])
        t.tag_configure("self", foreground=self.p["syn_self"], font=self.fonts["code_italic"])
        for i in range(4):
            t.tag_configure(f"bracket_{i}", foreground=self.p[f"syn_bracket_{i}"], font=self.fonts["code_bold"])
        t.tag_configure("bracket_match", background=self.p["syn_match_bg"], foreground=self.p["fg_black"], font=self.fonts["code_bold"])
        t.tag_configure("diag_error", underline=True, underlinefg=self.p["diag_error_fg"], background=self.p["diag_error_bg"])
        t.tag_configure("diag_warning", underline=True, underlinefg=self.p["diag_warn_fg"], background=self.p["diag_warn_bg"])
        t.tag_configure("diag_info", underline=True, underlinefg=self.p["diag_info_fg"])
        t.tag_configure("search_match", background=self.p["syn_search_bg"], foreground=self.p["fg_black"])
        t.tag_configure("search_current", background=self.p["bg_gold_rich"], foreground=self.p["fg_black"])
        t.tag_configure("snippet_stop", background=self.p["bg_gold_rich"], underline=True, underlinefg=self.p["blue_border"])
        t.tag_configure("sel", background=self.p["syn_selection"], foreground=self.p["fg_black"])

        self.minimap.tag_configure("vp", background=self.p["blue_soft"])
        self.minimap.tag_configure("err", background=self.p["diag_error_bg"])

        t.tag_lower("current_line")
        t.tag_raise("sel")

    def _bind_events(self) -> None:
        t = self.text
        t.bind("<KeyRelease>", self._on_key_release)
        t.bind("<KeyPress>", self._on_key_press)
        t.bind("<ButtonRelease-1>", self._on_cursor_moved)
        t.bind("<Configure>", lambda _e: self._redraw_gutter())
        t.bind("<Motion>", self._on_mouse_move)
        t.bind("<Leave>", lambda _e: self.hovertip.hide())
        t.bind("<Button-3>", self._on_right_click)
        t.bind("<Control-Button-1>", self._on_ctrl_click)

        # Standard & Pro editing shortcuts
        t.bind("<Tab>", self._on_tab)
        t.bind("<Shift-Tab>", self._on_shift_tab)
        t.bind("<Return>", self._on_return)
        t.bind("<Up>", lambda _e: self._ac_nav(-1))
        t.bind("<Down>", lambda _e: self._ac_nav(1))
        t.bind("<Escape>", self._on_escape)
        t.bind("<Control-space>", lambda _e: self._trigger_autocomplete(force=True) or "break")
        t.bind("<Control-slash>", lambda _e: self.toggle_comment() or "break")
        t.bind("<Control-d>", lambda _e: self.duplicate_or_select_line() or "break")
        t.bind("<Alt-Up>", lambda _e: self.move_lines(-1) or "break")
        t.bind("<Alt-Down>", lambda _e: self.move_lines(1) or "break")
        t.bind("<Control-f>", lambda _e: self.show_find_bar(replace=False) or "break")
        t.bind("<Control-h>", lambda _e: self.show_find_bar(replace=True) or "break")
        t.bind("<F12>", lambda _e: self._invoke_cb("go_to_definition") or "break")
        t.bind("<Shift-F12>", lambda _e: self._invoke_cb("find_references") or "break")
        t.bind("<Control-q>", lambda _e: self._show_hover_at_cursor() or "break")
        t.bind("<Control-F2>", lambda _e: self.toggle_bookmark() or "break")
        t.bind("<F9>", lambda _e: self.toggle_breakpoint() or "break")
        t.bind("<Alt-Return>", lambda _e: self._invoke_cb("quick_fix") or "break")

        # Gutter interaction
        self.gutter.bind("<Button-1>", self._on_gutter_click)
        self.gutter.bind("<Button-3>", self._on_gutter_right_click)
        self.minimap.bind("<Button-1>", self._on_minimap_click)
        self.minimap.bind("<B1-Motion>", self._on_minimap_click)
        t.bind("<Destroy>", self._cancel_jobs)

    def _cancel_jobs(self, _e=None) -> None:
        for attr in ("_highlight_job", "_analyze_job", "_hover_job"):
            jid = getattr(self, attr, None)
            if jid:
                try:
                    self.after_cancel(jid)
                except Exception:
                    pass
                setattr(self, attr, None)

    def _invoke_cb(self, name: str, *args: Any) -> Any:
        fn = self.cb.get(name)
        return fn(*args) if fn else None

    def set_text(self, content: str, mark_clean: bool = True) -> None:
        self.text.delete("1.0", "end")
        self.text.insert("1.0", content)
        self.text.edit_reset()
        self.text.edit_modified(False)
        self.dirty = not mark_clean
        self._apply_highlighting_now()
        self._run_analysis_now()
        self._refresh_minimap()
        self._redraw_gutter()

    def get_text(self) -> str:
        return self.text.get("1.0", "end-1c")

    def replace_all_text(self, new_content: str) -> None:
        """Replace editor buffer cleanly while keeping undo history & scroll position."""
        cursor = self.text.index("insert")
        yview = self.text.yview()
        self.text.edit_separator()
        self.text.delete("1.0", "end")
        self.text.insert("1.0", new_content)
        self.text.edit_separator()
        try:
            self.text.mark_set("insert", cursor)
            self.text.yview_moveto(yview[0])
        except tk.TclError:
            pass
        self.dirty = True
        self._apply_highlighting_now()
        self._run_analysis_now()
        self._refresh_minimap()
        self._invoke_cb("on_dirty_change", self)

    def set_font_size(self, size: int) -> None:
        self.fonts = get_fonts(editor_size=size)
        self.text.config(font=self.fonts["code"])
        self._configure_tags()
        self._redraw_gutter()

    def set_word_wrap(self, wrap: bool) -> None:
        self.text.config(wrap="word" if wrap else "none")
        self._redraw_gutter()

    def set_minimap_visible(self, visible: bool) -> None:
        self.show_minimap = visible
        if visible:
            self.minimap_frame.pack(side="right", fill="y", before=self.v_scroll)
            self._refresh_minimap()
        else:
            self.minimap_frame.pack_forget()

    def _on_vscroll(self, *args: Any) -> None:
        self.text.yview(*args)
        self._redraw_gutter()
        self._update_minimap_viewport()

    def _on_text_yscroll(self, first: str, last: str) -> None:
        self.v_scroll.set(first, last)
        self._redraw_gutter()
        self._update_minimap_viewport()

    def _on_minimap_click(self, event: tk.Event) -> None:
        total_lines = max(1, int(self.text.index("end-1c").split(".")[0]))
        idx = self.minimap.index(f"@0,{event.y}")
        line = int(idx.split(".")[0])
        frac = max(0.0, min(1.0, (line - 5) / total_lines))
        self.text.yview_moveto(frac)
        self._redraw_gutter()
        self._update_minimap_viewport()

    def _refresh_minimap(self) -> None:
        if not self.show_minimap:
            return
        content = self.get_text()
        self.minimap.config(state="normal")
        self.minimap.delete("1.0", "end")
        self.minimap.insert("1.0", content)
        for d in self.analysis.diagnostics:
            if d.severity == "error":
                self.minimap.tag_add("err", f"{d.line}.0", f"{d.line}.end")
        self.minimap.config(state="disabled")
        self._update_minimap_viewport()

    def _update_minimap_viewport(self) -> None:
        if not self.show_minimap:
            return
        first, last = self.text.yview()
        total = max(1, int(self.text.index("end-1c").split(".")[0]))
        s_line = max(1, int(first * total) + 1)
        e_line = max(s_line, int(last * total) + 1)
        self.minimap.tag_remove("vp", "1.0", "end")
        self.minimap.tag_add("vp", f"{s_line}.0", f"{e_line}.end")
        self.minimap.see(f"{s_line}.0")

    def _on_key_press(self, event: tk.Event) -> Optional[str]:
        self.hovertip.hide()
        ch = event.char
        if self.auto_close_brackets and ch in AUTO_CLOSE_PAIRS:
            # Wrap selection if text is selected
            try:
                s0, s1 = self.text.index("sel.first"), self.text.index("sel.last")
                selected = self.text.get(s0, s1)
                self.text.delete(s0, s1)
                self.text.insert(s0, f"{ch}{selected}{AUTO_CLOSE_PAIRS[ch]}")
                return "break"
            except tk.TclError:
                pass
            # Skip over already-present closing quote/bracket
            next_ch = self.text.get("insert", "insert+1c")
            if ch in ('"', "'", ")", "]", "}") and next_ch == ch:
                self.text.mark_set("insert", "insert+1c")
                return "break"
            if ch in ("(", "[", "{", '"', "'"):
                self.text.insert("insert", ch + AUTO_CLOSE_PAIRS[ch])
                self.text.mark_set("insert", "insert-1c")
                self._mark_dirty()
                return "break"
        # Smart Backspace deleting empty pair
        if event.keysym == "BackSpace":
            prev_ch = self.text.get("insert-1c", "insert")
            next_ch = self.text.get("insert", "insert+1c")
            if prev_ch in AUTO_CLOSE_PAIRS and AUTO_CLOSE_PAIRS[prev_ch] == next_ch:
                self.text.delete("insert-1c", "insert+1c")
                self._mark_dirty()
                return "break"
        return None

    def _on_key_release(self, event: tk.Event) -> None:
        if event.keysym in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R"):
            return
        if self.text.edit_modified():
            self._mark_dirty()
            self._schedule_highlight()
            self._schedule_analysis()

        self._highlight_current_line_and_brackets()
        self._redraw_gutter()
        self._invoke_cb("on_cursor_change", self)

        if event.keysym not in ("Up", "Down", "Left", "Right", "Escape", "Return", "Tab"):
            self._maybe_show_autocomplete_and_calltip(event)

    def _mark_dirty(self) -> None:
        if not self.dirty:
            self.dirty = True
            self._invoke_cb("on_dirty_change", self)
        self.text.edit_modified(False)

    def _on_cursor_moved(self, _e=None) -> None:
        self.ac_popup.hide()
        self.calltip.hide()
        self._highlight_current_line_and_brackets()
        self._redraw_gutter()
        self._invoke_cb("on_cursor_change", self)

    def refresh_snippets(self) -> None:
        self._snippets = load_snippets()

    def _clear_snippet_mode(self) -> None:
        self.text.tag_remove("snippet_stop", "1.0", "end")
        for s_mark, e_mark, _ in self._snippet_stops:
            try:
                self.text.mark_unset(s_mark)
                self.text.mark_unset(e_mark)
            except tk.TclError:
                pass
        self._snippet_stops.clear()
        self._snippet_idx = -1

    def _jump_snippet_stop(self, idx: int) -> None:
        if not (0 <= idx < len(self._snippet_stops)):
            self._clear_snippet_mode()
            return
        self._snippet_idx = idx
        s_mark, e_mark, stop_num = self._snippet_stops[idx]
        self.text.tag_remove("snippet_stop", "1.0", "end")
        self.text.tag_remove("sel", "1.0", "end")
        if stop_num == 0 or idx == len(self._snippet_stops) - 1 and self.text.compare(s_mark, "==", e_mark):
            self.text.mark_set("insert", s_mark)
            self.text.see("insert")
            self._clear_snippet_mode()
            return
        self.text.tag_add("snippet_stop", s_mark, e_mark)
        self.text.tag_add("sel", s_mark, e_mark)
        self.text.mark_set("insert", e_mark)
        self.text.see("insert")

    def insert_snippet(self, raw_body: str, prefix_len: int = 0) -> None:
        """Insert a VS Code-style snippet with interactive Tab-stops."""
        self._clear_snippet_mode()
        self.text.edit_separator()
        if prefix_len > 0:
            self.text.delete(f"insert-{prefix_len}c", "insert")

        cur_line = self.text.get("insert linestart", "insert")
        indent = " " * (len(cur_line) - len(cur_line.lstrip(" ")))
        fname = Path(self.file_path).name if self.file_path else "untitled.py"
        expanded, stops = expand_snippet_body(raw_body, indent, fname)

        base_mark = "snip_base_tmp"
        self.text.mark_set(base_mark, "insert")
        self.text.mark_gravity(base_mark, "left")
        self.text.insert("insert", expanded)
        base_idx = self.text.index(base_mark)
        self.text.mark_unset(base_mark)
        self.text.edit_separator()

        for i, (s_off, e_off, stop_num) in enumerate(stops):
            sm = f"snip_s_{i}"
            em = f"snip_e_{i}"
            self.text.mark_set(sm, f"{base_idx}+{s_off}c")
            self.text.mark_set(em, f"{base_idx}+{e_off}c")
            self.text.mark_gravity(sm, "left")
            self.text.mark_gravity(em, "right")
            self._snippet_stops.append((sm, em, stop_num))

        self._mark_dirty()
        self._schedule_highlight()
        self._schedule_analysis()
        if self._snippet_stops:
            self._jump_snippet_stop(0)

    def _on_tab(self, _e=None) -> str:
        if self.ac_popup.winfo_viewable() and self.ac_popup.accept_selected():
            return "break"
        if self._snippet_stops:
            self._jump_snippet_stop(self._snippet_idx + 1)
            return "break"
        try:
            s0 = self.text.index("sel.first linestart")
            s1 = self.text.index("sel.last lineend")
            start_ln = int(s0.split(".")[0])
            end_ln = int(s1.split(".")[0])
            self.text.edit_separator()
            for ln in range(start_ln, end_ln + 1):
                self.text.insert(f"{ln}.0", " " * self.tab_size)
            self.text.edit_separator()
            self._mark_dirty()
            return "break"
        except tk.TclError:
            # Expand snippet directly when typing `<prefix><Tab>`
            line_before = self.text.get("insert linestart", "insert")
            m = re.search(r"([A-Za-z_][A-Za-z0-9_]*)$", line_before)
            if m and self._is_python_file():
                word = m.group(1)
                self.refresh_snippets()
                for snip in self._snippets.values():
                    if snip.get("prefix") == word and snip.get("body"):
                        self.insert_snippet(snip["body"], prefix_len=len(word))
                        return "break"
            self.text.insert("insert", " " * self.tab_size)
            self._mark_dirty()
            return "break"

    def _on_shift_tab(self, _e=None) -> str:
        if self._snippet_stops:
            self._jump_snippet_stop(max(0, self._snippet_idx - 1))
            return "break"
        try:
            s0 = self.text.index("sel.first linestart")
            s1 = self.text.index("sel.last lineend")
            start_ln = int(s0.split(".")[0])
            end_ln = int(s1.split(".")[0])
        except tk.TclError:
            start_ln = end_ln = int(self.text.index("insert").split(".")[0])
        self.text.edit_separator()
        for ln in range(start_ln, end_ln + 1):
            line_txt = self.text.get(f"{ln}.0", f"{ln}.end")
            spaces = min(self.tab_size, len(line_txt) - len(line_txt.lstrip(" ")))
            if spaces > 0:
                self.text.delete(f"{ln}.0", f"{ln}.{spaces}")
        self.text.edit_separator()
        self._mark_dirty()
        return "break"

    def _on_return(self, _e=None) -> Optional[str]:
        if self.ac_popup.winfo_viewable() and self.ac_popup.accept_selected():
            return "break"
        line = self.text.get("insert linestart", "insert")
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()
        if stripped.endswith(":"):
            indent += self.tab_size
        elif any(stripped == w or stripped.startswith(w + " ") for w in DEDENT_WORDS):
            indent = max(0, indent - self.tab_size)
        self.text.insert("insert", "\n" + " " * indent)
        self.text.see("insert")
        self._mark_dirty()
        return "break"

    def _ac_nav(self, delta: int) -> Optional[str]:
        if self.ac_popup.winfo_viewable():
            self.ac_popup.move(delta)
            return "break"
        return None

    def _on_escape(self, _e=None) -> Optional[str]:
        if self._snippet_stops:
            self._clear_snippet_mode()
            return "break"
        if self.ac_popup.winfo_viewable():
            self.ac_popup.hide()
            return "break"
        self.calltip.hide()
        self.hovertip.hide()
        if self.find_bar.winfo_ismapped():
            self.hide_find_bar()
            return "break"
        return None

    def _maybe_show_autocomplete_and_calltip(self, event: tk.Event) -> None:
        if not self._is_python_file():
            return
        line_before = self.text.get("insert linestart", "insert")
        # Call tip placed cleanly ABOVE current line so it never hides text
        tip = get_call_tip(self.get_text(), line_before, self.project_index)
        if tip:
            bbox = self.text.bbox("insert")
            if bbox:
                x = self.text.winfo_rootx() + bbox[0]
                y = self.text.winfo_rooty() + bbox[1]
                self.calltip.show_tip(tip, x, y, place_above=True)
        else:
            self.calltip.hide()

        # Autocomplete after dot or >=2 word chars
        m = re.search(r"([A-Za-z_][A-Za-z0-9_]*)$", line_before)
        if line_before.endswith(".") or (m and len(m.group(1)) >= 2):
            self._trigger_autocomplete(force=False)
        else:
            self.ac_popup.hide()

    def _trigger_autocomplete(self, force: bool = False) -> None:
        self.refresh_snippets()
        line_before = self.text.get("insert linestart", "insert")
        m = re.search(r"([A-Za-z_][A-Za-z0-9_]*)$", line_before)
        prefix = m.group(1) if m else ""
        items = get_completions(self.get_text(), line_before, prefix, self.project_index, self._snippets)
        if not items and not force:
            self.ac_popup.hide()
            return
        bbox = self.text.bbox("insert")
        if bbox:
            x = self.text.winfo_rootx() + bbox[0]
            y = self.text.winfo_rooty() + bbox[1] + bbox[3] + 4
            self.ac_popup.show_items(items, x, y, line_height=bbox[3])

    def _insert_completion(self, item: CompletionItem) -> None:
        line_before = self.text.get("insert linestart", "insert")
        m = re.search(r"([A-Za-z_][A-Za-z0-9_]*)$", line_before)
        pref_len = len(m.group(1)) if m else 0
        if item.kind == "snip" and item.insert_text:
            self.insert_snippet(item.insert_text, prefix_len=pref_len)
            return
        if pref_len > 0:
            self.text.delete(f"insert-{pref_len}c", "insert")
        self.text.insert("insert", item.label)
        self._mark_dirty()
        self._schedule_highlight()
        self._schedule_analysis()

    def _is_python_file(self) -> bool:
        return not self.file_path or self.file_path.lower().endswith((".py", ".pyw"))

    def _schedule_highlight(self) -> None:
        if self._highlight_job:
            self.after_cancel(self._highlight_job)
        self._highlight_job = self.after(110, self._apply_highlighting_now)

    def _schedule_analysis(self) -> None:
        if self._analyze_job:
            self.after_cancel(self._analyze_job)
        self._analyze_job = self.after(320, self._run_analysis_now)

    def _apply_highlighting_now(self) -> None:
        self._highlight_job = None
        t = self.text
        for tag in ("keyword", "builtin", "definition", "decorator", "string", "number", "comment", "todo", "self", "bracket_0", "bracket_1", "bracket_2", "bracket_3"):
            t.tag_remove(tag, "1.0", "end")

        src = self.get_text()
        if self._is_python_file():
            spans = tokenize_python(src)
        else:
            ext = "." + self.file_path.rsplit(".", 1)[-1] if "." in self.file_path else ""
            spans = tokenize_generic(src, ext)

        for sp in spans:
            t.tag_add(sp.tag, f"{sp.line}.{sp.col}", f"{sp.end_line}.{sp.end_col}")

        # Rainbow brackets
        if self._is_python_file():
            depth = 0
            for ln, line in enumerate(src.splitlines(), start=1):
                code = line.split("#", 1)[0]
                in_q = ""
                for col, ch in enumerate(code):
                    if ch in ('"', "'"):
                        in_q = "" if in_q == ch else (ch if not in_q else in_q)
                    if in_q:
                        continue
                    if ch in "([{":
                        t.tag_add(f"bracket_{depth % 4}", f"{ln}.{col}", f"{ln}.{col + 1}")
                        depth += 1
                    elif ch in ")]}":
                        depth = max(0, depth - 1)
                        t.tag_add(f"bracket_{depth % 4}", f"{ln}.{col}", f"{ln}.{col + 1}")

    def _run_analysis_now(self) -> None:
        self._analyze_job = None
        src = self.get_text()
        for tag in ("diag_error", "diag_warning", "diag_info"):
            self.text.tag_remove(tag, "1.0", "end")

        if self._is_python_file():
            self.analysis = analyze_python(src, self.file_path or "<untitled>")
            for d in self.analysis.diagnostics:
                tag = f"diag_{d.severity}"
                start = f"{d.line}.{max(0, d.col)}"
                end = f"{d.line}.{max(d.col + 1, d.end_col)}"
                self.text.tag_add(tag, start, end)
            if self.file_path:
                self.project_index.index_file(self.file_path, src)
        else:
            self.analysis = AnalysisResult()

        self._refresh_minimap()
        self._redraw_gutter()
        self._invoke_cb("on_analysis_done", self)

    def _highlight_current_line_and_brackets(self) -> None:
        t = self.text
        t.tag_remove("current_line", "1.0", "end")
        t.tag_remove("bracket_match", "1.0", "end")
        ln = t.index("insert").split(".")[0]
        t.tag_add("current_line", f"{ln}.0", f"{ln}.end+1c")
        if self._debug_line:
            t.tag_remove("debug_line", "1.0", "end")
            t.tag_add("debug_line", f"{self._debug_line}.0", f"{self._debug_line}.end+1c")

        # Matching bracket pair highlight
        ch_after = t.get("insert", "insert+1c")
        ch_before = t.get("insert-1c", "insert")
        pairs = {"(": ")", "[": "]", "{": "}", ")": "(", "]": "[", "}": "{"}
        target_pos = None
        target_ch = ""
        if ch_after in pairs:
            target_pos = t.index("insert")
            target_ch = ch_after
        elif ch_before in pairs:
            target_pos = t.index("insert-1c")
            target_ch = ch_before
        if target_pos:
            match_pos = self._find_matching_bracket(target_pos, target_ch, pairs[target_ch])
            if match_pos:
                t.tag_add("bracket_match", target_pos, f"{target_pos}+1c")
                t.tag_add("bracket_match", match_pos, f"{match_pos}+1c")

    def _find_matching_bracket(self, start: str, open_ch: str, close_ch: str) -> Optional[str]:
        forward = open_ch in "([{"
        depth = 0
        idx = start
        steps = 0
        while steps < 4000:
            steps += 1
            ch = self.text.get(idx, f"{idx}+1c")
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    return idx
            nxt = self.text.index(f"{idx}+1c" if forward else f"{idx}-1c")
            if nxt == idx:
                break
            idx = nxt
        return None

    def _redraw_gutter(self) -> None:
        g = self.gutter
        g.delete("all")
        t = self.text
        cur_line = int(t.index("insert").split(".")[0])
        fold_map = {f.start_line: f for f in self.analysis.folds}
        diag_lines: Dict[int, str] = {}
        for d in self.analysis.diagnostics:
            if d.line not in diag_lines or d.severity == "error":
                diag_lines[d.line] = d.severity

        i = t.index("@0,0")
        while True:
            dinfo = t.dlineinfo(i)
            if dinfo is None:
                break
            y = dinfo[1]
            h = dinfo[3]
            ln = int(i.split(".")[0])

            # Active line highlight in gutter
            if ln == cur_line:
                g.create_rectangle(0, y, 72, y + h, fill=self.p["bg_gold_line"], outline="")
            if self._debug_line == ln:
                g.create_rectangle(0, y, 72, y + h, fill=self.p["bg_gold_rich"], outline="")

            # Breakpoint circle
            if ln in self.breakpoints:
                cond = self.breakpoints[ln]
                g.create_oval(4, y + 3, 15, y + 14, fill="#DC2626", outline=self.p["bg_gold_rich"] if cond else "#000000", width=2 if cond else 1)

            # Bookmark ribbon
            if ln in self.bookmarks:
                g.create_polygon(17, y + 2, 23, y + 2, 23, y + 14, 20, y + 10, 17, y + 14, fill=self.p["blue_border"], outline="#000000")

            # Diagnostic dot
            if ln in diag_lines:
                col = "#DC2626" if diag_lines[ln] == "error" else ("#D97706" if diag_lines[ln] == "warning" else "#1D4ED8")
                g.create_oval(18, y + 5, 24, y + 11, fill=col, outline="")

            # Line number (bold black on active line, muted slate on others like VS Code Light Modern)
            ln_color = self.p["fg_black"] if ln == cur_line else self.p["fg_muted"]
            g.create_text(52, y + h // 2, anchor="e", text=str(ln), fill=ln_color, font=self.fonts["gutter"])

            # Git gutter stripe
            if ln in self.git_markers:
                stripe = "#15803D" if self.git_markers[ln] == "added" else "#1D4ED8"
                g.create_rectangle(55, y + 1, 58, y + h - 1, fill=stripe, outline="")

            # Code fold arrow
            if ln in fold_map:
                sym = "▶" if ln in self.folded_starts else "▼"
                g.create_text(64, y + h // 2, text=sym, fill=self.p["blue_accent_dark"], font=("Segoe UI", 8, "bold"))

            nxt = t.index(f"{i}+1line")
            if t.compare(nxt, "==", i):
                break
            i = nxt

    def _on_gutter_click(self, event: tk.Event) -> None:
        idx = self.text.index(f"@0,{event.y}")
        ln = int(idx.split(".")[0])
        if event.x < 22:
            self.toggle_breakpoint(ln)
        elif event.x >= 56:
            self.toggle_fold(ln)
        else:
            self.goto_line(ln)

    def _on_gutter_right_click(self, event: tk.Event) -> None:
        idx = self.text.index(f"@0,{event.y}")
        ln = int(idx.split(".")[0])
        menu = tk.Menu(self, tearoff=0, bg=self.p["bg_gold_light"], fg=self.p["fg_black"], activebackground=self.p["blue_tab_active"], activeforeground=self.p["fg_black"])
        menu.add_command(label=f"Toggle Breakpoint (Line {ln})", command=lambda: self.toggle_breakpoint(ln))
        menu.add_command(label=f"Conditional Breakpoint (Line {ln})...", command=lambda: self.set_conditional_breakpoint(ln))
        menu.add_command(label=f"Toggle Bookmark (Line {ln})", command=lambda: self.toggle_bookmark(ln))
        menu.tk_popup(event.x_root, event.y_root)

    def toggle_breakpoint(self, line: Optional[int] = None) -> None:
        ln = line or int(self.text.index("insert").split(".")[0])
        if ln in self.breakpoints:
            del self.breakpoints[ln]
        else:
            self.breakpoints[ln] = ""
        self._redraw_gutter()
        self._invoke_cb("on_breakpoints_changed", self)

    def set_conditional_breakpoint(self, line: Optional[int] = None) -> None:
        ln = line or int(self.text.index("insert").split(".")[0])
        existing = self.breakpoints.get(ln, "")
        cond = simpledialog.askstring("Conditional Breakpoint", f"Break at line {ln} when Python expression is True:", initialvalue=existing, parent=self)
        if cond is not None:
            self.breakpoints[ln] = cond.strip()
            self._redraw_gutter()
            self._invoke_cb("on_breakpoints_changed", self)

    def toggle_bookmark(self, line: Optional[int] = None) -> None:
        ln = line or int(self.text.index("insert").split(".")[0])
        if ln in self.bookmarks:
            self.bookmarks.remove(ln)
        else:
            self.bookmarks.add(ln)
        self._redraw_gutter()
        self._invoke_cb("on_bookmarks_changed", self)

    def toggle_fold(self, start_line: int) -> None:
        fold = next((f for f in self.analysis.folds if f.start_line == start_line), None)
        if not fold:
            return
        tag = f"fold_{start_line}"
        if start_line in self.folded_starts:
            self.folded_starts.remove(start_line)
            self.text.tag_delete(tag)
        else:
            self.folded_starts.add(start_line)
            self.text.tag_add(tag, f"{fold.start_line + 1}.0", f"{fold.end_line + 1}.0")
            self.text.tag_configure(tag, elide=True)
        self._redraw_gutter()

    def fold_all(self) -> None:
        for f in self.analysis.folds:
            if f.start_line not in self.folded_starts:
                self.toggle_fold(f.start_line)

    def unfold_all(self) -> None:
        for ln in list(self.folded_starts):
            self.toggle_fold(ln)

    def set_debug_line(self, line: Optional[int]) -> None:
        self._debug_line = line
        self.text.tag_remove("debug_line", "1.0", "end")
        if line:
            self.text.tag_add("debug_line", f"{line}.0", f"{line}.end+1c")
            self.goto_line(line)
        self._redraw_gutter()

    def goto_line(self, line: int, col: int = 0) -> None:
        self.text.mark_set("insert", f"{line}.{col}")
        self.text.see(f"{line}.{col}")
        self.text.focus_set()
        self._highlight_current_line_and_brackets()
        self._redraw_gutter()
        self._invoke_cb("on_cursor_change", self)

    def get_cursor_pos(self) -> Tuple[int, int]:
        ln, col = self.text.index("insert").split(".")
        return int(ln), int(col)

    def get_word_at(self, index: str = "insert") -> str:
        line_no = index.split(".")[0]
        col = int(index.split(".")[1])
        line_txt = self.text.get(f"{line_no}.0", f"{line_no}.end")
        m_left = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", line_txt[:col])
        m_right = re.match(r"^[A-Za-z0-9_]*", line_txt[col:])
        left = m_left.group(0) if m_left else ""
        right = m_right.group(0) if m_right else ""
        word = left + right
        return word if word and re.match(r"^[A-Za-z_]", word) else ""

    def get_current_breadcrumbs(self) -> List[str]:
        ln, _ = self.get_cursor_pos()
        syms = get_breadcrumbs(self.analysis.symbols, ln)
        return [s.name for s in syms]

    def get_line_diagnostic(self, line: Optional[int] = None) -> Optional[Diagnostic]:
        ln = line or self.get_cursor_pos()[0]
        for d in self.analysis.diagnostics:
            if d.line == ln:
                return d
        return None

    def _on_mouse_move(self, event: tk.Event) -> None:
        if self._hover_job:
            self.after_cancel(self._hover_job)
        self._hover_job = self.after(420, lambda: self._show_hover_at_pos(event.x, event.y, event.x_root, event.y_root))

    def _show_hover_at_pos(self, x: int, y: int, rx: int, ry: int) -> None:
        idx = self.text.index(f"@{x},{y}")
        ln = int(idx.split(".")[0])
        diag = self.get_line_diagnostic(ln)
        if diag:
            self.hovertip.show_tip(f"[{diag.severity.upper()} {diag.code}] {diag.message}", rx, ry, anchor_side=True)
            return
        word = self.get_word_at(idx)
        if word and self._is_python_file():
            doc = get_hover_doc(self.get_text(), word, self.project_index)
            if doc:
                self.hovertip.show_tip(doc, rx, ry, anchor_side=True)
                return
        self.hovertip.hide()

    def _show_hover_at_cursor(self) -> None:
        word = self.get_word_at("insert")
        bbox = self.text.bbox("insert")
        if word and bbox:
            doc = get_hover_doc(self.get_text(), word, self.project_index)
            if doc:
                rx = self.text.winfo_rootx() + bbox[0] + bbox[2]
                ry = self.text.winfo_rooty() + bbox[1]
                self.hovertip.show_tip(doc, rx, ry, anchor_side=True)

    def _on_ctrl_click(self, event: tk.Event) -> str:
        idx = self.text.index(f"@{event.x},{event.y}")
        self.text.mark_set("insert", idx)
        self._invoke_cb("go_to_definition")
        return "break"

    def _on_right_click(self, event: tk.Event) -> None:
        menu = tk.Menu(self, tearoff=0, bg=self.p["bg_gold_light"], fg=self.p["fg_black"], activebackground=self.p["blue_tab_active"], activeforeground=self.p["fg_black"])
        menu.add_command(label="Go to Definition (F12)", command=lambda: self._invoke_cb("go_to_definition"))
        menu.add_command(label="Find All References (Shift+F12)", command=lambda: self._invoke_cb("find_references"))
        menu.add_separator()
        menu.add_command(label="Rename Symbol... (Shift+F6)", command=lambda: self._invoke_cb("rename_symbol"))
        menu.add_command(label="Extract Function...", command=lambda: self._invoke_cb("extract_function"))
        menu.add_command(label="Extract Variable...", command=lambda: self._invoke_cb("extract_variable"))
        menu.add_command(label="Generate Docstring", command=lambda: self._invoke_cb("generate_docstring"))
        menu.add_separator()
        menu.add_command(label="Format Code (Ctrl+Alt+L)", command=lambda: self._invoke_cb("format_code"))
        menu.add_command(label="Organize Imports (Ctrl+Alt+O)", command=lambda: self._invoke_cb("organize_imports"))
        menu.add_command(label="Quick Fix (Alt+Enter)", command=lambda: self._invoke_cb("quick_fix"))
        menu.add_separator()
        menu.add_command(label="Run Selection in Python Console", command=lambda: self._invoke_cb("run_selection_repl"))
        menu.add_command(label="Explain Code with Smart Assistant", command=lambda: self._invoke_cb("explain_selection"))
        menu.tk_popup(event.x_root, event.y_root)

    # Editing Helpers
    def toggle_comment(self) -> None:
        try:
            s_ln = int(self.text.index("sel.first").split(".")[0])
            e_ln = int(self.text.index("sel.last").split(".")[0])
        except tk.TclError:
            s_ln = e_ln = self.get_cursor_pos()[0]
        self.text.edit_separator()
        all_commented = all(self.text.get(f"{ln}.0", f"{ln}.end").lstrip().startswith("#") for ln in range(s_ln, e_ln + 1) if self.text.get(f"{ln}.0", f"{ln}.end").strip())
        for ln in range(s_ln, e_ln + 1):
            line = self.text.get(f"{ln}.0", f"{ln}.end")
            if not line.strip():
                continue
            lead = len(line) - len(line.lstrip(" "))
            if all_commented:
                if line[lead:].startswith("# "):
                    self.text.delete(f"{ln}.{lead}", f"{ln}.{lead + 2}")
                elif line[lead:].startswith("#"):
                    self.text.delete(f"{ln}.{lead}", f"{ln}.{lead + 1}")
            else:
                self.text.insert(f"{ln}.{lead}", "# ")
        self.text.edit_separator()
        self._mark_dirty()
        self._schedule_highlight()

    def duplicate_or_select_line(self) -> None:
        ln, _ = self.get_cursor_pos()
        line_txt = self.text.get(f"{ln}.0", f"{ln}.end")
        self.text.insert(f"{ln}.end", "\n" + line_txt)
        self.goto_line(ln + 1)
        self._mark_dirty()
        self._schedule_highlight()

    def move_lines(self, delta: int) -> None:
        ln, col = self.get_cursor_pos()
        total = int(self.text.index("end-1c").split(".")[0])
        target = ln + delta
        if not (1 <= target <= total):
            return
        a = self.text.get(f"{ln}.0", f"{ln}.end")
        b = self.text.get(f"{target}.0", f"{target}.end")
        self.text.edit_separator()
        self.text.delete(f"{ln}.0", f"{ln}.end")
        self.text.insert(f"{ln}.0", b)
        self.text.delete(f"{target}.0", f"{target}.end")
        self.text.insert(f"{target}.0", a)
        self.text.edit_separator()
        self.goto_line(target, col)
        self._mark_dirty()
        self._schedule_highlight()

    # Inline Find & Replace
    def show_find_bar(self, replace: bool = False) -> None:
        if not self.find_bar.winfo_ismapped():
            self.find_bar.pack(side="top", fill="x", before=self.body_frame)
        try:
            sel = self.text.get("sel.first", "sel.last")
            if sel and "\n" not in sel:
                self.find_var.set(sel)
        except tk.TclError:
            pass
        self.find_entry.focus_set()
        self.find_entry.select_range(0, "end")
        self._highlight_search()

    def hide_find_bar(self) -> None:
        self.text.tag_remove("search_match", "1.0", "end")
        self.text.tag_remove("search_current", "1.0", "end")
        self.find_bar.pack_forget()
        self.text.focus_set()

    def _find_matches(self) -> List[Tuple[str, str]]:
        pat_str = self.find_var.get()
        if not pat_str:
            return []
        flags = 0 if self.case_var.get() else re.IGNORECASE
        if not self.regex_var.get():
            pat_str = re.escape(pat_str)
        if self.word_var.get():
            pat_str = rf"\b{pat_str}\b"
        try:
            rx = re.compile(pat_str, flags)
        except re.error:
            return []
        matches: List[Tuple[str, str]] = []
        for ln, line in enumerate(self.get_text().splitlines(), start=1):
            for m in rx.finditer(line):
                matches.append((f"{ln}.{m.start()}", f"{ln}.{m.end()}"))
        return matches

    def _highlight_search(self) -> List[Tuple[str, str]]:
        self.text.tag_remove("search_match", "1.0", "end")
        self.text.tag_remove("search_current", "1.0", "end")
        matches = self._find_matches()
        for a, b in matches:
            self.text.tag_add("search_match", a, b)
        self.find_status_var.set(f"{len(matches)} match(es)" if self.find_var.get() else "")
        return matches

    def find_next(self, backwards: bool = False) -> None:
        matches = self._highlight_search()
        if not matches:
            return
        cur = self.text.index("insert")
        chosen = None
        if backwards:
            for a, b in reversed(matches):
                if self.text.compare(a, "<", cur):
                    chosen = (a, b)
                    break
            if not chosen:
                chosen = matches[-1]
        else:
            for a, b in matches:
                if self.text.compare(a, ">", cur):
                    chosen = (a, b)
                    break
            if not chosen:
                chosen = matches[0]
        self.text.tag_add("search_current", chosen[0], chosen[1])
        self.text.mark_set("insert", chosen[1] if not backwards else chosen[0])
        self.text.see(chosen[0])

    def replace_one(self) -> None:
        matches = self._highlight_search()
        if not matches:
            return
        rep = self.replace_var.get()
        cur = self.text.index("insert")
        for a, b in matches:
            if self.text.compare(a, ">=", cur) or self.text.compare(b, "==", cur):
                self.text.delete(a, b)
                self.text.insert(a, rep)
                self._mark_dirty()
                self._schedule_highlight()
                self.find_next()
                return
        a, b = matches[0]
        self.text.delete(a, b)
        self.text.insert(a, rep)
        self._mark_dirty()
        self._schedule_highlight()

    def replace_all(self) -> None:
        matches = self._find_matches()
        if not matches:
            return
        rep = self.replace_var.get()
        self.text.edit_separator()
        for a, b in reversed(matches):
            self.text.delete(a, b)
            self.text.insert(a, rep)
        self.text.edit_separator()
        self._mark_dirty()
        self._schedule_highlight()
        self._highlight_search()
