"""Execution engine: Script Runner, cProfile Visual Profiler, Unit Test Runner, and Venv/Pip Manager."""

from __future__ import annotations

import codecs
import json
import os
import pstats
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class ProfileRow:
    """Parsed cProfile performance hotspot entry."""

    func: str
    file_path: str
    line: int
    calls: int
    tottime: float
    cumtime: float
    percall: float


@dataclass
class TestResultItem:
    """Individual unittest result record."""

    test_id: str
    status: str  # pass, fail, error, skip
    duration_ms: float
    message: str = ""


class ScriptRunner:
    """Runs Python scripts asynchronously with live stdout/stderr streaming."""

    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self.running = False

    def run(
        self,
        python_exe: str,
        script_path: str,
        cwd: str,
        on_output: Callable[[str, str], None],
        on_exit: Callable[[int, float], None],
        args: Optional[List[str]] = None,
    ) -> None:
        self.stop()
        t0 = time.perf_counter()
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        cmd = [python_exe or sys.executable, "-u", script_path] + (args or [])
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

        def _read(stream, tag: str) -> None:
            if stream is None:
                return
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            try:
                fd = stream.fileno()
                while True:
                    chunk = os.read(fd, 4096)
                    if not chunk:
                        tail = decoder.decode(b"", final=True)
                        if tail:
                            on_output(tag, tail)
                        break
                    text = decoder.decode(chunk)
                    if text:
                        on_output(tag, text)
            except OSError:
                pass

        def _wait() -> None:
            proc = self._proc
            if proc is None:
                return
            t_out = threading.Thread(target=_read, args=(proc.stdout, "stdout"), daemon=True)
            t_err = threading.Thread(target=_read, args=(proc.stderr, "stderr"), daemon=True)
            t_out.start()
            t_err.start()
            code = proc.wait()
            t_out.join(timeout=1)
            t_err.join(timeout=1)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe:
                    try:
                        pipe.close()
                    except Exception:
                        pass
            self.running = False
            elapsed = time.perf_counter() - t0
            on_exit(code, elapsed)

        threading.Thread(target=_wait, daemon=True).start()

    def send_stdin(self, text: str) -> None:
        if self._proc and self._proc.stdin and self.running:
            try:
                self._proc.stdin.write((text + "\n").encode("utf-8"))
                self._proc.stdin.flush()
            except Exception:
                pass

    def stop(self) -> None:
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
        self.running = False


def run_cprofile(
    python_exe: str,
    script_path: str,
    cwd: str,
) -> Tuple[bool, str, List[ProfileRow], float]:
    """Execute script under cProfile and return structured hotspot rows."""
    t0 = time.perf_counter()
    with tempfile.NamedTemporaryFile(suffix=".prof", delete=False) as tf:
        prof_path = tf.name
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            [python_exe or sys.executable, "-m", "cProfile", "-o", prof_path, script_path],
            cwd=cwd or str(Path(script_path).parent),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=creationflags,
        )
        elapsed = time.perf_counter() - t0
        rows: List[ProfileRow] = []
        if Path(prof_path).exists() and Path(prof_path).stat().st_size > 0:
            stats = pstats.Stats(prof_path)
            for (filename, line, funcname), (cc, nc, tt, ct, _) in stats.stats.items():
                rows.append(
                    ProfileRow(
                        func=funcname,
                        file_path=filename,
                        line=line,
                        calls=nc,
                        tottime=tt,
                        cumtime=ct,
                        percall=ct / nc if nc else 0.0,
                    )
                )
            rows.sort(key=lambda r: r.cumtime, reverse=True)
        out = (proc.stdout or "") + (proc.stderr or "")
        return proc.returncode == 0, out, rows[:150], elapsed
    except Exception as exc:
        return False, str(exc), [], time.perf_counter() - t0
    finally:
        Path(prof_path).unlink(missing_ok=True)


_TEST_HARNESS_CODE = r"""
import json, sys, time, unittest

start_dir = sys.argv[1]
pattern = sys.argv[2] if len(sys.argv) > 2 else "test*.py"
loader = unittest.TestLoader()
suite = loader.discover(start_dir=start_dir, pattern=pattern)

results = []

class JsonResult(unittest.TestResult):
    def startTest(self, test):
        super().startTest(test)
        self._t0 = time.perf_counter()

    def _rec(self, test, status, msg=""):
        ms = (time.perf_counter() - self._t0) * 1000.0
        results.append({"id": test.id(), "status": status, "ms": round(ms, 2), "msg": msg})

    def addSuccess(self, test):
        self._rec(test, "pass")

    def addFailure(self, test, err):
        self._rec(test, "fail", self._exc_info_to_string(err, test))

    def addError(self, test, err):
        self._rec(test, "error", self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        self._rec(test, "skip", reason)

res = JsonResult()
suite.run(res)
print("__AURUM_TEST_JSON__" + json.dumps(results))
"""


def run_unittest_suite(
    python_exe: str,
    target_dir: str,
    pattern: str = "test*.py",
) -> Tuple[List[TestResultItem], str]:
    """Discover and execute unittest tests in target_dir, returning structured results."""
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            [python_exe or sys.executable, "-c", _TEST_HARNESS_CODE, target_dir, pattern],
            cwd=target_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=creationflags,
        )
        items: List[TestResultItem] = []
        raw_log_lines: List[str] = []
        for ln in proc.stdout.splitlines():
            if ln.startswith("__AURUM_TEST_JSON__"):
                payload = json.loads(ln[len("__AURUM_TEST_JSON__") :])
                for row in payload:
                    items.append(TestResultItem(row["id"], row["status"], row["ms"], row.get("msg", "")))
            else:
                raw_log_lines.append(ln)
        if proc.stderr:
            raw_log_lines.append(proc.stderr)
        return items, "\n".join(raw_log_lines)
    except Exception as exc:
        return [], str(exc)


class EnvManager:
    """Manage Python virtual environments and pip packages."""

    @staticmethod
    def discover_interpreters(workspace: str = "") -> List[str]:
        found: List[str] = [sys.executable]
        if workspace:
            for cand in (".venv", "venv", "env"):
                p = Path(workspace) / cand / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                if p.exists() and str(p) not in found:
                    found.append(str(p))
        py_launcher = shutil.which("py")
        if py_launcher:
            try:
                cf = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
                out = subprocess.check_output([py_launcher, "-0p"], text=True, stderr=subprocess.DEVNULL, creationflags=cf)
                for ln in out.splitlines():
                    parts = ln.strip().split(None, 1)
                    if len(parts) == 2 and Path(parts[1].strip()).exists():
                        p = parts[1].strip()
                        if p not in found:
                            found.append(p)
            except Exception:
                pass
        return found

    @staticmethod
    def create_venv(base_python: str, target_dir: str) -> Tuple[bool, str, str]:
        venv_path = Path(target_dir) / ".venv"
        cf = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            [base_python or sys.executable, "-m", "venv", str(venv_path)],
            capture_output=True,
            text=True,
            creationflags=cf,
        )
        exe = venv_path / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        return proc.returncode == 0, str(exe), (proc.stdout + proc.stderr).strip()

    @staticmethod
    def list_packages(python_exe: str) -> List[Dict[str, str]]:
        cf = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            proc = subprocess.run(
                [python_exe or sys.executable, "-m", "pip", "list", "--format=json"],
                capture_output=True,
                text=True,
                timeout=20,
                creationflags=cf,
            )
            if proc.returncode == 0:
                return json.loads(proc.stdout)
        except Exception:
            pass
        return []

    @staticmethod
    def pip_action(python_exe: str, action: str, package: str) -> Tuple[bool, str]:
        cf = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        args = [python_exe or sys.executable, "-m", "pip", action]
        if action == "install":
            args.extend(["--upgrade", package])
        elif action == "uninstall":
            args.extend(["-y", package])
        else:
            args.append(package)
        proc = subprocess.run(args, capture_output=True, text=True, timeout=120, creationflags=cf)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
