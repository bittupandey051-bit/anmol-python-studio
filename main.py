"""AurumPy IDE launcher entry point."""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path


def _enable_windows_dpi_awareness() -> None:
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def main() -> None:
    _enable_windows_dpi_awareness()
    workspace = sys.argv[1] if len(sys.argv) > 1 and os.path.isdir(sys.argv[1]) else str(Path(__file__).resolve().parent)
    from aurumpy.ui.main_window import AurumPyWindow

    app = AurumPyWindow(initial_workspace=workspace)
    app.mainloop()


if __name__ == "__main__":
    main()
