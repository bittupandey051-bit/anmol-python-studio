"""Interactive VS Code-style Python Snippet Engine with Tab-stops, variables, and JSON import/export."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple


@dataclass
class SnippetDef:
    """Represents a code snippet with prefix, description, and body containing Tab-stops."""

    key: str
    prefix: str
    description: str
    body: str
    builtin: bool = True


BUILTIN_SNIPPETS: Dict[str, SnippetDef] = {
    s.key: s
    for s in [
        SnippetDef(
            "inp",
            "inp",
            "Read string input from user via input()",
            '${1:value} = input("${2:Enter value: }")\n$0',
        ),
        SnippetDef(
            "inpi",
            "inpi",
            "Read integer input from user via int(input())",
            '${1:num} = int(input("${2:Enter integer: }"))\n$0',
        ),
        SnippetDef(
            "inpf",
            "inpf",
            "Read float input from user via float(input())",
            '${1:num} = float(input("${2:Enter number: }"))\n$0',
        ),
        SnippetDef(
            "pr",
            "pr",
            "Print formatted output with f-string",
            'print(f"${1:label}: {${2:value}}")\n$0',
        ),
        SnippetDef(
            "def",
            "def",
            "Python function with type hints & docstring",
            'def ${1:func_name}(${2:arg}: ${3:str}) -> ${4:None}:\n    """${5:Summary description.}"""\n    ${6:pass}\n$0',
        ),
        SnippetDef(
            "adef",
            "adef",
            "Async coroutine function with type hints",
            'async def ${1:fetch_data}(${2:url}: str) -> ${3:dict}:\n    """${4:Async docstring.}"""\n    ${5:return {}}\n$0',
        ),
        SnippetDef(
            "class",
            "class",
            "Python class with __init__ constructor",
            'class ${1:ClassName}:\n    """${2:Class description.}"""\n\n    def __init__(self, ${3:value}: ${4:str}) -> None:\n        self.${3:value} = ${3:value}\n$0',
        ),
        SnippetDef(
            "dataclass",
            "dataclass",
            "Dataclass model",
            'from dataclasses import dataclass\n\n\n@dataclass\nclass ${1:Item}:\n    ${2:name}: str\n    ${3:value}: int = 0\n$0',
        ),
        SnippetDef(
            "if",
            "if",
            "If conditional block",
            'if ${1:condition}:\n    ${2:pass}\n$0',
        ),
        SnippetDef(
            "ife",
            "ife",
            "If / else conditional block",
            'if ${1:condition}:\n    ${2:pass}\nelse:\n    ${3:pass}\n$0',
        ),
        SnippetDef(
            "for",
            "for",
            "For loop over iterable",
            'for ${1:item} in ${2:items}:\n    ${3:print(item)}\n$0',
        ),
        SnippetDef(
            "fore",
            "fore",
            "For loop with enumerate(items)",
            'for ${1:idx}, ${2:item} in enumerate(${3:items}):\n    ${4:print(idx, item)}\n$0',
        ),
        SnippetDef(
            "while",
            "while",
            "While loop",
            'while ${1:condition}:\n    ${2:pass}\n$0',
        ),
        SnippetDef(
            "match",
            "match",
            "Structural pattern matching (Python 3.10+)",
            'match ${1:value}:\n    case ${2:pattern}:\n        ${3:pass}\n    case _:\n        ${4:pass}\n$0',
        ),
        SnippetDef(
            "try",
            "try",
            "Try / except Exception block",
            'try:\n    ${1:pass}\nexcept ${2:Exception} as ${3:exc}:\n    print(f"Error: {${3:exc}}")\n$0',
        ),
        SnippetDef(
            "tryf",
            "tryf",
            "Try / except / finally block",
            'try:\n    ${1:pass}\nexcept ${2:Exception} as ${3:exc}:\n    print(f"Error: {${3:exc}}")\nfinally:\n    ${4:pass}\n$0',
        ),
        SnippetDef(
            "withopen",
            "withopen",
            "Read UTF-8 file safely with context manager",
            'with open(${1:"file.txt"}, "${2:r}", encoding="utf-8") as ${3:f}:\n    ${4:content = f.read()}\n$0',
        ),
        SnippetDef(
            "writefile",
            "writefile",
            "Write text to UTF-8 file safely",
            'with open(${1:"output.txt"}, "w", encoding="utf-8") as ${2:f}:\n    ${2:f}.write(${3:content})\n$0',
        ),
        SnippetDef(
            "jsonload",
            "jsonload",
            "Load JSON file into Python dict/list",
            'import json\nfrom pathlib import Path\n\n${1:data} = json.loads(Path(${2:"data.json"}).read_text(encoding="utf-8"))\n$0',
        ),
        SnippetDef(
            "lcomp",
            "lcomp",
            "List comprehension with filter",
            '[${1:expr} for ${2:item} in ${3:iterable} if ${4:True}]$0',
        ),
        SnippetDef(
            "dcomp",
            "dcomp",
            "Dictionary comprehension",
            '{${1:k}: ${2:v} for ${3:k}, ${4:v} in ${5:items}}$0',
        ),
        SnippetDef(
            "ifmain",
            "ifmain",
            "Main execution guard",
            'if __name__ == "__main__":\n    ${1:main()}\n$0',
        ),
        SnippetDef(
            "unittest",
            "unittest",
            "Unit test class scaffold",
            'import unittest\n\n\nclass Test${1:Feature}(unittest.TestCase):\n    def test_${2:behavior}(self) -> None:\n        self.assertEqual(${3:1 + 1}, ${4:2})\n\n\nif __name__ == "__main__":\n    unittest.main()\n$0',
        ),
        SnippetDef(
            "argparse",
            "argparse",
            "CLI argument parser boilerplate",
            'import argparse\n\nparser = argparse.ArgumentParser(description="${1:CLI tool}")\nparser.add_argument("${2:--name}", default="${3:world}", help="${4:Help text}")\nargs = parser.parse_args()\n$0',
        ),
        SnippetDef(
            "sqlite",
            "sqlite",
            "Safe SQLite connection query",
            'import sqlite3\nfrom contextlib import closing\n\nwith closing(sqlite3.connect(${1:"app.db"})) as conn:\n    rows = conn.execute("${2:SELECT * FROM table}").fetchall()\n$0',
        ),
    ]
}


_PLACEHOLDER_RE = re.compile(r"\$\{(\d+)(?::([^}]*))?\}|\$(\d+)")


def expand_snippet_body(
    raw_body: str,
    base_indent: str = "",
    file_name: str = "untitled.py",
) -> Tuple[str, List[Tuple[int, int, int]]]:
    """Expand a VS Code-style snippet body into text and ordered tab-stops.

    Returns:
        (expanded_text, [(start_offset, end_offset, stop_index), ...])
        Sorted by stop_index ascending, with stop 0 placed last.
    """
    body = (
        raw_body.replace("$TM_FILENAME", file_name)
        .replace("${TM_FILENAME}", file_name)
        .replace("$CURRENT_YEAR", time.strftime("%Y"))
        .replace("${CURRENT_YEAR}", time.strftime("%Y"))
    )

    lines = body.split("\n")
    indented = "\n".join((base_indent + ln if i > 0 and ln != "" else ln) for i, ln in enumerate(lines))

    out_parts: List[str] = []
    stops: List[Tuple[int, int, int]] = []
    cursor = 0
    out_len = 0

    for m in _PLACEHOLDER_RE.finditer(indented):
        plain = indented[cursor : m.start()]
        out_parts.append(plain)
        out_len += len(plain)

        if m.group(1) is not None:
            stop_num = int(m.group(1))
            default_txt = m.group(2) or ""
        else:
            stop_num = int(m.group(3))
            default_txt = ""

        start_off = out_len
        out_parts.append(default_txt)
        out_len += len(default_txt)
        end_off = out_len
        stops.append((start_off, end_off, stop_num))
        cursor = m.end()

    tail = indented[cursor:]
    out_parts.append(tail)
    expanded = "".join(out_parts)

    # Order stops: 1, 2, 3... then 0 (final cursor)
    non_zero = sorted([s for s in stops if s[2] != 0], key=lambda t: (t[2], t[0]))
    zeros = [s for s in stops if s[2] == 0]
    ordered = non_zero + zeros
    if not ordered:
        ordered = [(len(expanded), len(expanded), 0)]
    return expanded, ordered


class SnippetManager:
    """Manages built-in and user-defined Python snippets."""

    def __init__(self, snippets_file: Path) -> None:
        self.snippets_file = snippets_file

    def load_user_raw(self) -> Dict[str, Dict[str, str]]:
        if self.snippets_file.exists():
            try:
                data = json.loads(self.snippets_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {}

    def get_all(self) -> Dict[str, SnippetDef]:
        merged: Dict[str, SnippetDef] = dict(BUILTIN_SNIPPETS)
        for key, raw in self.load_user_raw().items():
            if isinstance(raw, dict):
                body = raw.get("body", "")
                if isinstance(body, list):
                    body = "\n".join(body)
                merged[key] = SnippetDef(
                    key=key,
                    prefix=str(raw.get("prefix", key)),
                    description=str(raw.get("description", "Custom snippet")),
                    body=str(body),
                    builtin=False,
                )
        return merged

    def find_by_prefix(self, prefix: str) -> Optional[SnippetDef]:
        if not prefix:
            return None
        all_snips = self.get_all()
        # User snippets take priority over builtins
        user_first = sorted(all_snips.values(), key=lambda s: s.builtin)
        for snip in user_first:
            if snip.prefix == prefix:
                return snip
        return None

    def save_user_snippet(self, key: str, prefix: str, description: str, body: str) -> None:
        self.snippets_file.parent.mkdir(parents=True, exist_ok=True)
        data = self.load_user_raw()
        data[key] = {"prefix": prefix, "description": description, "body": body}
        self.snippets_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def delete_user_snippet(self, key: str) -> bool:
        data = self.load_user_raw()
        if key in data:
            del data[key]
            self.snippets_file.parent.mkdir(parents=True, exist_ok=True)
            self.snippets_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
            return True
        return False

    def export_vscode_json(self) -> str:
        """Export all snippets in standard VS Code .code-snippets JSON format."""
        out: Dict[str, Dict[str, object]] = {}
        for s in self.get_all().values():
            out[s.key] = {
                "prefix": s.prefix,
                "description": s.description,
                "body": s.body.splitlines(),
            }
        return json.dumps(out, indent=2)

    def import_vscode_json(self, raw_json: str) -> int:
        """Import VS Code .code-snippets JSON into user snippets. Returns count imported."""
        parsed = json.loads(raw_json)
        if not isinstance(parsed, dict):
            raise ValueError("Expected a JSON object mapping snippet names to definitions.")
        count = 0
        for name, item in parsed.items():
            if not isinstance(item, dict):
                continue
            prefix = item.get("prefix", name)
            if isinstance(prefix, list):
                prefix = prefix[0] if prefix else name
            body = item.get("body", "")
            if isinstance(body, list):
                body = "\n".join(str(x) for x in body)
            desc = str(item.get("description", name))
            self.save_user_snippet(str(name), str(prefix), desc, str(body))
            count += 1
        return count
