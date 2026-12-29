# -*- coding: utf-8 -*-
"""命令行生成热点短视频（不启动主界面）。

示例（在项目根目录执行）：
    python tools/cli_video.py --kind daily --events 4
    python tools/cli_video.py --kind single --top 1 --orientation horizontal
    python tools/cli_video.py --kind daily --no-render        # 只导出文稿 / 分镜 / 字幕 / 画面
    python tools/cli_video.py --list                          # 查看最近视频任务与候选事件
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _build_parse():
    p = argparse.ArgumentParser(description="热点雷达 · 视频工坊命令行")
    p.add_argument("--kind", choices=["daily", "single"], default="daily", help="daily=当天日报视频，single=单条事件视频")
    p.add_argument("--top", type=int, default=1, help="单条模式选第几条热点（按综合热度排序，1=头条）")
    p.add_argument("--match", default="", help="单条模式：按标题/事件关键词筛选")
    p.add_argument("--events", type=int, default=0, help="日报模式精选事件条数（默认取设置，2~8）")
    p.add_argument("--orientation", choices=["vertical", "horizontal"], default="", help="竖屏 9:16 / 横屏 16:9")
    p.add_argument("--engine", choices=["auto", "local", "edge", "sapi", "none"], default="", help="配音引擎：auto=本地模型已安装时优先本地，其次 Edge/SAPI")
    p.add_argument("--voice", default="", help="Edge TTS 音色，如 zh-CN-XiaoxiaoNeural")
    p.add_argument("--local-model", default="", help="本地语音模型：piper-xiaoya / kokoro-v1.1")
    p.add_argument("--local-voice", default="", help="本地模型音色 ID（默认用模型首个音色）")
    p.add_argument("--no-article", action="store_true", help="不抓取来源文章正文（口播只用事件摘要）")
    p.add_argument("--no-media", action="store_true", help="不下载/分配原文配图与网络配图（只渲染纯卡片画面）")
    p.add_argument("--out", default="", help="输出根目录（默认 data/videos）")
    p.add_argument("--bgm", default="", help="可选背景音乐文件路径")
    p.add_argument("--no-render", action="store_true", help="跳过配音与 FFmpeg 合成，仅导出文稿/分镜/字幕/画面")
    p.add_argument("--llm", action="store_true", help="尝试用设置中的大模型 API 优化文稿（失败会回退模板）")
    p.add_argument("--list", action="store_true", help="列出最近视频任务与当前候选热点后退出")
    return p


def _print_jobs(ctx, limit: int = 10) -> None:
    jobs = ctx.repo.list_video_jobs(limit)
    if not jobs:
        print("还没有视频生成记录。")
        return
    print(f"最近 {len(jobs)} 个视频任务：")
    for j in jobs:
        ts = time.strftime("%m-%d %H:%M", time.localtime(float(j.get("created_at") or 0)))
        status = "MP4" if j.get("mp4_path") and Path(j["mp4_path"]).exists() else "半成品/已清理"
        print(f"  [{status}] {ts} | {j.get('kind')} | {float(j.get('duration') or 0):5.1f}s | {j.get('engine')} | {j.get('title')}")
        print(f"           {j.get('output_dir')}")


def _print_candidates(ctx, limit: int = 12) -> None:
    from news_radar.processing.events import group_events

    window = float(ctx.settings.get("display_window_hours", 72))
    rows = ctx.repo.fetch_display(time.time() - window * 3600, limit=4000)
    events = sorted(group_events(rows), key=lambda e: (e.score, e.activity_at or 0.0), reverse=True)
    print(f"候选事件（窗口内 {len(events)} 个，按综合热度排序，可用于 --kind single --top N）：")
    for i, ev in enumerate(events[:limit], 1):
        print(f"  {i:2d}. [{ev.level_enum.label}] {ev.score:5.1f} | {ev.platform_count:2d} 平台 | {ev.category} | {ev.title[:44]}")


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    args = _build_parse().parse_args(argv)

    from PySide6.QtGui import QGuiApplication

    qt_app = QGuiApplication.instance() or QGuiApplication([sys.argv[0]])

    from news_radar.core import AppContext
    from news_radar.video import (
        ScriptGenerationError,
        build_event_fact,
        build_template_script,
        collect_daily_facts,
        enrich_facts_with_articles,
        generate_script_with_llm,
        generate_video,
        llm_is_configured,
        options_from_settings,
        single_meta,
    )
    from news_radar.processing.events import group_events

    ctx = AppContext()
    try:
        if args.list:
            _print_jobs(ctx)
            print()
            _print_candidates(ctx)
            return 0

        opts = options_from_settings(ctx.settings)
        if args.orientation:
            opts.orientation = args.orientation
        if args.engine:
            opts.tts_engine = args.engine
        if args.voice:
            opts.voice = args.voice
        if args.local_model:
            opts.local_model = args.local_model
        if args.local_voice:
            opts.local_voice = args.local_voice
        if args.bgm:
            opts.bgm_path = args.bgm
        if args.events:
            opts.max_events = max(2, min(8, int(args.events)))
        opts.llm = dict((ctx.settings.get("video", {}) or {}).get("llm") or {})
        if args.llm:
            opts.llm["enabled"] = True

        now = time.time()
        if args.kind == "daily":
            facts, meta = collect_daily_facts(ctx, now=now, max_events=opts.max_events)
        else:
            window = float(ctx.settings.get("display_window_hours", 72))
            rows = ctx.repo.fetch_display(now - window * 3600, limit=4000)
            events = sorted(group_events(rows), key=lambda e: (e.score, e.activity_at or 0.0), reverse=True)
            if args.match:
                kw = args.match.strip()
                events = [e for e in events if kw in (e.title or "") or any(kw in (m.title or "") for m in e.members)]
            if not events:
                print("没有匹配到新闻事件，可先运行 python tools/cli_fetch.py 或调整 --match。")
                return 2
            idx = max(1, min(len(events), int(args.top))) - 1
            ev = events[idx]
            facts = [build_event_fact(ev)]
            meta = single_meta(ev, now=now)
            print(f"选中事件：{ev.title}（{ev.category} · {ev.level_enum.label} · {ev.score:.1f} 分 · {ev.platform_count} 平台）")

        if not args.no_article:
            print("正在抓取来源文章正文，提炼口播要点…")
            enrich_facts_with_articles(facts)
            ok_count = sum(1 for f in facts if (f.get("article") or {}).get("ok"))
            print(f"原文抓取：{ok_count}/{len(facts)} 条命中（失败或只有热榜链接的事件将退回事件摘要）")
        script = build_template_script(args.kind, facts, meta)

        if args.llm:
            if llm_is_configured(opts.llm):
                print("正在调用大模型优化文稿…")
                try:
                    script = generate_script_with_llm(script.kind, facts, meta, opts.llm, template=script)
                    print(f"文稿已由 {script.generator} 优化。")
                except Exception as exc:  # noqa: BLE001
                    print(f"大模型优化失败，保留模板文稿：{exc}")
            else:
                print("尚未在 设置 → 视频工坊 中启用大模型并填写 API Key，保留模板文稿。")

        print(f"视频主题：{script.title} ｜ 分镜 {len(script.scenes)} 屏 ｜ 方向 {opts.orientation} ｜ 配音 {opts.tts_engine}")
        last = {"pct": -1}

        def on_progress(pct: int, msg: str) -> None:
            step = max(1, pct // 5) * 5
            if step != last["pct"] or pct >= 100:
                last["pct"] = step
                print(f"  [{pct:3d}%] {msg}")

        started = time.time()
        result = generate_video(
            ctx,
            script,
            options=opts,
            output_root=args.out or None,
            render=not args.no_render,
            progress=on_progress,
            facts=None if args.no_media else facts,
        )
        elapsed = time.time() - started
        result.error = "" if result.ok else "未生成 MP4（已导出半成品）"
        print("=" * 88)
        print(f"输出目录：{result.output_dir}")
        if result.mp4_path:
            size_mb = Path(result.mp4_path).stat().st_size / 1024 / 1024
            print(f"视频文件：{result.mp4_path}（{size_mb:.2f} MB）")
        else:
            print("视频文件：未生成")
        print(f"时长：{result.duration:.1f}s ｜ 分镜：{result.scene_count} 屏 ｜ 配音：{result.engine_used} ｜ 耗时：{elapsed:.1f}s")
        print(f"配音音轨：{result.audio_path or '无'}")
        print(f"字幕文件：{result.srt_path}")
        print(f"文稿文件：{result.script_md_path}")
        print(f"分镜 JSON：{result.storyboard_path}")
        if result.warnings:
            print("提示 / 警告：")
            for w in result.warnings:
                print(f"  - {w}")
        print("生成结果：" + ("完成（MP4 已生成）" if result.ok else "半成品（未生成 MP4）"))
        if args.no_render:
            return 0
        return 0 if result.ok else 2
    except (ValueError, ScriptGenerationError) as exc:
        print(f"无法生成：{exc}")
        return 2
    except KeyboardInterrupt:
        print("已取消。")
        return 130
    finally:
        ctx.close()


if __name__ == "__main__":
    raise SystemExit(main())