"""Visual Python Debugger controller managing child process & TCP JSON-RPC socket."""

from __future__ import annotations

import codecs
import json
import os
import queue
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


class DebuggerController:
    """Controls a live debug session using aurumpy.core.debug_agent over loopback TCP."""

    def __init__(self, event_queue: "queue.Queue[Dict[str, Any]]") -> None:
        self.event_queue = event_queue
        self._server: Optional[socket.socket] = None
        self._conn: Optional[socket.socket] = None
        self._proc: Optional[subprocess.Popen] = None
        self._send_lock = threading.Lock()
        self.running = False
        self.paused = False

    def start(
        self,
        python_exe: str,
        script_path: str,
        cwd: str,
        breakpoints: Dict[str, List[Dict[str, Any]]],
    ) -> None:
        """Launch script under debugger with initial breakpoints."""
        self.stop()
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(1)
        port = self._server.getsockname()[1]

        ide_root = str(Path(__file__).resolve().parents[2])
        env = os.environ.copy()
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = ide_root + (os.pathsep + existing_pp if existing_pp else "")
        env["PYTHONUNBUFFERED"] = "1"

        cmd = [python_exe or sys.executable, "-u", "-m", "aurumpy.core.debug_agent", str(port), script_path]
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self._proc = subprocess.Popen(
            cmd,
            cwd=cwd or str(Path(script_path).parent),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.PIPE,
            bufsize=0,
            creationflags=creationflags,
        )
        self.running = True
        self.paused = False

        threading.Thread(target=self._accept_and_read, args=(breakpoints,), daemon=True).start()
        threading.Thread(target=self._pipe_reader, args=(self._proc.stdout, "stdout"), daemon=True).start()
        threading.Thread(target=self._pipe_reader, args=(self._proc.stderr, "stderr"), daemon=True).start()

    def _pipe_reader(self, pipe, stream_name: str) -> None:
        if pipe is None:
            return
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        try:
            fd = pipe.fileno()
            while True:
                chunk = os.read(fd, 4096)
                if not chunk:
                    tail = decoder.decode(b"", final=True)
                    if tail:
                        self.event_queue.put({"event": "output", "stream": stream_name, "text": tail})
                    break
                text = decoder.decode(chunk)
                if text:
                    self.event_queue.put({"event": "output", "stream": stream_name, "text": text})
        except Exception:
            pass

    def _accept_and_read(self, breakpoints: Dict[str, List[Dict[str, Any]]]) -> None:
        try:
            assert self._server is not None
            self._server.settimeout(12)
            conn, _ = self._server.accept()
            conn.settimeout(None)
            self._conn = conn
        except Exception as exc:
            self.running = False
            self.event_queue.put({"event": "exited", "code": -1, "error": f"Debugger failed to connect: {exc}"})
            return

        # Flatten and send initial breakpoints
        flat_bps: List[Dict[str, Any]] = []
        for fp, entries in breakpoints.items():
            for entry in entries:
                flat_bps.append({"file": fp, "line": entry["line"], "condition": entry.get("condition", "")})
        self._send({"cmd": "set_breakpoints", "breakpoints": flat_bps})
        self._send({"cmd": "start"})

        buf = b""
        while True:
            try:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    if not raw.strip():
                        continue
                    evt = json.loads(raw.decode("utf-8"))
                    if evt.get("event") == "stopped":
                        self.paused = True
                    elif evt.get("event") in ("resumed", "exited"):
                        self.paused = False
                    if evt.get("event") == "exited":
                        self.running = False
                    self.event_queue.put(evt)
            except Exception:
                break

        self.running = False
        self.paused = False
        self.event_queue.put({"event": "exited", "code": 0})

    def _send(self, payload: Dict[str, Any]) -> None:
        if not self._conn:
            return
        msg = (json.dumps(payload) + "\n").encode("utf-8")
        with self._send_lock:
            try:
                self._conn.sendall(msg)
            except OSError:
                pass

    def sync_breakpoints(self, breakpoints: Dict[str, List[Dict[str, Any]]]) -> None:
        if not self.running:
            return
        flat_bps = []
        for fp, entries in breakpoints.items():
            for entry in entries:
                flat_bps.append({"file": fp, "line": entry["line"], "condition": entry.get("condition", "")})
        self._send({"cmd": "set_breakpoints", "breakpoints": flat_bps})

    def continue_exec(self) -> None:
        self._send({"cmd": "continue"})

    def step_over(self) -> None:
        self._send({"cmd": "step_over"})

    def step_into(self) -> None:
        self._send({"cmd": "step_into"})

    def step_out(self) -> None:
        self._send({"cmd": "step_out"})

    def select_frame(self, index: int) -> None:
        self._send({"cmd": "select_frame", "index": index})

    def eval_expr(self, expr: str, req_id: str = "console") -> None:
        self._send({"cmd": "eval", "expr": expr, "id": req_id})

    def send_stdin(self, text: str) -> None:
        if self._proc and self._proc.stdin:
            try:
                self._proc.stdin.write((text + "\n").encode("utf-8"))
                self._proc.stdin.flush()
            except Exception:
                pass

    def stop(self) -> None:
        self.running = False
        self.paused = False
        try:
            self._send({"cmd": "stop"})
        except Exception:
            pass
        if self._conn:
            try:
                self._conn.close()
            except OSError:
                pass
            self._conn = None
        if self._server:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None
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
            for pipe in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                if pipe:
                    try:
                        pipe.close()
                    except Exception:
                        pass
            self._proc = None
