"""Developer Pro Tools: SQLite Browser/SQL Runner, REST API Client + Code Gen, CSV/JSON/Notebook helpers."""

from __future__ import annotations

from contextlib import closing
import csv
import io
import json
import sqlite3
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class QueryResult:
    columns: List[str]
    rows: List[Tuple[Any, ...]]
    row_count: int
    elapsed_ms: float
    message: str = ""


@dataclass
class HttpResponseData:
    status: int
    headers: Dict[str, str]
    body: str
    elapsed_ms: float
    error: str = ""


class DatabaseService:
    """SQLite database inspector & query runner."""

    @staticmethod
    def list_tables(db_path: str) -> List[str]:
        with closing(sqlite3.connect(db_path)) as conn:
            cur = conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view') ORDER BY name")
            return [r[0] for r in cur.fetchall()]

    @staticmethod
    def table_schema(db_path: str, table: str) -> List[Tuple[Any, ...]]:
        with closing(sqlite3.connect(db_path)) as conn:
            cur = conn.execute(f'PRAGMA table_info("{table}")')
            return cur.fetchall()

    @staticmethod
    def execute_sql(db_path: str, sql: str) -> QueryResult:
        t0 = time.perf_counter()
        with closing(sqlite3.connect(db_path)) as conn:
            cur = conn.cursor()
            cur.execute(sql)
            elapsed = (time.perf_counter() - t0) * 1000.0
            if cur.description:
                cols = [d[0] for d in cur.description]
                rows = cur.fetchmany(1000)
                return QueryResult(cols, rows, len(rows), elapsed, f"Returned {len(rows)} row(s) in {elapsed:.1f} ms")
            conn.commit()
            return QueryResult([], [], cur.rowcount, elapsed, f"Executed OK ({cur.rowcount} affected) in {elapsed:.1f} ms")


class RestClientService:
    """Built-in REST/HTTP client with Python code generation."""

    @staticmethod
    def send_request(
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        body: str = "",
        timeout: int = 20,
    ) -> HttpResponseData:
        t0 = time.perf_counter()
        data = body.encode("utf-8") if body and method.upper() in ("POST", "PUT", "PATCH", "DELETE") else None
        req_headers = dict(headers or {})
        if data and "Content-Type" not in req_headers:
            req_headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=req_headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                elapsed = (time.perf_counter() - t0) * 1000.0
                return HttpResponseData(resp.status, dict(resp.headers), _pretty_body(raw), elapsed)
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", errors="replace")
            elapsed = (time.perf_counter() - t0) * 1000.0
            return HttpResponseData(err.code, dict(err.headers or {}), _pretty_body(raw), elapsed, str(err))
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return HttpResponseData(0, {}, "", elapsed, str(exc))

    @staticmethod
    def generate_python_code(method: str, url: str, headers: Dict[str, str], body: str) -> str:
        return (
            "import json\n"
            "import urllib.request\n\n"
            f"url = {url!r}\n"
            f"headers = {json.dumps(headers, indent=4)}\n"
            f"payload = {body!r}.encode('utf-8') if {bool(body)!r} else None\n"
            f"req = urllib.request.Request(url, data=payload, headers=headers, method={method.upper()!r})\n"
            "with urllib.request.urlopen(req, timeout=20) as resp:\n"
            "    print('Status:', resp.status)\n"
            "    print(resp.read().decode('utf-8'))\n"
        )


def _pretty_body(raw: str) -> str:
    try:
        return json.dumps(json.loads(raw), indent=2)
    except Exception:
        return raw


def load_tabular_file(file_path: str, limit: int = 500) -> Tuple[List[str], List[List[str]]]:
    """Load CSV, TSV, or JSON list-of-dicts into table columns and rows."""
    p = Path(file_path)
    ext = p.suffix.lower()
    raw = p.read_text(encoding="utf-8", errors="replace")
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        reader = csv.reader(io.StringIO(raw), delimiter=delim)
        rows = list(reader)
        if not rows:
            return [], []
        return rows[0], rows[1 : limit + 1]
    if ext == ".json":
        data = json.loads(raw)
        if isinstance(data, list) and data and isinstance(data[0], dict):
            cols = list(dict.fromkeys(k for row in data[:limit] for k in row.keys()))
            rows = [[str(row.get(c, "")) for c in cols] for row in data[:limit]]
            return cols, rows
        if isinstance(data, dict):
            return ["Key", "Value"], [[str(k), json.dumps(v)[:200]] for k, v in list(data.items())[:limit]]
    return ["Content"], [[ln] for ln in raw.splitlines()[:limit]]


def load_notebook_cells(file_path: str) -> List[Dict[str, str]]:
    """Parse .ipynb notebook into editable cells (code / markdown)."""
    data = json.loads(Path(file_path).read_text(encoding="utf-8", errors="replace"))
    cells = []
    for c in data.get("cells", []):
        ctype = c.get("cell_type", "code")
        src = c.get("source", "")
        if isinstance(src, list):
            src = "".join(src)
        cells.append({"type": ctype, "source": src})
    return cells
