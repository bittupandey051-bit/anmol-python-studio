# Anmol Python Studio — VS Code Light Modern Python IDE

**Anmol Python Studio** is a full-featured Python development environment built for Windows styled after **VS Code Light Modern** (`#FFFFFF` white editor, `#F8F8F8` workbench, `#E5E5E5` hairlines, crisp black text, and `#005FB8` blue accents) plus selectable **getdesign.md** light themes.

![Anmol Python Studio](docs/screenshot.png)

## Launching Anmol Python Studio
- Double-click **`launch.bat`**, or run:
  ```powershell
  python main.py
  ```
- Pass a folder path to open a specific project:
  ```powershell
  python main.py "C:\path\to\your\project"
  ```

## Included Pro / Commercial IDE Features
- **Intelligent Code Editor**: Multi-tab & side-by-side Split Editor (`Ctrl+\`), Pure White code surface, clean gutter with line numbers, breakpoints, bookmarks, Git diff stripes, code folding (`▼`/`▶`), Minimap, Rainbow Brackets, bracket matching, and inline Find & Replace (`Ctrl+F` / `Ctrl+H`) with Regex.
- **Python 3.14 AST Analysis & Error Lens**: Live syntax checks, undefined variable detection, unused imports/variables, mutable defaults, bare `except:`, unreachable code, cyclomatic complexity hints, inline Error Lens bar, and 1-click **Quick Fixes** (`Alt+Enter`).
- **IntelliSense & Navigation**: Context-aware Autocomplete (`Ctrl+Space`) for local symbols, `self.`, imported stdlib/third-party modules, and snippets; Call-Tip signatures; Hover Docs (`Ctrl+Q`); Go to Definition (`F12` / `Ctrl+Click`); Find All References (`Shift+F12`); Breadcrumbs; and Symbol Outline.
- **AST Refactoring & Code Quality**: Project-wide Rename Symbol with Unified Diff Preview (`Shift+F6`), Extract Function, Extract Variable, PEP 8 Code Formatter (`Ctrl+Alt+L`), and Import Organizer (`Ctrl+Alt+O`).
- **Visual Python Debugger (`F5`)**: Line & Conditional Breakpoints (`F9`), Continue, Step Over (`F10`), Step Into (`F11`), Step Out (`Shift+F11`), Variables Inspector (Locals/Globals), Watch Expressions, Call Stack frame switching, and Debug Eval Console.
- **Profiler & Test Runner**: Visual `cProfile` hotspot table with click-to-jump + integrated `unittest` suite runner (`Run All` / `Run File`) with assertion diffs.
- **Terminal & Interactive Python Console**: Built-in Windows PowerShell terminal (`PS>`) + Interactive Python REPL with live **Variable Explorer** (`Shift+Enter` runs editor selection).
- **Developer Pro Tools**:
  - **Smart Code Assistant**: Offline AST code explanation, auto-generated Google/NumPy docstrings, auto-generated `unittest` skeletons, plus optional remote LLM endpoint configuration in Settings.
  - **SQLite Database Explorer**: Browse tables, inspect schemas, execute SQL queries, and export results to CSV.
  - **REST / HTTP API Client**: Send `GET/POST/PUT/PATCH/DELETE` requests, inspect JSON responses & latency, and generate Python `urllib` code.
  - **Python Env & Pip Manager**: Switch interpreters, create `.venv`, install/uninstall `pip` packages, export `requirements.txt`.
  - **Git Source Control**: Stage/unstage/commit, branch switcher, unified diff viewer, commit log, and inline Git Blame.
  - **Local History Snapshots, Markdown Preview, CSV/JSON Data Table Viewer, `.ipynb` Notebook Runner, Bookmarks/TODO Explorer, Command Palette (`Ctrl+Shift+P`), and Quick Open (`Ctrl+P`)**.
