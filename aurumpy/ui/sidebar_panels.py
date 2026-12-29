"""Left sidebar panels: File Explorer, Project Search & Replace, Symbol Outline, Git, Bookmarks/TODOs, Snippets."""

from __future__ import annotations

import os
import re
import shutil
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk
from typing import Any, Callable, Dict, List, Optional

from ..config import load_snippets, save_user_snippet
from ..core.analyzer import SymbolItem
from ..core.git_service import GitService
from ..core.intellisense import SKIP_DIRS
from ..icons import IconRegistry
from ..theme import PALETTE, get_fonts


def _header(parent: tk.Widget, title: str, p: Dict[str, str], fonts: Dict[str, tuple]) -> tk.Frame:
    bar = tk.Frame(parent, bg=p["blue_header"], height=28)
    bar.pack(side="top", fill="x")
    tk.Label(bar, text=title, bg=p["blue_header"], fg=p["fg_black"], font=fonts["ui_bold"], padx=8, pady=4).pack(side="left")
    return bar


class ExplorerPanel(tk.Frame):
    """Workspace file explorer with lazy loading, CRUD operations, and tool launchers."""

    def __init__(
        self,
        master: tk.Widget,
        palette: Dict[str, str],
        icons: IconRegistry,
        callbacks: Dict[str, Callable[..., Any]],
    ) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.p = palette
        self.icons = icons
        self.cb = callbacks
        self.fonts = get_fonts()
        self.root_path: Optional[Path] = None
        self.node_paths: Dict[str, Path] = {}

        hdr = _header(self, "EXPLORER", self.p, self.fonts)
        ttk.Button(hdr, text="↻", width=3, style="Tool.TButton", command=self.refresh).pack(side="right", padx=2, pady=2)
        ttk.Button(hdr, text="+Dir", width=5, style="Tool.TButton", command=self.create_folder).pack(side="right", padx=1, pady=2)
        ttk.Button(hdr, text="+File", width=5, style="Tool.TButton", command=self.create_file).pack(side="right", padx=1, pady=2)

        self.folder_label = tk.Label(self, text="No folder open", anchor="w", bg=self.p["bg_gold_medium"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], padx=6, pady=3)
        self.folder_label.pack(fill="x")

        tree_wrap = tk.Frame(self, bg=self.p["bg_gold_light"])
        tree_wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_wrap, show="tree", selectmode="browse")
        ysb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        ysb.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewOpen>>", self._on_expand)
        self.tree.bind("<Double-Button-1>", self._on_double_click)
        self.tree.bind("<Return>", self._on_double_click)
        self.tree.bind("<Button-3>", self._on_right_click)

    def set_root(self, folder: str) -> None:
        self.root_path = Path(folder).resolve()
        self.folder_label.config(text=f" {self.root_path.name}")
        self.refresh()

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.node_paths.clear()
        if not self.root_path or not self.root_path.exists():
            return
        self._populate_dir("", self.root_path)

    def _populate_dir(self, parent_iid: str, directory: Path) -> None:
        try:
            entries = sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except PermissionError:
            return
        for entry in entries:
            if entry.name in ("__pycache__", ".git"):
                continue
            icon_key = "folder" if entry.is_dir() else ("file_py" if entry.suffix == ".py" else "file_generic")
            iid = self.tree.insert(parent_iid, "end", text=" " + entry.name, image=self.icons.get(icon_key, 15))
            self.node_paths[iid] = entry
            if entry.is_dir():
                self.tree.insert(iid, "end", text="...")

    def _on_expand(self, _e=None) -> None:
        iid = self.tree.focus()
        path = self.node_paths.get(iid)
        if not path or not path.is_dir():
            return
        children = self.tree.get_children(iid)
        if len(children) == 1 and self.tree.item(children[0], "text") == "...":
            self.tree.delete(children[0])
            self._populate_dir(iid, path)

    def _on_double_click(self, _e=None) -> None:
        iid = self.tree.focus()
        path = self.node_paths.get(iid)
        if not path or path.is_dir():
            return
        ext = path.suffix.lower()
        if ext in (".db", ".sqlite", ".sqlite3"):
            self.cb.get("open_db", lambda _p: None)(str(path))
        elif ext == ".ipynb":
            self.cb.get("open_notebook", lambda _p: None)(str(path))
        else:
            self.cb.get("open_file", lambda _p: None)(str(path))

    def _selected_dir(self) -> Optional[Path]:
        iid = self.tree.focus()
        p = self.node_paths.get(iid)
        if p:
            return p if p.is_dir() else p.parent
        return self.root_path

    def create_file(self) -> None:
        base = self._selected_dir()
        if not base:
            return
        name = simpledialog.askstring("New File", "Enter file name (e.g. module.py):", parent=self)
        if not name:
            return
        target = base / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_text("", encoding="utf-8")
        self.refresh()
        self.cb.get("open_file", lambda _p: None)(str(target))

    def create_folder(self) -> None:
        base = self._selected_dir()
        if not base:
            return
        name = simpledialog.askstring("New Folder", "Enter folder name:", parent=self)
        if name:
            (base / name).mkdir(parents=True, exist_ok=True)
            self.refresh()

    def _on_right_click(self, event: tk.Event) -> None:
        iid = self.tree.identify_row(event.y)
        if iid:
            self.tree.selection_set(iid)
            self.tree.focus(iid)
        path = self.node_paths.get(iid)
        m = tk.Menu(self, tearoff=0, bg=self.p["bg_gold_light"], fg=self.p["fg_black"], activebackground=self.p["blue_tab_active"], activeforeground=self.p["fg_black"])
        m.add_command(label="New File...", command=self.create_file)
        m.add_command(label="New Folder...", command=self.create_folder)
        if path and path.is_file():
            m.add_separator()
            m.add_command(label="Open in Editor", command=lambda: self.cb.get("open_file", lambda _p: None)(str(path)))
            m.add_command(label="Open in Split Pane", command=lambda: self.cb.get("open_split", lambda _p: None)(str(path)))
            if path.suffix.lower() == ".py":
                m.add_command(label="Run Python Script", command=lambda: self.cb.get("run_file", lambda _p: None)(str(path)))
            elif path.suffix.lower() in (".csv", ".tsv", ".json"):
                m.add_command(label="Open in Table Data Viewer", command=lambda: self.cb.get("open_data_viewer", lambda _p: None)(str(path)))
            elif path.suffix.lower() in (".md", ".markdown"):
                m.add_command(label="Open Markdown Live Preview", command=lambda: self.cb.get("open_markdown_preview", lambda _p: None)(str(path)))
            elif path.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
                m.add_command(label="Open in Database Explorer", command=lambda: self.cb.get("open_db", lambda _p: None)(str(path)))
            elif path.suffix.lower() == ".ipynb":
                m.add_command(label="Open in Notebook Runner", command=lambda: self.cb.get("open_notebook", lambda _p: None)(str(path)))
            m.add_separator()
            m.add_command(label="Rename...", command=lambda: self._rename(path))
            m.add_command(label="Delete", command=lambda: self._delete(path))
        elif path and path.is_dir():
            m.add_separator()
            m.add_command(label="Rename...", command=lambda: self._rename(path))
            m.add_command(label="Delete Folder", command=lambda: self._delete(path))
        m.tk_popup(event.x_root, event.y_root)

    def _rename(self, path: Path) -> None:
        new_name = simpledialog.askstring("Rename", "New name:", initialvalue=path.name, parent=self)
        if new_name and new_name != path.name:
            path.rename(path.parent / new_name)
            self.refresh()

    def _delete(self, path: Path) -> None:
        if messagebox.askyesno("Confirm Delete", f"Permanently delete '{path.name}'?", parent=self):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
            self.refresh()


class SearchInFilesPanel(tk.Frame):
    """Multi-file workspace Search & Replace with Regex support."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.p = palette
        self.cb = callbacks
        self.fonts = get_fonts()
        self.root_path: Optional[Path] = None
        self.hits: Dict[str, tuple[str, int]] = {}

        _header(self, "SEARCH IN FILES", self.p, self.fonts)
        form = tk.Frame(self, bg=self.p["bg_gold_light"], padx=6, pady=6)
        form.pack(fill="x")
        self.query_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        self.case_var = tk.BooleanVar()
        self.regex_var = tk.BooleanVar()

        ttk.Label(form, text="Find:").pack(anchor="w")
        qe = ttk.Entry(form, textvariable=self.query_var)
        qe.pack(fill="x", pady=(1, 4))
        qe.bind("<Return>", lambda _e: self.run_search())

        ttk.Label(form, text="Replace with:").pack(anchor="w")
        ttk.Entry(form, textvariable=self.replace_var).pack(fill="x", pady=(1, 4))

        opts = tk.Frame(form, bg=self.p["bg_gold_light"])
        opts.pack(fill="x", pady=2)
        ttk.Checkbutton(opts, text="Case (Aa)", variable=self.case_var).pack(side="left")
        ttk.Checkbutton(opts, text="Regex (.*)", variable=self.regex_var).pack(side="left", padx=6)

        btns = tk.Frame(form, bg=self.p["bg_gold_light"])
        btns.pack(fill="x", pady=4)
        ttk.Button(btns, text="Find All", command=self.run_search).pack(side="left", expand=True, fill="x", padx=(0, 3))
        ttk.Button(btns, text="Replace All", style="Gold.TButton", command=self.replace_all).pack(side="left", expand=True, fill="x")

        self.summary_var = tk.StringVar(value="")
        tk.Label(self, textvariable=self.summary_var, bg=self.p["bg_gold_medium"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w", padx=6).pack(fill="x")

        self.tree = ttk.Treeview(self, show="tree")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-Button-1>", self._on_open)

    def set_root(self, folder: str) -> None:
        self.root_path = Path(folder).resolve()

    def _compile_rx(self) -> Optional[re.Pattern]:
        q = self.query_var.get()
        if not q:
            return None
        flags = 0 if self.case_var.get() else re.IGNORECASE
        if not self.regex_var.get():
            q = re.escape(q)
        try:
            return re.compile(q, flags)
        except re.error as exc:
            messagebox.showerror("Invalid Regex", str(exc), parent=self)
            return None

    def run_search(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.hits.clear()
        if not self.root_path:
            return
        rx = self._compile_rx()
        if not rx:
            return
        total = 0
        files_hit = 0
        for dp, dns, fns in os.walk(self.root_path):
            dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in fns:
                if not fn.endswith((".py", ".txt", ".md", ".json", ".yaml", ".yml", ".toml", ".sql", ".ini", ".bat", ".ps1")):
                    continue
                fp = Path(dp) / fn
                try:
                    lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
                except Exception:
                    continue
                matches = [(idx, ln.strip()) for idx, ln in enumerate(lines, start=1) if rx.search(ln)]
                if matches:
                    files_hit += 1
                    rel = str(fp.relative_to(self.root_path))
                    parent = self.tree.insert("", "end", text=f"{rel} ({len(matches)})", open=True)
                    for ln_no, prev in matches[:40]:
                        iid = self.tree.insert(parent, "end", text=f"L{ln_no}: {prev[:80]}")
                        self.hits[iid] = (str(fp), ln_no)
                        total += 1
        self.summary_var.set(f"{total} match(es) across {files_hit} file(s)")

    def replace_all(self) -> None:
        if not self.root_path:
            return
        rx = self._compile_rx()
        if not rx:
            return
        rep = self.replace_var.get()
        if not messagebox.askyesno("Confirm Workspace Replace", f"Replace all matches of '{self.query_var.get()}' with '{rep}' across project?", parent=self):
            return
        changed_files = 0
        total_reps = 0
        for dp, dns, fns in os.walk(self.root_path):
            dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in fns:
                if not fn.endswith((".py", ".txt", ".md", ".json", ".yaml", ".yml", ".toml", ".sql")):
                    continue
                fp = Path(dp) / fn
                try:
                    old = fp.read_text(encoding="utf-8")
                    new, n = rx.subn(rep, old)
                    if n > 0:
                        fp.write_text(new, encoding="utf-8")
                        changed_files += 1
                        total_reps += n
                except Exception:
                    pass
        messagebox.showinfo("Replace Complete", f"Replaced {total_reps} occurrence(s) in {changed_files} file(s).", parent=self)
        self.run_search()
        self.cb.get("refresh_open_files", lambda: None)()

    def _on_open(self, _e=None) -> None:
        iid = self.tree.focus()
        if iid in self.hits:
            fp, ln = self.hits[iid]
            self.cb.get("open_file", lambda _p, line=1: None)(fp, line=ln)


class OutlinePanel(tk.Frame):
    """AST Symbol Outline panel showing classes, methods, functions, and module variables."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.p = palette
        self.cb = callbacks
        self.fonts = get_fonts()
        self.line_map: Dict[str, int] = {}

        _header(self, "SYMBOL OUTLINE", self.p, self.fonts)
        self.tree = ttk.Treeview(self, show="tree")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-Button-1>", self._jump)
        self.tree.bind("<<TreeviewSelect>>", self._jump)

    def update_symbols(self, symbols: List[SymbolItem]) -> None:
        self.tree.delete(*self.tree.get_children())
        self.line_map.clear()
        badge = {"class": "[C]", "function": "[F]", "async_function": "[AF]", "method": "[M]", "variable": "[V]"}

        def add_nodes(parent: str, items: List[SymbolItem]) -> None:
            for s in items:
                iid = self.tree.insert(parent, "end", text=f"{badge.get(s.kind, '[*]')} {s.name}  (L{s.line})", open=True)
                self.line_map[iid] = s.line
                if s.children:
                    add_nodes(iid, s.children)

        add_nodes("", symbols)

    def _jump(self, _e=None) -> None:
        iid = self.tree.focus()
        if iid in self.line_map:
            self.cb.get("goto_line", lambda _ln: None)(self.line_map[iid])


class GitPanel(tk.Frame):
    """Visual Git version control panel: status, stage/unstage, commit, diff, branch, and commit history."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], git: GitService, callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.p = palette
        self.git = git
        self.cb = callbacks
        self.fonts = get_fonts()
        self.root_path: str = ""
        self.item_meta: Dict[str, tuple[str, bool]] = {}

        hdr = _header(self, "GIT SOURCE CONTROL", self.p, self.fonts)
        ttk.Button(hdr, text="↻", width=3, style="Tool.TButton", command=self.refresh).pack(side="right", padx=2, pady=2)

        top = tk.Frame(self, bg=self.p["bg_gold_light"], padx=6, pady=4)
        top.pack(fill="x")
        self.branch_var = tk.StringVar(value="no-repo")
        brow = tk.Frame(top, bg=self.p["bg_gold_light"])
        brow.pack(fill="x")
        tk.Label(brow, text="Branch:", bg=self.p["bg_gold_light"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"]).pack(side="left")
        self.branch_cb = ttk.Combobox(brow, textvariable=self.branch_var, state="readonly", width=16)
        self.branch_cb.pack(side="left", padx=4, fill="x", expand=True)
        self.branch_cb.bind("<<ComboboxSelected>>", self._switch_branch)
        ttk.Button(brow, text="+Br", width=4, style="Tool.TButton", command=self._new_branch).pack(side="right")

        self.msg_box = tk.Text(top, height=3, bg=self.p["bg_white"], fg=self.p["fg_black"], font=self.fonts["ui_small"], relief="solid", bd=1)
        self.msg_box.pack(fill="x", pady=4)

        act = tk.Frame(top, bg=self.p["bg_gold_light"])
        act.pack(fill="x")
        ttk.Button(act, text="Stage All", command=self._stage_all).pack(side="left", expand=True, fill="x", padx=(0, 3))
        ttk.Button(act, text="Commit", style="Gold.TButton", command=self._commit).pack(side="left", expand=True, fill="x")

        tk.Label(self, text="Changed Files (Double-click for Diff)", bg=self.p["bg_gold_medium"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w", padx=6).pack(fill="x", pady=(4, 0))
        self.tree = ttk.Treeview(self, show="tree", height=8)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-Button-1>", self._show_diff)
        self.tree.bind("<Button-3>", self._file_menu)

        tk.Label(self, text="Recent Commits", bg=self.p["bg_gold_medium"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w", padx=6).pack(fill="x")
        self.log_list = tk.Listbox(self, height=6, bg=self.p["bg_white"], fg=self.p["fg_black"], font=self.fonts["ui_small"], selectbackground=self.p["blue_soft"], selectforeground=self.p["fg_black"])
        self.log_list.pack(fill="x")

    def set_root(self, folder: str) -> None:
        self.root_path = folder
        self.refresh()

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.item_meta.clear()
        self.log_list.delete(0, "end")
        if not self.root_path:
            return
        if not self.git.is_repo(self.root_path):
            self.branch_var.set("Not a Git repo")
            self.branch_cb["values"] = []
            self.tree.insert("", "end", text="Right-click or Tools -> Git Init to initialize")
            return
        branch, items = self.git.get_status(self.root_path)
        self.branch_var.set(branch)
        self.branch_cb["values"] = self.git.get_branches(self.root_path)
        for it in items:
            tag = "[S]" if it.staged else "[M]"
            iid = self.tree.insert("", "end", text=f"{tag} {it.xy}  {it.path}")
            self.item_meta[iid] = (it.path, it.staged)
        for c in self.git.get_log(self.root_path, 20):
            self.log_list.insert("end", f"{c.short_hash} • {c.subject} ({c.rel_date})")

    def _stage_all(self) -> None:
        if self.root_path:
            self.git.stage_all(self.root_path)
            self.refresh()

    def _commit(self) -> None:
        msg = self.msg_box.get("1.0", "end-1c").strip()
        ok, out = self.git.commit(self.root_path, msg)
        if ok:
            self.msg_box.delete("1.0", "end")
            self.refresh()
            self.cb.get("status_msg", lambda _m: None)("Git commit created.")
        else:
            messagebox.showwarning("Git Commit", out, parent=self)

    def _switch_branch(self, _e=None) -> None:
        br = self.branch_var.get()
        if br and self.root_path:
            ok, out = self.git.checkout_branch(self.root_path, br)
            if not ok:
                messagebox.showwarning("Git Branch", out, parent=self)
            self.refresh()
            self.cb.get("on_git_updated", lambda: None)()

    def _new_branch(self) -> None:
        if not self.root_path:
            return
        name = simpledialog.askstring("New Git Branch", "Branch name:", parent=self)
        if name:
            ok, out = self.git.checkout_branch(self.root_path, name.strip(), create=True)
            if not ok:
                messagebox.showwarning("Git Branch", out, parent=self)
            self.refresh()

    def _show_diff(self, _e=None) -> None:
        iid = self.tree.focus()
        if iid not in self.item_meta:
            return
        rel, staged = self.item_meta[iid]
        diff = self.git.get_diff(self.root_path, rel, staged=staged)
        if not diff:
            p = Path(self.root_path) / rel
            if p.exists():
                diff = f"--- Untracked File: {rel} ---\n" + "\n".join("+" + l for l in p.read_text(encoding="utf-8", errors="replace").splitlines())
        self.cb.get("show_diff", lambda _t, _d: None)(f"Git Diff: {rel}", diff or "No diff available.")

    def _file_menu(self, event: tk.Event) -> None:
        iid = self.tree.identify_row(event.y)
        m = tk.Menu(self, tearoff=0, bg=self.p["bg_gold_light"], fg=self.p["fg_black"], activebackground=self.p["blue_tab_active"], activeforeground=self.p["fg_black"])
        if not self.git.is_repo(self.root_path):
            m.add_command(label="Initialize Git Repository (git init)", command=lambda: [self.git.init_repo(self.root_path), self.refresh()])
        elif iid in self.item_meta:
            rel, staged = self.item_meta[iid]
            if staged:
                m.add_command(label="Unstage File", command=lambda: [self.git.unstage_file(self.root_path, rel), self.refresh()])
            else:
                m.add_command(label="Stage File", command=lambda: [self.git.stage_file(self.root_path, rel), self.refresh()])
                m.add_command(label="Discard Changes", command=lambda: [self.git.discard_file(self.root_path, rel), self.refresh()])
            m.add_command(label="Open File", command=lambda: self.cb.get("open_file", lambda _p: None)(str(Path(self.root_path) / rel)))
            m.add_command(label="View Diff", command=self._show_diff)
        m.tk_popup(event.x_root, event.y_root)


class BookmarksTodosPanel(tk.Frame):
    """Unified Bookmarks, Breakpoints, and TODO/FIXME explorer."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.p = palette
        self.cb = callbacks
        self.fonts = get_fonts()
        self.jumps: Dict[str, tuple[str, int]] = {}

        hdr = _header(self, "BOOKMARKS / TODOs / BREAKPOINTS", self.p, self.fonts)
        ttk.Button(hdr, text="↻", width=3, style="Tool.TButton", command=lambda: self.cb.get("refresh_bookmarks", lambda: None)()).pack(side="right", padx=2, pady=2)

        self.tree = ttk.Treeview(self, show="tree")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-Button-1>", self._jump)

    def populate(
        self,
        bookmarks: List[tuple[str, int]],
        breakpoints: List[tuple[str, int, str]],
        todos: List[tuple[str, int, str, str]],
    ) -> None:
        self.tree.delete(*self.tree.get_children())
        self.jumps.clear()

        bp_node = self.tree.insert("", "end", text=f"Breakpoints ({len(breakpoints)})", open=True)
        for fp, ln, cond in breakpoints:
            lbl = f"{Path(fp).name}:L{ln}" + (f" [if {cond}]" if cond else "")
            iid = self.tree.insert(bp_node, "end", text=lbl)
            self.jumps[iid] = (fp, ln)

        bm_node = self.tree.insert("", "end", text=f"Bookmarks ({len(bookmarks)})", open=True)
        for fp, ln in bookmarks:
            iid = self.tree.insert(bm_node, "end", text=f"{Path(fp).name}:L{ln}")
            self.jumps[iid] = (fp, ln)

        td_node = self.tree.insert("", "end", text=f"TODO / FIXME ({len(todos)})", open=True)
        for fp, ln, tag, msg in todos:
            iid = self.tree.insert(td_node, "end", text=f"[{tag}] {Path(fp).name}:L{ln} — {msg[:55]}")
            self.jumps[iid] = (fp, ln)

    def _jump(self, _e=None) -> None:
        iid = self.tree.focus()
        if iid in self.jumps:
            fp, ln = self.jumps[iid]
            self.cb.get("open_file", lambda _p, line=1: None)(fp, line=ln)


class SnippetsPanel(tk.Frame):
    """Reusable code snippets manager with clean prefix list, description card, and Studio launcher."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.p = palette
        self.cb = callbacks
        self.fonts = get_fonts()
        self.snippets = load_snippets()

        hdr = _header(self, "CODE SNIPPETS", self.p, self.fonts)
        ttk.Button(hdr, text="Studio...", style="Tool.TButton", command=lambda: self.cb.get("open_snippet_studio", lambda: None)()).pack(side="right", padx=2, pady=2)
        ttk.Button(hdr, text="+New", style="Tool.TButton", command=self._add_snippet).pack(side="right", padx=2, pady=2)

        tk.Label(
            self,
            text="Tip: Type prefix + Tab in editor (e.g. inp, def, for)",
            bg=self.p["blue_soft"],
            fg=self.p["fg_black"],
            font=self.fonts["ui_small"],
            anchor="w",
            padx=6,
            pady=3,
        ).pack(fill="x")

        self.listbox = tk.Listbox(self, bg=self.p["bg_white"], fg=self.p["fg_black"], font=self.fonts["ui"], selectbackground=self.p["blue_soft"], selectforeground=self.p["fg_black"])
        self.listbox.pack(fill="both", expand=True, padx=4, pady=4)
        self.listbox.bind("<<ListboxSelect>>", self._preview)
        self.listbox.bind("<Double-Button-1>", lambda _e: self._insert())

        self.desc_lbl = tk.Label(
            self,
            text="Select a snippet to view description",
            bg=self.p["bg_gold_medium"],
            fg=self.p["fg_black"],
            font=self.fonts["ui_small_bold"],
            anchor="w",
            justify="left",
            wraplength=215,
            padx=6,
            pady=4,
        )
        self.desc_lbl.pack(fill="x", padx=4)

        self.preview = tk.Text(self, height=7, bg=self.p["bg_white"], fg=self.p["fg_black"], font=self.fonts["code_small"], state="disabled")
        self.preview.pack(fill="x", padx=4, pady=(2, 4))
        ttk.Button(self, text="Insert Snippet at Cursor", style="Gold.TButton", command=self._insert).pack(fill="x", padx=4, pady=(0, 6))
        self.refresh()

    def refresh(self) -> None:
        self.snippets = load_snippets()
        self.listbox.delete(0, "end")
        for key, data in self.snippets.items():
            badge = "" if data.get("builtin", True) else " [custom]"
            self.listbox.insert("end", f"{data.get('prefix', key)}{badge}")
        if self.snippets:
            self.listbox.selection_set(0)
            self._preview()

    def _selected_key(self) -> Optional[str]:
        sel = self.listbox.curselection()
        if not sel:
            return None
        return list(self.snippets.keys())[sel[0]]

    def _preview(self, _e=None) -> None:
        k = self._selected_key()
        if not k:
            return
        snip = self.snippets[k]
        self.desc_lbl.config(text=f"{snip.get('prefix', k)}: {snip.get('description', '')}")
        body = re.sub(r"\$\{\d+:([^}]*)\}", r"\1", snip["body"]).replace("$0", "")
        self.preview.config(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", body.strip())
        self.preview.config(state="disabled")

    def _insert(self) -> None:
        k = self._selected_key()
        if not k:
            return
        raw_body = self.snippets[k]["body"]
        if "insert_snippet" in self.cb:
            self.cb["insert_snippet"](raw_body)
        else:
            body = re.sub(r"\$\{\d+:([^}]*)\}", r"\1", raw_body).replace("$0", "")
            self.cb.get("insert_text", lambda _t: None)(body)

    def _add_snippet(self) -> None:
        name = simpledialog.askstring("New Snippet", "Snippet prefix/name:", parent=self)
        if not name:
            return
        desc = simpledialog.askstring("New Snippet", "Short description:", parent=self) or "Custom snippet"
        body = self.cb.get("get_selection_or_buffer", lambda: "")()
        if not body.strip():
            body = simpledialog.askstring("New Snippet", "Snippet code body:", parent=self) or ""
        if body:
            save_user_snippet(name, name, desc, body)
            self.refresh()
