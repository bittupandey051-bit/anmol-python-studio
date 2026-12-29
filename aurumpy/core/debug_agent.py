"""Standalone bdb-based Python visual debug agent running in the target process."""

from __future__ import annotations

import bdb
import json
import os
import queue
import runpy
import socket
import sys
import threading
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _safe_repr(val: Any, limit: int = 180) -> str:
    try:
        r = repr(val)
    except Exception as exc:
        r = f"<unprintable {type(val).__name__}: {exc}>"
    if len(r) > limit:
        return r[:limit] + "..."
    return r


def _serialize_vars(mapping: Dict[str, Any]) -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    for k, v in list(mapping.items()):
        if k.startswith("__") and k.endswith("__"):
            continue
        items.append({
            "name": str(k),
            "type": type(v).__name__,
            "value": _safe_repr(v),
        })
    items.sort(key=lambda d: d["name"].lower())
    return items[:120]


class AurumDebugAgent(bdb.Bdb):
    """BDB debugger communicating over newline-delimited JSON TCP socket."""

    def __init__(self, conn: socket.socket, target_root: str) -> None:
        super().__init__()
        self.conn = conn
        self.target_root = os.path.normcase(os.path.abspath(target_root))
        self.agent_file = os.path.normcase(os.path.abspath(__file__))
        self.cmd_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self.conditions: Dict[Tuple[str, int], str] = {}
        self.frames: List[Any] = []
        self.selected_frame_idx = 0
        self.started_event = threading.Event()
        self.stopped = False
        self._entered_script = False
        self._send_lock = threading.Lock()
        self._reader_thread = threading.Thread(target=self._read_loop, daemon=True)
        self._reader_thread.start()

    def send(self, payload: Dict[str, Any]) -> None:
        msg = (json.dumps(payload) + "\n").encode("utf-8", errors="replace")
        with self._send_lock:
            try:
                self.conn.sendall(msg)
            except OSError:
                pass

    def _read_loop(self) -> None:
        buf = b""
        while True:
            try:
                chunk = self.conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line.strip():
                        continue
                    cmd = json.loads(line.decode("utf-8"))
                    self._handle_async_cmd(cmd)
            except Exception:
                break
        self.cmd_queue.put({"cmd": "stop"})

    def _handle_async_cmd(self, cmd: Dict[str, Any]) -> None:
        action = cmd.get("cmd")
        if action == "set_breakpoints":
            self.clear_all_breaks()
            self.conditions.clear()
            for bp in cmd.get("breakpoints", []):
                fp = self.canonic(bp["file"])
                ln = int(bp["line"])
                cond = (bp.get("condition") or "").strip()
                self.set_break(fp, ln, cond=cond or None)
                if cond:
                    self.conditions[(fp, ln)] = cond
        elif action == "start":
            self.started_event.set()
        elif action == "stop":
            self.stopped = True
            self.set_quit()
            self.cmd_queue.put(cmd)
        else:
            self.cmd_queue.put(cmd)

    def user_line(self, frame) -> None:
        fn = self.canonic(frame.f_code.co_filename)
        if fn == self.agent_file or fn.startswith("<"):
            return
        if not self._entered_script:
            self._entered_script = True
            if not self.break_here(frame):
                self.set_continue()
                return
        elif not self.break_here(frame) and not self.stop_here(frame):
            return
        self._pause(frame, "breakpoint" if self.break_here(frame) else "step")

    def user_exception(self, frame, exc_info) -> None:
        exc_type, exc_val, _ = exc_info
        fn = self.canonic(frame.f_code.co_filename)
        if fn == self.agent_file or "runpy.py" in fn:
            return
        self.send({
            "event": "exception",
            "file": frame.f_code.co_filename,
            "line": frame.f_lineno,
            "exc_type": exc_type.__name__,
            "message": str(exc_val),
        })

    def _collect_frames(self, frame) -> List[Any]:
        stack = []
        cur = frame
        while cur is not None:
            fn = os.path.normcase(os.path.abspath(cur.f_code.co_filename))
            if fn != self.agent_file and "runpy.py" not in fn and "<frozen" not in cur.f_code.co_filename:
                stack.append(cur)
            cur = cur.f_back
        return stack

    def _pause(self, frame, reason: str) -> None:
        self.frames = self._collect_frames(frame)
        self.selected_frame_idx = 0
        self._emit_stopped_state(reason)

        while not self.stopped:
            cmd = self.cmd_queue.get()
            action = cmd.get("cmd")
            if action == "continue":
                self.set_continue()
                self.send({"event": "resumed"})
                return
            elif action == "step_over":
                self.set_next(frame)
                self.send({"event": "resumed"})
                return
            elif action == "step_into":
                self.set_step()
                self.send({"event": "resumed"})
                return
            elif action == "step_out":
                self.set_return(frame)
                self.send({"event": "resumed"})
                return
            elif action == "select_frame":
                idx = int(cmd.get("index", 0))
                if 0 <= idx < len(self.frames):
                    self.selected_frame_idx = idx
                    self._emit_stopped_state("frame_select")
            elif action == "eval":
                expr = cmd.get("expr", "")
                req_id = cmd.get("id", "")
                target_frame = self.frames[self.selected_frame_idx] if self.frames else frame
                try:
                    val = eval(expr, target_frame.f_globals, target_frame.f_locals)
                    self.send({"event": "eval_result", "id": req_id, "ok": True, "value": _safe_repr(val, 400), "type": type(val).__name__})
                except Exception as exc:
                    self.send({"event": "eval_result", "id": req_id, "ok": False, "value": f"{type(exc).__name__}: {exc}", "type": "error"})
            elif action == "stop":
                self.set_quit()
                return

    def _emit_stopped_state(self, reason: str) -> None:
        if not self.frames:
            return
        cur = self.frames[self.selected_frame_idx]
        stack_payload = [
            {
                "index": i,
                "func": fr.f_code.co_name,
                "file": fr.f_code.co_filename,
                "line": fr.f_lineno,
            }
            for i, fr in enumerate(self.frames)
        ]
        self.send({
            "event": "stopped",
            "reason": reason,
            "file": cur.f_code.co_filename,
            "line": cur.f_lineno,
            "stack": stack_payload,
            "locals": _serialize_vars(cur.f_locals),
            "globals": _serialize_vars({k: v for k, v in cur.f_globals.items() if not callable(v) or not getattr(v, "__module__", "").startswith("builtins")}),
        })


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit(2)
    port = int(sys.argv[1])
    script_path = os.path.abspath(sys.argv[2])
    sys.argv = [script_path] + sys.argv[3:]
    script_dir = str(Path(script_path).parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)

    sock = socket.create_connection(("127.0.0.1", port), timeout=10)
    sock.settimeout(None)
    agent = AurumDebugAgent(sock, script_dir)
    agent.send({"event": "ready", "file": script_path})
    agent.started_event.wait(timeout=10)

    exit_code = 0
    try:
        source = Path(script_path).read_text(encoding="utf-8", errors="replace")
        code_obj = compile(source, script_path, "exec")
        script_globals = {
            "__name__": "__main__",
            "__file__": script_path,
            "__package__": None,
            "__cached__": None,
        }
        agent.run(code_obj, script_globals, script_globals)
    except bdb.BdbQuit:
        exit_code = 0
    except SystemExit as exc:
        exit_code = exc.code if isinstance(exc.code, int) else 0
    except Exception:
        traceback.print_exc()
        exit_code = 1
    finally:
        agent.send({"event": "exited", "code": exit_code})
        try:
            sock.close()
        except OSError:
            pass


if __name__ == "__main__":
    main()
