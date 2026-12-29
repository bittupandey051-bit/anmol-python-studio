"""Configuration, session persistence, and Local History snapshots for AurumPy IDE."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional


def _resolve_state_dir() -> Path:
    candidates = []
    if os.environ.get("AURUMPY_STATE_DIR"):
        candidates.append(Path(os.environ["AURUMPY_STATE_DIR"]))
    candidates.extend([
        Path.home() / ".aurumpy_ide",
        Path(tempfile.gettempdir()) / "aurumpy_ide",
        Path(__file__).resolve().parents[1] / ".aurumpy_state",
    ])
    for cand in candidates:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return cand
        except OSError:
            continue
    return Path(tempfile.gettempdir()) / "aurumpy_ide"


APP_STATE_DIR = _resolve_state_dir()
CONFIG_FILE = APP_STATE_DIR / "config.json"
SESSION_FILE = APP_STATE_DIR / "session.json"
HISTORY_DIR = APP_STATE_DIR / "local_history"
SNIPPETS_FILE = APP_STATE_DIR / "user_snippets.json"


DEFAULT_SNIPPETS: Dict[str, Dict[str, str]] = {
    "def": {
        "prefix": "def",
        "description": "Python function with type hints & docstring",
        "body": "def ${1:func_name}(${2:arg}: ${3:str}) -> ${4:None}:\n    \"\"\"${5:Summary description.}\"\"\"\n    ${6:pass}\n",
    },
    "class": {
        "prefix": "class",
        "description": "Python class with __init__",
        "body": "class ${1:ClassName}:\n    \"\"\"${2:Class description.}\"\"\"\n\n    def __init__(self, ${3:value}: ${4:str}) -> None:\n        self.${3:value} = ${3:value}\n",
    },
    "ifmain": {
        "prefix": "ifmain",
        "description": "Main execution guard",
        "body": "if __name__ == \"__main__\":\n    ${1:main()}\n",
    },
    "dataclass": {
        "prefix": "dataclass",
        "description": "Dataclass model",
        "body": "from dataclasses import dataclass\n\n\n@dataclass\nclass ${1:Item}:\n    ${2:name}: str\n    ${3:value}: int = 0\n",
    },
    "try": {
        "prefix": "try",
        "description": "Try / except / finally block",
        "body": "try:\n    ${1:pass}\nexcept Exception as exc:\n    ${2:print(f\"Error: {exc}\")}\n",
    },
    "unittest": {
        "prefix": "unittest",
        "description": "Unit test class scaffold",
        "body": "import unittest\n\n\nclass Test${1:Feature}(unittest.TestCase):\n    def test_${2:behavior}(self) -> None:\n        self.assertTrue(${3:True})\n\n\nif __name__ == \"__main__\":\n    unittest.main()\n",
    },
    "async": {
        "prefix": "async",
        "description": "Async coroutine function",
        "body": "async def ${1:fetch_data}(${2:url}: str) -> ${3:dict}:\n    ${4:return {}}\n",
    },
    "withopen": {
        "prefix": "withopen",
        "description": "Safe UTF-8 file read/write context manager",
        "body": "with open(${1:path}, \"r\", encoding=\"utf-8\") as f:\n    ${2:content = f.read()}\n",
    },
}


@dataclass
class IDEConfig:
    """User preferences persisted in ~/.aurumpy_ide/config.json."""

    theme: str = "VS Code Light Modern (Default)"
    editor_font_size: int = 11
    ui_font_size: int = 10
    tab_size: int = 4
    word_wrap: bool = False
    show_minimap: bool = True
    show_indent_guides: bool = True
    show_error_lens: bool = True
    auto_close_brackets: bool = True
    auto_save: bool = False
    format_on_save: bool = False
    python_interpreter: str = sys.executable
    ai_api_base: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    recent_projects: List[str] = field(default_factory=list)
    recent_files: List[str] = field(default_factory=list)

    @classmethod
    def load(cls) -> "IDEConfig":
        APP_STATE_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_FILE.exists():
            try:
                raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
                filtered = {k: v for k, v in raw.items() if k in valid_keys}
                if "theme" in filtered and "Gold" in str(filtered["theme"]):
                    filtered["theme"] = "VS Code Light Modern (Default)"
                return cls(**filtered)
            except Exception:
                pass
        return cls()

    def save(self) -> None:
        APP_STATE_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    def add_recent_project(self, path: str) -> None:
        norm = str(Path(path).resolve())
        items = [p for p in self.recent_projects if p != norm]
        self.recent_projects = [norm] + items[:9]
        self.save()

    def add_recent_file(self, path: str) -> None:
        norm = str(Path(path).resolve())
        items = [p for p in self.recent_files if p != norm]
        self.recent_files = [norm] + items[:14]
        self.save()


def load_session() -> Dict[str, Any]:
    """Load previous workspace session (open files, cursor positions, breakpoints, bookmarks)."""
    APP_STATE_DIR.mkdir(parents=True, exist_ok=True)
    if SESSION_FILE.exists():
        try:
            return json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "workspace": "",
        "open_files": [],
        "active_file": "",
        "split_files": [],
        "breakpoints": {},
        "bookmarks": {},
        "watches": [],
    }


def save_session(data: Dict[str, Any]) -> None:
    """Persist current workspace session."""
    APP_STATE_DIR.mkdir(parents=True, exist_ok=True)
    SESSION_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def save_local_history(file_path: str, content: str, max_snapshots: int = 25) -> Optional[Path]:
    """Save timestamped Local History snapshot of a file (PyCharm-style backup)."""
    try:
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha1(str(Path(file_path).resolve()).encode("utf-8")).hexdigest()[:16]
        folder = HISTORY_DIR / key
        folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        snap = folder / f"{stamp}.snap"
        meta = folder / "meta.json"
        if not meta.exists():
            meta.write_text(json.dumps({"path": str(file_path)}), encoding="utf-8")

        # Skip identical consecutive snapshot
        existing = sorted(folder.glob("*.snap"))
        if existing and existing[-1].read_text(encoding="utf-8", errors="replace") == content:
            return existing[-1]

        snap.write_text(content, encoding="utf-8")
        # Prune oldest snapshots
        existing = sorted(folder.glob("*.snap"))
        for old in existing[:-max_snapshots]:
            old.unlink(missing_ok=True)
        return snap
    except Exception:
        return None


def list_local_history(file_path: str) -> List[Dict[str, str]]:
    """List saved Local History snapshots for a file, newest first."""
    key = hashlib.sha1(str(Path(file_path).resolve()).encode("utf-8")).hexdigest()[:16]
    folder = HISTORY_DIR / key
    if not folder.exists():
        return []
    snaps = sorted(folder.glob("*.snap"), reverse=True)
    result = []
    for snap in snaps:
        stem = snap.stem
        pretty = f"{stem[:4]}-{stem[4:6]}-{stem[6:8]} {stem[9:11]}:{stem[11:13]}:{stem[13:15]}" if len(stem) == 15 else stem
        result.append({"label": pretty, "snapshot_path": str(snap)})
    return result


def get_snippet_manager():
    """Return SnippetManager bound to user_snippets.json."""
    from .core.snippets import SnippetManager

    return SnippetManager(SNIPPETS_FILE)


def load_snippets() -> Dict[str, Dict[str, str]]:
    """Load merged built-in + user custom snippets as plain dicts."""
    mgr = get_snippet_manager()
    return {
        k: {"prefix": s.prefix, "description": s.description, "body": s.body, "builtin": s.builtin}
        for k, s in mgr.get_all().items()
    }


def save_user_snippet(name: str, prefix: str, description: str, body: str) -> None:
    """Save a custom snippet to ~/.aurumpy_ide/user_snippets.json."""
    get_snippet_manager().save_user_snippet(name, prefix, description, body)
