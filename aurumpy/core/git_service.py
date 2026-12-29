"""Git integration service for repository status, diff, stage, commit, log, blame, and gutter markers."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


@dataclass
class GitFileStatus:
    path: str
    xy: str
    staged: bool
    label: str


@dataclass
class GitCommit:
    short_hash: str
    author: str
    rel_date: str
    subject: str


class GitService:
    """Thin, safe wrapper around the system git executable."""

    def __init__(self) -> None:
        self.git_exe = shutil.which("git") or (
            r"C:\Program Files\Git\cmd\git.exe" if Path(r"C:\Program Files\Git\cmd\git.exe").exists() else ""
        )

    def _run(self, root: str, args: List[str], timeout: int = 10) -> Tuple[int, str, str]:
        if not self.git_exe or not root:
            return 1, "", "Git is not available or no folder is open."
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            proc = subprocess.run(
                [self.git_exe] + args,
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=creationflags,
            )
            return proc.returncode, proc.stdout, proc.stderr
        except Exception as exc:
            return 1, "", str(exc)

    def is_repo(self, root: str) -> bool:
        code, out, _ = self._run(root, ["rev-parse", "--is-inside-work-tree"])
        return code == 0 and out.strip() == "true"

    def init_repo(self, root: str) -> Tuple[bool, str]:
        code, out, err = self._run(root, ["init"])
        return code == 0, (out or err).strip()

    def get_branch(self, root: str) -> str:
        code, out, _ = self._run(root, ["rev-parse", "--abbrev-ref", "HEAD"])
        return out.strip() if code == 0 else "no-repo"

    def get_status(self, root: str) -> Tuple[str, List[GitFileStatus]]:
        if not self.is_repo(root):
            return "Not a Git repo", []
        branch = self.get_branch(root)
        code, out, _ = self._run(root, ["status", "--porcelain"])
        items: List[GitFileStatus] = []
        if code != 0:
            return branch, items
        for ln in out.splitlines():
            if len(ln) < 4:
                continue
            x, y = ln[0], ln[1]
            rel = ln[3:].strip().strip('"')
            if x == "?" and y == "?":
                items.append(GitFileStatus(rel, "??", False, "Untracked"))
            else:
                if x != " ":
                    items.append(GitFileStatus(rel, x, True, f"Staged ({x})"))
                if y != " ":
                    items.append(GitFileStatus(rel, y, False, f"Modified ({y})"))
        return branch, items

    def stage_file(self, root: str, rel_path: str) -> Tuple[bool, str]:
        code, out, err = self._run(root, ["add", "--", rel_path])
        return code == 0, err or out

    def unstage_file(self, root: str, rel_path: str) -> Tuple[bool, str]:
        code, out, err = self._run(root, ["restore", "--staged", "--", rel_path])
        if code != 0:
            code, out, err = self._run(root, ["reset", "HEAD", "--", rel_path])
        return code == 0, err or out

    def stage_all(self, root: str) -> Tuple[bool, str]:
        code, out, err = self._run(root, ["add", "-A"])
        return code == 0, err or out

    def discard_file(self, root: str, rel_path: str) -> Tuple[bool, str]:
        code, out, err = self._run(root, ["checkout", "--", rel_path])
        return code == 0, err or out

    def commit(self, root: str, message: str) -> Tuple[bool, str]:
        if not message.strip():
            return False, "Commit message cannot be empty."
        code, out, err = self._run(root, ["commit", "-m", message.strip()])
        return code == 0, (out or err).strip()

    def get_diff(self, root: str, rel_path: Optional[str] = None, staged: bool = False) -> str:
        args = ["diff"]
        if staged:
            args.append("--cached")
        if rel_path:
            args.extend(["--", rel_path])
        code, out, err = self._run(root, args)
        return out if code == 0 else err

    def get_log(self, root: str, limit: int = 30) -> List[GitCommit]:
        code, out, _ = self._run(root, ["log", f"-n{limit}", "--pretty=format:%h|%an|%ar|%s"])
        commits: List[GitCommit] = []
        if code != 0:
            return commits
        for ln in out.splitlines():
            parts = ln.split("|", 3)
            if len(parts) == 4:
                commits.append(GitCommit(*parts))
        return commits

    def get_branches(self, root: str) -> List[str]:
        code, out, _ = self._run(root, ["branch", "--format=%(refname:short)"])
        return [b.strip() for b in out.splitlines() if b.strip()] if code == 0 else []

    def checkout_branch(self, root: str, name: str, create: bool = False) -> Tuple[bool, str]:
        args = ["checkout", "-b", name] if create else ["checkout", name]
        code, out, err = self._run(root, args)
        return code == 0, (out or err).strip()

    def get_gutter_markers(self, root: str, file_path: str) -> Dict[int, str]:
        """Return {line_no: 'added'|'modified'} for Git gutter indicators."""
        markers: Dict[int, str] = {}
        if not root or not file_path or not self.is_repo(root):
            return markers
        try:
            rel = str(Path(file_path).resolve().relative_to(Path(root).resolve()))
        except Exception:
            return markers
        code, out, _ = self._run(root, ["diff", "-U0", "--", rel], timeout=3)
        if code != 0 or not out:
            return markers
        for ln in out.splitlines():
            m = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", ln)
            if m:
                start = int(m.group(1))
                count = int(m.group(2) or "1")
                for line_no in range(start, start + max(1, count)):
                    markers[line_no] = "modified" if count == 0 else "added"
        return markers

    def get_line_blame(self, root: str, file_path: str, line: int) -> str:
        """Return concise Git Blame annotation for current line."""
        if not root or not file_path or not self.is_repo(root):
            return ""
        try:
            rel = str(Path(file_path).resolve().relative_to(Path(root).resolve()))
        except Exception:
            return ""
        code, out, _ = self._run(root, ["blame", "-L", f"{line},{line}", "--porcelain", "--", rel], timeout=2)
        if code != 0 or not out:
            return ""
        author = ""
        summary = ""
        for ln in out.splitlines():
            if ln.startswith("author "):
                author = ln[7:].strip()
            elif ln.startswith("summary "):
                summary = ln[8:].strip()
        if author:
            return f"Git Blame: {author} — {summary[:45]}"
        return ""
