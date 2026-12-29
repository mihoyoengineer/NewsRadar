#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把暂存目录压缩为 zip（顶层带文件夹名，方便解压后直接使用便携版）。"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path


def _force_utf8_console() -> None:
    """Windows / CI 的默认控制台可能是 cp1252 等编码，中文进度输出不能因此失败。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


def main() -> int:
    _force_utf8_console()
    if len(sys.argv) != 4:
        print("用法: make_zip.py <stage_parent> <stage_name> <output.zip>")
        return 2
    parent = Path(sys.argv[1]).resolve()
    name = sys.argv[2]
    out = Path(sys.argv[3]).resolve()
    src = parent / name
    if not src.is_dir():
        print(f"源目录不存在: {src}", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in src.rglob("*") if p.is_file())
    total = sum(p.stat().st_size for p in files)
    print(f"压缩 {len(files)} 个文件（{total / 1024 / 1024:.1f} MB）-> {out}")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zf:
        for path in files:
            arcname = (Path(name) / path.relative_to(src)).as_posix()
            zf.write(path, arcname)
    print(f"完成: {out} ({out.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())