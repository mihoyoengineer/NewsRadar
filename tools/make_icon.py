#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成应用图标：assets/newsradar.ico（多尺寸）与 assets/newsradar_256.png。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main() -> int:
    from PIL import Image
    from PySide6.QtWidgets import QApplication

    from news_radar.ui.theme import make_app_icon

    app = QApplication.instance() or QApplication([sys.argv[0]])
    out_dir = ROOT / "assets"
    out_dir.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = []
    tmp_paths: list[Path] = []
    try:
        for size in sizes:
            pm = make_app_icon(size).pixmap(size, size)
            tmp = out_dir / f"_icon_{size}.png"
            pm.save(str(tmp), "PNG")
            tmp_paths.append(tmp)
            images.append(Image.open(tmp).convert("RGBA").copy())
        ico_path = out_dir / "newsradar.ico"
        images[-1].save(ico_path, format="ICO", sizes=[(s, s) for s in sizes], append_images=images[:-1])
        images[-1].save(out_dir / "newsradar_256.png", format="PNG")
        print(f"icon generated: {ico_path} ({ico_path.stat().st_size} bytes)")
        print(f"png generated: {out_dir / 'newsradar_256.png'}")
    finally:
        for tmp in tmp_paths:
            try:
                tmp.unlink()
            except OSError:
                pass
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())