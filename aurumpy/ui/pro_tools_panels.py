"""Commercial Pro Tools: Smart Code Assistant, SQLite Database Client, REST API Client, Env/Pip Manager, and Visual Viewers."""

from __future__ import annotations

import csv
import io
import json
import os
import queue
import sqlite3
import sys
import threading
import tkinter as tk
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Callable, Dict, List, Optional

from ..config import IDEConfig
from ..core.refactor import SmartAssistant
from ..core.runner import EnvManager
from ..core.tools_service import (
    DatabaseService,
    RestClientService,
    load_notebook_cells,
    load_tabular_file,
)
from ..theme import PALETTE, get_fonts


def _hdr(parent: tk.Widget, title: str, p: Dict[str, str], fonts: Dict[str, tuple]) -> tk.Frame:
    bar = tk.Frame(parent, bg=p["blue_header"], height=28)
    bar.pack(side="top", fill="x")
    tk.Label(bar, text=title, bg=p["blue_header"], fg=p["fg_black"], font=fonts["ui_bold"], padx=8, pady=4).pack(side="left")
    return bar


class AssistantPanel(tk.Frame):
    """Offline AST Smart Assistant + optional bring-your-own LLM API support."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], config: IDEConfig, callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.p = palette
        self.cfg = config
        self.cb = callbacks
        self.fonts = get_fonts()
        self._ui_q: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._poll_id: Optional[str] = self.after(60, self._drain_ui_q)
        self.bind("<Destroy>", lambda _e: self._stop_poll())

        _hdr(self, "SMART CODE ASSISTANT", self.p, self.fonts)
        actions = tk.Frame(self, bg=self.p["bg_gold_light"], padx=6, pady=6)
        actions.pack(fill="x")
        ttk.Button(actions, text="Explain Active Code", command=self.explain_active).pack(fill="x", pady=2)
        ttk.Button(actions, text="Generate Docstring at Cursor", command=self.gen_docstring).pack(fill="x", pady=2)
        ttk.Button(actions, text="Generate Unit Tests", style="Gold.TButton", command=self.gen_tests).pack(fill="x", pady=2)

        tk.Label(self, text="Ask Question (Offline AST or Configured AI):", bg=self.p["bg_gold_medium"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w", padx=6).pack(fill="x")
        ask_row = tk.Frame(self, bg=self.p["bg_gold_light"], padx=6, pady=4)
        ask_row.pack(fill="x")
        self.prompt_var = tk.StringVar()
        ent = ttk.Entry(ask_row, textvariable=self.prompt_var)
        ent.pack(side="left", fill="x", expand=True)
        ent.bind("<Return>", lambda _e: self.ask())
        ttk.Button(ask_row, text="Ask", style="Tool.TButton", command=self.ask).pack(side="right", padx=(4, 0))

        self.out = tk.Text(self, bg=self.p["bg_white"], fg=self.p["fg_black"], font=self.fonts["code_small"], wrap="word", width=32, height=12)
        self.out.pack(fill="both", expand=True, padx=6, pady=4)

        bot = tk.Frame(self, bg=self.p["bg_gold_light"], padx=6, pady=4)
        bot.pack(fill="x")
        ttk.Button(bot, text="Open Output as Tab", style="Tool.TButton", command=self._open_as_tab).pack(side="left", fill="x", expand=True)

    def _stop_poll(self) -> None:
        if self._poll_id:
            try:
                self.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None

    def _drain_ui_q(self) -> None:
        try:
            while True:
                self._ui_q.get_nowait()()
        except queue.Empty:
            pass
        if self.winfo_exists():
            self._poll_id = self.after(60, self._drain_ui_q)

    def _set_output(self, text: str) -> None:
        self.out.delete("1.0", "end")
        self.out.insert("1.0", text)

    def explain_active(self) -> None:
        src = self.cb.get("get_active_code", lambda: "")()
        if not src.strip():
            self._set_output("Open a Python file to analyze.")
            return
        self._set_output(SmartAssistant.explain_code(src))

    def gen_docstring(self) -> None:
        self.cb.get("generate_docstring", lambda: None)()

    def gen_tests(self) -> None:
        src = self.cb.get("get_active_code", lambda: "")()
        mod_name = self.cb.get("get_active_module_name", lambda: "target_module")()
        if not src.strip():
            return
        tests = SmartAssistant.generate_unit_tests(src, mod_name)
        self._set_output(tests)

    def ask(self) -> None:
        q = self.prompt_var.get().strip()
        src = self.cb.get("get_active_code", lambda: "")()
        if not q:
            return
        if self.cfg.ai_api_base and self.cfg.ai_api_key:
            self._set_output("Querying configured AI endpoint...")
            def _worker() -> None:
                try:
                    ans = SmartAssistant.ask_remote_llm(q, src, self.cfg.ai_api_base, self.cfg.ai_api_key, self.cfg.ai_model)
                except Exception as exc:
                    ans = f"Remote AI request failed: {exc}\n\nFallback AST Analysis:\n" + SmartAssistant.explain_code(src)
                self._ui_q.put(lambda a=ans: self._set_output(a))
            threading.Thread(target=_worker, daemon=True).start()
        else:
            report = SmartAssistant.explain_code(src)
            self._set_output(f"Question: {q}\n(Offline AST Mode — configure optional API in Settings for remote AI)\n\n{report}")

    def _open_as_tab(self) -> None:
        txt = self.out.get("1.0", "end-1c")
        if txt.strip():
            self.cb.get("open_new_with_content", lambda _c: None)(txt)


class DatabasePanel(tk.Frame):
    """Built-in SQLite Database Explorer & SQL Query Runner."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str]) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.p = palette
        self.fonts = get_fonts()
        self.db_path: str = ""
        self.last_cols: List[str] = []
        self.last_rows: List[tuple] = []

        hdr = _hdr(self, "DATABASE / SQLITE", self.p, self.fonts)
        ttk.Button(hdr, text="Open .db", style="Tool.TButton", command=self.pick_db).pack(side="right", padx=2, pady=2)
        ttk.Button(hdr, text="Sample DB", style="Tool.TButton", command=self.create_sample_db).pack(side="right", padx=2, pady=2)

        self.db_lbl = tk.Label(self, text="No database connected", anchor="w", bg=self.p["bg_gold_medium"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], padx=6, pady=3)
        self.db_lbl.pack(fill="x")

        self.tables_list = tk.Listbox(self, height=5, bg=self.p["bg_white"], fg=self.p["fg_black"], font=self.fonts["ui_small"], selectbackground=self.p["blue_soft"], selectforeground=self.p["fg_black"])
        self.tables_list.pack(fill="x", padx=4, pady=3)
        self.tables_list.bind("<Double-Button-1>", self._preview_table)

        tk.Label(self, text="SQL Query:", bg=self.p["bg_gold_light"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w", padx=6).pack(fill="x")
        self.sql_box = tk.Text(self, height=4, width=32, bg=self.p["bg_white"], fg=self.p["fg_black"], font=self.fonts["code_small"])
        self.sql_box.pack(fill="x", padx=4, pady=2)

        btns = tk.Frame(self, bg=self.p["bg_gold_light"], padx=4)
        btns.pack(fill="x")
        ttk.Button(btns, text="Execute SQL", style="Gold.TButton", command=self.run_sql).pack(side="left", expand=True, fill="x", padx=(0, 3))
        ttk.Button(btns, text="Export CSV", command=self.export_csv).pack(side="left", expand=True, fill="x")

        self.msg_lbl = tk.Label(self, text="", bg=self.p["bg_gold_light"], fg=self.p["fg_black"], font=self.fonts["ui_small"], anchor="w", padx=6)
        self.msg_lbl.pack(fill="x", pady=2)

        self.res_tree = ttk.Treeview(self, show="headings", height=6)
        self.res_tree.pack(fill="both", expand=True, padx=4, pady=4)

    def open_db(self, path: str) -> None:
        self.db_path = path
        self.db_lbl.config(text=f" {Path(path).name}")
        self.tables_list.delete(0, "end")
        try:
            for tbl in DatabaseService.list_tables(path):
                self.tables_list.insert("end", tbl)
        except Exception as exc:
            messagebox.showerror("SQLite Error", str(exc), parent=self)

    def pick_db(self) -> None:
        fp = filedialog.askopenfilename(title="Open SQLite Database", filetypes=[("SQLite DB", "*.db *.sqlite *.sqlite3"), ("All Files", "*.*")], parent=self)
        if fp:
            self.open_db(fp)

    def create_sample_db(self) -> None:
        fp = filedialog.asksaveasfilename(title="Create Sample SQLite DB", defaultextension=".db", initialfile="anmol_sample.db", parent=self)
        if not fp:
            return
        with closing(sqlite3.connect(fp)) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT, language TEXT, stars INTEGER)")
            conn.execute("DELETE FROM projects")
            conn.executemany(
                "INSERT INTO projects (name, language, stars) VALUES (?, ?, ?)",
                [("Anmol Python Studio", "Python", 500), ("FastAPI App", "Python", 320), ("SQLite Toolkit", "SQL", 190)],
            )
            conn.commit()
        self.open_db(fp)
        self.sql_box.delete("1.0", "end")
        self.sql_box.insert("1.0", "SELECT * FROM projects ORDER BY stars DESC;")
        self.run_sql()

    def _preview_table(self, _e=None) -> None:
        sel = self.tables_list.curselection()
        if not sel:
            return
        tbl = self.tables_list.get(sel[0])
        self.sql_box.delete("1.0", "end")
        self.sql_box.insert("1.0", f'SELECT * FROM "{tbl}" LIMIT 100;')
        self.run_sql()

    def run_sql(self) -> None:
        if not self.db_path:
            return
        sql = self.sql_box.get("1.0", "end-1c").strip()
        if not sql:
            return
        try:
            res = DatabaseService.execute_sql(self.db_path, sql)
            self.msg_lbl.config(text=res.message)
            self.last_cols = res.columns
            self.last_rows = res.rows
            self.res_tree.delete(*self.res_tree.get_children())
            self.res_tree["columns"] = res.columns
            for c in res.columns:
                self.res_tree.heading(c, text=c)
                self.res_tree.column(c, width=100, anchor="w")
            for row in res.rows:
                self.res_tree.insert("", "end", values=row)
            self.open_db(self.db_path)
        except Exception as exc:
            self.msg_lbl.config(text=f"SQL Error: {exc}")

    def export_csv(self) -> None:
        if not self.last_cols:
            return
        fp = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")], parent=self)
        if not fp:
            return
        with open(fp, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(self.last_cols)
            w.writerows(self.last_rows)
        messagebox.showinfo("Exported", f"Saved {len(self.last_rows)} rows to {fp}", parent=self)


class RestClientPanel(tk.Frame):
    """Built-in REST/HTTP API tester + Python code generator."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.p = palette
        self.cb = callbacks
        self.fonts = get_fonts()
        self._ui_q: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._poll_id: Optional[str] = self.after(60, self._drain_ui_q)
        self.bind("<Destroy>", lambda _e: self._stop_poll())

        _hdr(self, "HTTP / REST CLIENT", self.p, self.fonts)
        req_box = tk.Frame(self, bg=self.p["bg_gold_light"], padx=6, pady=6)
        req_box.pack(fill="x")

        r1 = tk.Frame(req_box, bg=self.p["bg_gold_light"])
        r1.pack(fill="x")
        self.method_var = tk.StringVar(value="GET")
        ttk.Combobox(r1, textvariable=self.method_var, values=("GET", "POST", "PUT", "PATCH", "DELETE"), width=8, state="readonly").pack(side="left")
        self.url_var = tk.StringVar(value="https://httpbin.org/get")
        ttk.Entry(r1, textvariable=self.url_var).pack(side="left", fill="x", expand=True, padx=4)

        btns = tk.Frame(req_box, bg=self.p["bg_gold_light"])
        btns.pack(fill="x", pady=4)
        ttk.Button(btns, text="Send Request", style="Gold.TButton", command=self.send).pack(side="left", fill="x", expand=True, padx=(0, 3))
        ttk.Button(btns, text="Gen Python Code", command=self.gen_code).pack(side="left", fill="x", expand=True)

        tk.Label(req_box, text="Headers (JSON):", bg=self.p["bg_gold_light"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w").pack(fill="x")
        self.headers_txt = tk.Text(req_box, height=3, width=30, bg=self.p["bg_white"], fg=self.p["fg_black"], font=self.fonts["code_small"])
        self.headers_txt.insert("1.0", '{"Accept": "application/json"}')
        self.headers_txt.pack(fill="x", pady=(1, 4))

        tk.Label(req_box, text="Body:", bg=self.p["bg_gold_light"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w").pack(fill="x")
        self.body_txt = tk.Text(req_box, height=4, width=30, bg=self.p["bg_white"], fg=self.p["fg_black"], font=self.fonts["code_small"])
        self.body_txt.pack(fill="x", pady=(1, 4))

        self.status_lbl = tk.Label(self, text="Response", bg=self.p["bg_gold_medium"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w", padx=6, pady=3)
        self.status_lbl.pack(fill="x")
        self.resp_txt = tk.Text(self, width=30, height=10, bg=self.p["bg_white"], fg=self.p["fg_black"], font=self.fonts["code_small"])
        self.resp_txt.pack(fill="both", expand=True, padx=6, pady=4)

    def _stop_poll(self) -> None:
        if self._poll_id:
            try:
                self.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None

    def _drain_ui_q(self) -> None:
        try:
            while True:
                self._ui_q.get_nowait()()
        except queue.Empty:
            pass
        if self.winfo_exists():
            self._poll_id = self.after(60, self._drain_ui_q)

    def _parsed_headers(self) -> Dict[str, str]:
        try:
            d = json.loads(self.headers_txt.get("1.0", "end-1c").strip() or "{}")
            return {str(k): str(v) for k, v in d.items()}
        except Exception:
            return {}

    def send(self) -> None:
        method = self.method_var.get()
        url = self.url_var.get().strip()
        hdrs = self._parsed_headers()
        body = self.body_txt.get("1.0", "end-1c")
        self.status_lbl.config(text=f"Sending {method}...")

        def _worker() -> None:
            resp = RestClientService.send_request(method, url, hdrs, body)
            def _ui() -> None:
                if resp.error and resp.status == 0:
                    self.status_lbl.config(text=f"Error ({resp.elapsed_ms:.0f} ms)")
                    self.resp_txt.delete("1.0", "end")
                    self.resp_txt.insert("1.0", resp.error)
                else:
                    self.status_lbl.config(text=f"HTTP {resp.status} • {resp.elapsed_ms:.1f} ms")
                    self.resp_txt.delete("1.0", "end")
                    self.resp_txt.insert("1.0", resp.body)
            self._ui_q.put(_ui)

        threading.Thread(target=_worker, daemon=True).start()

    def gen_code(self) -> None:
        code = RestClientService.generate_python_code(
            self.method_var.get(),
            self.url_var.get().strip(),
            self._parsed_headers(),
            self.body_txt.get("1.0", "end-1c"),
        )
        self.cb.get("open_new_with_content", lambda _c: None)(code)


class EnvPackagesPanel(tk.Frame):
    """Python Interpreter, Virtual Environment (.venv), and Pip Package Manager."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], config: IDEConfig, callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.p = palette
        self.cfg = config
        self.cb = callbacks
        self.fonts = get_fonts()
        self._ui_q: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._poll_id: Optional[str] = self.after(60, self._drain_ui_q)
        self.bind("<Destroy>", lambda _e: self._stop_poll())
        self.workspace = ""

        hdr = _hdr(self, "PYTHON ENV & PACKAGES", self.p, self.fonts)
        ttk.Button(hdr, text="↻", width=3, style="Tool.TButton", command=self.refresh).pack(side="right", padx=2, pady=2)

        top = tk.Frame(self, bg=self.p["bg_gold_light"], padx=6, pady=6)
        top.pack(fill="x")
        tk.Label(top, text="Active Python Interpreter:", bg=self.p["bg_gold_light"], fg=self.p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w").pack(fill="x")
        self.interp_var = tk.StringVar(value=self.cfg.python_interpreter)
        self.interp_cb = ttk.Combobox(top, textvariable=self.interp_var, state="readonly")
        self.interp_cb.pack(fill="x", pady=3)
        self.interp_cb.bind("<<ComboboxSelected>>", self._on_interp_selected)

        btns = tk.Frame(top, bg=self.p["bg_gold_light"])
        btns.pack(fill="x", pady=3)
        ttk.Button(btns, text="Create .venv", command=self._create_venv).pack(side="left", expand=True, fill="x", padx=(0, 3))
        ttk.Button(btns, text="Export reqs", command=self._export_reqs).pack(side="left", expand=True, fill="x")

        pip_row = tk.Frame(top, bg=self.p["bg_gold_light"])
        pip_row.pack(fill="x", pady=3)
        self.pkg_var = tk.StringVar()
        ttk.Entry(pip_row, textvariable=self.pkg_var).pack(side="left", fill="x", expand=True, padx=(0, 3))
        ttk.Button(pip_row, text="Install", style="Gold.TButton", command=lambda: self._pip("install")).pack(side="left")

        self.tree = ttk.Treeview(self, columns=("name", "ver"), show="headings")
        self.tree.heading("name", text="Package")
        self.tree.heading("ver", text="Version")
        self.tree.column("name", width=155)
        self.tree.column("ver", width=85)
        self.tree.pack(fill="both", expand=True, padx=4, pady=4)
        ttk.Button(self, text="Uninstall Selected", command=lambda: self._pip("uninstall")).pack(fill="x", padx=4, pady=(0, 6))

    def _stop_poll(self) -> None:
        if self._poll_id:
            try:
                self.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None

    def _drain_ui_q(self) -> None:
        try:
            while True:
                self._ui_q.get_nowait()()
        except queue.Empty:
            pass
        if self.winfo_exists():
            self._poll_id = self.after(60, self._drain_ui_q)

    def set_workspace(self, folder: str) -> None:
        self.workspace = folder
        self.refresh()

    def refresh(self) -> None:
        interps = EnvManager.discover_interpreters(self.workspace)
        self.interp_cb["values"] = interps
        if self.cfg.python_interpreter in interps:
            self.interp_var.set(self.cfg.python_interpreter)

        def _load() -> None:
            pkgs = EnvManager.list_packages(self.cfg.python_interpreter)
            def _ui() -> None:
                self.tree.delete(*self.tree.get_children())
                for pkg in pkgs:
                    self.tree.insert("", "end", values=(pkg.get("name", ""), pkg.get("version", "")))
            self._ui_q.put(_ui)
        threading.Thread(target=_load, daemon=True).start()

    def _on_interp_selected(self, _e=None) -> None:
        self.cfg.python_interpreter = self.interp_var.get()
        self.cfg.save()
        self.cb.get("on_interpreter_changed", lambda: None)()
        self.refresh()

    def _create_venv(self) -> None:
        if not self.workspace:
            messagebox.showinfo("Open Folder", "Open a project folder first to create .venv inside it.", parent=self)
            return
        ok, exe, msg = EnvManager.create_venv(sys.executable, self.workspace)
        if ok:
            self.cfg.python_interpreter = exe
            self.cfg.save()
            self.refresh()
            self.cb.get("on_interpreter_changed", lambda: None)()
            messagebox.showinfo("Virtual Environment", f"Created .venv at:\n{exe}", parent=self)
        else:
            messagebox.showerror("Venv Error", msg, parent=self)

    def _pip(self, action: str) -> None:
        if action == "uninstall":
            iid = self.tree.focus()
            if not iid:
                return
            pkg = self.tree.item(iid, "values")[0]
        else:
            pkg = self.pkg_var.get().strip()
        if not pkg:
            return
        self.cb.get("status_msg", lambda _m: None)(f"Running pip {action} {pkg}...")
        def _worker() -> None:
            ok, msg = EnvManager.pip_action(self.cfg.python_interpreter, action, pkg)
            def _done() -> None:
                if ok:
                    self.pkg_var.set("")
                    self.refresh()
                    messagebox.showinfo("Pip Complete", f"pip {action} {pkg} succeeded.", parent=self)
                else:
                    messagebox.showerror("Pip Failed", msg[:600], parent=self)
            self._ui_q.put(_done)
        threading.Thread(target=_worker, daemon=True).start()

    def _export_reqs(self) -> None:
        pkgs = EnvManager.list_packages(self.cfg.python_interpreter)
        content = "\n".join(f"{p['name']}=={p['version']}" for p in pkgs) + "\n"
        if self.workspace:
            fp = Path(self.workspace) / "requirements.txt"
            fp.write_text(content, encoding="utf-8")
            self.cb.get("open_file", lambda _p: None)(str(fp))
        else:
            self.cb.get("open_new_with_content", lambda _c: None)(content)


class RightProPanelHost(tk.Frame):
    """Switchable right-hand Pro Tools drawer (Assistant, Database, REST Client, Packages)."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], config: IDEConfig, callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=palette["bg_gold_light"])
        self.assistant = AssistantPanel(self, palette, config, callbacks)
        self.database = DatabasePanel(self, palette)
        self.rest = RestClientPanel(self, palette, callbacks)
        self.packages = EnvPackagesPanel(self, palette, config, callbacks)
        self.panels = {
            "assistant": self.assistant,
            "database": self.database,
            "api": self.rest,
            "packages": self.packages,
        }
        self.active_name = "assistant"
        self.assistant.pack(fill="both", expand=True)

    def show_panel(self, name: str) -> None:
        if name not in self.panels:
            return
        for pnl in self.panels.values():
            pnl.pack_forget()
        self.panels[name].pack(fill="both", expand=True)
        self.active_name = name


# Visual Pop-out / Document Viewers (Diff, CSV/JSON Table, Markdown Preview, Notebook Runner)
class DiffViewerWindow(tk.Toplevel):
    """Colorized Unified Diff viewer for Git diffs and Local History snapshots."""

    def __init__(self, master: tk.Widget, title: str, diff_text: str, palette: Dict[str, str], on_restore: Optional[Callable[[], None]] = None) -> None:
        super().__init__(master)
        self.title(title)
        self.geometry("860x560")
        self.configure(bg=palette["blue_chrome"])
        fonts = get_fonts()

        bar = tk.Frame(self, bg=palette["blue_header"], padx=8, pady=6)
        bar.pack(fill="x")
        tk.Label(bar, text=title, bg=palette["blue_header"], fg=palette["fg_black"], font=fonts["ui_bold"]).pack(side="left")
        if on_restore:
            ttk.Button(bar, text="Restore This Snapshot", style="Gold.TButton", command=lambda: [on_restore(), self.destroy()]).pack(side="right")

        txt = tk.Text(self, bg=palette["bg_white"], fg=palette["fg_black"], font=fonts["code_small"], wrap="none")
        ysb = ttk.Scrollbar(self, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=ysb.set)
        txt.tag_configure("add", background=palette["diff_add_bg"], foreground="#14532D")
        txt.tag_configure("del", background=palette["diff_del_bg"], foreground="#991B1B")
        txt.tag_configure("hunk", background=palette["bg_gold_medium"], foreground="#1E40AF", font=fonts["code_small"])
        for ln in diff_text.splitlines(keepends=True):
            tag = "add" if ln.startswith("+") and not ln.startswith("+++") else ("del" if ln.startswith("-") and not ln.startswith("---") else ("hunk" if ln.startswith("@@") else ""))
            txt.insert("end", ln, tag)
        txt.config(state="disabled")
        ysb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True)


class DataViewerWindow(tk.Toplevel):
    """Spreadsheet-style CSV/TSV/JSON data viewer."""

    def __init__(self, master: tk.Widget, file_path: str, palette: Dict[str, str]) -> None:
        super().__init__(master)
        self.title(f"Data Table Viewer — {Path(file_path).name}")
        self.geometry("920x560")
        cols, rows = load_tabular_file(file_path)

        bar = tk.Frame(self, bg=palette["blue_header"], padx=8, pady=6)
        bar.pack(fill="x")
        tk.Label(bar, text=f"{Path(file_path).name} ({len(rows)} rows, {len(cols)} cols)", bg=palette["blue_header"], fg=palette["fg_black"], font=get_fonts()["ui_bold"]).pack(side="left")

        tree = ttk.Treeview(self, columns=cols, show="headings")
        for c in cols:
            tree.heading(c, text=c)
            tree.column(c, width=120, anchor="w")
        for r in rows:
            tree.insert("", "end", values=r)
        ysb = ttk.Scrollbar(self, orient="vertical", command=tree.yview)
        xsb = ttk.Scrollbar(self, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        ysb.pack(side="right", fill="y")
        xsb.pack(side="bottom", fill="x")
        tree.pack(fill="both", expand=True)


class MarkdownPreviewWindow(tk.Toplevel):
    """Clean rendered Markdown preview in White & Gold paper styling."""

    def __init__(self, master: tk.Widget, title: str, md_text: str, palette: Dict[str, str]) -> None:
        super().__init__(master)
        self.title(f"Markdown Preview — {title}")
        self.geometry("760x580")
        fonts = get_fonts()

        txt = tk.Text(self, bg=palette["bg_white"], fg=palette["fg_black"], font=("Segoe UI", 11), wrap="word", padx=20, pady=16)
        txt.tag_configure("h1", font=("Segoe UI", 18, "bold"), foreground="#0F4C81", spacing3=8)
        txt.tag_configure("h2", font=("Segoe UI", 14, "bold"), foreground="#1E40AF", spacing1=8, spacing3=4)
        txt.tag_configure("h3", font=("Segoe UI", 12, "bold"), foreground="#9A6700", spacing1=6)
        txt.tag_configure("code", font=fonts["code_small"], background=palette["bg_gold_light"])
        txt.tag_configure("quote", background=palette["bg_gold_medium"], lmargin1=14, lmargin2=14)

        in_code = False
        for ln in md_text.splitlines():
            if ln.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                txt.insert("end", ln + "\n", "code")
            elif ln.startswith("# "):
                txt.insert("end", ln[2:] + "\n", "h1")
            elif ln.startswith("## "):
                txt.insert("end", ln[3:] + "\n", "h2")
            elif ln.startswith("### "):
                txt.insert("end", ln[4:] + "\n", "h3")
            elif ln.startswith("> "):
                txt.insert("end", ln[2:] + "\n", "quote")
            else:
                txt.insert("end", ln + "\n")
        txt.config(state="disabled")
        txt.pack(fill="both", expand=True)


class NotebookRunnerWindow(tk.Toplevel):
    """Interactive Jupyter .ipynb viewer and cell-by-cell Python runner."""

    def __init__(self, master: tk.Widget, file_path: str, palette: Dict[str, str]) -> None:
        super().__init__(master)
        self.title(f"Notebook Runner — {Path(file_path).name}")
        self.geometry("880x640")
        self.configure(bg=palette["bg_gold_light"])
        self.ns: Dict[str, Any] = {
            "__name__": "__notebook__",
            "input": lambda prompt="": simpledialog.askstring("Notebook input()", str(prompt) or "Enter value:", parent=self) or "",
        }
        fonts = get_fonts()

        bar = tk.Frame(self, bg=palette["blue_header"], padx=8, pady=6)
        bar.pack(fill="x")
        tk.Label(bar, text=f"Notebook: {Path(file_path).name}", bg=palette["blue_header"], fg=palette["fg_black"], font=fonts["ui_bold"]).pack(side="left")

        canvas = tk.Canvas(self, bg=palette["bg_gold_light"], highlightthickness=0)
        ysb = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=palette["bg_gold_light"])
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=ysb.set)
        ysb.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True)

        cells = load_notebook_cells(file_path)
        for idx, cell in enumerate(cells, start=1):
            card = tk.Frame(inner, bg=palette["bg_white"], highlightbackground=palette["gold_border"], highlightthickness=1, padx=8, pady=6)
            card.pack(fill="x", padx=12, pady=6)
            hdr = tk.Frame(card, bg=palette["blue_soft"])
            hdr.pack(fill="x")
            tk.Label(hdr, text=f"Cell [{idx}] ({cell['type']})", bg=palette["blue_soft"], fg=palette["fg_black"], font=fonts["ui_small_bold"], padx=6).pack(side="left")

            ed = tk.Text(card, height=max(3, min(14, len(cell["source"].splitlines()) + 1)), bg=palette["bg_white"], fg=palette["fg_black"], font=fonts["code_small"])
            ed.insert("1.0", cell["source"])
            ed.pack(fill="x", pady=4)

            out_lbl = tk.Text(card, height=3, bg=palette["bg_gold_light"], fg=palette["fg_black"], font=fonts["code_small"], state="disabled")

            if cell["type"] == "code":
                def _run_cell(e=ed, o=out_lbl) -> None:
                    code_src = e.get("1.0", "end-1c")
                    buf, err = io.StringIO(), io.StringIO()
                    with redirect_stdout(buf), redirect_stderr(err):
                        try:
                            exec(compile(code_src, "<notebook>", "exec"), self.ns)
                        except Exception:
                            import traceback
                            traceback.print_exc()
                    res = (buf.getvalue() + err.getvalue()).strip() or "[Executed OK]"
                    o.config(state="normal")
                    o.delete("1.0", "end")
                    o.insert("1.0", res)
                    o.config(state="disabled")
                    o.pack(fill="x", pady=(2, 0))

                ttk.Button(hdr, text="▶ Run Cell", style="Gold.TButton", command=_run_cell).pack(side="right", padx=2, pady=1)
