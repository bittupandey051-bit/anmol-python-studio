"""Programmatic crisp high-DPI icons rendered via Pillow in Blue, Gold & Black."""

from __future__ import annotations

import tkinter as tk
from typing import Dict
from PIL import Image, ImageDraw, ImageTk

from .theme import PALETTE


class IconRegistry:
    """Generates and caches PhotoImage icons in memory for toolbar, rail, and trees."""

    def __init__(self, palette: Dict[str, str] | None = None) -> None:
        self.p = palette or PALETTE
        self._cache: Dict[tuple[str, int], ImageTk.PhotoImage] = {}

    def get(self, name: str, size: int = 18) -> ImageTk.PhotoImage:
        """Return a cached PhotoImage icon by name and pixel size."""
        key = (name, size)
        if key not in self._cache:
            img = self._render(name, size)
            self._cache[key] = ImageTk.PhotoImage(img)
        return self._cache[key]

    def _render(self, name: str, size: int) -> Image.Image:
        scale = 2
        s = size * scale
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)

        black = "#000000"
        blue_deep = self.p["blue_border"]
        blue_fill = self.p["blue_soft"]
        gold_fill = self.p["bg_gold_rich"]
        gold_dark = self.p["gold_accent"]
        white = "#FFFFFF"
        green = "#15803D"
        red = "#B91C1C"

        pad = 3 * scale
        mid = s // 2

        if name == "logo":
            r = max(4, s // 5)
            bw = max(2, s // 18)
            d.rounded_rectangle([bw, bw, s - bw - 1, s - bw - 1], radius=r, fill=blue_deep, outline="#003E7E", width=bw)
            # Crisp white code brackets < / >
            cx, cy = mid, mid
            dx = int(s * 0.24)
            dy = int(s * 0.17)
            ox = int(s * 0.30)
            lw = max(2, s // 12)
            # Left bracket <
            d.line([(cx - dx + int(s * 0.08), cy - dy), (cx - ox, cy), (cx - dx + int(s * 0.08), cy + dy)], fill=white, width=lw, joint="curve")
            # Right bracket >
            d.line([(cx + dx - int(s * 0.08), cy - dy), (cx + ox, cy), (cx + dx - int(s * 0.08), cy + dy)], fill=white, width=lw, joint="curve")
            # Center slash /
            d.line([(cx + int(s * 0.06), cy - dy - int(s * 0.03)), (cx - int(s * 0.06), cy + dy + int(s * 0.03))], fill="#7CC4FF", width=lw)

        elif name == "new_file":
            d.rectangle([5 * scale, 2 * scale, s - 5 * scale, s - 2 * scale], fill=white, outline=black, width=2)
            d.line([(s - 9 * scale, 2 * scale), (s - 5 * scale, 6 * scale)], fill=black, width=2)
            d.line([(mid - 3 * scale, mid + 2), (mid + 3 * scale, mid + 2)], fill=blue_deep, width=3)
            d.line([(mid, mid - 2 * scale), (mid, mid + 4 * scale)], fill=blue_deep, width=3)

        elif name in ("folder", "explorer"):
            d.polygon([(2 * scale, 5 * scale), (8 * scale, 5 * scale), (10 * scale, 7 * scale), (s - 2 * scale, 7 * scale), (s - 2 * scale, s - 3 * scale), (2 * scale, s - 3 * scale)], fill=gold_fill, outline=black)
            d.line([(2 * scale, 8 * scale), (s - 2 * scale, 8 * scale)], fill=gold_dark, width=2)

        elif name == "save":
            d.rectangle([3 * scale, 3 * scale, s - 3 * scale, s - 3 * scale], fill=blue_fill, outline=black, width=2)
            d.rectangle([6 * scale, 3 * scale, s - 6 * scale, 8 * scale], fill=gold_fill, outline=black, width=2)
            d.rectangle([6 * scale, 11 * scale, s - 6 * scale, s - 4 * scale], fill=white, outline=black, width=2)

        elif name == "run":
            d.polygon([(5 * scale, 3 * scale), (s - 4 * scale, mid), (5 * scale, s - 3 * scale)], fill=gold_fill, outline=black)
            d.line([(5 * scale, 3 * scale), (s - 4 * scale, mid), (5 * scale, s - 3 * scale), (5 * scale, 3 * scale)], fill=black, width=2)

        elif name == "stop":
            d.rectangle([4 * scale, 4 * scale, s - 4 * scale, s - 4 * scale], fill=red, outline=black, width=2)

        elif name == "debug":
            d.ellipse([5 * scale, 6 * scale, s - 5 * scale, s - 3 * scale], fill=gold_fill, outline=black, width=2)
            d.ellipse([7 * scale, 3 * scale, s - 7 * scale, 8 * scale], fill=blue_deep, outline=black, width=2)
            for y in (9 * scale, 12 * scale, 15 * scale):
                d.line([(2 * scale, y), (5 * scale, y)], fill=black, width=2)
                d.line([(s - 5 * scale, y), (s - 2 * scale, y)], fill=black, width=2)

        elif name == "search":
            d.ellipse([3 * scale, 3 * scale, 13 * scale, 13 * scale], fill=white, outline=black, width=3)
            d.line([(12 * scale, 12 * scale), (s - 3 * scale, s - 3 * scale)], fill=blue_deep, width=4)

        elif name == "outline":
            for idx, y in enumerate((4 * scale, 9 * scale, 14 * scale)):
                x0 = 3 * scale if idx == 0 else 7 * scale
                d.rectangle([x0, y, x0 + 3 * scale, y + 3 * scale], fill=gold_fill if idx == 0 else blue_fill, outline=black)
                d.line([(x0 + 5 * scale, y + 1 * scale), (s - 3 * scale, y + 1 * scale)], fill=black, width=2)

        elif name == "git":
            d.line([(6 * scale, 4 * scale), (6 * scale, s - 4 * scale)], fill=black, width=3)
            d.line([(6 * scale, 10 * scale), (13 * scale, 6 * scale)], fill=blue_deep, width=3)
            for cx, cy in ((6 * scale, 4 * scale), (6 * scale, s - 4 * scale), (13 * scale, 6 * scale)):
                d.ellipse([cx - 2 * scale, cy - 2 * scale, cx + 2 * scale, cy + 2 * scale], fill=gold_fill, outline=black, width=2)

        elif name == "test":
            d.polygon([(7 * scale, 3 * scale), (11 * scale, 3 * scale), (11 * scale, 8 * scale), (15 * scale, s - 3 * scale), (3 * scale, s - 3 * scale), (7 * scale, 8 * scale)], fill=white, outline=black)
            d.polygon([(5 * scale, 12 * scale), (13 * scale, 12 * scale), (15 * scale, s - 3 * scale), (3 * scale, s - 3 * scale)], fill=gold_fill, outline=black)

        elif name == "profiler":
            d.rectangle([3 * scale, 11 * scale, 6 * scale, s - 3 * scale], fill=blue_fill, outline=black, width=2)
            d.rectangle([8 * scale, 7 * scale, 11 * scale, s - 3 * scale], fill=gold_fill, outline=black, width=2)
            d.rectangle([13 * scale, 3 * scale, 16 * scale, s - 3 * scale], fill=blue_deep, outline=black, width=2)

        elif name == "database":
            d.ellipse([4 * scale, 3 * scale, s - 4 * scale, 7 * scale], fill=gold_fill, outline=black, width=2)
            d.rectangle([4 * scale, 5 * scale, s - 4 * scale, s - 5 * scale], fill=blue_fill, outline=black, width=2)
            d.ellipse([4 * scale, s - 7 * scale, s - 4 * scale, s - 3 * scale], fill=blue_fill, outline=black, width=2)
            d.ellipse([4 * scale, 3 * scale, s - 4 * scale, 7 * scale], fill=gold_fill, outline=black, width=2)

        elif name == "api":
            d.rounded_rectangle([2 * scale, 4 * scale, s - 2 * scale, s - 4 * scale], radius=3 * scale, fill=blue_fill, outline=black, width=2)
            d.line([(5 * scale, 9 * scale), (9 * scale, 9 * scale)], fill=black, width=3)
            d.line([(9 * scale, 9 * scale), (13 * scale, 9 * scale)], fill=gold_dark, width=3)
            d.polygon([(12 * scale, 6 * scale), (15 * scale, 9 * scale), (12 * scale, 12 * scale)], fill=gold_fill, outline=black)

        elif name == "assistant":
            d.polygon([(mid, 2 * scale), (mid + 3 * scale, mid - 2 * scale), (s - 2 * scale, mid), (mid + 3 * scale, mid + 2 * scale), (mid, s - 2 * scale), (mid - 3 * scale, mid + 2 * scale), (2 * scale, mid), (mid - 3 * scale, mid - 2 * scale)], fill=gold_fill, outline=black)

        elif name == "packages":
            d.polygon([(mid, 2 * scale), (s - 3 * scale, 6 * scale), (mid, 10 * scale), (3 * scale, 6 * scale)], fill=gold_fill, outline=black)
            d.polygon([(3 * scale, 6 * scale), (mid, 10 * scale), (mid, s - 2 * scale), (3 * scale, s - 6 * scale)], fill=blue_fill, outline=black)
            d.polygon([(s - 3 * scale, 6 * scale), (mid, 10 * scale), (mid, s - 2 * scale), (s - 3 * scale, s - 6 * scale)], fill=white, outline=black)

        elif name == "bookmarks":
            d.polygon([(5 * scale, 2 * scale), (s - 5 * scale, 2 * scale), (s - 5 * scale, s - 2 * scale), (mid, s - 6 * scale), (5 * scale, s - 2 * scale)], fill=gold_fill, outline=black)

        elif name == "snippets":
            d.line([(7 * scale, 5 * scale), (3 * scale, mid), (7 * scale, s - 5 * scale)], fill=blue_deep, width=3)
            d.line([(s - 7 * scale, 5 * scale), (s - 3 * scale, mid), (s - 7 * scale, s - 5 * scale)], fill=blue_deep, width=3)
            d.line([(11 * scale, 4 * scale), (7 * scale, s - 4 * scale)], fill=gold_dark, width=3)

        elif name == "split":
            d.rectangle([2 * scale, 3 * scale, s - 2 * scale, s - 3 * scale], fill=white, outline=black, width=2)
            d.line([(mid, 3 * scale), (mid, s - 3 * scale)], fill=blue_deep, width=3)

        elif name == "format":
            for i, w in enumerate((12, 9, 13, 7)):
                y = (4 + i * 3) * scale
                d.line([(3 * scale, y), ((3 + w) * scale, y)], fill=blue_deep if i % 2 == 0 else gold_dark, width=3)

        elif name == "terminal":
            d.rounded_rectangle([2 * scale, 3 * scale, s - 2 * scale, s - 3 * scale], radius=2 * scale, fill=gold_fill, outline=black, width=2)
            d.line([(5 * scale, 7 * scale), (9 * scale, 10 * scale), (5 * scale, 13 * scale)], fill=black, width=3)
            d.line([(10 * scale, 13 * scale), (14 * scale, 13 * scale)], fill=blue_deep, width=3)

        elif name == "settings":
            d.ellipse([4 * scale, 4 * scale, s - 4 * scale, s - 4 * scale], fill=gold_fill, outline=black, width=3)
            d.ellipse([7 * scale, 7 * scale, s - 7 * scale, s - 7 * scale], fill=blue_fill, outline=black, width=2)

        elif name == "file_py":
            d.rectangle([4 * scale, 2 * scale, s - 4 * scale, s - 2 * scale], fill=white, outline=black, width=2)
            d.rectangle([4 * scale, 2 * scale, s - 4 * scale, 7 * scale], fill=blue_fill, outline=black, width=2)
            d.rectangle([7 * scale, 10 * scale, s - 7 * scale, 14 * scale], fill=gold_fill, outline=black, width=1)

        elif name == "file_generic":
            d.rectangle([4 * scale, 2 * scale, s - 4 * scale, s - 2 * scale], fill=white, outline=black, width=2)
            d.line([(6 * scale, 7 * scale), (s - 6 * scale, 7 * scale)], fill=blue_deep, width=2)
            d.line([(6 * scale, 11 * scale), (s - 6 * scale, 11 * scale)], fill=gold_dark, width=2)

        elif name == "step_over":
            d.arc([4 * scale, 3 * scale, s - 4 * scale, 13 * scale], 180, 360, fill=blue_deep, width=3)
            d.ellipse([mid - 2 * scale, 12 * scale, mid + 2 * scale, 16 * scale], fill=gold_fill, outline=black)

        elif name == "step_into":
            d.line([(mid, 3 * scale), (mid, 12 * scale)], fill=blue_deep, width=3)
            d.polygon([(mid - 3 * scale, 9 * scale), (mid + 3 * scale, 9 * scale), (mid, 13 * scale)], fill=blue_deep)
            d.ellipse([mid - 2 * scale, 13 * scale, mid + 2 * scale, 17 * scale], fill=gold_fill, outline=black)

        elif name == "step_out":
            d.line([(mid, 14 * scale), (mid, 4 * scale)], fill=blue_deep, width=3)
            d.polygon([(mid - 3 * scale, 7 * scale), (mid + 3 * scale, 7 * scale), (mid, 3 * scale)], fill=blue_deep)
            d.ellipse([mid - 2 * scale, 13 * scale, mid + 2 * scale, 17 * scale], fill=gold_fill, outline=black)

        elif name == "continue":
            d.rectangle([4 * scale, 4 * scale, 7 * scale, s - 4 * scale], fill=blue_deep, outline=black)
            d.polygon([(9 * scale, 4 * scale), (s - 3 * scale, mid), (9 * scale, s - 4 * scale)], fill=green, outline=black)

        else:
            d.rectangle([pad, pad, s - pad, s - pad], fill=gold_fill, outline=black, width=2)

        return img.resize((size, size), Image.Resampling.LANCZOS)
