"""AST and tokenizer engine: syntax tokens, folding, symbols, diagnostics, formatter, imports."""

from __future__ import annotations

import ast
import builtins
import io
import keyword
import re
import sys
import tokenize
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple


BUILTIN_NAMES: Set[str] = set(dir(builtins)) | {
    "__name__", "__file__", "__doc__", "__package__", "__spec__",
    "__annotations__", "__builtins__", "__cached__", "__loader__",
}
SOFT_KEYWORDS: Set[str] = {"match", "case", "type"}
TODO_RE = re.compile(r"\b(TODO|FIXME|NOTE|BUG|HACK|XXX)\b")


@dataclass
class TokenSpan:
    """Represents a syntax-colored span in 1-based line / 0-based col coordinates."""

    tag: str
    line: int
    col: int
    end_line: int
    end_col: int


@dataclass
class SymbolItem:
    """AST outline symbol item (class, function, method, import, variable)."""

    name: str
    kind: str
    line: int
    end_line: int
    col: int
    signature: str = ""
    docstring: str = ""
    children: List["SymbolItem"] = field(default_factory=list)


@dataclass
class FoldRegion:
    """Collapsible code block range (1-based line numbers)."""

    start_line: int
    end_line: int
    label: str


@dataclass
class Diagnostic:
    """Static analysis diagnostic with optional auto-fix hint."""

    line: int
    col: int
    end_col: int
    severity: str  # "error", "warning", "info"
    code: str
    message: str
    fix_kind: str = ""
    fix_data: str = ""


@dataclass
class AnalysisResult:
    """Full analysis snapshot for a Python buffer."""

    symbols: List[SymbolItem] = field(default_factory=list)
    folds: List[FoldRegion] = field(default_factory=list)
    diagnostics: List[Diagnostic] = field(default_factory=list)
    todos: List[Tuple[int, str, str]] = field(default_factory=list)  # (line, tag, text)
    ast_tree: Optional[ast.Module] = None


def tokenize_python(source: str) -> List[TokenSpan]:
    """Tokenize Python source into styled spans, falling back cleanly on partial input."""
    spans: List[TokenSpan] = []
    lines = source.splitlines(keepends=True)
    if not lines:
        return spans

    prev_tok_val = ""
    prev_tok_type = None
    in_decorator = False
    try:
        gen = tokenize.generate_tokens(io.StringIO(source).readline)
        for tok in gen:
            ttype, tval, (sline, scol), (eline, ecol), _ = tok
            if ttype in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER, tokenize.ENCODING):
                if ttype == tokenize.NEWLINE:
                    in_decorator = False
                continue

            if ttype == tokenize.OP and tval == "@":
                in_decorator = True
                spans.append(TokenSpan("decorator", sline, scol, eline, ecol))
            elif in_decorator and ttype in (tokenize.NAME, tokenize.OP) and tval in (".", ) or (in_decorator and ttype == tokenize.NAME):
                spans.append(TokenSpan("decorator", sline, scol, eline, ecol))
                if ttype == tokenize.OP and tval == "(":
                    in_decorator = False
            elif ttype == tokenize.COMMENT:
                spans.append(TokenSpan("comment", sline, scol, eline, ecol))
                for m in TODO_RE.finditer(tval):
                    spans.append(TokenSpan("todo", sline, scol + m.start(), sline, scol + m.end()))
            elif ttype == tokenize.STRING or (hasattr(tokenize, "FSTRING_START") and ttype in (tokenize.FSTRING_START, tokenize.FSTRING_MIDDLE, tokenize.FSTRING_END)):
                spans.append(TokenSpan("string", sline, scol, eline, ecol))
            elif ttype == tokenize.NUMBER:
                spans.append(TokenSpan("number", sline, scol, eline, ecol))
            elif ttype == tokenize.NAME:
                if keyword.iskeyword(tval) or (tval in SOFT_KEYWORDS and scol == len(lines[sline - 1]) - len(lines[sline - 1].lstrip())):
                    spans.append(TokenSpan("keyword", sline, scol, eline, ecol))
                elif prev_tok_type == tokenize.NAME and prev_tok_val in ("def", "class"):
                    spans.append(TokenSpan("definition", sline, scol, eline, ecol))
                elif tval in ("self", "cls"):
                    spans.append(TokenSpan("self", sline, scol, eline, ecol))
                elif tval in BUILTIN_NAMES and prev_tok_val != ".":
                    spans.append(TokenSpan("builtin", sline, scol, eline, ecol))
            elif ttype == tokenize.OP and tval in "()[]{}":
                # Handled separately or styled lightly
                pass

            if in_decorator and ttype == tokenize.OP and tval not in ("@", "."):
                in_decorator = False

            prev_tok_val = tval
            prev_tok_type = ttype
    except (tokenize.TokenError, IndentationError):
        # Partial code while user types — regex fallback ensures highlighting stays intact
        spans.extend(_regex_fallback_tokenize(source))

    return spans


_FALLBACK_PATTERNS = [
    ("comment", re.compile(r"#.*")),
    ("string", re.compile(r'("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"[^"\n\\]*(?:\\.[^"\n\\]*)*"|\'[^\'\n\\]*(?:\\.[^\'\n\\]*)*\')')),
    ("decorator", re.compile(r"^\s*@[A-Za-z_][A-Za-z0-9_\.]*", re.MULTILINE)),
    ("number", re.compile(r"\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b")),
    ("word", re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")),
]


def _regex_fallback_tokenize(source: str) -> List[TokenSpan]:
    """Regex-based partial tokenizer when Python source has an unclosed quote/indent."""
    spans: List[TokenSpan] = []
    for line_no, line in enumerate(source.splitlines(), start=1):
        # Find comment index outside quotes naively
        in_sq = False
        in_dq = False
        comment_idx = -1
        i = 0
        while i < len(line):
            ch = line[i]
            if ch == "\\" and i + 1 < len(line):
                i += 2
                continue
            if ch == "'" and not in_dq:
                in_sq = not in_sq
            elif ch == '"' and not in_sq:
                in_dq = not in_dq
            elif ch == "#" and not in_sq and not in_dq:
                comment_idx = i
                break
            i += 1
        code_part = line[:comment_idx] if comment_idx != -1 else line
        if comment_idx != -1:
            spans.append(TokenSpan("comment", line_no, comment_idx, line_no, len(line)))
            for m in TODO_RE.finditer(line[comment_idx:]):
                spans.append(TokenSpan("todo", line_no, comment_idx + m.start(), line_no, comment_idx + m.end()))

        # Decorators
        stripped = code_part.lstrip()
        if stripped.startswith("@"):
            col = len(code_part) - len(stripped)
            spans.append(TokenSpan("decorator", line_no, col, line_no, len(code_part)))
            continue

        # Strings on single line
        covered: List[Tuple[int, int]] = []
        for m in re.finditer(r'([furbFURB]{0,2}"[^"\\]*(?:\\.[^"\\]*)*"|[furbFURB]{0,2}\'[^\'\\]*(?:\\.[^\'\\]*)*\')', code_part):
            spans.append(TokenSpan("string", line_no, m.start(), line_no, m.end()))
            covered.append((m.start(), m.end()))

        def _in_covered(pos: int) -> bool:
            return any(a <= pos < b for a, b in covered)

        for m in re.finditer(r"\b\d+(?:\.\d+)?\b", code_part):
            if not _in_covered(m.start()):
                spans.append(TokenSpan("number", line_no, m.start(), line_no, m.end()))

        prev = ""
        for m in re.finditer(r"\b[A-Za-z_][A-Za-z0-9_]*\b", code_part):
            if _in_covered(m.start()):
                continue
            w = m.group(0)
            if keyword.iskeyword(w):
                spans.append(TokenSpan("keyword", line_no, m.start(), line_no, m.end()))
            elif prev in ("def", "class"):
                spans.append(TokenSpan("definition", line_no, m.start(), line_no, m.end()))
            elif w in ("self", "cls"):
                spans.append(TokenSpan("self", line_no, m.start(), line_no, m.end()))
            elif w in BUILTIN_NAMES:
                spans.append(TokenSpan("builtin", line_no, m.start(), line_no, m.end()))
            prev = w
    return spans


def tokenize_generic(source: str, ext: str) -> List[TokenSpan]:
    """Lightweight syntax highlighting for JSON, Markdown, SQL, YAML, TOML, HTML/CSS."""
    spans: List[TokenSpan] = []
    ext = ext.lower()
    for line_no, line in enumerate(source.splitlines(), start=1):
        if ext in (".json", ".toml", ".yml", ".yaml", ".ini"):
            for m in re.finditer(r'"[^"\\]*(?:\\.[^"\\]*)*"', line):
                spans.append(TokenSpan("string", line_no, m.start(), line_no, m.end()))
            for m in re.finditer(r"\b(true|false|null|True|False|None)\b", line):
                spans.append(TokenSpan("keyword", line_no, m.start(), line_no, m.end()))
            for m in re.finditer(r"\b-?\d+(?:\.\d+)?\b", line):
                spans.append(TokenSpan("number", line_no, m.start(), line_no, m.end()))
            if ext != ".json":
                idx = line.find("#")
                if idx != -1:
                    spans.append(TokenSpan("comment", line_no, idx, line_no, len(line)))
        elif ext in (".md", ".markdown"):
            if line.lstrip().startswith("#"):
                spans.append(TokenSpan("keyword", line_no, 0, line_no, len(line)))
            elif line.lstrip().startswith(("```", "---", "***")):
                spans.append(TokenSpan("decorator", line_no, 0, line_no, len(line)))
            else:
                for m in re.finditer(r"`[^`]+`", line):
                    spans.append(TokenSpan("string", line_no, m.start(), line_no, m.end()))
        elif ext == ".sql":
            idx = line.find("--")
            if idx != -1:
                spans.append(TokenSpan("comment", line_no, idx, line_no, len(line)))
            for m in re.finditer(r"'[^']*'", line):
                spans.append(TokenSpan("string", line_no, m.start(), line_no, m.end()))
            for m in re.finditer(r"\b(SELECT|FROM|WHERE|INSERT|INTO|VALUES|UPDATE|SET|DELETE|CREATE|TABLE|DROP|ALTER|JOIN|LEFT|RIGHT|INNER|ON|GROUP|BY|ORDER|LIMIT|AS|AND|OR|NOT|NULL|PRIMARY|KEY|INTEGER|TEXT|REAL)\b", line, re.IGNORECASE):
                spans.append(TokenSpan("keyword", line_no, m.start(), line_no, m.end()))
    return spans


def _format_arg_list(args: ast.arguments) -> str:
    """Format function signature arguments cleanly."""
    parts: List[str] = []
    for a in args.posonlyargs:
        parts.append(a.arg + (f": {ast.unparse(a.annotation)}" if a.annotation else ""))
    if args.posonlyargs:
        parts.append("/")
    all_args = args.args
    defaults = [None] * (len(all_args) - len(args.defaults)) + list(args.defaults)
    for a, d in zip(all_args, defaults):
        s = a.arg
        if a.annotation:
            s += f": {ast.unparse(a.annotation)}"
        if d is not None:
            s += f" = {ast.unparse(d)}"
        parts.append(s)
    if args.vararg:
        parts.append(f"*{args.vararg.arg}")
    elif args.kwonlyargs:
        parts.append("*")
    for a, d in zip(args.kwonlyargs, args.kw_defaults):
        s = a.arg + (f": {ast.unparse(a.annotation)}" if a.annotation else "")
        if d is not None:
            s += f" = {ast.unparse(d)}"
        parts.append(s)
    if args.kwarg:
        parts.append(f"**{args.kwarg.arg}")
    return ", ".join(parts)


def analyze_python(source: str, file_path: str = "<buffer>") -> AnalysisResult:
    """Run AST symbol extraction, fold discovery, TODO scan, and static diagnostics."""
    res = AnalysisResult()

    # Scan TODO/FIXME comments regardless of syntax errors
    for line_no, line in enumerate(source.splitlines(), start=1):
        if "#" in line:
            comment = line[line.index("#"):]
            m = TODO_RE.search(comment)
            if m:
                res.todos.append((line_no, m.group(1), comment.strip()))

    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError as err:
        ln = err.lineno or 1
        col = max(0, (err.offset or 1) - 1)
        res.diagnostics.append(
            Diagnostic(ln, col, col + 4, "error", "E001", f"SyntaxError: {err.msg}")
        )
        res.folds = _fallback_indent_folds(source)
        return res

    res.ast_tree = tree
    res.symbols = _extract_symbols(tree)
    res.folds = _extract_folds(tree, source)
    res.diagnostics.extend(_run_static_checks(tree, source))
    return res


def _extract_symbols(node: ast.AST, is_class_body: bool = False) -> List[SymbolItem]:
    items: List[SymbolItem] = []
    body = getattr(node, "body", [])
    for stmt in body:
        if isinstance(stmt, ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in stmt.bases)
            sig = f"class {stmt.name}({bases})" if bases else f"class {stmt.name}"
            doc = ast.get_docstring(stmt) or ""
            item = SymbolItem(
                name=stmt.name,
                kind="class",
                line=stmt.lineno,
                end_line=getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno,
                col=stmt.col_offset,
                signature=sig,
                docstring=doc,
                children=_extract_symbols(stmt, is_class_body=True),
            )
            items.append(item)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            prefix = "async def" if isinstance(stmt, ast.AsyncFunctionDef) else "def"
            ret = f" -> {ast.unparse(stmt.returns)}" if stmt.returns else ""
            sig = f"{prefix} {stmt.name}({_format_arg_list(stmt.args)}){ret}"
            doc = ast.get_docstring(stmt) or ""
            kind = "method" if is_class_body else ("async_function" if isinstance(stmt, ast.AsyncFunctionDef) else "function")
            item = SymbolItem(
                name=stmt.name,
                kind=kind,
                line=stmt.lineno,
                end_line=getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno,
                col=stmt.col_offset,
                signature=sig,
                docstring=doc,
                children=_extract_symbols(stmt, is_class_body=False),
            )
            items.append(item)
        elif isinstance(stmt, ast.Assign) and isinstance(node, ast.Module):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    items.append(
                        SymbolItem(
                            name=target.id,
                            kind="variable",
                            line=stmt.lineno,
                            end_line=getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno,
                            col=stmt.col_offset,
                            signature=f"{target.id} = {ast.unparse(stmt.value)[:40]}",
                        )
                    )
        elif isinstance(stmt, ast.AnnAssign) and isinstance(node, ast.Module) and isinstance(stmt.target, ast.Name):
            items.append(
                SymbolItem(
                    name=stmt.target.id,
                    kind="variable",
                    line=stmt.lineno,
                    end_line=getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno,
                    col=stmt.col_offset,
                    signature=f"{stmt.target.id}: {ast.unparse(stmt.annotation)}",
                )
            )
    return items


def _extract_folds(tree: ast.Module, source: str) -> List[FoldRegion]:
    folds: List[FoldRegion] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            end_line = getattr(node, "end_lineno", node.lineno) or node.lineno
            if end_line > node.lineno:
                folds.append(FoldRegion(node.lineno, end_line, f"{node.name}"))
    # Also fold leading multi-line import blocks
    import_start = None
    import_end = None
    for stmt in tree.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            if import_start is None:
                import_start = stmt.lineno
            import_end = getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno
        else:
            break
    if import_start and import_end and import_end - import_start >= 2:
        folds.append(FoldRegion(import_start, import_end, "imports"))
    folds.sort(key=lambda f: f.start_line)
    return folds


def _fallback_indent_folds(source: str) -> List[FoldRegion]:
    folds: List[FoldRegion] = []
    lines = source.splitlines()
    for idx, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        if stripped.startswith(("def ", "async def ", "class ")):
            base_indent = len(line) - len(stripped)
            end = idx
            for j in range(idx + 1, len(lines) + 1):
                cur = lines[j - 1]
                if not cur.strip():
                    continue
                if (len(cur) - len(cur.lstrip())) <= base_indent:
                    break
                end = j
            if end > idx:
                folds.append(FoldRegion(idx, end, stripped.split("(")[0].split(":")[0]))
    return folds


def get_breadcrumbs(symbols: List[SymbolItem], line: int) -> List[SymbolItem]:
    """Return nested symbol path containing the given 1-based line."""
    trail: List[SymbolItem] = []
    current = symbols
    while current:
        found = None
        for sym in current:
            if sym.line <= line <= sym.end_line:
                found = sym
                break
        if found is None:
            break
        trail.append(found)
        current = found.children
    return trail


def _collect_pattern_names(pattern: ast.AST) -> Set[str]:
    """Collect variable bindings in match/case patterns (Python 3.10+)."""
    names: Set[str] = set()
    for n in ast.walk(pattern):
        if isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
            names.add(n.name)
        elif isinstance(n, ast.MatchMapping) and n.rest:
            names.add(n.rest)
    return names


def _collect_target_names(target: ast.AST) -> List[Tuple[str, int, int]]:
    out: List[Tuple[str, int, int]] = []
    if isinstance(target, ast.Name):
        out.append((target.id, getattr(target, "lineno", 1), getattr(target, "col_offset", 0)))
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            out.extend(_collect_target_names(elt))
    elif isinstance(target, ast.Starred):
        out.extend(_collect_target_names(target.value))
    return out


def _cyclomatic_complexity(fn: ast.AST) -> int:
    score = 1
    for node in ast.walk(fn):
        if isinstance(node, (ast.If, ast.While, ast.For, ast.AsyncFor, ast.ExceptHandler, ast.IfExp, ast.With, ast.AsyncWith)):
            score += 1
        elif isinstance(node, ast.BoolOp):
            score += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            score += 1 + len(node.ifs)
        elif hasattr(ast, "match_case") and isinstance(node, ast.match_case):
            score += 1
    return score


class _ScopeChecker(ast.NodeVisitor):
    """Scope-aware Python static analyzer for undefined names, unused vars/imports, and smells."""

    def __init__(self) -> None:
        self.diagnostics: List[Diagnostic] = []
        # Each scope dict maps name -> (line, col, kind, used)
        self.scopes: List[Dict[str, Tuple[int, int, str, bool]]] = [{}]
        self.scope_kinds: List[str] = ["module"]

    def _define(self, name: str, line: int, col: int, kind: str = "var") -> None:
        if name == "_":
            return
        cur = self.scopes[-1]
        if name in cur:
            old_line, old_col, old_kind, used = cur[name]
            cur[name] = (old_line, old_col, old_kind, used)
        else:
            cur[name] = (line, col, kind, False)
            if kind == "var" and name in BUILTIN_NAMES and len(self.scopes) > 1:
                self.diagnostics.append(
                    Diagnostic(line, col, col + len(name), "info", "W005", f"Variable '{name}' shadows built-in '{name}'")
                )

    def _mark_used(self, name: str, line: int, col: int) -> None:
        # Walk backwards skipping class scopes (Python LEGB rule: class scopes aren't enclosed for methods)
        for idx in range(len(self.scopes) - 1, -1, -1):
            if idx < len(self.scopes) - 1 and self.scope_kinds[idx] == "class":
                continue
            scope = self.scopes[idx]
            if name in scope:
                ln, c, k, _ = scope[name]
                scope[name] = (ln, c, k, True)
                return
        if name in BUILTIN_NAMES or name in ("self", "cls"):
            return
        self.diagnostics.append(
            Diagnostic(line, col, col + len(name), "error", "F821", f"Undefined name '{name}'")
        )

    def _check_body_unreachable(self, stmts: List[ast.stmt]) -> None:
        terminated = False
        for stmt in stmts:
            if terminated:
                self.diagnostics.append(
                    Diagnostic(
                        stmt.lineno,
                        stmt.col_offset,
                        stmt.col_offset + 8,
                        "warning",
                        "W003",
                        "Unreachable code detected after terminating statement",
                    )
                )
                break
            if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                terminated = True

    def _predeclare_block_defs(self, stmts: List[ast.stmt]) -> None:
        """Pre-register functions, classes, imports, and assignments in current scope for forward references."""
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self._define(stmt.name, stmt.lineno, stmt.col_offset, "def")
            elif isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    bound = alias.asname or alias.name.split(".")[0]
                    self._define(bound, stmt.lineno, stmt.col_offset, "import")
            elif isinstance(stmt, ast.ImportFrom):
                if stmt.module == "__future__":
                    continue
                for alias in stmt.names:
                    if alias.name == "*":
                        continue
                    bound = alias.asname or alias.name
                    self._define(bound, stmt.lineno, stmt.col_offset, "import")

    def visit_Module(self, node: ast.Module) -> None:
        self._predeclare_block_defs(node.body)
        for stmt in node.body:
            self.visit(stmt)
        # Report unused imports at module scope
        for name, (ln, col, kind, used) in self.scopes[0].items():
            if kind == "import" and not used and not name.startswith("_"):
                self.diagnostics.append(
                    Diagnostic(
                        ln,
                        col,
                        col + len(name) + 7,
                        "warning",
                        "F401",
                        f"Unused import '{name}'",
                        fix_kind="remove_unused_import",
                        fix_data=name,
                    )
                )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        for base in node.bases:
            self.visit(base)
        for kw in node.keywords:
            self.visit(kw.value)
        self._define(node.name, node.lineno, node.col_offset, "def")
        self.scopes.append({})
        self.scope_kinds.append("class")
        self._predeclare_block_defs(node.body)
        for stmt in node.body:
            self.visit(stmt)
        self.scopes.pop()
        self.scope_kinds.pop()

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        for d in list(node.args.defaults) + [x for x in node.args.kw_defaults if x is not None]:
            self.visit(d)
            if isinstance(d, (ast.List, ast.Dict, ast.Set)):
                self.diagnostics.append(
                    Diagnostic(
                        d.lineno,
                        d.col_offset,
                        getattr(d, "end_col_offset", d.col_offset + 2),
                        "warning",
                        "W001",
                        "Mutable default argument; prefer None and initialize inside the function",
                    )
                )
        for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            if a.annotation:
                self.visit(a.annotation)
        if node.returns:
            self.visit(node.returns)

        self._define(node.name, node.lineno, node.col_offset, "def")
        self.scopes.append({})
        self.scope_kinds.append("function")

        for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            self._define(a.arg, a.lineno, a.col_offset, "param")
        if node.args.vararg:
            self._define(node.args.vararg.arg, node.args.vararg.lineno, node.args.vararg.col_offset, "param")
        if node.args.kwarg:
            self._define(node.args.kwarg.arg, node.args.kwarg.lineno, node.args.kwarg.col_offset, "param")

        self._predeclare_block_defs(node.body)
        self._check_body_unreachable(node.body)
        for stmt in node.body:
            self.visit(stmt)

        comp = _cyclomatic_complexity(node)
        if comp > 12:
            self.diagnostics.append(
                Diagnostic(
                    node.lineno,
                    node.col_offset,
                    node.col_offset + len(node.name) + 4,
                    "info",
                    "I001",
                    f"Function '{node.name}' has high cyclomatic complexity ({comp}); consider refactoring",
                )
            )

        func_scope = self.scopes.pop()
        self.scope_kinds.pop()
        for name, (ln, col, kind, used) in func_scope.items():
            if kind == "var" and not used and not name.startswith("_"):
                self.diagnostics.append(
                    Diagnostic(ln, col, col + len(name), "warning", "F841", f"Local variable '{name}' is assigned but never used")
                )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_func(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_func(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        for target in node.targets:
            self._handle_assign_target(target)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if isinstance(node.target, ast.Name):
            self._mark_used(node.target.id, node.target.lineno, node.target.col_offset)
        else:
            self.visit(node.target)
        self.visit(node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self.visit(node.annotation)
        if node.value:
            self.visit(node.value)
        self._handle_assign_target(node.target)

    def _handle_assign_target(self, target: ast.AST) -> None:
        if isinstance(target, ast.Name):
            self._define(target.id, target.lineno, target.col_offset, "var")
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._handle_assign_target(elt)
        elif isinstance(target, ast.Starred):
            self._handle_assign_target(target.value)
        else:
            self.visit(target)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        self._define(node.target.id, node.target.lineno, node.target.col_offset, "var")

    def visit_For(self, node: ast.For) -> None:
        self.visit(node.iter)
        self._handle_assign_target(node.target)
        self._check_body_unreachable(node.body)
        for stmt in node.body:
            self.visit(stmt)
        for stmt in node.orelse:
            self.visit(stmt)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self.visit_For(node)  # type: ignore[arg-type]

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars:
                self._handle_assign_target(item.optional_vars)
        self._check_body_unreachable(node.body)
        for stmt in node.body:
            self.visit(stmt)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        self.visit_With(node)  # type: ignore[arg-type]

    def visit_If(self, node: ast.If) -> None:
        self.visit(node.test)
        self._check_body_unreachable(node.body)
        for stmt in node.body:
            self.visit(stmt)
        self._check_body_unreachable(node.orelse)
        for stmt in node.orelse:
            self.visit(stmt)

    def visit_While(self, node: ast.While) -> None:
        self.visit(node.test)
        self._check_body_unreachable(node.body)
        for stmt in node.body:
            self.visit(stmt)
        for stmt in node.orelse:
            self.visit(stmt)

    def visit_Try(self, node: ast.Try) -> None:
        self._check_body_unreachable(node.body)
        for stmt in node.body:
            self.visit(stmt)
        for handler in node.handlers:
            if handler.type is None:
                self.diagnostics.append(
                    Diagnostic(
                        handler.lineno,
                        handler.col_offset,
                        handler.col_offset + 7,
                        "warning",
                        "W002",
                        "Bare 'except:' catches SystemExit/KeyboardInterrupt; use 'except Exception:'",
                        fix_kind="fix_bare_except",
                    )
                )
            else:
                self.visit(handler.type)
            if handler.name:
                self._define(handler.name, handler.lineno, handler.col_offset, "var")
            self._check_body_unreachable(handler.body)
            for stmt in handler.body:
                self.visit(stmt)
        for stmt in node.orelse + node.finalbody:
            self.visit(stmt)

    def visit_Compare(self, node: ast.Compare) -> None:
        self.visit(node.left)
        for op, comp in zip(node.ops, node.comparators):
            self.visit(comp)
            if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(comp, ast.Constant) and comp.value in (None, True, False):
                target_op = "is" if isinstance(op, ast.Eq) else "is not"
                self.diagnostics.append(
                    Diagnostic(
                        comp.lineno,
                        comp.col_offset,
                        getattr(comp, "end_col_offset", comp.col_offset + 4),
                        "warning",
                        "W004",
                        f"Comparison to {comp.value!r} should use '{target_op} {comp.value!r}'",
                        fix_kind="fix_identity_cmp",
                        fix_data=f"{target_op} {comp.value!r}",
                    )
                )

    def visit_Global(self, node: ast.Global) -> None:
        for n in node.names:
            self._define(n, node.lineno, node.col_offset, "global")

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        for n in node.names:
            self._define(n, node.lineno, node.col_offset, "nonlocal")

    def _visit_comp(self, generators: List[ast.comprehension], exprs: List[ast.AST]) -> None:
        self.scopes.append({})
        self.scope_kinds.append("comp")
        for gen in generators:
            self.visit(gen.iter)
            self._handle_assign_target(gen.target)
            for cond in gen.ifs:
                self.visit(cond)
        for e in exprs:
            self.visit(e)
        self.scopes.pop()
        self.scope_kinds.pop()

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._visit_comp(node.generators, [node.elt])

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._visit_comp(node.generators, [node.elt])

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        self._visit_comp(node.generators, [node.elt])

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._visit_comp(node.generators, [node.key, node.value])

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self.scopes.append({})
        self.scope_kinds.append("lambda")
        for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            self._define(a.arg, a.lineno, a.col_offset, "param")
        if node.args.vararg:
            self._define(node.args.vararg.arg, node.args.vararg.lineno, node.args.vararg.col_offset, "param")
        if node.args.kwarg:
            self._define(node.args.kwarg.arg, node.args.kwarg.lineno, node.args.kwarg.col_offset, "param")
        self.visit(node.body)
        self.scopes.pop()
        self.scope_kinds.pop()

    def visit_Match(self, node: ast.Match) -> None:  # type: ignore[name-defined]
        self.visit(node.subject)
        for case in node.cases:
            for nm in _collect_pattern_names(case.pattern):
                self._define(nm, node.lineno, node.col_offset, "var")
            if case.guard:
                self.visit(case.guard)
            for stmt in case.body:
                self.visit(stmt)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self._mark_used(node.id, node.lineno, node.col_offset)
        elif isinstance(node.ctx, ast.Store):
            self._define(node.id, node.lineno, node.col_offset, "var")


def _run_static_checks(tree: ast.Module, source: str) -> List[Diagnostic]:
    checker = _ScopeChecker()
    checker.visit(tree)
    # Check duplicate dictionary keys
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            seen: Set[str] = set()
            for k in node.keys:
                if isinstance(k, ast.Constant):
                    r = repr(k.value)
                    if r in seen:
                        checker.diagnostics.append(
                            Diagnostic(k.lineno, k.col_offset, k.col_offset + len(r), "warning", "W006", f"Duplicate dictionary key {r}")
                        )
                    seen.add(r)
    checker.diagnostics.sort(key=lambda d: (d.line, d.col))
    return checker.diagnostics


def apply_quick_fix(source: str, diag: Diagnostic) -> str:
    """Apply automated Quick Fix for supported diagnostic codes."""
    lines = source.splitlines(keepends=True)
    idx = diag.line - 1
    if not (0 <= idx < len(lines)):
        return source

    line = lines[idx]
    if diag.fix_kind == "fix_bare_except":
        lines[idx] = re.sub(r"\bexcept\s*:", "except Exception:", line, count=1)
        return "".join(lines)

    if diag.fix_kind == "fix_identity_cmp":
        new_line = re.sub(r"==\s*(None|True|False)\b", r"is \1", line, count=1)
        new_line = re.sub(r"!=\s*(None|True|False)\b", r"is not \1", new_line, count=1)
        lines[idx] = new_line
        return "".join(lines)

    if diag.fix_kind == "remove_unused_import":
        name = diag.fix_data
        # Simple single-item import line removal
        if re.match(rf"^\s*import\s+{re.escape(name)}(\s+as\s+\w+)?\s*(#.*)?\r?\n?$", line):
            del lines[idx]
            return "".join(lines)
        if re.match(rf"^\s*from\s+\S+\s+import\s+{re.escape(name)}(\s+as\s+\w+)?\s*(#.*)?\r?\n?$", line):
            del lines[idx]
            return "".join(lines)
        # Remove from comma-separated list
        lines[idx] = re.sub(rf",?\s*\b{re.escape(name)}\b\s*,?", lambda m: ", " if m.group(0).startswith(",") and m.group(0).endswith(",") else "", line, count=1)
        return "".join(lines)

    return source


def format_python_code(source: str, tab_size: int = 4) -> str:
    """Clean PEP 8 formatter: normalizes indentation, blank lines, trailing spaces, and EOF newline."""
    if not source.strip():
        return ""
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    cleaned: List[str] = []
    for ln in lines:
        # Expand leading tabs only so strings stay untouched
        leading = len(ln) - len(ln.lstrip(" \t"))
        indent = ln[:leading].replace("\t", " " * tab_size)
        body = ln[leading:].rstrip()
        cleaned.append(indent + body)

    # Collapse >2 consecutive blank lines to 2
    collapsed: List[str] = []
    blank_run = 0
    for ln in cleaned:
        if ln == "":
            blank_run += 1
            if blank_run <= 2:
                collapsed.append(ln)
        else:
            blank_run = 0
            collapsed.append(ln)

    # Ensure 2 blank lines before top-level def/class (when preceded by code)
    final_lines: List[str] = []
    for i, ln in enumerate(collapsed):
        if ln.startswith(("def ", "async def ", "class ")) and final_lines:
            # Count trailing blank lines
            blanks = 0
            for prev in reversed(final_lines):
                if prev == "":
                    blanks += 1
                else:
                    break
            # Don't add extra blank lines directly after a decorator or comment header
            last_non_blank = next((x for x in reversed(final_lines) if x != ""), "")
            if not last_non_blank.startswith(("@", "#")) and blanks < 2:
                final_lines.extend([""] * (2 - blanks))
        final_lines.append(ln)

    result = "\n".join(final_lines).rstrip("\n") + "\n"
    return result


def organize_imports(source: str, workspace_modules: Optional[Set[str]] = None) -> str:
    """Sort and group top-level Python imports (future, stdlib, third-party, local)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source

    lines = source.splitlines(keepends=True)
    import_nodes = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            import_nodes.append(stmt)
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
            continue  # Skip module docstring
        else:
            break

    if not import_nodes:
        return source

    first_line = import_nodes[0].lineno
    last_line = max(getattr(n, "end_lineno", n.lineno) or n.lineno for n in import_nodes)
    ws_mods = workspace_modules or set()
    stdlib = getattr(sys, "stdlib_module_names", set())

    future_imps: List[str] = []
    stdlib_imps: List[str] = []
    third_imps: List[str] = []
    local_imps: List[str] = []

    seen: Set[str] = set()
    for node in import_nodes:
        stmt_text = "".join(lines[node.lineno - 1 : (getattr(node, "end_lineno", node.lineno) or node.lineno)]).strip()
        if stmt_text in seen:
            continue
        seen.add(stmt_text)

        if isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if node.module == "__future__":
                future_imps.append(stmt_text)
            elif node.level > 0 or mod in ws_mods:
                local_imps.append(stmt_text)
            elif mod in stdlib:
                stdlib_imps.append(stmt_text)
            else:
                third_imps.append(stmt_text)
        else:
            mod = node.names[0].name.split(".")[0]
            if mod in ws_mods:
                local_imps.append(stmt_text)
            elif mod in stdlib:
                stdlib_imps.append(stmt_text)
            else:
                third_imps.append(stmt_text)

    groups = [
        sorted(future_imps, key=str.lower),
        sorted(stdlib_imps, key=str.lower),
        sorted(third_imps, key=str.lower),
        sorted(local_imps, key=str.lower),
    ]
    formatted_groups = ["\n".join(g) for g in groups if g]
    new_block = "\n\n".join(formatted_groups) + "\n"

    before = "".join(lines[: first_line - 1])
    after = "".join(lines[last_line:])
    return before + new_block + ("\n" + after.lstrip("\r\n") if after.strip() else after)
