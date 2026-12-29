# -*- coding: utf-8 -*-
"""开发自测脚本：不联网，用本地数据库渲染各页面并截图。

输出：头版、资讯流、事件详情、视频工坊、今日日报、三日报、订阅源、添加网址、平台登录/Cookie、设置。
用法：python tools/ui_snapshots.py [输出目录，默认 docs/]
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from news_radar.app import create_qapplication, setup_logging  # noqa: E402
from news_radar.core import AppContext  # noqa: E402
from news_radar.ui.add_source_dialog import AddSourceDialog  # noqa: E402
from news_radar.ui.detail_dialog import DetailDialog  # noqa: E402
from news_radar.ui.main_window import MainWindow  # noqa: E402
from news_radar.ui.settings_dialog import SettingsDialog  # noqa: E402
from news_radar.ui.video_studio_dialog import VideoStudioDialog  # noqa: E402


def pump(app, ms: int) -> None:
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        time.sleep(0.015)


def wait_video_ready(dlg, app, timeout: float = 25.0) -> None:
    """等待视频工坊后台完成原文/配图抓取（截图时确保界面展示的是最终状态）。"""
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if getattr(dlg, "_facts_ready", True) and getattr(dlg, "_prep_worker", None) is None:
            return
        time.sleep(0.03)


def save(widget, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pixmap = widget.grab()
    pixmap.save(str(path))
    print(f"saved {path} ({pixmap.width()}x{pixmap.height()})")


def main() -> int:
    setup_logging()
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs"
    ctx = AppContext()
    app = create_qapplication([sys.argv[0]])
    win = MainWindow(ctx, auto_fetch=False)
    win.show()
    pump(app, 500)

    # 1) 头版
    save(win, out / "screenshot_main.png")

    # 2) 资讯流（事件卡片：多平台合并 + 平台列表）
    win._switch_page(1)
    pump(app, 350)
    win._scroll.verticalScrollBar().setValue(0)
    save(win, out / "screenshot_feed.png")

    # 3) 事件详情（全平台报道列表 + 热度构成）
    if win._all_events:
        dlg = DetailDialog(win._all_events[0], ctx, win)
        dlg.show()
        pump(app, 350)
        save(dlg, out / "screenshot_detail.png")
        dlg.close()

        # 3b) 视频工坊：单条新闻 → 编辑文稿 / 预览分镜
        vdlg = VideoStudioDialog(ctx, "single", win._all_events[0], win)
        vdlg.show()
        wait_video_ready(vdlg, app)
        pump(app, 400)
        save(vdlg, out / "screenshot_video_editor.png")
        vdlg._go_preview()
        pump(app, 500)
        save(vdlg, out / "screenshot_video_preview.png")
        vdlg.close()
        pump(app, 200)

    # 3c) 视频工坊：今日日报 → 合成导出页
    dd = VideoStudioDialog(ctx, "daily", None, win)
    dd.show()
    wait_video_ready(dd, app)
    pump(app, 400)
    save(dd, out / "screenshot_video_daily_editor.png")
    dd._go_render()
    pump(app, 300)
    save(dd, out / "screenshot_video_render.png")
    dd.close()
    pump(app, 200)

    # 4) 今日日报
    win._switch_page(2)
    win._report_view.set_kind("daily")
    pump(app, 350)
    save(win, out / "screenshot_report_daily.png")

    # 5) 三日报
    win._report_view.set_kind("three_day")
    pump(app, 350)
    save(win, out / "screenshot_report_3day.png")

    # 6) 订阅源页
    win._switch_page(3)
    pump(app, 300)
    save(win, out / "screenshot_sources.png")

    # 7) 添加订阅源：网址 / RSS
    adlg = AddSourceDialog(ctx, win, initial_tab=0)
    adlg.show()
    pump(app, 300)
    save(adlg, out / "screenshot_add_url.png")

    # 8) 添加订阅源：平台账号登录 / Cookie
    adlg.tabs.setCurrentIndex(1)
    if adlg.platform_list.count():
        adlg.platform_list.setCurrentRow(0)
    pump(app, 300)
    save(adlg, out / "screenshot_add_platform.png")
    adlg.close()

    # 9) 设置弹窗
    sdlg = SettingsDialog(ctx, win)
    sdlg.show()
    pump(app, 300)
    save(sdlg, out / "screenshot_settings.png")
    sdlg.tabs.setCurrentIndex(1)
    pump(app, 250)
    save(sdlg, out / "screenshot_settings_sources.png")
    sdlg.tabs.setCurrentIndex(2)
    pump(app, 300)
    save(sdlg, out / "screenshot_settings_video.png")
    video_page = sdlg.tabs.currentWidget()
    if hasattr(video_page, "ensureWidgetVisible") and "piper-xiaoya" in getattr(sdlg, "_local_rows", {}):
        video_page.ensureWidgetVisible(sdlg._local_rows["piper-xiaoya"]["name"], 0, 60)
        pump(app, 300)
        save(sdlg, out / "screenshot_settings_local_tts.png")
    sdlg.close()

    win.close()
    ctx.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())