"""Theme definitions and ttk styling for AurumPy IDE.

Default Theme: VS Code Light Modern
- Clean white editor surface (#FFFFFF), off-white workbench (#F8F8F8),
  crisp hairline borders (#E5E5E5), dark ink text (#1F1F1F / #000000),
  and VS Code Light Modern Blue accents (#005FB8 / #ADD6FF).
- Includes curated light themes from getdesign.md with live switching.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Dict


# Core Default Palette — VS Code Light Modern
PALETTE: Dict[str, str] = {
    # Workbench Chrome (VS Code Light Modern off-white & cool blue accents)
    "blue_chrome": "#F8F8F8",         # Menu bar, activity bar, tab strip, status bar
    "blue_header": "#F3F3F3",         # Toolbar & panel section headers
    "blue_tab_active": "#FEFEFF",     # Active editor tab (clean pure white)
    "blue_soft": "#E8F2FF",           # Breadcrumb strip, subtle blue selection & banners
    "blue_pale": "#F2F7FF",           # Subtle hover tint
    "blue_border": "#005FB8",         # VS Code Light Modern Primary Blue (#005FB8)
    "blue_accent_dark": "#004B94",    # Deep VS Code Blue accent

    # Surfaces & Borders
    "bg_white": "#FFFFFF",            # Main code editor canvas
    "bg_white_warm": "#FEFEFE",       # Treeview / secondary white cards
    "bg_gold_light": "#F8F8F9",       # Sidebars & bottom workbench panels
    "bg_gold_medium": "#F4F4F4",      # Gutter, inactive tabs, input bars
    "bg_gold_rich": "#D6EBFF",        # Highlighted active badges / callouts (clean sky blue)
    "bg_gold_line": "#F1F6FF",        # Current cursor line highlight in white editor
    "bg_gold_minimap": "#FAFAFA",     # Minimap background
    "gold_border": "#E5E5E5",         # Authentic VS Code Light Modern 1px hairline border
    "gold_accent": "#6E7681",         # Cool slate accent for secondary icons

    # Text Hierarchy (Crisp Black / Charcoal)
    "fg_black": "#000000",            # Primary code & UI text
    "fg_charcoal": "#1F1F1F",         # Secondary labels, line numbers, breadcrumbs
    "fg_muted": "#616161",            # Hints, inline blame, comments

    # Semantic Diagnostics & Diffs
    "diag_error_bg": "#FCE8E6",
    "diag_error_fg": "#C5221F",
    "diag_warn_bg": "#E8F2FF",
    "diag_warn_fg": "#005FB8",
    "diag_info_bg": "#EEF6FF",
    "diag_info_fg": "#005FB8",
    "diff_add_bg": "#E6FFEC",
    "diff_del_bg": "#FFEBE9",
    "diff_chg_bg": "#E8F2FF",
    "pass_bg": "#DCFCE7",
    "pass_fg": "#166534",
    "fail_bg": "#FEE2E2",
    "fail_fg": "#991B1B",

    # VS Code Light Modern Syntax Highlighting on #FFFFFF
    "syn_default": "#000000",         # Identifiers, variables, operators (Black)
    "syn_keyword": "#0000FF",         # Keywords (Classic VS Code Blue)
    "syn_builtin": "#267F99",         # Types & builtins (VS Code Teal)
    "syn_definition": "#795E26",      # Class & function definitions (VS Code Warm Umber)
    "syn_decorator": "#AF00DB",       # Decorators / control (VS Code Purple)
    "syn_string": "#A31515",          # Strings (VS Code Crimson)
    "syn_number": "#098658",          # Numbers (VS Code Emerald)
    "syn_comment": "#008000",         # Comments (VS Code Forest Green italic)
    "syn_todo_bg": "#D6EBFF",         # Blue highlight behind TODO/FIXME
    "syn_self": "#001080",            # Deep Navy italic for self/cls
    "syn_bracket_0": "#0431FA",       # Rainbow bracket 1: VS Code Blue
    "syn_bracket_1": "#AF00DB",       # Rainbow bracket 2: VS Code Purple
    "syn_bracket_2": "#098658",       # Rainbow bracket 3: VS Code Green
    "syn_bracket_3": "#795E26",       # Rainbow bracket 4: VS Code Umber
    "syn_selection": "#ADD6FF",       # Authentic VS Code Light Modern selection
    "syn_match_bg": "#D6EBFF",        # Matching bracket highlight
    "syn_search_bg": "#BAE6FD",       # Search result highlight
}


THEMES: Dict[str, Dict[str, str]] = {
    "VS Code Light Modern (Default)": dict(PALETTE),
    "Notion Light (getdesign.md)": {
        **PALETTE,
        "blue_chrome": "#8CC8F7",
        "blue_header": "#62AEF0",
        "blue_tab_active": "#B3DBFA",
        "blue_soft": "#DCEFFD",
        "blue_pale": "#EEF7FE",
        "blue_border": "#0075DE",
        "blue_accent_dark": "#005BAB",
        "bg_white": "#FFFFFF",
        "bg_white_warm": "#FBFBFB",
        "bg_gold_light": "#F6F5F4",
        "bg_gold_medium": "#ECEAE7",
        "bg_gold_rich": "#C9E6FC",
        "bg_gold_line": "#F4F3F1",
        "bg_gold_minimap": "#F7F6F5",
        "gold_border": "#E6E6E6",
        "gold_accent": "#615D59",
        "fg_black": "#000000",
        "fg_charcoal": "#31302E",
        "fg_muted": "#5E5A56",
        "syn_keyword": "#005BAB",
        "syn_builtin": "#0075DE",
        "syn_decorator": "#523410",
        "syn_string": "#0F7A28",
        "syn_number": "#B84700",
        "syn_comment": "#615D59",
        "syn_self": "#213183",
        "syn_selection": "#DAEBFD",
    },
    "Apple Action Blue Light (getdesign.md)": {
        **PALETTE,
        "blue_chrome": "#D6E9FF",
        "blue_header": "#BFDDFD",
        "blue_tab_active": "#A6D0FC",
        "blue_soft": "#E3F0FF",
        "blue_pale": "#F2F8FF",
        "blue_border": "#0066CC",
        "blue_accent_dark": "#0071E3",
        "bg_white": "#FFFFFF",
        "bg_white_warm": "#FAFAFC",
        "bg_gold_light": "#F5F5F7",
        "bg_gold_medium": "#EBEBF0",
        "bg_gold_rich": "#C5E0FF",
        "bg_gold_line": "#F3F3F6",
        "bg_gold_minimap": "#F6F6F8",
        "gold_border": "#E0E0E0",
        "gold_accent": "#7A7A7A",
        "fg_black": "#1D1D1F",
        "fg_charcoal": "#333333",
        "fg_muted": "#787878",
        "syn_keyword": "#0066CC",
        "syn_builtin": "#0071E3",
        "syn_selection": "#D4E7FD",
    },
    "Vercel Minimal Light (getdesign.md)": {
        **PALETTE,
        "blue_chrome": "#E6F0FF",
        "blue_header": "#D0E4FF",
        "blue_tab_active": "#B8D6FF",
        "blue_soft": "#DCEBFF",
        "blue_pale": "#F0F6FF",
        "blue_border": "#0070F3",
        "blue_accent_dark": "#0059C9",
        "bg_white": "#FFFFFF",
        "bg_white_warm": "#FCFCFC",
        "bg_gold_light": "#FAFAFA",
        "bg_gold_medium": "#F2F2F2",
        "bg_gold_rich": "#C8DFFF",
        "bg_gold_line": "#F6F6F6",
        "bg_gold_minimap": "#F9F9F9",
        "gold_border": "#EBEBEB",
        "gold_accent": "#8F8F8F",
        "fg_black": "#171717",
        "fg_charcoal": "#4D4D4D",
        "fg_muted": "#8D8D8D",
        "syn_keyword": "#0070F3",
        "syn_builtin": "#0059C9",
        "syn_selection": "#DAE9FD",
    },
    "Stripe Crisp Light (getdesign.md)": {
        **PALETTE,
        "blue_chrome": "#DFDCFE",
        "blue_header": "#CBC6FD",
        "blue_tab_active": "#B9B2FC",
        "blue_soft": "#ECEAFF",
        "blue_pale": "#F5F4FF",
        "blue_border": "#533AFD",
        "blue_accent_dark": "#4434D4",
        "bg_white": "#FFFFFF",
        "bg_white_warm": "#FAFBFD",
        "bg_gold_light": "#F6F9FC",
        "bg_gold_medium": "#ECEFF5",
        "bg_gold_rich": "#CFCBFE",
        "bg_gold_line": "#F3F6FA",
        "bg_gold_minimap": "#F8FAFD",
        "gold_border": "#E3E8EE",
        "gold_accent": "#64748D",
        "fg_black": "#0D253D",
        "fg_charcoal": "#1E3A5F",
        "fg_muted": "#64748D",
        "syn_keyword": "#4434D4",
        "syn_builtin": "#533AFD",
        "syn_decorator": "#B83280",
        "syn_string": "#0F766E",
        "syn_number": "#B83280",
        "syn_selection": "#DDD9FE",
    },
    "Claude Warm Parchment (getdesign.md)": {
        **PALETTE,
        "blue_chrome": "#EFE5DC",
        "blue_header": "#E6D5C8",
        "blue_tab_active": "#DFC5B4",
        "blue_soft": "#F4EBE3",
        "blue_pale": "#FAF5F0",
        "blue_border": "#C96442",
        "blue_accent_dark": "#A84E30",
        "bg_white": "#FAF9F5",
        "bg_white_warm": "#F7F6F0",
        "bg_gold_light": "#F5F4ED",
        "bg_gold_medium": "#F5F0E8",
        "bg_gold_rich": "#E8D8CA",
        "bg_gold_line": "#EFECE4",
        "bg_gold_minimap": "#F4EFE6",
        "gold_border": "#EBE6DF",
        "gold_accent": "#C96442",
        "fg_black": "#141413",
        "fg_charcoal": "#3A3936",
        "fg_muted": "#6B6862",
        "syn_keyword": "#A84E30",
        "syn_builtin": "#C96442",
        "syn_decorator": "#6B4F3B",
        "syn_selection": "#EDE2D8",
    },
}


def get_theme(name: str | None = None) -> Dict[str, str]:
    """Return palette dictionary by theme name."""
    if name and name in THEMES:
        return THEMES[name]
    return PALETTE


def get_fonts(editor_size: int = 11, ui_size: int = 10) -> Dict[str, tuple]:
    """Return consistent cross-widget font tuples for Windows."""
    return {
        "ui": ("Segoe UI", ui_size),
        "ui_bold": ("Segoe UI", ui_size, "bold"),
        "ui_small": ("Segoe UI", max(8, ui_size - 1)),
        "ui_small_bold": ("Segoe UI", max(8, ui_size - 1), "bold"),
        "ui_title": ("Segoe UI", ui_size + 1, "bold"),
        "code": ("Consolas", editor_size),
        "code_bold": ("Consolas", editor_size, "bold"),
        "code_italic": ("Consolas", editor_size, "italic"),
        "code_small": ("Consolas", max(8, editor_size - 2)),
        "gutter": ("Consolas", max(9, editor_size - 1)),
        "minimap": ("Consolas", 3),
    }


def apply_ttk_theme(root: tk.Misc, palette: Dict[str, str] | None = None, ui_size: int = 10) -> ttk.Style:
    """Configure ttk widgets globally using the clam theme for VS Code Light Modern styling."""
    p = palette or PALETTE
    fonts = get_fonts(ui_size=ui_size)
    style = ttk.Style(root)
    style.theme_use("clam")

    # Base defaults
    style.configure(
        ".",
        background=p["bg_gold_light"],
        foreground=p["fg_black"],
        bordercolor=p["gold_border"],
        lightcolor=p["bg_gold_medium"],
        darkcolor=p["gold_border"],
        troughcolor=p["bg_gold_medium"],
        selectbackground=p["blue_soft"],
        selectforeground=p["fg_black"],
        font=fonts["ui"],
    )

    # Containers
    style.configure("TFrame", background=p["bg_gold_light"])
    style.configure("Blue.TFrame", background=p["blue_chrome"])
    style.configure("BlueSoft.TFrame", background=p["blue_soft"])
    style.configure("Gold.TFrame", background=p["bg_gold_light"])
    style.configure("GoldMed.TFrame", background=p["bg_gold_medium"])
    style.configure("White.TFrame", background=p["bg_white"])

    # Labels
    style.configure("TLabel", background=p["bg_gold_light"], foreground=p["fg_black"], font=fonts["ui"])
    style.configure("Blue.TLabel", background=p["blue_chrome"], foreground=p["fg_black"], font=fonts["ui"])
    style.configure("BlueBold.TLabel", background=p["blue_chrome"], foreground=p["fg_black"], font=fonts["ui_bold"])
    style.configure("BlueHeader.TLabel", background=p["blue_header"], foreground=p["fg_black"], font=fonts["ui_bold"])
    style.configure("BlueSoft.TLabel", background=p["blue_soft"], foreground=p["fg_black"], font=fonts["ui"])
    style.configure("GoldMed.TLabel", background=p["bg_gold_medium"], foreground=p["fg_black"], font=fonts["ui_bold"])
    style.configure("White.TLabel", background=p["bg_white"], foreground=p["fg_black"], font=fonts["ui"])

    # Buttons — clean light modern secondary + accent primary buttons
    style.configure(
        "TButton",
        background=p["blue_soft"],
        foreground=p["fg_black"],
        bordercolor=p["gold_border"],
        focusthickness=1,
        focuscolor=p["blue_border"],
        padding=(8, 4),
        font=fonts["ui_bold"],
    )
    style.map(
        "TButton",
        background=[("pressed", p["bg_gold_rich"]), ("active", p["bg_gold_rich"])],
        foreground=[("disabled", p["fg_muted"]), ("active", p["fg_black"])],
    )

    style.configure(
        "Gold.TButton",
        background=p["blue_border"],
        foreground="#FFFFFF",
        bordercolor=p["blue_accent_dark"],
        padding=(8, 4),
        font=fonts["ui_bold"],
    )
    style.map(
        "Gold.TButton",
        background=[("pressed", p["blue_accent_dark"]), ("active", p["blue_accent_dark"])],
        foreground=[("active", "#FFFFFF")],
    )

    style.configure(
        "Tool.TButton",
        background=p["blue_chrome"],
        foreground=p["fg_black"],
        bordercolor=p["gold_border"],
        padding=(6, 3),
        font=fonts["ui"],
    )
    style.map(
        "Tool.TButton",
        background=[("pressed", p["bg_gold_rich"]), ("active", p["blue_soft"])],
        bordercolor=[("active", p["blue_border"])],
    )

    # Entries & Comboboxes
    style.configure(
        "TEntry",
        fieldbackground=p["bg_white"],
        foreground=p["fg_black"],
        insertcolor=p["fg_black"],
        bordercolor=p["gold_border"],
        padding=4,
    )
    style.configure(
        "TCombobox",
        fieldbackground=p["bg_white"],
        background=p["blue_soft"],
        foreground=p["fg_black"],
        arrowcolor=p["fg_black"],
        bordercolor=p["gold_border"],
        padding=3,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", p["bg_white"])],
        foreground=[("readonly", p["fg_black"])],
        selectbackground=[("readonly", p["blue_soft"])],
        selectforeground=[("readonly", p["fg_black"])],
    )

    # Checkbutton & Radiobutton
    style.configure("TCheckbutton", background=p["bg_gold_light"], foreground=p["fg_black"])
    style.map("TCheckbutton", background=[("active", p["bg_gold_medium"])])
    style.configure("TRadiobutton", background=p["bg_gold_light"], foreground=p["fg_black"])

    # Notebook Tabs
    style.configure(
        "TNotebook",
        background=p["blue_chrome"],
        bordercolor=p["gold_border"],
        tabmargins=(2, 2, 2, 0),
    )
    style.configure(
        "TNotebook.Tab",
        background=p["bg_gold_medium"],
        foreground=p["fg_charcoal"],
        bordercolor=p["gold_border"],
        padding=(10, 4),
        font=fonts["ui"],
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", p["blue_tab_active"]), ("active", p["blue_soft"])],
        foreground=[("selected", p["fg_black"]), ("active", p["fg_black"])],
        expand=[("selected", (1, 1, 1, 0))],
    )

    # Treeview
    style.configure(
        "Treeview",
        background=p["bg_white_warm"],
        fieldbackground=p["bg_white_warm"],
        foreground=p["fg_black"],
        bordercolor=p["gold_border"],
        rowheight=24,
        font=fonts["ui"],
    )
    style.map(
        "Treeview",
        background=[("selected", p["blue_soft"])],
        foreground=[("selected", p["fg_black"])],
    )
    style.configure(
        "Treeview.Heading",
        background=p["blue_header"],
        foreground=p["fg_black"],
        bordercolor=p["gold_border"],
        font=fonts["ui_bold"],
        padding=(6, 4),
    )
    style.map(
        "Treeview.Heading",
        background=[("active", p["blue_soft"])],
    )

    # Scrollbars
    style.configure(
        "Vertical.TScrollbar",
        background="#D4D4D4",
        troughcolor=p["bg_gold_medium"],
        bordercolor=p["gold_border"],
        arrowcolor=p["fg_black"],
        width=13,
    )
    style.configure(
        "Horizontal.TScrollbar",
        background="#D4D4D4",
        troughcolor=p["bg_gold_medium"],
        bordercolor=p["gold_border"],
        arrowcolor=p["fg_black"],
        width=13,
    )
    style.map(
        "Vertical.TScrollbar",
        background=[("active", "#AEAEAE")],
    )
    style.map(
        "Horizontal.TScrollbar",
        background=[("active", "#AEAEAE")],
    )

    # PanedWindow & Separators
    style.configure("TPanedwindow", background=p["gold_border"])
    style.configure("Sash", sashthickness=5, gripcount=6, background=p["gold_border"])
    style.configure("TSeparator", background=p["gold_border"])

    # Progressbar
    style.configure(
        "Gold.Horizontal.TProgressbar",
        troughcolor=p["bg_gold_light"],
        background=p["blue_border"],
        bordercolor=p["gold_border"],
    )

    # LabelFrame
    style.configure(
        "TLabelframe",
        background=p["bg_gold_light"],
        bordercolor=p["gold_border"],
    )
    style.configure(
        "TLabelframe.Label",
        background=p["bg_gold_light"],
        foreground=p["fg_black"],
        font=fonts["ui_bold"],
    )

    return style


def retheme_widget_tree(root: tk.Misc, old_palette: Dict[str, str], new_palette: Dict[str, str]) -> None:
    """Recursively update standard tk widget colors losslessly using palette role tracking."""
    reverse_map: Dict[str, str] = {}
    for k, v in old_palette.items():
        up = v.upper()
        if up not in reverse_map:
            reverse_map[up] = k

    opts = (
        "bg",
        "fg",
        "activebackground",
        "activeforeground",
        "highlightbackground",
        "insertbackground",
        "selectbackground",
        "selectforeground",
    )

    def _walk(w: tk.Misc) -> None:
        if hasattr(w, "p") and isinstance(getattr(w, "p"), dict):
            setattr(w, "p", new_palette)

        roles = getattr(w, "_aurum_roles", None)
        if roles is None:
            roles = {}
            for opt in opts:
                try:
                    cur = str(w.cget(opt)).upper()
                    if cur in reverse_map:
                        roles[opt] = reverse_map[cur]
                except Exception:
                    pass
            setattr(w, "_aurum_roles", roles)

        updates = {}
        for opt, role_key in roles.items():
            if role_key in new_palette:
                updates[opt] = new_palette[role_key]
        if updates:
            try:
                w.config(**updates)
            except Exception:
                pass

        if hasattr(w, "_configure_tags") and hasattr(w, "_redraw_gutter"):
            try:
                w._configure_tags()  # type: ignore[attr-defined]
                w._redraw_gutter()  # type: ignore[attr-defined]
                w._highlight_current_line_and_brackets()  # type: ignore[attr-defined]
            except Exception:
                pass
        if hasattr(w, "_render_tabs"):
            try:
                w._render_tabs()  # type: ignore[attr-defined]
                cur_ed = w.current_editor()  # type: ignore[attr-defined]
                if cur_ed:
                    w._update_error_lens(cur_ed)  # type: ignore[attr-defined]
            except Exception:
                pass

        for child in w.winfo_children():
            _walk(child)

    _walk(root)
