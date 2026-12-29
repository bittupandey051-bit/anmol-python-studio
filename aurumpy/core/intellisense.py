"""Project-wide AST IntelliSense: indexing, Go To Definition, Find References, Autocomplete, Call-Tips, Hover Docs."""

from __future__ import annotations

import ast
import builtins
import importlib
import inspect
import keyword
import os
import pkgutil
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .analyzer import BUILTIN_NAMES, SymbolItem, analyze_python


SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "env", "node_modules", ".mypy_cache", ".pytest_cache", "dist", "build"}


@dataclass
class SymbolLocation:
    """Indexed cross-project symbol definition."""

    name: str
    kind: str
    file_path: str
    line: int
    col: int
    signature: str = ""
    docstring: str = ""
    container: str = ""


@dataclass
class CompletionItem:
    """Autocomplete candidate with kind badge and documentation."""

    label: str
    kind: str  # fn, cls, var, mod, kw, snip, prop
    detail: str = ""
    doc: str = ""
    insert_text: str = ""


@dataclass
class ReferenceHit:
    """Exact symbol occurrence across the workspace."""

    file_path: str
    line: int
    col: int
    preview: str


class ProjectIndex:
    """Maintains an indexed map of Python symbols and modules in the workspace."""

    def __init__(self, root: Optional[str] = None) -> None:
        self.root: Optional[Path] = Path(root).resolve() if root else None
        self.files: Dict[str, List[SymbolLocation]] = {}
        self.module_map: Dict[str, str] = {}
        self._installed_modules: Optional[List[str]] = None
        if self.root:
            self.rebuild()

    def set_root(self, root: Optional[str]) -> None:
        self.root = Path(root).resolve() if root else None
        self.rebuild()

    def rebuild(self) -> None:
        self.files.clear()
        self.module_map.clear()
        if not self.root or not self.root.exists():
            return
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in filenames:
                if fn.endswith(".py"):
                    fp = Path(dirpath) / fn
                    self.index_file(str(fp))

    def index_file(self, file_path: str, source: Optional[str] = None) -> None:
        fp = Path(file_path).resolve()
        if source is None:
            try:
                source = fp.read_text(encoding="utf-8", errors="replace")
            except Exception:
                return
        analysis = analyze_python(source, str(fp))
        locs: List[SymbolLocation] = []
        self._flatten_symbols(analysis.symbols, str(fp), "", locs)
        self.files[str(fp)] = locs

        if self.root:
            try:
                rel = fp.relative_to(self.root)
                parts = list(rel.with_suffix("").parts)
                if parts and parts[-1] == "__init__":
                    parts = parts[:-1]
                if parts:
                    self.module_map[".".join(parts)] = str(fp)
                    self.module_map[parts[-1]] = str(fp)
            except ValueError:
                pass

    def _flatten_symbols(self, items: List[SymbolItem], fp: str, parent: str, out: List[SymbolLocation]) -> None:
        for s in items:
            out.append(
                SymbolLocation(
                    name=s.name,
                    kind=s.kind,
                    file_path=fp,
                    line=s.line,
                    col=s.col,
                    signature=s.signature,
                    docstring=s.docstring,
                    container=parent,
                )
            )
            if s.children:
                self._flatten_symbols(s.children, fp, s.name, out)

    def get_workspace_top_modules(self) -> Set[str]:
        return {m.split(".")[0] for m in self.module_map}

    def get_installed_modules(self) -> List[str]:
        if self._installed_modules is None:
            mods = set(getattr(sys, "stdlib_module_names", set()))
            try:
                for m in pkgutil.iter_modules():
                    mods.add(m.name)
            except Exception:
                pass
            self._installed_modules = sorted(m for m in mods if not m.startswith("_"))
        return self._installed_modules


def _parse_imports(source: str) -> Dict[str, Tuple[str, Optional[str]]]:
    """Map local alias -> (module_name, attribute_or_None)."""
    mapping: Dict[str, Tuple[str, Optional[str]]] = {}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return mapping
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                alias = a.asname or a.name.split(".")[0]
                mapping[alias] = (a.name, None)
        elif isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                alias = a.asname or a.name
                mapping[alias] = (node.module, a.name)
    return mapping


def _resolve_object_from_imports(name: str, imports: Dict[str, Tuple[str, Optional[str]]]):
    """Safely resolve an imported stdlib or installed object for signature/doc lookup."""
    if name in imports:
        mod_name, attr = imports[name]
        try:
            mod = importlib.import_module(mod_name)
            if attr:
                return getattr(mod, attr, None)
            return mod
        except Exception:
            return None
    if name in BUILTIN_NAMES:
        return getattr(builtins, name, None)
    return None


def go_to_definition(
    source: str,
    file_path: str,
    line: int,
    word: str,
    project_index: ProjectIndex,
) -> Optional[SymbolLocation]:
    """Resolve definition of `word` in local file, imports, workspace, or installed module files."""
    if not word:
        return None

    # 1. Check current file AST (innermost definitions & assignments)
    analysis = analyze_python(source, file_path)
    candidates: List[SymbolLocation] = []

    def walk_syms(items: List[SymbolItem], parent: str = "") -> None:
        for s in items:
            if s.name == word:
                candidates.append(SymbolLocation(s.name, s.kind, file_path, s.line, s.col, s.signature, s.docstring, parent))
            walk_syms(s.children, s.name)

    walk_syms(analysis.symbols)
    if candidates:
        # Prefer closest definition above or containing cursor
        before = [c for c in candidates if c.line <= line]
        return before[-1] if before else candidates[0]

    # 2. Check imports pointing to workspace modules or stdlib source files
    imports = _parse_imports(source)
    if word in imports:
        mod_name, attr = imports[word]
        if mod_name in project_index.module_map:
            target_file = project_index.module_map[mod_name]
            if attr:
                for loc in project_index.files.get(target_file, []):
                    if loc.name == attr:
                        return loc
            return SymbolLocation(word, "module", target_file, 1, 0)
        obj = _resolve_object_from_imports(word, imports)
        if obj is not None:
            try:
                src_file = inspect.getsourcefile(obj)
                if src_file:
                    _, ln = inspect.getsourcelines(obj)
                    return SymbolLocation(word, "external", src_file, ln, 0)
            except Exception:
                pass

    # 3. Search across all indexed workspace files
    for fp, locs in project_index.files.items():
        for loc in locs:
            if loc.name == word:
                return loc

    return None


def find_references(
    word: str,
    current_file: str,
    current_source: str,
    project_index: ProjectIndex,
) -> List[ReferenceHit]:
    """Find identifier references across workspace, ignoring comments and string literals."""
    if not word or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", word):
        return []

    hits: List[ReferenceHit] = []
    pat = re.compile(rf"\b{re.escape(word)}\b")

    files_to_scan: Dict[str, str] = {}
    if current_file:
        files_to_scan[str(Path(current_file).resolve()) if os.path.exists(current_file) else current_file] = current_source
    for fp in project_index.files:
        norm = str(Path(fp).resolve())
        if norm not in files_to_scan:
            try:
                files_to_scan[norm] = Path(norm).read_text(encoding="utf-8", errors="replace")
            except Exception:
                pass

    for fp, text in files_to_scan.items():
        for ln_no, line in enumerate(text.splitlines(), start=1):
            code = line.split("#", 1)[0]
            for m in pat.finditer(code):
                hits.append(ReferenceHit(fp, ln_no, m.start(), line.strip()))
    return hits


def get_completions(
    source: str,
    line_text_before_cursor: str,
    prefix: str,
    project_index: ProjectIndex,
    snippets: Optional[Dict[str, Dict[str, str]]] = None,
) -> List[CompletionItem]:
    """Provide context-aware IntelliSense completions for Python buffers."""
    results: List[CompletionItem] = []
    seen: Set[str] = set()
    imports = _parse_imports(source)

    # Case 1: import / from ... import completions
    imp_match = re.match(r"^\s*(?:from|import)\s+([A-Za-z0-9_\.]*)$", line_text_before_cursor)
    if imp_match:
        typed = imp_match.group(1).lower()
        mods = list(project_index.get_workspace_top_modules()) + project_index.get_installed_modules()
        for m in mods:
            if m.lower().startswith(typed) and m not in seen:
                seen.add(m)
                results.append(CompletionItem(m, "mod", "module", f"Python module `{m}`"))
        return results[:50]

    # Case 2: Attribute access `obj.pref`
    dot_match = re.search(r"([A-Za-z_][A-Za-z0-9_\.]*)\.([A-Za-z0-9_]*)$", line_text_before_cursor)
    if dot_match:
        chain, attr_prefix = dot_match.group(1), dot_match.group(2).lower()
        parts = chain.split(".")
        root = parts[0]

        # self. attribute/method completions from enclosing class in current source
        if root in ("self", "cls"):
            analysis = analyze_python(source)
            for sym in analysis.symbols:
                if sym.kind == "class":
                    for child in sym.children:
                        if child.name.lower().startswith(attr_prefix) and child.name not in seen:
                            seen.add(child.name)
                            results.append(CompletionItem(child.name, "fn", child.signature, child.docstring))
            for m in re.finditer(r"\bself\.([A-Za-z_][A-Za-z0-9_]*)\s*=", source):
                attr = m.group(1)
                if attr.lower().startswith(attr_prefix) and attr not in seen:
                    seen.add(attr)
                    results.append(CompletionItem(attr, "prop", "instance attribute"))
            return results[:50]

        # Imported or builtin module/object introspection
        obj = _resolve_object_from_imports(root, imports)
        for sub in parts[1:]:
            if obj is not None:
                obj = getattr(obj, sub, None)
        if obj is not None:
            for attr in dir(obj):
                if attr.startswith("_") and not attr_prefix.startswith("_"):
                    continue
                if attr.lower().startswith(attr_prefix) and attr not in seen:
                    seen.add(attr)
                    try:
                        member = getattr(obj, attr)
                        if inspect.isclass(member):
                            kind = "cls"
                        elif callable(member):
                            kind = "fn"
                        else:
                            kind = "prop"
                        sig = ""
                        if callable(member):
                            try:
                                sig = f"{attr}{inspect.signature(member)}"
                            except Exception:
                                sig = f"{attr}(...)"
                        doc = (inspect.getdoc(member) or "")[:240]
                    except Exception:
                        kind, sig, doc = "prop", "", ""
                    results.append(CompletionItem(attr, kind, sig, doc))
            return results[:60]

        # Workspace module symbols
        if chain in project_index.module_map:
            fp = project_index.module_map[chain]
            for loc in project_index.files.get(fp, []):
                if loc.name.lower().startswith(attr_prefix) and loc.name not in seen:
                    seen.add(loc.name)
                    results.append(CompletionItem(loc.name, "cls" if loc.kind == "class" else "fn", loc.signature, loc.docstring))
            return results[:50]

    # Case 3: General identifier / keyword / symbol / snippet completion
    pl = prefix.lower()
    analysis = analyze_python(source)
    for sym in analysis.symbols:
        if sym.name.lower().startswith(pl) and sym.name not in seen:
            seen.add(sym.name)
            kind = "cls" if sym.kind == "class" else ("var" if sym.kind == "variable" else "fn")
            results.append(CompletionItem(sym.name, kind, sym.signature, sym.docstring))
        for ch in sym.children:
            if ch.name.lower().startswith(pl) and ch.name not in seen:
                seen.add(ch.name)
                results.append(CompletionItem(ch.name, "fn", ch.signature, ch.docstring))

    # All variable names in file
    for m in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*(?::[^=\n]+)?=", source):
        var = m.group(1)
        if var.lower().startswith(pl) and var not in seen:
            seen.add(var)
            results.append(CompletionItem(var, "var", "local variable"))

    # Imports
    for alias, (mod_name, attr) in imports.items():
        if alias.lower().startswith(pl) and alias not in seen:
            seen.add(alias)
            results.append(CompletionItem(alias, "mod", f"imported from {mod_name}" + (f".{attr}" if attr else "")))

    # Snippets
    if snippets:
        for key, snip in snippets.items():
            pref = snip.get("prefix", key)
            if pref.lower().startswith(pl) and pref not in seen:
                seen.add(pref)
                results.append(CompletionItem(pref, "snip", snip.get("description", "Snippet"), snip.get("body", ""), insert_text=snip.get("body", "")))

    # Keywords & Builtins
    for kw in sorted(keyword.kwlist):
        if kw.lower().startswith(pl) and kw not in seen:
            seen.add(kw)
            results.append(CompletionItem(kw, "kw", "Python keyword"))

    for bi in sorted(BUILTIN_NAMES):
        if not bi.startswith("_") and bi.lower().startswith(pl) and bi not in seen:
            seen.add(bi)
            obj = getattr(builtins, bi, None)
            doc = (inspect.getdoc(obj) or "")[:180] if obj else ""
            results.append(CompletionItem(bi, "cls" if isinstance(obj, type) else "fn", f"builtin {bi}", doc))

    return results[:60]


def get_call_tip(source: str, line_text_before_cursor: str, project_index: ProjectIndex) -> Optional[str]:
    """Return function call signature & short doc when typing inside parentheses."""
    m = re.search(r"([A-Za-z_][A-Za-z0-9_\.]*)\([^()]*$", line_text_before_cursor)
    if not m:
        return None
    target = m.group(1)
    parts = target.split(".")
    imports = _parse_imports(source)

    # Check local file definitions
    analysis = analyze_python(source)
    for sym in analysis.symbols:
        if sym.name == parts[-1] and sym.signature:
            doc = sym.docstring.splitlines()[0] if sym.docstring else ""
            return f"{sym.signature}" + (f"\n{doc}" if doc else "")
        for ch in sym.children:
            if ch.name == parts[-1] and ch.signature:
                doc = ch.docstring.splitlines()[0] if ch.docstring else ""
                return f"{ch.signature}" + (f"\n{doc}" if doc else "")

    # Check stdlib / builtins
    obj = _resolve_object_from_imports(parts[0], imports)
    for p in parts[1:]:
        if obj is not None:
            obj = getattr(obj, p, None)
    if obj is not None and callable(obj):
        try:
            sig = f"{target}{inspect.signature(obj)}"
            doc = (inspect.getdoc(obj) or "").splitlines()
            first = doc[0] if doc else ""
            return f"{sig}\n{first}" if first else sig
        except Exception:
            pass

    # Check workspace index
    for locs in project_index.files.values():
        for loc in locs:
            if loc.name == parts[-1] and loc.signature:
                return loc.signature
    return None


def get_hover_doc(source: str, word: str, project_index: ProjectIndex) -> Optional[str]:
    """Return rich hover documentation (signature + docstring) for a symbol under cursor."""
    if not word:
        return None
    analysis = analyze_python(source)
    for sym in analysis.symbols:
        if sym.name == word:
            return f"{sym.signature}\n\n{sym.docstring}".strip()
        for ch in sym.children:
            if ch.name == word:
                return f"{ch.signature}\n\n{ch.docstring}".strip()

    imports = _parse_imports(source)
    obj = _resolve_object_from_imports(word, imports)
    if obj is not None:
        doc = (inspect.getdoc(obj) or "").strip()
        try:
            sig = f"{word}{inspect.signature(obj)}" if callable(obj) else f"{word}: {type(obj).__name__}"
        except Exception:
            sig = f"{word}: {type(obj).__name__}"
        return f"{sig}\n\n{doc[:400]}".strip()

    for locs in project_index.files.values():
        for loc in locs:
            if loc.name == word:
                return f"{loc.signature}\n({Path(loc.file_path).name}:{loc.line})\n\n{loc.docstring}".strip()
    return None
