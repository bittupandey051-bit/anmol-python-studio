"""AST-safe Refactoring suite and Offline/Optional-AI Smart Code Assistant."""

from __future__ import annotations

import ast
import difflib
import json
import re
import textwrap
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .analyzer import SymbolItem, analyze_python
from .intellisense import ProjectIndex, find_references


@dataclass
class FileEditPreview:
    """Represents proposed changes to a single file with unified diff."""

    file_path: str
    old_text: str
    new_text: str
    diff: str
    occurrences: int


def rename_symbol_preview(
    old_name: str,
    new_name: str,
    current_file: str,
    current_source: str,
    project_index: ProjectIndex,
    project_wide: bool = True,
) -> Tuple[Optional[str], List[FileEditPreview]]:
    """Compute safe identifier rename previews across file or workspace."""
    if not old_name or not new_name:
        return "Symbol name cannot be empty.", []
    if not new_name.isidentifier():
        return f"'{new_name}' is not a valid Python identifier.", []
    if old_name == new_name:
        return "New name matches old name.", []

    hits = find_references(old_name, current_file, current_source, project_index)
    if not project_wide and current_file:
        norm_cur = str(Path(current_file).resolve()) if Path(current_file).exists() else current_file
        hits = [h for h in hits if h.file_path == norm_cur]

    by_file: Dict[str, List[int]] = {}
    for h in hits:
        by_file.setdefault(h.file_path, []).append(h.line)

    pat = re.compile(rf"\b{re.escape(old_name)}\b")
    previews: List[FileEditPreview] = []
    for fp, _ in by_file.items():
        if current_file and (fp == current_file or fp == str(Path(current_file).resolve())):
            old_text = current_source
        else:
            try:
                old_text = Path(fp).read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
        count = 0
        new_lines: List[str] = []
        for ln in old_text.splitlines(keepends=True):
            # Preserve comments; replace in code portion
            if "#" in ln:
                idx = ln.index("#")
                code_part, comment_part = ln[:idx], ln[idx:]
                replaced, n = pat.subn(new_name, code_part)
                count += n
                new_lines.append(replaced + comment_part)
            else:
                replaced, n = pat.subn(new_name, ln)
                count += n
                new_lines.append(replaced)
        new_text = "".join(new_lines)
        if count > 0:
            diff = "".join(
                difflib.unified_diff(
                    old_text.splitlines(keepends=True),
                    new_text.splitlines(keepends=True),
                    fromfile=f"a/{Path(fp).name}",
                    tofile=f"b/{Path(fp).name}",
                )
            )
            previews.append(FileEditPreview(fp, old_text, new_text, diff, count))

    return None, previews


def extract_function(source: str, start_line: int, end_line: int, func_name: str) -> Tuple[Optional[str], str]:
    """Extract selected lines into a new Python function using AST free-variable analysis."""
    if not func_name.isidentifier():
        return f"'{func_name}' is not a valid function name.", source
    lines = source.splitlines(keepends=True)
    if not (1 <= start_line <= end_line <= len(lines)):
        return "Invalid line selection.", source

    sel_lines = lines[start_line - 1 : end_line]
    raw_block = "".join(sel_lines)
    if not raw_block.strip():
        return "Selection is empty.", source

    # Determine selection indentation
    non_empty = [ln for ln in sel_lines if ln.strip()]
    base_indent = min(len(ln) - len(ln.lstrip(" ")) for ln in non_empty)
    indent_str = " " * base_indent
    dedented = textwrap.dedent(raw_block)

    try:
        sel_tree = ast.parse(dedented)
    except SyntaxError as exc:
        return f"Selected block must be valid Python statements ({exc.msg}).", source

    # Collect variables loaded vs stored in selection
    loaded: Set[str] = set()
    stored: Set[str] = set()
    for n in ast.walk(sel_tree):
        if isinstance(n, ast.Name):
            if isinstance(n.ctx, ast.Load):
                loaded.add(n.id)
            elif isinstance(n.ctx, ast.Store):
                stored.add(n.id)

    before_code = "".join(lines[: start_line - 1])
    after_code = "".join(lines[end_line:])
    before_vars = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\b", before_code))
    after_vars = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\b", after_code))

    params = sorted(v for v in (loaded - stored) if v in before_vars and v not in ("self", "cls"))
    returns = sorted(v for v in stored if v in after_vars)

    param_sig = ", ".join(params)
    body_lines = ["    " + ln if ln.strip() else "" for ln in dedented.splitlines()]
    if returns:
        body_lines.append(f"    return {', '.join(returns)}")
    new_func = f"\ndef {func_name}({param_sig}):\n" + "\n".join(body_lines) + "\n"

    call_expr = f"{func_name}({param_sig})"
    call_line = f"{indent_str}{', '.join(returns)} = {call_expr}\n" if returns else f"{indent_str}{call_expr}\n"

    new_lines = lines[: start_line - 1] + [call_line] + lines[end_line:]
    updated = "".join(new_lines).rstrip() + "\n\n" + new_func.lstrip("\n")
    return None, updated


def extract_variable(source: str, line: int, col_start: int, col_end: int, var_name: str) -> Tuple[Optional[str], str]:
    """Extract an inline expression into a local variable on the line above."""
    if not var_name.isidentifier():
        return f"'{var_name}' is not a valid variable name.", source
    lines = source.splitlines(keepends=True)
    if not (1 <= line <= len(lines)):
        return "Invalid line.", source
    target_line = lines[line - 1]
    expr = target_line[col_start:col_end].strip()
    if not expr:
        return "Select an expression to extract.", source
    try:
        ast.parse(expr, mode="eval")
    except SyntaxError:
        return "Selection is not a valid Python expression.", source

    indent = target_line[: len(target_line) - len(target_line.lstrip(" \t"))]
    assign_line = f"{indent}{var_name} = {expr}\n"
    replaced_line = target_line[:col_start] + var_name + target_line[col_end:]
    lines[line - 1 : line] = [assign_line, replaced_line]
    return None, "".join(lines)


class SmartAssistant:
    """Offline AST-powered intelligent Python assistant with optional remote LLM support."""

    @staticmethod
    def explain_code(source: str) -> str:
        analysis = analyze_python(source)
        if not analysis.ast_tree:
            diags = "\n".join(f"- Line {d.line}: {d.message}" for d in analysis.diagnostics)
            return f"Code has syntax issues:\n{diags}"

        tree = analysis.ast_tree
        imports: List[str] = []
        for stmt in tree.body:
            if isinstance(stmt, ast.Import):
                imports.extend(a.name for a in stmt.names)
            elif isinstance(stmt, ast.ImportFrom) and stmt.module:
                imports.append(stmt.module)

        lines_count = len(source.splitlines())
        classes = [s for s in analysis.symbols if s.kind == "class"]
        funcs = [s for s in analysis.symbols if s.kind in ("function", "async_function")]

        out = [
            f"Code Structure Summary ({lines_count} lines)",
            "=" * 44,
            f"Imports ({len(imports)}): {', '.join(imports) if imports else 'None'}",
            f"Classes ({len(classes)}), Top-level Functions ({len(funcs)})",
            "",
        ]
        for s in analysis.symbols:
            if s.kind == "class":
                out.append(f"[Class] {s.signature} (lines {s.line}-{s.end_line})")
                for ch in s.children:
                    out.append(f"   - {ch.signature} (line {ch.line})")
            elif s.kind in ("function", "async_function"):
                out.append(f"[Func] {s.signature} (lines {s.line}-{s.end_line})")

        if analysis.diagnostics:
            out.append("\nDetected Issues & Suggestions:")
            for d in analysis.diagnostics[:12]:
                out.append(f"  [{d.severity.upper()} {d.code}] Line {d.line}: {d.message}")
        else:
            out.append("\nStatic Check: Clean! No issues detected.")
        return "\n".join(out)

    @staticmethod
    def generate_docstring(source: str, target_line: int, style: str = "google") -> Tuple[Optional[str], str]:
        """Generate and insert a Google or NumPy docstring for the function/class at `target_line`."""
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            return f"Fix syntax error first: {exc.msg}", source

        target_node = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                end = getattr(node, "end_lineno", node.lineno) or node.lineno
                if node.lineno <= target_line <= end:
                    if target_node is None or node.lineno >= target_node.lineno:
                        target_node = node

        if target_node is None:
            return "Place cursor inside a function or class to generate a docstring.", source

        lines = source.splitlines(keepends=True)
        body = target_node.body
        if not body:
            return "Target definition has an empty body.", source

        first_stmt = body[0]
        indent = " " * first_stmt.col_offset

        if isinstance(target_node, ast.ClassDef):
            doc = f'{indent}"""Summary for {target_node.name}.\n\n{indent}Attributes:\n{indent}    ...\n{indent}"""\n'
        else:
            params = [a.arg for a in target_node.args.posonlyargs + target_node.args.args + target_node.args.kwonlyargs if a.arg not in ("self", "cls")]
            raises = sorted({ast.unparse(n.exc).split("(")[0] for n in ast.walk(target_node) if isinstance(n, ast.Raise) and n.exc})
            has_return = any(isinstance(n, ast.Return) and n.value is not None for n in ast.walk(target_node))

            doc_lines = [f'{indent}"""Summary of {target_node.name}.']
            if style == "numpy":
                if params:
                    doc_lines.append("")
                    doc_lines.append(f"{indent}Parameters")
                    doc_lines.append(f"{indent}----------")
                    for p in params:
                        doc_lines.append(f"{indent}{p} : Any")
                        doc_lines.append(f"{indent}    Description of {p}.")
                if has_return or target_node.returns:
                    ret_t = ast.unparse(target_node.returns) if target_node.returns else "Any"
                    doc_lines.extend(["", f"{indent}Returns", f"{indent}-------", f"{indent}{ret_t}", f"{indent}    Result value."])
            else:
                if params:
                    doc_lines.append("")
                    doc_lines.append(f"{indent}Args:")
                    for p in params:
                        doc_lines.append(f"{indent}    {p}: Description of {p}.")
                if has_return or target_node.returns:
                    ret_t = ast.unparse(target_node.returns) if target_node.returns else "Any"
                    doc_lines.append("")
                    doc_lines.append(f"{indent}Returns:")
                    doc_lines.append(f"{indent}    {ret_t}: Result value.")
                if raises:
                    doc_lines.append("")
                    doc_lines.append(f"{indent}Raises:")
                    for r in raises:
                        doc_lines.append(f"{indent}    {r}: When ...")
            doc_lines.append(f'{indent}"""\n')
            doc = "\n".join(doc_lines)

        insert_idx = first_stmt.lineno - 1
        lines.insert(insert_idx, doc)
        return None, "".join(lines)

    @staticmethod
    def generate_unit_tests(source: str, module_name: str = "module_under_test") -> str:
        """Generate a ready-to-run unittest scaffold for all top-level functions & classes."""
        analysis = analyze_python(source)
        lines = [
            f'"""Auto-generated unit tests for {module_name}."""',
            "",
            "import unittest",
            f"import {module_name}",
            "",
            "",
            f"class Test{''.join(w.capitalize() for w in module_name.split('_')) or 'Module'}(unittest.TestCase):",
        ]
        added = 0
        for sym in analysis.symbols:
            if sym.kind in ("function", "async_function") and not sym.name.startswith("_"):
                added += 1
                lines.extend([
                    f"    def test_{sym.name}(self) -> None:",
                    f"        # TODO: Provide representative inputs for {sym.signature}",
                    f"        self.assertTrue(callable({module_name}.{sym.name}))",
                    "",
                ])
            elif sym.kind == "class":
                added += 1
                lines.extend([
                    f"    def test_{sym.name.lower()}_creation(self) -> None:",
                    f"        self.assertTrue(hasattr({module_name}, {sym.name!r}))",
                    "",
                ])
        if added == 0:
            lines.extend([
                "    def test_placeholder(self) -> None:",
                "        self.assertTrue(True)",
                "",
            ])
        lines.extend(["", 'if __name__ == "__main__":', "    unittest.main()", ""])
        return "\n".join(lines)

    @staticmethod
    def ask_remote_llm(prompt: str, code: str, api_base: str, api_key: str, model: str) -> str:
        """Optional HTTPS call to user's own OpenAI-compatible endpoint if configured."""
        if not api_base or not api_key:
            return "Remote AI endpoint is not configured. Using built-in offline AST assistant instead."
        url = api_base.rstrip("/") + "/chat/completions"
        payload = {
            "model": model or "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": "You are an expert Python engineer helping inside Anmol Python Studio."},
                {"role": "user", "content": f"{prompt}\n\n```python\n{code[:12000]}\n```"},
            ],
            "temperature": 0.2,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]
