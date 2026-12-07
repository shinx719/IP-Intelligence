"""Рендер PNG-флагов из SVG набора flag-icons (MIT, https://github.com/lipis/flag-icons).

Использование:
    git clone --depth 1 https://github.com/lipis/flag-icons <dir>
    python scripts/render_flags.py <dir>

Результат: assets/flags/<cc>.png (64x48) и assets/flags/LICENSE-flag-icons.txt.
PNG используются и в интерфейсе, и в Excel-отчёте (openpyxl не поддерживает SVG).
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "flags"
WIDTH, HEIGHT = 64, 48


def main(src: Path) -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])  # noqa: F841
    svg_dir = src / "flags" / "4x3"
    OUT.mkdir(parents=True, exist_ok=True)
    count = 0
    for svg in sorted(svg_dir.glob("*.svg")):
        code = svg.stem.lower()
        if len(code) != 2:  # пропускаем региональные флаги (gb-eng и т.п.)
            continue
        renderer = QSvgRenderer(str(svg))
        image = QImage(WIDTH, HEIGHT, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter)
        painter.end()
        image.save(str(OUT / f"{code}.png"), "PNG", 9)
        count += 1
    shutil.copyfile(src / "LICENSE", OUT / "LICENSE-flag-icons.txt")
    print(f"Сохранено {count} флагов в {OUT}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(Path(sys.argv[1])))
