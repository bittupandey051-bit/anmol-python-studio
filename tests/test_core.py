"""Comprehensive test suite for AurumPy IDE core engines, debugger, tools, and UI startup."""

from __future__ import annotations

from contextlib import closing
import queue
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aurumpy.config import list_local_history, save_local_history
from aurumpy.core.analyzer import (
    analyze_python,
    apply_quick_fix,
    format_python_code,
    get_breadcrumbs,
    organize_imports,
    tokenize_python,
)
from aurumpy.core.debugger_engine import DebuggerController
from aurumpy.core.intellisense import (
    ProjectIndex,
    find_references,
    get_call_tip,
    get_completions,
    get_hover_doc,
    go_to_definition,
)
from aurumpy.core.refactor import (
    SmartAssistant,
    extract_function,
    extract_variable,
    rename_symbol_preview,
)
from aurumpy.core.runner import ScriptRunner, run_cprofile, run_unittest_suite
from aurumpy.core.snippets import SnippetManager, expand_snippet_body
from aurumpy.core.tools_service import DatabaseService, RestClientService, load_tabular_file
from aurumpy.theme import PALETTE, THEMES


class TestAnalyzerAndFormatting(unittest.TestCase):
    def test_tokenize_and_symbols(self) -> None:
        src = (
            "@dataclass\n"
            "class Greeter:\n"
            "    def greet(self, name: str) -> str:\n"
            "        # TODO: localize\n"
            "        return f'Hello {name}'\n"
        )
        spans = tokenize_python(src)
        tags = {s.tag for s in spans}
        self.assertIn("decorator", tags)
        self.assertIn("keyword", tags)
        self.assertIn("definition", tags)
        self.assertIn("todo", tags)

        res = analyze_python(src)
        self.assertEqual(len(res.symbols), 1)
        self.assertEqual(res.symbols[0].name, "Greeter")
        self.assertEqual(res.symbols[0].children[0].name, "greet")
        self.assertEqual([s.name for s in get_breadcrumbs(res.symbols, 4)], ["Greeter", "greet"])
        self.assertTrue(any(f.start_line == 2 for f in res.folds))
        self.assertEqual(len(res.todos), 1)

    def test_diagnostics_and_quick_fixes(self) -> None:
        src = (
            "import os\n"
            "def f(x=[]):\n"
            "    try:\n"
            "        if x == None:\n"
            "            return missing_var\n"
            "        return 1\n"
            "        y = 2\n"
            "    except:\n"
            "        pass\n"
        )
        res = analyze_python(src)
        codes = {d.code for d in res.diagnostics}
        self.assertTrue({"F401", "W001", "W004", "F821", "W003", "W002"}.issubset(codes))

        # Apply quick fix for bare except
        bare_diag = next(d for d in res.diagnostics if d.code == "W002")
        fixed = apply_quick_fix(src, bare_diag)
        self.assertIn("except Exception:", fixed)

        # Apply quick fix for unused import
        imp_diag = next(d for d in res.diagnostics if d.code == "F401")
        fixed2 = apply_quick_fix(fixed, imp_diag)
        self.assertNotIn("import os", fixed2)

    def test_format_and_organize_imports(self) -> None:
        raw = "import sys\nimport json\nimport math\ndef foo():   \n\treturn 1   \n"
        organized = organize_imports(raw)
        lines = [l for l in organized.splitlines() if l.startswith("import ")]
        self.assertEqual(lines, ["import json", "import math", "import sys"])
        formatted = format_python_code(organized)
        self.assertIn("\n\n\ndef foo():\n    return 1\n", formatted)


class TestIntelliSenseAndRefactor(unittest.TestCase):
    def test_cross_file_index_and_refactor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            mod = p / "helpers.py"
            mod.write_text('def calc_sum(a: int, b: int) -> int:\n    """Add two numbers."""\n    return a + b\n', encoding="utf-8")
            main_f = p / "app.py"
            main_src = "from helpers import calc_sum\nimport math\n\nres = calc_sum(2, 3)\n"
            main_f.write_text(main_src, encoding="utf-8")

            idx = ProjectIndex(str(p))
            loc = go_to_definition(main_src, str(main_f), 4, "calc_sum", idx)
            self.assertIsNotNone(loc)
            self.assertEqual(Path(loc.file_path).resolve(), mod.resolve())

            refs = find_references("calc_sum", str(main_f), main_src, idx)
            self.assertGreaterEqual(len(refs), 3)

            comps = get_completions(main_src, "math.", "", idx)
            self.assertTrue(any(c.label == "sqrt" for c in comps))

            tip = get_call_tip(main_src, "calc_sum(", idx)
            self.assertIsNotNone(tip)
            self.assertIn("calc_sum", tip)

            hover = get_hover_doc(main_src, "calc_sum", idx)
            self.assertIsNotNone(hover)

            err, previews = rename_symbol_preview("calc_sum", "add_nums", str(main_f), main_src, idx, project_wide=True)
            self.assertIsNone(err)
            self.assertEqual(len(previews), 2)

    def test_extract_function_variable_and_assistant(self) -> None:
        src = "def run(x):\n    y = x + 1\n    z = y * 2\n    return z\n"
        err, ext = extract_function(src, 2, 3, "compute")
        self.assertIsNone(err)
        self.assertIn("def compute(x):", ext)
        self.assertIn("z = compute(x)", ext)

        err2, ext_var = extract_variable("total = 10 + 20\n", 1, 8, 15, "sum_val")
        self.assertIsNone(err2)
        self.assertIn("sum_val = 10 + 20", ext_var)

        err3, doc_src = SmartAssistant.generate_docstring("def area(w: int, h: int) -> int:\n    return w * h\n", 1)
        self.assertIsNone(err3)
        self.assertIn("Args:", doc_src)
        self.assertIn("Returns:", doc_src)

        tests = SmartAssistant.generate_unit_tests("def area(w, h):\n    return w * h\n", "geom")
        self.assertIn("def test_area", tests)


class TestDebuggerProfilerAndTools(unittest.TestCase):
    def test_visual_debugger_breakpoint_and_eval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "dbg_sample.py"
            script.write_text("x = 10\ny = 25\nresult = x + y\nprint('DONE', result)\n", encoding="utf-8")
            q: "queue.Queue[dict]" = queue.Queue()
            dbg = DebuggerController(q)
            bps = {str(script): [{"line": 3, "condition": ""}]}
            dbg.start(sys.executable, str(script), tmp, bps)

            events = []
            deadline = time.time() + 10
            paused = False
            evaluated = False
            while time.time() < deadline:
                try:
                    evt = q.get(timeout=0.2)
                    events.append(evt)
                    if evt.get("event") == "stopped" and not paused:
                        paused = True
                        self.assertEqual(evt.get("line"), 3)
                        names = {v["name"]: v["value"] for v in evt.get("locals", [])}
                        self.assertEqual(names.get("x"), "10")
                        self.assertEqual(names.get("y"), "25")
                        dbg.eval_expr("x * y", "test_eval")
                    elif evt.get("event") == "eval_result" and evt.get("id") == "test_eval":
                        evaluated = True
                        self.assertEqual(evt.get("value"), "250")
                        dbg.continue_exec()
                    elif evt.get("event") == "exited":
                        break
                except queue.Empty:
                    pass
            dbg.stop()
            self.assertTrue(paused)
            self.assertTrue(evaluated)

    def test_profiler_database_csv_history_and_rest_codegen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            sc = p / "work.py"
            sc.write_text("s = sum(range(1000))\nprint(s)\n", encoding="utf-8")
            ok, _out, rows, _elapsed = run_cprofile(sys.executable, str(sc), tmp)
            self.assertTrue(ok)
            self.assertGreater(len(rows), 0)

            db = p / "test.db"
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("CREATE TABLE items (id INTEGER, name TEXT)")
                conn.execute("INSERT INTO items VALUES (1, 'Aurum')")
                conn.commit()
            self.assertEqual(DatabaseService.list_tables(str(db)), ["items"])
            qres = DatabaseService.execute_sql(str(db), "SELECT * FROM items")
            self.assertEqual(qres.rows, [(1, "Aurum")])

            csv_p = p / "data.csv"
            csv_p.write_text("a,b\n1,2\n", encoding="utf-8")
            cols, drows = load_tabular_file(str(csv_p))
            self.assertEqual(cols, ["a", "b"])
            self.assertEqual(drows, [["1", "2"]])

            code_str = RestClientService.generate_python_code("GET", "https://example.com", {"X": "1"}, "")
            self.assertIn("urllib.request.Request", code_str)

            save_local_history(str(sc), "v1")
            snaps = list_local_history(str(sc))
            self.assertGreaterEqual(len(snaps), 1)

            # Unit test runner self-check on a tiny temp test
            tf = p / "test_mini.py"
            tf.write_text("import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(1+1, 2)\n", encoding="utf-8")
            titems, _ = run_unittest_suite(sys.executable, tmp, "test_mini.py")
            self.assertEqual(len(titems), 1)
            self.assertEqual(titems[0].status, "pass")


class TestGUIStartupAndColors(unittest.TestCase):
    def test_gui_window_launches_with_vscode_light_modern_palette(self) -> None:
        from aurumpy import config as cfg_mod
        from aurumpy.ui.main_window import AurumPyWindow

        with tempfile.TemporaryDirectory() as tmp_state:
            old_cfg, old_sess = cfg_mod.CONFIG_FILE, cfg_mod.SESSION_FILE
            cfg_mod.CONFIG_FILE = Path(tmp_state) / "config.json"
            cfg_mod.SESSION_FILE = Path(tmp_state) / "session.json"
            try:
                app = AurumPyWindow(initial_workspace=str(ROOT))
                app.withdraw()
                app.update_idletasks()

                # Verify VS Code Light Modern workbench, crisp text, white editor, and clean gutter
                self.assertIn("Anmol Python Studio", app.title())
                self.assertEqual(app.menubar.cget("bg"), PALETTE["blue_chrome"])
                self.assertEqual(app.toolbar.cget("bg"), PALETTE["blue_header"])
                self.assertEqual(app.explorer_panel.cget("bg"), PALETTE["bg_gold_light"])

                ed = app.workspace.open_file(None, initial_content="def hello():\n    return 'AurumPy'\n")
                app.update_idletasks()
                self.assertEqual(ed.text.cget("bg"), PALETTE["bg_white"])
                self.assertEqual(ed.text.cget("fg"), PALETTE["fg_black"])
                self.assertEqual(ed.gutter.cget("bg"), PALETTE["bg_gold_medium"])

                # Test Split Editor & formatting
                self.assertTrue(app.workspace.toggle_split())
                app.action_format_code()
                app.update_idletasks()

                # Test live theme switching with getdesign.md light themes and round-trip back
                orig_theme = app.cfg.theme
                for theme_name in (
                    "Notion Light (getdesign.md)",
                    "Apple Action Blue Light (getdesign.md)",
                    "Stripe Crisp Light (getdesign.md)",
                    "Vercel Minimal Light (getdesign.md)",
                    "Claude Warm Parchment (getdesign.md)",
                    orig_theme,
                ):
                    app.switch_theme(theme_name)
                    app.update_idletasks()
                    expected = THEMES[theme_name]
                    self.assertEqual(app.menubar.cget("bg"), expected["blue_chrome"])
                    self.assertEqual(ed.text.cget("bg"), expected["bg_white"])
                    self.assertEqual(ed.gutter.cget("bg"), expected["bg_gold_medium"])

                ed.dirty = False
                if app.workspace.right_pane:
                    for e in app.workspace.right_pane.tabs.values():
                        e.dirty = False

                # Verify interactive snippet expansion & Tab-stop stepping in editor
                ed.set_text("inp", mark_clean=True)
                ed.text.mark_set("insert", "1.3")
                ed._on_tab()
                self.assertIn('= input("Enter value: ")', ed.get_text())
                self.assertEqual(ed.text.get("sel.first", "sel.last"), "value")
                ed._on_tab()
                self.assertEqual(ed.text.get("sel.first", "sel.last"), "Enter value: ")
                ed._on_tab()
                self.assertEqual(len(ed._snippet_stops), 0)

                # Verify side description panel inside AutocompletePopup
                ed.ac_popup.show_items(
                    [
                        type("C", (), {"label": "input", "kind": "fn", "detail": "input(prompt='')", "doc": "Read a string from standard input."})(),
                    ],
                    100,
                    100,
                )
                self.assertIn("input", ed.ac_popup.side_header.cget("text"))
                self.assertIn("standard input", ed.ac_popup.doc_panel.get("1.0", "end-1c"))
                ed.ac_popup.hide()
                ed.dirty = False

                app.action_stop_all()
                app.destroy()
            finally:
                cfg_mod.CONFIG_FILE, cfg_mod.SESSION_FILE = old_cfg, old_sess


class TestInputAndSnippets(unittest.TestCase):
    def test_script_runner_streams_input_prompt_without_newline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sc = Path(tmp) / "ask.py"
            sc.write_text("name = input('Enter name: ')\nprint('Hello ' + name)\n", encoding="utf-8")

            chunks: list[str] = []
            done: list[int] = []
            runner = ScriptRunner()
            runner.run(
                sys.executable,
                str(sc),
                tmp,
                lambda _stream, txt: chunks.append(txt),
                lambda code, _el: done.append(code),
            )

            # Wait for prompt BEFORE sending stdin (verifies unbuffered prompt streaming!)
            deadline = time.time() + 6
            while time.time() < deadline and "Enter name: " not in "".join(chunks):
                time.sleep(0.05)
            self.assertIn("Enter name: ", "".join(chunks))

            runner.send_stdin("Ali")
            deadline = time.time() + 6
            while time.time() < deadline and not done:
                time.sleep(0.05)
            runner.stop()
            self.assertEqual(done, [0])
            self.assertIn("Hello Ali", "".join(chunks))

    def test_snippet_manager_expand_and_vscode_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = SnippetManager(Path(tmp) / "user_snippets.json")
            all_snips = mgr.get_all()
            self.assertIn("inp", all_snips)
            self.assertIn("inpi", all_snips)

            expanded, stops = expand_snippet_body('x = input("${1:Name: }")\nprint(${2:x})\n$0', base_indent="    ")
            self.assertEqual(expanded, 'x = input("Name: ")\n    print(x)\n    ')
            self.assertEqual([s[2] for s in stops], [1, 2, 0])

            # Import & Export VS Code JSON
            count = mgr.import_vscode_json('{"greet": {"prefix": "gr", "description": "Greeting", "body": ["print(\\"hi ${1:you}\\")"]}}')
            self.assertEqual(count, 1)
            self.assertIsNotNone(mgr.find_by_prefix("gr"))
            self.assertIn("greet", mgr.export_vscode_json())
            self.assertTrue(mgr.delete_user_snippet("greet"))

    def test_gui_runs_anmol_py_with_interactive_input(self) -> None:
        from aurumpy import config as cfg_mod
        from aurumpy.ui.main_window import AurumPyWindow

        anmol_file = ROOT / "anmol.py"
        self.assertTrue(anmol_file.exists())

        with tempfile.TemporaryDirectory() as tmp_state:
            old_cfg, old_sess = cfg_mod.CONFIG_FILE, cfg_mod.SESSION_FILE
            cfg_mod.CONFIG_FILE = Path(tmp_state) / "config.json"
            cfg_mod.SESSION_FILE = Path(tmp_state) / "session.json"
            try:
                app = AurumPyWindow(initial_workspace=str(ROOT))
                app.withdraw()
                app.update()
                app._apply_initial_sashes()
                app.open_file(str(anmol_file))
                app.update()

                ot = app.bottom_host.output_tab
                self.assertGreater(ot.in_row.winfo_height(), 0)

                app.action_run_active()
                deadline = time.time() + 6
                while time.time() < deadline:
                    app.update()
                    if "Enter your name: " in ot.text.get("1.0", "end-1c"):
                        break
                    time.sleep(0.03)
                self.assertIn("Enter your name: ", ot.text.get("1.0", "end-1c"))

                # Simulate typing directly via forward key & entry submit
                for answer, next_prompt in [
                    ("Anmol", "Enter your age: "),
                    ("20", "Enter your city: "),
                    ("Delhi", "Process finished with exit code 0"),
                ]:
                    ot.in_var.set(answer)
                    ot._submit_input()
                    dl = time.time() + 6
                    while time.time() < dl:
                        app.update()
                        if next_prompt in ot.text.get("1.0", "end-1c"):
                            break
                        time.sleep(0.03)
                    self.assertIn(next_prompt, ot.text.get("1.0", "end-1c"))

                final_out = ot.text.get("1.0", "end-1c")
                self.assertIn("Hello Anmol!", final_out)
                self.assertIn("You are 20 years old (next year: 21) and live in Delhi.", final_out)

                app.action_stop_all()
                app.destroy()
            finally:
                cfg_mod.CONFIG_FILE, cfg_mod.SESSION_FILE = old_cfg, old_sess


if __name__ == "__main__":
    unittest.main(verbosity=2)
