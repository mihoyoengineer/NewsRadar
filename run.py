#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""热点雷达 NewsRadar 启动入口。

用法（在项目根目录执行）：
    python run.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from news_radar.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())