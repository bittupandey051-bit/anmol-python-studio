"""Bottom workbench panels: Run Output, Problems, Visual Debugger, Terminal, Python REPL + Variable Explorer, Profiler, Tests."""

from __future__ import annotations

import code
import codecs
import io
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tkinter import simpledialog, ttk
from typing import Any, Callable, Dict, List, Optional

from ..core.analyzer import Diagnostic
from ..core.debugger_engine import DebuggerController
from ..core.runner import ProfileRow, TestResultItem
from ..icons import IconRegistry
from ..theme import PALETTE, get_fonts


class RunOutputTab(tk.Frame):
    """Streaming stdout/stderr execution console with interactive input() support."""

    def __init__(
        self,
        master: tk.Widget,
        p: Dict[str, str],
        on_stop: Callable[[], None],
        on_stdin: Callable[[str], None],
        on_run_terminal: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(master, bg=p["bg_gold_light"])
        self.p = p
        self.fonts = get_fonts()
        self._is_running = False

        bar = tk.Frame(self, bg=p["blue_soft"], padx=6, pady=3)
        bar.pack(side="top", fill="x")
        self.status_lbl = tk.Label(bar, text="Idle", bg=p["blue_soft"], fg=p["fg_black"], font=self.fonts["ui_small_bold"])
        self.status_lbl.pack(side="left")
        ttk.Button(bar, text="Clear", style="Tool.TButton", command=self.clear).pack(side="right", padx=2)
        ttk.Button(bar, text="Stop", style="Gold.TButton", command=on_stop).pack(side="right", padx=2)
        if on_run_terminal:
            ttk.Button(bar, text="Run in Terminal", style="Tool.TButton", command=on_run_terminal).pack(side="right", padx=2)

        # Pack input bar BEFORE expanding text so it is never clipped when pane is small
        self.in_row = tk.Frame(self, bg=p["blue_soft"], padx=6, pady=5, highlightbackground=p["blue_border"], highlightthickness=1)
        self.in_row.pack(side="bottom", fill="x")
        self.in_lbl = tk.Label(
            self.in_row,
            text="Input (for input()):",
            bg=p["blue_soft"],
            fg=p["fg_black"],
            font=self.fonts["ui_small_bold"],
        )
        self.in_lbl.pack(side="left")
        self.in_var = tk.StringVar()
        self.in_entry = ttk.Entry(self.in_row, textvariable=self.in_var)
        self.in_entry.pack(side="left", fill="x", expand=True, padx=6)
        self._on_stdin = on_stdin
        self.in_entry.bind("<Return>", self._submit_input)
        ttk.Button(self.in_row, text="Send Input", style="Gold.TButton", command=self._submit_input).pack(side="right")

        self.text = tk.Text(self, bg=p["bg_white"], fg=p["fg_black"], font=self.fonts["code_small"], wrap="word", height=8, state="disabled")
        ysb = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=ysb.set)
        self.text.tag_configure("stderr", foreground="#B91C1C")
        self.text.tag_configure("info", foreground="#005FB8", font=self.fonts["code_small"])
        self.text.tag_configure("stdin_echo", foreground="#098658", font=self.fonts["code_small"])
        ysb.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)
        self.text.bind("<KeyPress>", self._forward_text_key)
        self._out_q: "queue.Queue[tuple]" = queue.Queue()
        self._poll_id: Optional[str] = self.after(25, self._drain_output_queue)
        self.bind("<Destroy>", self._on_destroy)

    def _on_destroy(self, _e=None) -> None:
        if self._poll_id:
            try:
                self.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None

    def enqueue(self, msg: str, stream: str = "stdout") -> None:
        self._out_q.put(("out", msg, stream))

    def enqueue_exit(self, code: int, elapsed: float) -> None:
        self._out_q.put(("exit", code, elapsed))

    def _drain_output_queue(self) -> None:
        try:
            while True:
                item = self._out_q.get_nowait()
                if item[0] == "out":
                    self.append(item[1], item[2])
                elif item[0] == "exit":
                    code, elapsed = item[1], item[2]
                    self.append(f"\n[Process finished with exit code {code} in {elapsed:.3f}s]\n", "info")
                    self.set_status(f"Finished (exit {code}, {elapsed:.2f}s)")
        except queue.Empty:
            pass
        if self.winfo_exists():
            self._poll_id = self.after(25, self._drain_output_queue)

    def _submit_input(self, _e=None) -> None:
        txt = self.in_var.get()
        self.in_var.set("")
        self.append(f"{txt}\n", "stdin_echo")
        self._on_stdin(txt)
        self.in_entry.focus_set()

    def _forward_text_key(self, event: tk.Event) -> Optional[str]:
        if not self._is_running or (event.state & 0x4):
            return None
        if event.keysym in ("Return", "KP_Enter"):
            self._submit_input()
            return "break"
        if event.keysym == "BackSpace":
            cur = self.in_var.get()
            if cur:
                self.in_var.set(cur[:-1])
            self.in_entry.focus_set()
            self.in_entry.icursor("end")
            return "break"
        if event.char and event.char.isprintable():
            self.in_var.set(self.in_var.get() + event.char)
            self.in_entry.focus_set()
            self.in_entry.icursor("end")
            return "break"
        return None

    def clear(self) -> None:
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.config(state="disabled")

    def append(self, msg: str, stream: str = "stdout") -> None:
        self.text.config(state="normal")
        tag = "stderr" if stream == "stderr" else ("info" if stream == "info" else ("stdin_echo" if stream == "stdin_echo" else ""))
        self.text.insert("end", msg, tag)
        self.text.see("end")
        self.text.config(state="disabled")
        if self._is_running and stream == "stdout":
            self.in_lbl.config(text="Type input & press Enter:")
            self.in_entry.focus_set()

    def set_status(self, text: str) -> None:
        self._is_running = text.startswith("Running")
        if self._is_running:
            self.in_lbl.config(text="Type input & press Enter:")
            self.in_entry.focus_set()
        else:
            self.in_lbl.config(text="Input (for input()):")
        self.status_lbl.config(text=text)


class ProblemsTab(tk.Frame):
    """Live diagnostics & quick-fix problems list."""

    def __init__(self, master: tk.Widget, p: Dict[str, str], callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=p["bg_gold_light"])
        self.p = p
        self.cb = callbacks
        self.fonts = get_fonts()
        self.diag_map: Dict[str, tuple[str, Diagnostic]] = {}

        bar = tk.Frame(self, bg=p["blue_soft"], padx=6, pady=3)
        bar.pack(fill="x")
        self.summary_lbl = tk.Label(bar, text="0 Problems", bg=p["blue_soft"], fg=p["fg_black"], font=self.fonts["ui_small_bold"])
        self.summary_lbl.pack(side="left")
        ttk.Button(bar, text="Apply Quick Fix", style="Gold.TButton", command=self._apply_fix).pack(side="right")

        cols = ("sev", "code", "file", "line", "message")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=7)
        for c, w, title in [("sev", 75, "Severity"), ("code", 65, "Code"), ("file", 160, "File"), ("line", 55, "Line"), ("message", 480, "Message")]:
            self.tree.heading(c, text=title)
            self.tree.column(c, width=w, anchor="w")
        ysb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        ysb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-Button-1>", self._jump)

    def update_diagnostics(self, items: List[tuple[str, Diagnostic]]) -> None:
        self.tree.delete(*self.tree.get_children())
        self.diag_map.clear()
        errs = sum(1 for _, d in items if d.severity == "error")
        warns = sum(1 for _, d in items if d.severity == "warning")
        infos = sum(1 for _, d in items if d.severity == "info")
        self.summary_lbl.config(text=f"Errors: {errs}   Warnings: {warns}   Info: {infos}")
        for fp, d in items:
            iid = self.tree.insert("", "end", values=(d.severity.upper(), d.code, Path(fp).name if fp else "Untitled.py", d.line, d.message))
            self.diag_map[iid] = (fp, d)

    def _jump(self, _e=None) -> None:
        iid = self.tree.focus()
        if iid in self.diag_map:
            fp, d = self.diag_map[iid]
            self.cb.get("open_file", lambda _p, line=1: None)(fp, line=d.line)

    def _apply_fix(self) -> None:
        iid = self.tree.focus()
        if iid in self.diag_map:
            fp, d = self.diag_map[iid]
            self.cb.get("apply_diag_fix", lambda _fp, _d: None)(fp, d)


class DebuggerTab(tk.Frame):
    """Visual Debugger UI: step toolbar, Variables, Watches, Call Stack, and Debug Console."""

    def __init__(self, master: tk.Widget, p: Dict[str, str], icons: IconRegistry, dbg: DebuggerController, callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=p["bg_gold_light"])
        self.p = p
        self.icons = icons
        self.dbg = dbg
        self.cb = callbacks
        self.fonts = get_fonts()
        self.watches: List[str] = []
        self.stack_data: List[Dict[str, Any]] = []

        bar = tk.Frame(self, bg=p["blue_chrome"], padx=6, pady=3)
        bar.pack(fill="x")
        ttk.Button(bar, text="Continue (F5)", image=icons.get("continue", 15), compound="left", style="Tool.TButton", command=dbg.continue_exec).pack(side="left", padx=2)
        ttk.Button(bar, text="Step Over (F10)", image=icons.get("step_over", 15), compound="left", style="Tool.TButton", command=dbg.step_over).pack(side="left", padx=2)
        ttk.Button(bar, text="Step Into (F11)", image=icons.get("step_into", 15), compound="left", style="Tool.TButton", command=dbg.step_into).pack(side="left", padx=2)
        ttk.Button(bar, text="Step Out", image=icons.get("step_out", 15), compound="left", style="Tool.TButton", command=dbg.step_out).pack(side="left", padx=2)
        ttk.Button(bar, text="Stop", image=icons.get("stop", 15), compound="left", style="Gold.TButton", command=lambda: self.cb.get("stop_debug", dbg.stop)()).pack(side="left", padx=4)
        self.state_lbl = tk.Label(bar, text="Debugger Ready", bg=p["blue_chrome"], fg=p["fg_black"], font=self.fonts["ui_small_bold"])
        self.state_lbl.pack(side="right", padx=6)

        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True)

        # Left: Variables + Watches
        left_nb = ttk.Notebook(paned)
        var_frame = tk.Frame(left_nb, bg=p["bg_gold_light"])
        self.vars_tree = ttk.Treeview(var_frame, columns=("name", "type", "value"), show="headings")
        for col, w, title in [("name", 130, "Variable"), ("type", 90, "Type"), ("value", 240, "Value")]:
            self.vars_tree.heading(col, text=title)
            self.vars_tree.column(col, width=w, anchor="w")
        self.vars_tree.pack(fill="both", expand=True)
        left_nb.add(var_frame, text="Variables")

        watch_frame = tk.Frame(left_nb, bg=p["bg_gold_light"])
        w_bar = tk.Frame(watch_frame, bg=p["bg_gold_medium"])
        w_bar.pack(fill="x")
        ttk.Button(w_bar, text="+ Add Watch", style="Tool.TButton", command=self._add_watch).pack(side="left", padx=4, pady=2)
        ttk.Button(w_bar, text="- Remove", style="Tool.TButton", command=self._remove_watch).pack(side="left", padx=2, pady=2)
        self.watch_tree = ttk.Treeview(watch_frame, columns=("expr", "value", "type"), show="headings")
        for col, w, title in [("expr", 150, "Expression"), ("value", 220, "Result"), ("type", 80, "Type")]:
            self.watch_tree.heading(col, text=title)
            self.watch_tree.column(col, width=w, anchor="w")
        self.watch_tree.pack(fill="both", expand=True)
        left_nb.add(watch_frame, text="Watches")
        paned.add(left_nb, weight=2)

        # Middle: Call Stack
        stack_frame = tk.Frame(paned, bg=p["bg_gold_light"])
        tk.Label(stack_frame, text="Call Stack", bg=p["blue_soft"], fg=p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w", padx=6).pack(fill="x")
        self.stack_list = tk.Listbox(stack_frame, bg=p["bg_white"], fg=p["fg_black"], font=self.fonts["ui_small"], selectbackground=p["blue_soft"], selectforeground=p["fg_black"])
        self.stack_list.pack(fill="both", expand=True)
        self.stack_list.bind("<<ListboxSelect>>", self._select_frame)
        paned.add(stack_frame, weight=1)

        # Right: Debug Console
        con_frame = tk.Frame(paned, bg=p["bg_gold_light"])
        tk.Label(con_frame, text="Debug Eval Console", bg=p["blue_soft"], fg=p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w", padx=6).pack(fill="x")
        self.console_out = tk.Text(con_frame, bg=p["bg_white"], fg=p["fg_black"], font=self.fonts["code_small"], state="disabled")
        self.console_out.pack(fill="both", expand=True)
        self.eval_var = tk.StringVar()
        eval_ent = ttk.Entry(con_frame, textvariable=self.eval_var)
        eval_ent.pack(fill="x", padx=2, pady=2)
        eval_ent.bind("<Return>", self._send_eval)
        paned.add(con_frame, weight=2)

    def handle_event(self, evt: Dict[str, Any]) -> None:
        kind = evt.get("event")
        if kind == "stopped":
            self.state_lbl.config(text=f"Paused ({evt.get('reason')}) at {Path(evt.get('file', '')).name}:{evt.get('line')}")
            self.vars_tree.delete(*self.vars_tree.get_children())
            loc_node = self.vars_tree.insert("", "end", values=("Locals", "", ""), open=True)
            for v in evt.get("locals", []):
                self.vars_tree.insert(loc_node, "end", values=(v["name"], v["type"], v["value"]))
            glob_node = self.vars_tree.insert("", "end", values=("Globals", "", ""), open=False)
            for v in evt.get("globals", []):
                self.vars_tree.insert(glob_node, "end", values=(v["name"], v["type"], v["value"]))

            self.stack_data = evt.get("stack", [])
            self.stack_list.delete(0, "end")
            for fr in self.stack_data:
                self.stack_list.insert("end", f"{fr['func']}() — {Path(fr['file']).name}:{fr['line']}")

            # Refresh watches
            self.watch_tree.delete(*self.watch_tree.get_children())
            for idx, expr in enumerate(self.watches):
                self.watch_tree.insert("", "end", iid=f"w_{idx}", values=(expr, "...", ""))
                self.dbg.eval_expr(expr, req_id=f"watch:{idx}")

        elif kind == "resumed":
            self.state_lbl.config(text="Running...")
        elif kind == "exited":
            self.state_lbl.config(text=f"Exited (code {evt.get('code', 0)})")
        elif kind == "eval_result":
            rid = evt.get("id", "")
            if rid.startswith("watch:"):
                idx = int(rid.split(":", 1)[1])
                iid = f"w_{idx}"
                if self.watch_tree.exists(iid):
                    self.watch_tree.item(iid, values=(self.watches[idx], evt.get("value", ""), evt.get("type", "")))
            else:
                self._append_console(f"=> {evt.get('value', '')}\n")
        elif kind == "exception":
            self._append_console(f"[Exception] {evt.get('exc_type')}: {evt.get('message')} (L{evt.get('line')})\n")

    def _add_watch(self) -> None:
        expr = simpledialog.askstring("Add Watch", "Python expression to watch:", parent=self)
        if expr and expr.strip():
            self.watches.append(expr.strip())
            if self.dbg.paused:
                idx = len(self.watches) - 1
                self.watch_tree.insert("", "end", iid=f"w_{idx}", values=(expr.strip(), "...", ""))
                self.dbg.eval_expr(expr.strip(), req_id=f"watch:{idx}")
            else:
                self.watch_tree.insert("", "end", values=(expr.strip(), "<not paused>", ""))

    def _remove_watch(self) -> None:
        sel = self.watch_tree.focus()
        if sel and sel.startswith("w_"):
            idx = int(sel.split("_")[1])
            if 0 <= idx < len(self.watches):
                self.watches.pop(idx)
                self.watch_tree.delete(sel)

    def _select_frame(self, _e=None) -> None:
        sel = self.stack_list.curselection()
        if sel and sel[0] < len(self.stack_data):
            fr = self.stack_data[sel[0]]
            self.dbg.select_frame(fr["index"])
            self.cb.get("open_file", lambda _p, line=1: None)(fr["file"], line=fr["line"])

    def _send_eval(self, _e=None) -> None:
        expr = self.eval_var.get().strip()
        if not expr:
            return
        self.eval_var.set("")
        self._append_console(f">>> {expr}\n")
        if self.dbg.paused:
            self.dbg.eval_expr(expr, req_id="console")
        else:
            self._append_console("Pause debugger at a breakpoint to evaluate frame expressions.\n")

    def _append_console(self, text: str) -> None:
        self.console_out.config(state="normal")
        self.console_out.insert("end", text)
        self.console_out.see("end")
        self.console_out.config(state="disabled")


class TerminalTab(tk.Frame):
    """Built-in Windows PowerShell / CMD terminal emulator."""

    def __init__(self, master: tk.Widget, p: Dict[str, str], cwd: str = "") -> None:
        super().__init__(master, bg=p["bg_gold_light"])
        self.p = p
        self.fonts = get_fonts()
        self.cwd = cwd or os.getcwd()
        self.history: List[str] = []
        self.hist_idx = 0
        self._proc: Optional[subprocess.Popen] = None
        self._q: "queue.Queue[str]" = queue.Queue()

        bar = tk.Frame(self, bg=p["blue_soft"], padx=6, pady=3)
        bar.pack(side="top", fill="x")
        self.cwd_lbl = tk.Label(bar, text=f"Shell ({self.cwd})", bg=p["blue_soft"], fg=p["fg_black"], font=self.fonts["ui_small_bold"])
        self.cwd_lbl.pack(side="left")
        ttk.Button(bar, text="Clear", style="Tool.TButton", command=self.clear).pack(side="right", padx=2)
        ttk.Button(bar, text="Restart Shell", style="Tool.TButton", command=self.start_shell).pack(side="right", padx=2)

        in_row = tk.Frame(self, bg=p["bg_gold_medium"], padx=6, pady=4)
        in_row.pack(side="bottom", fill="x")
        tk.Label(in_row, text="PS>", bg=p["bg_gold_medium"], fg=p["fg_black"], font=self.fonts["code_bold"]).pack(side="left")
        self.cmd_var = tk.StringVar()
        self.entry = ttk.Entry(in_row, textvariable=self.cmd_var)
        self.entry.pack(side="left", fill="x", expand=True, padx=4)
        self.entry.bind("<Return>", self._send_cmd)
        self.entry.bind("<Up>", lambda _e: self._nav_hist(-1))
        self.entry.bind("<Down>", lambda _e: self._nav_hist(1))
        ttk.Button(in_row, text="Run", style="Gold.TButton", command=self._send_cmd).pack(side="right")

        self.out = tk.Text(self, bg=p["bg_white"], fg=p["fg_black"], font=self.fonts["code_small"], wrap="word", height=8, state="disabled")
        ysb = ttk.Scrollbar(self, orient="vertical", command=self.out.yview)
        self.out.configure(yscrollcommand=ysb.set)
        ysb.pack(side="right", fill="y")
        self.out.pack(fill="both", expand=True)
        self.out.bind("<KeyPress>", self._forward_key)

        self.start_shell()
        self._poll_id: Optional[str] = self.after(60, self._drain_queue)
        self.bind("<Destroy>", lambda _e: self.shutdown())

    def set_cwd(self, path: str) -> None:
        if path and os.path.isdir(path):
            self.cwd = path
            self.cwd_lbl.config(text=f"Shell ({self.cwd})")
            if self._proc and self._proc.stdin and self._proc.poll() is None:
                try:
                    self._proc.stdin.write(f'Set-Location -LiteralPath "{path}"\n'.encode("utf-8"))
                    self._proc.stdin.flush()
                except Exception:
                    pass

    def start_shell(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:
                pass
        shell_cmd = ["powershell.exe", "-NoLogo", "-NoExit", "-Command", "-"] if os.name == "nt" else ["/bin/bash"]
        cf = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            self._proc = subprocess.Popen(
                shell_cmd,
                cwd=self.cwd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
                creationflags=cf,
            )
            threading.Thread(target=self._reader, daemon=True).start()
            self._q.put(f"[Anmol Python Studio Terminal ready in {self.cwd}]\n")
        except Exception as exc:
            self._q.put(f"Failed to start shell: {exc}\n")

    def _reader(self) -> None:
        if not self._proc or not self._proc.stdout:
            return
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        try:
            fd = self._proc.stdout.fileno()
            while True:
                chunk = os.read(fd, 4096)
                if not chunk:
                    tail = decoder.decode(b"", final=True)
                    if tail:
                        self._q.put(tail)
                    break
                text = decoder.decode(chunk)
                if text:
                    self._q.put(text)
        except OSError:
            pass

    def run_command(self, cmd: str) -> None:
        if not cmd.strip():
            return
        self.history.append(cmd)
        self.hist_idx = len(self.history)
        self._q.put(f"PS> {cmd}\n")
        if self._proc and self._proc.stdin and self._proc.poll() is None:
            try:
                self._proc.stdin.write((cmd + "\n").encode("utf-8"))
                self._proc.stdin.flush()
            except Exception as exc:
                self._q.put(f"Error: {exc}\n")
        self.entry.focus_set()

    def _drain_queue(self) -> None:
        chunks: List[str] = []
        try:
            while True:
                chunks.append(self._q.get_nowait())
        except queue.Empty:
            pass
        if chunks:
            self.out.config(state="normal")
            self.out.insert("end", "".join(chunks))
            self.out.see("end")
            self.out.config(state="disabled")
        if self.winfo_exists():
            self._poll_id = self.after(60, self._drain_queue)

    def _send_cmd(self, _e=None) -> None:
        cmd = self.cmd_var.get()
        self.cmd_var.set("")
        self._q.put(f"PS> {cmd}\n")
        if cmd.strip():
            self.history.append(cmd)
            self.hist_idx = len(self.history)
        if self._proc and self._proc.stdin and self._proc.poll() is None:
            try:
                self._proc.stdin.write((cmd + "\n").encode("utf-8"))
                self._proc.stdin.flush()
            except Exception as exc:
                self._q.put(f"Error: {exc}\n")

    def _nav_hist(self, delta: int) -> None:
        if not self.history:
            return
        self.hist_idx = max(0, min(len(self.history), self.hist_idx + delta))
        if self.hist_idx < len(self.history):
            self.cmd_var.set(self.history[self.hist_idx])
        else:
            self.cmd_var.set("")

    def _forward_key(self, event: tk.Event) -> Optional[str]:
        if event.state & 0x4:
            return None
        if event.keysym in ("Return", "KP_Enter"):
            self._send_cmd()
            return "break"
        if event.keysym == "BackSpace":
            cur = self.cmd_var.get()
            if cur:
                self.cmd_var.set(cur[:-1])
            self.entry.focus_set()
            self.entry.icursor("end")
            return "break"
        if event.char and event.char.isprintable():
            self.cmd_var.set(self.cmd_var.get() + event.char)
            self.entry.focus_set()
            self.entry.icursor("end")
            return "break"
        return None

    def clear(self) -> None:
        self.out.config(state="normal")
        self.out.delete("1.0", "end")
        self.out.config(state="disabled")

    def shutdown(self) -> None:
        if getattr(self, "_poll_id", None):
            try:
                self.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None
        if self._proc:
            if self._proc.poll() is None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=2)
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
            for pipe in (self._proc.stdin, self._proc.stdout):
                if pipe:
                    try:
                        pipe.close()
                    except Exception:
                        pass
            self._proc = None


class PythonReplTab(tk.Frame):
    """Interactive Python Console (REPL) with live Variable Explorer (Scientific Mode)."""

    def __init__(self, master: tk.Widget, p: Dict[str, str]) -> None:
        super().__init__(master, bg=p["bg_gold_light"])
        self.p = p
        self.fonts = get_fonts()
        self.ns: Dict[str, Any] = {"__name__": "__console__", "input": self._gui_input}
        self.console = code.InteractiveConsole(self.ns)

        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True)

        left = tk.Frame(paned, bg=p["bg_gold_light"])
        bar = tk.Frame(left, bg=p["blue_soft"], padx=6, pady=3)
        bar.pack(side="top", fill="x")
        tk.Label(bar, text=f"Python {sys.version.split()[0]} Interactive Console", bg=p["blue_soft"], fg=p["fg_black"], font=self.fonts["ui_small_bold"]).pack(side="left")
        ttk.Button(bar, text="Reset", style="Tool.TButton", command=self.reset_session).pack(side="right", padx=2)
        ttk.Button(bar, text="Clear", style="Tool.TButton", command=self.clear).pack(side="right", padx=2)

        in_row = tk.Frame(left, bg=p["bg_gold_medium"], padx=6, pady=3)
        in_row.pack(side="bottom", fill="x")
        tk.Label(in_row, text=">>>", bg=p["bg_gold_medium"], fg=p["fg_black"], font=self.fonts["code_bold"]).pack(side="left")
        self.in_var = tk.StringVar()
        ent = ttk.Entry(in_row, textvariable=self.in_var)
        ent.pack(side="left", fill="x", expand=True, padx=4)
        ent.bind("<Return>", lambda _e: self.execute(self.in_var.get(), clear_input=True))
        ttk.Button(in_row, text="Eval", style="Gold.TButton", command=lambda: self.execute(self.in_var.get(), clear_input=True)).pack(side="right")

        self.out = tk.Text(left, bg=p["bg_white"], fg=p["fg_black"], font=self.fonts["code_small"], wrap="word", height=8, width=48, state="disabled")
        self.out.pack(fill="both", expand=True)
        paned.add(left, weight=3)

        # Right: Live Variable Explorer
        right = tk.Frame(paned, bg=p["bg_gold_light"])
        tk.Label(right, text="Variable Explorer", bg=p["blue_soft"], fg=p["fg_black"], font=self.fonts["ui_small_bold"], anchor="w", padx=6, pady=4).pack(fill="x")
        self.var_tree = ttk.Treeview(right, columns=("name", "type", "val"), show="headings")
        for col, w, title in [("name", 100, "Name"), ("type", 80, "Type"), ("val", 170, "Value")]:
            self.var_tree.heading(col, text=title)
            self.var_tree.column(col, width=w, anchor="w")
        self.var_tree.pack(fill="both", expand=True)
        paned.add(right, weight=2)

        self._append(f"Anmol Python Studio — Python {sys.version.split()[0]} Console Ready. Run editor selection anytime!\n")

    def execute(self, code_str: str, clear_input: bool = False) -> None:
        if clear_input:
            self.in_var.set("")
        if not code_str.strip():
            return
        self._append(f">>> {code_str}\n")
        buf = io.StringIO()
        err_buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err_buf):
            try:
                if "\n" in code_str:
                    exec(compile(code_str, "<repl>", "exec"), self.ns)
                else:
                    try:
                        val = eval(compile(code_str, "<repl>", "eval"), self.ns)
                        if val is not None:
                            print(repr(val))
                    except SyntaxError:
                        exec(compile(code_str, "<repl>", "exec"), self.ns)
            except Exception:
                import traceback
                traceback.print_exc()
        if buf.getvalue():
            self._append(buf.getvalue())
        if err_buf.getvalue():
            self._append(err_buf.getvalue())
        self._refresh_vars()

    def _refresh_vars(self) -> None:
        self.var_tree.delete(*self.var_tree.get_children())
        for k, v in sorted(self.ns.items()):
            if k.startswith("_") or callable(v) and getattr(v, "__module__", "") == "builtins":
                continue
            r = repr(v)
            if len(r) > 120:
                r = r[:120] + "..."
            self.var_tree.insert("", "end", values=(k, type(v).__name__, r))

    def _append(self, text: str) -> None:
        self.out.config(state="normal")
        self.out.insert("end", text)
        self.out.see("end")
        self.out.config(state="disabled")

    def clear(self) -> None:
        self.out.config(state="normal")
        self.out.delete("1.0", "end")
        self.out.config(state="disabled")

    def _gui_input(self, prompt: Any = "") -> str:
        res = simpledialog.askstring("Python input()", str(prompt) if prompt else "Enter value:", parent=self)
        if res is None:
            raise EOFError("Input cancelled")
        self._append(f"{prompt}{res}\n")
        return res

    def reset_session(self) -> None:
        self.ns = {"__name__": "__console__", "input": self._gui_input}
        self.console = code.InteractiveConsole(self.ns)
        self._refresh_vars()
        self._append("[Session reset]\n")


class ProfilerTab(tk.Frame):
    """Visual cProfile hotspot explorer."""

    def __init__(self, master: tk.Widget, p: Dict[str, str], callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=p["bg_gold_light"])
        self.p = p
        self.cb = callbacks
        self.fonts = get_fonts()
        self.row_loc: Dict[str, tuple[str, int]] = {}

        bar = tk.Frame(self, bg=p["blue_soft"], padx=6, pady=3)
        bar.pack(fill="x")
        self.summary_lbl = tk.Label(bar, text="Run 'Profile Script' to inspect CPU hotspots", bg=p["blue_soft"], fg=p["fg_black"], font=self.fonts["ui_small_bold"])
        self.summary_lbl.pack(side="left")
        ttk.Button(bar, text="Profile Active File", style="Gold.TButton", command=lambda: self.cb.get("profile_active", lambda: None)()).pack(side="right")

        cols = ("func", "calls", "tottime", "cumtime", "percall", "loc")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=7)
        for col, w, title in [("func", 180, "Function"), ("calls", 70, "Calls"), ("tottime", 85, "TotTime (s)"), ("cumtime", 85, "CumTime (s)"), ("percall", 85, "PerCall (s)"), ("loc", 250, "Location")]:
            self.tree.heading(col, text=title)
            self.tree.column(col, width=w, anchor="w")
        ysb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        ysb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-Button-1>", self._jump)

    def show_results(self, rows: List[ProfileRow], elapsed: float) -> None:
        self.tree.delete(*self.tree.get_children())
        self.row_loc.clear()
        self.summary_lbl.config(text=f"Profiled in {elapsed:.3f}s — showing top {len(rows)} hotspot(s)")
        for r in rows:
            loc = f"{Path(r.file_path).name}:{r.line}"
            iid = self.tree.insert("", "end", values=(r.func, r.calls, f"{r.tottime:.5f}", f"{r.cumtime:.5f}", f"{r.percall:.6f}", loc))
            self.row_loc[iid] = (r.file_path, r.line)

    def _jump(self, _e=None) -> None:
        iid = self.tree.focus()
        if iid in self.row_loc:
            fp, ln = self.row_loc[iid]
            if os.path.exists(fp):
                self.cb.get("open_file", lambda _p, line=1: None)(fp, line=ln)


class TestsTab(tk.Frame):
    """Unit Test discovery and results runner."""

    def __init__(self, master: tk.Widget, p: Dict[str, str], callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=p["bg_gold_light"])
        self.p = p
        self.cb = callbacks
        self.fonts = get_fonts()
        self.msg_map: Dict[str, str] = {}

        bar = tk.Frame(self, bg=p["blue_soft"], padx=6, pady=3)
        bar.pack(fill="x")
        self.summary_lbl = tk.Label(bar, text="Ready to run unit tests", bg=p["blue_soft"], fg=p["fg_black"], font=self.fonts["ui_small_bold"])
        self.summary_lbl.pack(side="left")
        ttk.Button(bar, text="Run All Workspace Tests", style="Gold.TButton", command=lambda: self.cb.get("run_all_tests", lambda: None)()).pack(side="right", padx=2)
        ttk.Button(bar, text="Run Active File Tests", style="Tool.TButton", command=lambda: self.cb.get("run_file_tests", lambda: None)()).pack(side="right", padx=2)

        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(paned, columns=("status", "test", "ms"), show="headings")
        for col, w, title in [("status", 80, "Status"), ("test", 320, "Test Case"), ("ms", 80, "Time (ms)")]:
            self.tree.heading(col, text=title)
            self.tree.column(col, width=w, anchor="w")
        self.tree.bind("<<TreeviewSelect>>", self._show_msg)
        paned.add(self.tree, weight=2)

        self.detail = tk.Text(paned, bg=p["bg_white"], fg=p["fg_black"], font=self.fonts["code_small"], state="disabled")
        paned.add(self.detail, weight=2)

    def show_results(self, items: List[TestResultItem], raw_log: str) -> None:
        self.tree.delete(*self.tree.get_children())
        self.msg_map.clear()
        passed = sum(1 for i in items if i.status == "pass")
        failed = sum(1 for i in items if i.status in ("fail", "error"))
        skipped = sum(1 for i in items if i.status == "skip")
        self.summary_lbl.config(text=f"Total: {len(items)}   Passed: {passed}   Failed/Err: {failed}   Skipped: {skipped}")
        for it in items:
            iid = self.tree.insert("", "end", values=(it.status.upper(), it.test_id, f"{it.duration_ms:.2f}"))
            self.msg_map[iid] = it.message or "Passed cleanly."
        self.detail.config(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", raw_log or "Select a test case to inspect assertion details.")
        self.detail.config(state="disabled")

    def _show_msg(self, _e=None) -> None:
        iid = self.tree.focus()
        if iid in self.msg_map:
            self.detail.config(state="normal")
            self.detail.delete("1.0", "end")
            self.detail.insert("1.0", self.msg_map[iid])
            self.detail.config(state="disabled")


class BottomPanelHost(tk.Frame):
    """Tabbed container hosting Run, Problems, Debugger, Terminal, Python REPL, Profiler, and Tests."""

    def __init__(self, master: tk.Widget, palette: Dict[str, str], icons: IconRegistry, dbg: DebuggerController, callbacks: Dict[str, Callable[..., Any]]) -> None:
        super().__init__(master, bg=palette["blue_chrome"])
        self.p = palette
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True)

        self.output_tab = RunOutputTab(
            self.nb,
            palette,
            callbacks.get("stop_run", lambda: None),
            callbacks.get("send_stdin", lambda _s: None),
            callbacks.get("run_in_terminal"),
        )
        self.problems_tab = ProblemsTab(self.nb, palette, callbacks)
        self.debugger_tab = DebuggerTab(self.nb, palette, icons, dbg, callbacks)
        self.terminal_tab = TerminalTab(self.nb, palette)
        self.repl_tab = PythonReplTab(self.nb, palette)
        self.profiler_tab = ProfilerTab(self.nb, palette, callbacks)
        self.tests_tab = TestsTab(self.nb, palette, callbacks)

        self.nb.add(self.output_tab, text=" Run Output ")
        self.nb.add(self.problems_tab, text=" Problems ")
        self.nb.add(self.debugger_tab, text=" Debugger ")
        self.nb.add(self.terminal_tab, text=" Terminal ")
        self.nb.add(self.repl_tab, text=" Python Console ")
        self.nb.add(self.profiler_tab, text=" Profiler ")
        self.nb.add(self.tests_tab, text=" Tests ")

    def focus_tab(self, tab_widget: tk.Widget) -> None:
        self.nb.select(tab_widget)
