"""应用入口：日志、QApplication（深色主题）、主窗口；支持 --screenshot 自测模式。"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import APP_TITLE, __version__, paths


def setup_logging(verbose: bool = False) -> None:
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        # 打包为无控制台的窗口程序时 sys.stdout / sys.stderr 为 None，只写文件日志
        stream = sys.stdout if sys.stdout is not None else sys.stderr
        if stream is not None:
            sh = logging.StreamHandler(stream)
            sh.setFormatter(fmt)
            root.addHandler(sh)
    try:
        paths.data_dir()
        file_handler = RotatingFileHandler(
            paths.log_path(), maxBytes=1_000_000, backupCount=2, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except OSError:
        pass


def run_self_test(out_path: str) -> int:
    """离线自检（打包冒烟测试用）：核对配置、FFmpeg 与可选语音依赖，结果写入 JSON。"""
    from .config import Settings, SourceStore, load_category_keywords, load_hot_words
    from .video.ffmpeg import find_ffmpeg, run as run_cmd

    checks: dict[str, dict] = {}

    def check(name: str, fn) -> None:
        try:
            detail = fn()
            checks[name] = {"ok": True, "detail": detail}
        except Exception as exc:  # noqa: BLE001
            checks[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def _configs():
        sources = SourceStore.load()
        hot = load_hot_words()
        cats = load_category_keywords()
        assert len(sources.sources) > 0, "未加载到内置新闻源"
        assert hot, "未加载到热词表"
        assert cats, "未加载到分类关键词表"
        return {"sources": len(sources.sources), "hot_words": len(hot), "categories": len(cats)}

    def _ffmpeg():
        path = find_ffmpeg()
        assert path, "未找到 ffmpeg"
        proc = run_cmd([path, "-version"], timeout=20)
        assert proc.returncode == 0, (proc.stderr or "")[:300]
        first = (proc.stdout or "").splitlines()[0] if proc.stdout else ""
        assert "ffmpeg version" in first
        return {"path": path, "version": first[:80]}

    def _local_tts():
        from .video import local_tts

        assert local_tts.sherpa_available(), "sherpa_onnx 不可用"
        status = local_tts.all_status()
        return {"sherpa_available": True, "models": [m["id"] for m in status]}

    def _edge_tts():
        import edge_tts

        return {"version": getattr(edge_tts, "__version__", "installed")}

    check("config", _configs)
    check("ffmpeg", _ffmpeg)
    check("local_tts", _local_tts)
    check("edge_tts", _edge_tts)
    ok = all(item["ok"] for item in checks.values())
    payload = {
        "ok": ok,
        "version": __version__,
        "frozen": paths.is_frozen(),
        "portable": paths.is_portable(),
        "root": str(paths.project_root()),
        "checks": checks,
    }
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if ok else 1


def create_qapplication(argv: list[str]):
    from PySide6.QtGui import QColor, QFont, QPalette
    from PySide6.QtWidgets import QApplication

    from .ui.theme import COLORS, app_stylesheet, make_app_icon

    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("NewsRadar")
    app.setApplicationDisplayName(APP_TITLE)
    app.setOrganizationName("NewsRadar")
    app.setWindowIcon(make_app_icon(128))

    font = QFont("Microsoft YaHei UI", 10)
    app.setFont(font)

    pal = app.palette()
    pal.setColor(QPalette.ColorRole.Window, QColor(COLORS["bg"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(COLORS["text"]))
    pal.setColor(QPalette.ColorRole.Base, QColor("#111722"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#131926"))
    pal.setColor(QPalette.ColorRole.Text, QColor(COLORS["text"]))
    pal.setColor(QPalette.ColorRole.Button, QColor("#161C28"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#DCE3F0"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#356FE0"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#1D2534"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#E3E9F4"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(COLORS["text_faint"]))
    app.setPalette(pal)
    app.setStyleSheet(app_stylesheet())
    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{APP_TITLE} 实时新闻热点聚合桌面程序")
    parser.add_argument("--screenshot", default="", help="保存主窗口截图到指定路径后退出（自测用）")
    parser.add_argument("--no-fetch", action="store_true", help="启动时不自动抓取")
    parser.add_argument("--autoclose", type=float, default=0, help="运行指定秒数后自动退出（自测用）")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志")
    parser.add_argument("--page", default="front", choices=["front", "feed", "report", "track", "sources"],
                        help="启动后显示的页面：头版 / 资讯流 / 日报 / 追踪 / 订阅源（默认头版）")
    parser.add_argument("--self-test", default="", help="运行环境自检并写入 JSON 文件后退出（打包验证用）")
    args, qt_args = parser.parse_known_args(argv)

    setup_logging(args.verbose)
    log = logging.getLogger("news_radar")
    log.info("启动 %s v%s", APP_TITLE, __version__)
    if args.self_test:
        try:
            code = run_self_test(args.self_test)
        except Exception:  # noqa: BLE001
            log.exception("自检失败")
            code = 1
        log.info("自检结束，退出码 %s", code)
        return code

    from PySide6.QtCore import QTimer

    from .core.context import AppContext
    from .ui.main_window import MainWindow

    ctx = AppContext()
    app = create_qapplication([sys.argv[0]] + qt_args)

    auto_fetch = not args.no_fetch
    win = MainWindow(ctx, auto_fetch=auto_fetch)
    page_index = {"front": 0, "feed": 1, "report": 2, "track": 3, "sources": 4}.get(args.page, 0)
    if page_index:
        win._switch_page(page_index)
    win.show()

    def _grab_and_quit() -> None:
        if args.screenshot:
            out = Path(args.screenshot)
            try:
                out.parent.mkdir(parents=True, exist_ok=True)
                pixmap = win.grab()
                pixmap.save(str(out))
                log.info("截图已保存: %s (%dx%d)", out, pixmap.width(), pixmap.height())
            except Exception:  # noqa: BLE001
                log.exception("截图失败")
        app.quit()

    if args.screenshot:
        if auto_fetch:
            # 等首轮抓取结束（或 30 秒超时）后再截图，确保截到的是抓取完成后的界面
            win.scheduler.cycle_finished.connect(lambda _report: QTimer.singleShot(600, _grab_and_quit))
            win.scheduler.cycle_failed.connect(lambda _message: QTimer.singleShot(200, _grab_and_quit))
            QTimer.singleShot(30_000, _grab_and_quit)
        else:
            QTimer.singleShot(900, _grab_and_quit)
    elif args.autoclose > 0:
        QTimer.singleShot(int(args.autoclose * 1000), _grab_and_quit)

    exit_code = app.exec()
    ctx.close()
    return exit_code