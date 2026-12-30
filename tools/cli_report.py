# -*- coding: utf-8 -*-
"""命令行生成日报 / 三日报 / 关注简报（不启动界面）。

用法（在项目根目录执行）：
    python tools/cli_report.py                       # 生成今日日报 + 三日报（Markdown + HTML）
    python tools/cli_report.py --kind daily          # 只生成今日日报
    python tools/cli_report.py --kind three_day --format md
    python tools/cli_report.py --kind watch --format both   # 按关注规则生成「关注简报」
    python tools/cli_report.py --out reports --no-save   # 只在终端打印统计，不写文件
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from news_radar.core import AppContext  # noqa: E402
from news_radar.reporting import build_report, export_report, render_markdown  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="热点雷达 · 日报 / 三日报 / 关注简报命令行生成工具")
    parser.add_argument("--kind", choices=["daily", "three_day", "watch", "both"], default="both")
    parser.add_argument("--format", choices=["md", "html", "both"], default="both")
    parser.add_argument("--out", default="", help="输出目录（默认 reports/）")
    parser.add_argument("--print", dest="do_print", action="store_true", help="在终端打印 Markdown 正文")
    parser.add_argument("--no-save", action="store_true", help="只生成不写文件")
    args = parser.parse_args()

    kinds = ["daily", "three_day"] if args.kind == "both" else [args.kind]
    formats = ["md", "html"] if args.format == "both" else [args.format]
    out_dir = Path(args.out) if args.out else ROOT / "reports"

    ctx = AppContext()
    try:
        now = time.time()
        for kind in kinds:
            rep = build_report(ctx, kind, now=now)
            print("=" * 96)
            print(f"{rep.title} ｜ {rep.date_label} ｜ {rep.period_label}")
            print(
                f"收录 {rep.item_count} 条 → 合并为 {rep.event_count} 个事件"
                f"（多平台事件 {rep.multi_platform_count} 个，覆盖平台 {rep.platform_total} 个）"
            )
            print("分级：" + " / ".join(f"{lbl} {rep.level_counts.get(i, 0)}" for i, lbl in enumerate(["普通", "关注", "热点", "爆点"])))
            print("类别：" + "  ".join(f"{k} {v}" for k, v in rep.category_counts.items()))
            if rep.day_stats:
                print("分日：" + "  ".join(f"{d} 事件{e}/条目{i}" for d, e, i in rep.day_stats))
            print("头条 Top 5：")
            for i, ev in enumerate(rep.events[:5], 1):
                print(f"  {i}. [{ev.level_enum.label}] {ev.score:5.1f} | {ev.platform_count} 平台 | {ev.category} | {ev.title[:44]}")
                print(f"     平台：{' / '.join(ev.platforms[:8])}{' …' if ev.platform_count > 8 else ''}")
            if args.do_print:
                print("-" * 96)
                print(render_markdown(rep))
            if not args.no_save:
                for fmt in formats:
                    path = export_report(rep, fmt, out_dir)
                    print(f"已导出：{path}")
    finally:
        ctx.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())