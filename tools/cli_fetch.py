# -*- coding: utf-8 -*-
"""命令行调试工具：不启动界面，直接抓取一轮并打印各源状态、等级分布和热度榜。

用法（在项目根目录执行）：
    python tools/cli_fetch.py
    python tools/cli_fetch.py --sources baidu_hot,ithome --top 40
    python tools/cli_fetch.py --rescore-only   # 不抓取，仅按当前设置重新评分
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
from news_radar.processing.events import group_events  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="热点雷达命令行抓取/调试工具")
    parser.add_argument("--sources", default="", help="只抓指定源（逗号分隔的 source id）")
    parser.add_argument("--top", type=int, default=25, help="显示热度前 N 条")
    parser.add_argument("--rescore-only", action="store_true", help="不抓取，仅重新评分")
    args = parser.parse_args()

    ctx = AppContext()
    try:
        if args.rescore_only:
            scored, levels, categories = ctx.pipeline.recluster_and_score()
            print(f"重新评分 {scored} 条")
        else:
            ids = [s.strip() for s in args.sources.split(",") if s.strip()] or None
            report = ctx.pipeline.run_cycle(ids)
            print("=" * 110)
            print(
                f"抓取结果：{report.ok_count}/{len(report.source_results)} 个源成功，收到 {report.total_received} 条，"
                f"新增 {report.new_count} 条，窗口内共评分 {report.scored_count} 条，耗时 {report.duration_s:.1f}s"
            )
            for r in report.source_results:
                if r.ok:
                    print(f"  [OK ] {r.name:<16} {r.count:>3} 条（新增 {r.new_count:>2}） {r.duration_ms:>5} ms")
                else:
                    print(f"  [ERR] {r.name:<16} {r.error}")
            levels, categories = report.levels, report.categories

        print("-" * 110)
        print(
            "等级分布：普通 {0} / 关注 {1} / 热点 {2} / 爆点 {3}".format(*(levels.get(i, 0) for i in range(4)))
        )
        print("类别分布：" + "  ".join(f"{k} {v}" for k, v in sorted(categories.items(), key=lambda kv: -kv[1])))
        print("-" * 110)

        window_h = ctx.settings.get("display_window_hours", 72)
        items = ctx.repo.fetch_display(time.time() - window_h * 3600, limit=4000)
        events = group_events(items)[: args.top]
        print(f"当前窗口事件热度 Top {len(events)}（同一事件多平台合并）：")
        for i, ev in enumerate(events, 1):
            print(
                f"{i:2d}. [{ev.level_enum.label}] {ev.score:5.1f} | {ev.category:<4} | {ev.platform_count} 平台 | "
                f"共{len(ev.members)}条 | {ev.title[:48]}"
            )
            print("     平台：" + " / ".join(ev.platforms))
    finally:
        ctx.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())