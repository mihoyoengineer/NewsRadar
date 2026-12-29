"""视频工坊弹窗：三步式流程（编辑文稿 → 预览分镜 → 合成导出）。

入口：事件详情页「生成视频」按钮（单条事件）、日报中心「生成今日视频」按钮（今日日报）。
只生成本地文件，不自动发布；没有 FFmpeg 或合成失败时保留文稿 / 分镜 / 字幕 / 画面等半成品。
"""
from __future__ import annotations

import copy
import shutil
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..config import DEFAULT_SETTINGS
from ..video.article import enrich_facts_with_articles
from ..video.facts import build_event_fact, collect_daily_facts, single_meta
from ..video.ffmpeg import find_ffmpeg
from ..video.frames import FrameRenderer
from ..video.local_tts import LOCAL_TTS_MODELS, get_model as local_tts_meta, is_installed as local_tts_installed
from ..video.media import assign_scene_media, media_for_facts, media_stats
from ..video.models import ORIENTATION_LABELS, ORIENTATION_SIZES, VideoOptions, VideoResult, VideoScript
from ..video.pipeline import generate_video, options_from_settings
from ..video.renderer import VideoCancelled
from ..video.scriptwriter import (
    build_template_script,
    generate_script_with_llm,
    llm_is_configured,
)
from ..video.tts import estimate_speech_seconds, scene_duration_for, synthesize  # noqa: F401
from .theme import COLORS
from .widgets import StyledComboBox, make_chip


def _clip(text: str, limit: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[: max(1, limit - 1)] + "…"


def _fmt_duration(seconds: float) -> str:
    sec = max(0, int(round(float(seconds or 0))))
    if sec >= 60:
        return f"{sec // 60} 分 {sec % 60:02d} 秒"
    return f"{sec} 秒"


def _engine_label(engine: str, local_model: str = "") -> str:
    if str(engine or "") == "local":
        meta = local_tts_meta(local_model) if local_model else None
        return f"本地神经语音 · {meta['short']}" if meta else "本地神经语音"
    return {
        "edge": "Edge 在线语音",
        "sapi": "Windows 本地语音",
        "mixed": "混合音色（多个引擎回退）",
        "none": "无配音",
    }.get(str(engine or ""), str(engine or "—"))


class FactsPrepWorker(QThread):
    """后台抓取来源文章要点 + 下载原文配图/视频封面，完成后一次性交回主线程。"""

    progress = Signal(str)
    succeeded = Signal(object, object)  # facts, stats
    failed = Signal(str)

    def __init__(self, facts: list[dict], ffmpeg: str = "", parent=None):
        super().__init__(parent)
        self.facts = copy.deepcopy(facts)
        self.ffmpeg = ffmpeg
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:  # noqa: D401
        try:
            def on_article(done: int, total: int, _title: str) -> None:
                if not self.cancel_event.is_set():
                    self.progress.emit(f"正在抓取来源文章正文 {done}/{total}…")

            enrich_facts_with_articles(
                self.facts,
                progress=on_article,
                fetch=not self.cancel_event.is_set(),
            )
            if self.cancel_event.is_set():
                return
            self.progress.emit("正在查找原文配图与相关新闻图片…")

            def on_media(done: int, total: int) -> None:
                if not self.cancel_event.is_set():
                    self.progress.emit(f"正在下载图片 / 视频素材 {done}/{total}…")

            stats = media_for_facts(self.facts, ffmpeg=self.ffmpeg, progress=on_media)
            if self.cancel_event.is_set():
                return
            self.succeeded.emit(self.facts, stats)
        except Exception as exc:  # noqa: BLE001
            if not self.cancel_event.is_set():
                self.failed.emit(f"{type(exc).__name__}: {exc}")


class PreviewImageLabel(QLabel):
    """按比例缩放展示分镜预览图。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self.setObjectName("VideoPreview")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 380)
        self.setText("预览画面将在这里显示")

    def set_image(self, path: str | None) -> None:
        if path and Path(path).exists():
            self._pixmap = QPixmap(path)
        else:
            self._pixmap = None
            self.clear()
            self.setText("暂无预览")
        self._rescale()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self) -> None:
        if self._pixmap is None or self._pixmap.isNull():
            return
        target = self.size() - QSize(28, 28)
        if target.width() < 20 or target.height() < 20:
            return
        self.setPixmap(self._pixmap.scaled(target, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))


class ScriptLLMWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, kind: str, facts: list[dict], meta: dict, llm_cfg: dict, template: VideoScript, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.facts = copy.deepcopy(facts)
        self.meta = copy.deepcopy(meta)
        self.llm_cfg = copy.deepcopy(llm_cfg)
        self.template = copy.deepcopy(template)

    def run(self) -> None:  # noqa: D401
        try:
            res = generate_script_with_llm(self.kind, self.facts, self.meta, self.llm_cfg, template=self.template)
            self.succeeded.emit(res)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class VideoRenderWorker(QThread):
    progress = Signal(int, str)
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, ctx, script: VideoScript, options: VideoOptions, facts: list[dict] | None = None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.script = script
        self.options = options
        self.facts = copy.deepcopy(facts) if facts else None
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:  # noqa: D401
        try:
            res = generate_video(
                self.ctx,
                self.script,
                options=self.options,
                render=True,
                progress=lambda pct, msg: self.progress.emit(int(pct), str(msg)),
                cancel=self.cancel_event.is_set,
                facts=self.facts,
            )
            self.succeeded.emit(res)
        except VideoCancelled:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class VideoStudioDialog(QDialog):
    def __init__(self, ctx, kind: str = "single", event=None, parent=None, auto_enrich: bool = True):
        super().__init__(parent)
        self.ctx = ctx
        self.kind = "daily" if kind == "daily" else "single"
        self.news_event = event
        self._facts: list[dict] = []
        self._meta: dict = {}
        self._script: VideoScript | None = None
        self._load_error = ""
        self._loading = False
        self._preview_paths: list[str] = []
        self._preview_dir: str = ""
        self._preview_orientation = ""
        self._preview_dirty = True
        self._result: VideoResult | None = None
        self._render_worker: VideoRenderWorker | None = None
        self._llm_worker: ScriptLLMWorker | None = None
        self._prep_worker: FactsPrepWorker | None = None
        self._auto_enrich = bool(auto_enrich)
        self._facts_ready = not self._auto_enrich
        self._prep_stats: dict = {}
        self._user_edited = False
        self._llm_applied = False
        self._max_events_saved = 3

        self._load_initial_script()
        self.setWindowTitle("视频工坊 · 热点雷达")
        self.resize(1200, 840)
        self.setMinimumSize(1040, 720)
        self._build()
        self._load_options()
        self._refresh_scene_list()
        if self._script and self._script.scenes:
            self._load_scene(0)
        self._update_all_summaries()
        if self._load_error:
            QTimer.singleShot(80, self._show_load_error)
        else:
            # 预热中文字体，避免在后台线程首次加载字体
            QTimer.singleShot(0, self._prewarm_fonts)
            if self._auto_enrich and self._facts:
                QTimer.singleShot(120, self._start_prep)
            else:
                self._apply_prep_state()

    # ------------------------------------------------------------------ 初始数据
    def _load_initial_script(self) -> None:
        try:
            vcfg = dict((self.ctx.settings.get("video", {}) or {}))
            if self.kind == "single":
                if self.news_event is None:
                    raise ValueError("未提供新闻事件，无法生成单条视频。")
                self._facts = [build_event_fact(self.news_event)]
                self._meta = single_meta(self.news_event)
            else:
                max_events = int(vcfg.get("max_events") or DEFAULT_SETTINGS["video"]["max_events"])
                self._facts, self._meta = collect_daily_facts(self.ctx, max_events=max_events)
            self._script = build_template_script(self.kind, self._facts, self._meta)
            self._max_events_saved = max(2, min(8, len(self._facts))) if self.kind == "daily" else 0
        except Exception as exc:  # noqa: BLE001
            self._load_error = str(exc)
            self._script = VideoScript(kind=self.kind, title="", scenes=[])

    def _show_load_error(self) -> None:
        QMessageBox.warning(self, "视频工坊", self._load_error)
        self.reject()

    def _prewarm_fonts(self) -> None:
        try:
            FrameRenderer(self._current_orientation()).family
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 后台抓取原文与配图
    def _start_prep(self) -> None:
        if not self._facts:
            self._facts_ready = True
            self._apply_prep_state()
            return
        if self._prep_worker is not None and self._prep_worker.isRunning():
            return
        self._facts_ready = False
        self._prep_stats = {}
        try:
            opts = options_from_settings(self.ctx.settings)
            ffmpeg = find_ffmpeg(opts.ffmpeg_path or "") or ""
        except Exception:  # noqa: BLE001
            ffmpeg = ""
        worker = FactsPrepWorker(self._facts, ffmpeg=ffmpeg, parent=self)
        self._prep_worker = worker
        worker.progress.connect(self._on_prep_progress)
        worker.succeeded.connect(self._on_prep_done)
        worker.failed.connect(self._on_prep_failed)
        worker.finished.connect(self._on_prep_finished)
        self._apply_prep_state()
        if hasattr(self, "_options_note"):
            self._options_note.setText("正在抓取来源文章正文与配图…")
        if hasattr(self, "_facts_preview") and self._tabs.currentIndex() == 0:
            self._facts_preview.setText("正在抓取来源文章正文与配图，完成后自动更新口播要点和画面素材…")
        worker.start()

    def _on_prep_progress(self, msg: str) -> None:
        if hasattr(self, "_options_note"):
            self._options_note.setText(msg)
        if hasattr(self, "_facts_preview") and self._tabs.currentIndex() == 0 and not self._facts_ready:
            self._facts_preview.setText(f"{msg} 抓取完成后会自动更新口播和分镜素材。")

    def _on_prep_done(self, facts: list[dict], stats: dict) -> None:
        self._facts = facts or self._facts
        self._prep_stats = dict(stats or {})
        self._prep_stats.update(media_stats(self._facts))
        self._facts_ready = True
        rebuild = (not self._user_edited and not self._llm_applied and self._script is not None
                   and str(self._script.generator or "template") == "template")
        if rebuild:
            self._script = build_template_script(self.kind, self._facts, self._meta)
        if self._script is not None:
            assign_scene_media(self._script, self._facts, download=False)
        self._preview_dirty = True
        if rebuild:
            self._refresh_scene_list()
            if self._script and self._script.scenes:
                self._load_scene(0)
        elif self._script and self._script.scenes:
            idx = max(0, min(self._scene_list.currentRow(), len(self._script.scenes) - 1))
            self._update_facts_preview(self._script.scenes[idx])
        self._apply_prep_state()
        self._update_all_summaries()
        if hasattr(self, "_options_note"):
            n = len(self._facts)
            a = int(self._prep_stats.get("articles") or 0)
            w = int(self._prep_stats.get("with_media") or 0)
            cover = next((s for s in self._script.scenes if s.kind == "cover"), None) if self._script else None
            cover_ok = bool(cover and cover.media_path)
            cover_txt = "封面已配图" if cover_ok else "封面暂无相关配图"
            self._options_note.setText(
                f"原文要点 {a}/{n} 条已抓取 · 配图/视频素材 {w} 个事件已就绪 · {cover_txt}"
            )
        if self._tabs.currentIndex() == 1:
            self._ensure_previews(force=True)

    def _on_prep_failed(self, error: str) -> None:
        self._facts_ready = True
        if hasattr(self, "_options_note"):
            self._options_note.setText("原文/配图抓取失败，已使用事件摘要生成（不影响导出）")
        if hasattr(self, "_facts_preview") and self._script and self._script.scenes:
            idx = max(0, min(self._scene_list.currentRow(), len(self._script.scenes) - 1))
            self._update_facts_preview(self._script.scenes[idx])
        self._apply_prep_state()

    def _on_prep_finished(self) -> None:
        worker = self._prep_worker
        self._prep_worker = None
        if worker is not None:
            worker.deleteLater()
        self._apply_prep_state()
        self._update_all_summaries()

    def _apply_prep_state(self) -> None:
        """原文抓取/配图尚未完成时，暂时禁用 AI 优化与开始生成，避免用半成品文稿导出。"""
        prep_busy = (not self._facts_ready) or (self._prep_worker is not None and self._prep_worker.isRunning())
        render_busy = self._render_worker is not None and self._render_worker.isRunning()
        has = bool(self._script and self._script.scenes)
        if hasattr(self, "_ai_btn"):
            self._ai_btn.setEnabled(has and not prep_busy and self._llm_worker is None)
            if prep_busy and self._llm_worker is None:
                self._ai_btn.setText("原文抓取中…")
            elif self._llm_worker is None:
                self._ai_btn.setText("✨ AI 优化文稿")
            self._reset_btn.setEnabled(has and not prep_busy)
            self._next_preview_btn.setEnabled(has)
        if hasattr(self, "_start_btn"):
            busy_any = render_busy or (self._render_worker is not None)
            self._start_btn.setEnabled(has and not prep_busy and not busy_any)
            if prep_busy:
                self._start_btn.setText("原文抓取中…")
            elif not busy_any:
                self._start_btn.setText("重新生成视频" if self._result else "开始生成视频")
        if self.spin_events is not None:
            self.spin_events.setEnabled(not prep_busy and not render_busy)

    def _restart_prep(self) -> None:
        """精选条数变化后，重新抓取新一批事件的原文与配图。"""
        if self._prep_worker is not None and self._prep_worker.isRunning():
            self._prep_worker.cancel()
        self._user_edited = False
        self._llm_applied = False
        self._script = build_template_script(self.kind, self._facts, self._meta)
        self._preview_dirty = True
        self._refresh_scene_list()
        if self._script.scenes:
            self._load_scene(0)
        self._update_all_summaries()
        self._start_prep()

    # ------------------------------------------------------------------ 界面
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(12)

        self._build_header(root)
        self._build_options_bar(root)

        self._tabs = QTabWidget()
        self._tabs.setObjectName("VideoTabs")
        self._tabs.addTab(self._build_editor_tab(), "① 编辑文稿")
        self._tabs.addTab(self._build_preview_tab(), "② 预览分镜")
        self._tabs.addTab(self._build_render_tab(), "③ 合成导出")
        self._tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self._tabs, 1)

        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("只导出本地文件，不自动发布；结尾与画面固定标注“AI 辅助生成 · 信息以原文为准”。"))
        bottom.itemAt(0).widget().setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        bottom.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("GhostButton")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.close)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)

    def _build_header(self, root: QVBoxLayout) -> None:
        row = QHBoxLayout()
        row.setSpacing(10)
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("视频工坊")
        title.setStyleSheet(f"color: {COLORS['text']}; font-size: 22px; font-weight: 800;")
        subtitle = QLabel("")
        subtitle.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        self._header_subtitle = subtitle
        if self.kind == "single" and self.news_event is not None:
            subtitle.setText(f"单条事件视频 · {self.news_event.category} · {self.news_event.level_enum.label} · "
                             f"{self.news_event.platform_count} 个平台 · {self.news_event.title}")
        elif self._script is not None and self._script.scenes:
            meta = self._meta
            subtitle.setText(
                f"今日日报视频 · {meta.get('date_label', '')} · 精选 {len(self._facts)} 条事件 · "
                f"今日共 {meta.get('event_count', 0)} 个事件 / {meta.get('item_count', 0)} 条报道 / {meta.get('platform_total', 0)} 个平台"
            )
        else:
            subtitle.setText("暂无可用新闻事件")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        row.addLayout(title_box, 1)
        self._mode_chip = make_chip("单条事件" if self.kind == "single" else "今日日报", "#FFD08A", "#3D2A12",
                                    border="#7A5A27", size=12, weight=700, padding="3px 10px", radius=10)
        row.addWidget(self._mode_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(row)

    def _build_options_bar(self, root: QVBoxLayout) -> None:
        bar = QFrame()
        bar.setObjectName("Panel")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(14, 9, 14, 9)
        lay.setSpacing(10)

        def add_label(text: str) -> None:
            lab = QLabel(text)
            lab.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
            lay.addWidget(lab)

        add_label("画幅")
        self.orient_combo = StyledComboBox()
        self.orient_combo.addItem("竖屏 9:16 · 1080×1920", "vertical")
        self.orient_combo.addItem("横屏 16:9 · 1920×1080", "horizontal")
        self.orient_combo.setFixedWidth(208)
        self.orient_combo.currentIndexChanged.connect(self._on_orientation_changed)
        lay.addWidget(self.orient_combo)

        lay.addSpacing(6)
        add_label("配音")
        self.tts_combo = StyledComboBox()
        self.tts_combo.addItem("自动（本地模型优先 → Edge → 系统语音）", "auto")
        self.tts_combo.addItem("本地神经语音（离线小模型，需下载）", "local")
        self.tts_combo.addItem("Edge 在线语音（Neural）", "edge")
        self.tts_combo.addItem("Windows 本地语音（离线）", "sapi")
        self.tts_combo.addItem("无配音（仅保留字幕文件）", "none")
        self.tts_combo.setFixedWidth(292)
        self.tts_combo.setToolTip("本地神经语音模型在 设置 → 视频工坊 中按需下载；未安装时“自动”会跳过本地直接使用 Edge / 系统语音")
        self.tts_combo.currentIndexChanged.connect(self._on_tts_changed)
        lay.addWidget(self.tts_combo)

        if self.kind == "daily":
            lay.addSpacing(6)
            add_label("今日精选")
            self.spin_events = QSpinBox()
            self.spin_events.setRange(2, 8)
            self.spin_events.setSuffix(" 条")
            self.spin_events.setFixedWidth(82)
            self.spin_events.setToolTip("更改后会按最新今日事件重新生成模板文稿")
            self.spin_events.valueChanged.connect(self._on_max_events_changed)
            lay.addWidget(self.spin_events)
        else:
            self.spin_events = None

        lay.addStretch(1)
        self._options_note = QLabel("")
        self._options_note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        lay.addWidget(self._options_note)
        root.addWidget(bar)

    # ------------------------------ Tab 1：编辑文稿
    def _build_editor_tab(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(6)
        tip = QLabel("分镜场景")
        tip.setObjectName("SectionTitle")
        left.addWidget(tip)
        self._scene_list = QListWidget()
        self._scene_list.setObjectName("SceneList")
        self._scene_list.setFixedWidth(240)
        self._scene_list.currentRowChanged.connect(self._on_scene_row_changed)
        left.addWidget(self._scene_list, 1)
        lay.addLayout(left)

        right = QVBoxLayout()
        right.setSpacing(10)
        self._editor_meta = QLabel("")
        self._editor_meta.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        right.addWidget(self._editor_meta)

        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(9)

        def add_row(row: int, label: str, widget: QWidget) -> None:
            lab = QLabel(label)
            lab.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
            lab.setFixedWidth(92)
            lab.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            form.addWidget(lab, row, 0, Qt.AlignmentFlag.AlignTop)
            form.addWidget(widget, row, 1)

        self._heading_edit = QLineEdit()
        self._heading_edit.setPlaceholderText("画面上方引导小标题，例如：热点 01 · 国际")
        self._heading_edit.textChanged.connect(self._on_edit_changed)
        add_row(0, "小标题", self._heading_edit)

        self._title_edit = QLineEdit()
        self._title_edit.setPlaceholderText("画面主标题")
        self._title_edit.textChanged.connect(self._on_edit_changed)
        add_row(1, "画面主标题", self._title_edit)

        self._narration_edit = QPlainTextEdit()
        self._narration_edit.setPlaceholderText("口播解说词（会生成配音，并写入 SRT 字幕文件）")
        self._narration_edit.setFixedHeight(150)
        self._narration_edit.textChanged.connect(self._on_edit_changed)
        add_row(2, "口播解说", self._narration_edit)

        self._bullets_edit = QPlainTextEdit()
        self._bullets_edit.setPlaceholderText("每行一条，最多 4 条；优先使用原文要点")
        self._bullets_edit.setFixedHeight(112)
        self._bullets_edit.textChanged.connect(self._on_edit_changed)
        add_row(3, "画面要点", self._bullets_edit)

        self._footnote_edit = QLineEdit()
        self._footnote_edit.setPlaceholderText("可选，例如：2026年12月29日 · 覆盖 26 个平台")
        self._footnote_edit.textChanged.connect(self._on_edit_changed)
        add_row(4, "注脚", self._footnote_edit)

        form.setColumnStretch(1, 1)
        right.addLayout(form)

        self._facts_preview = QLabel("")
        self._facts_preview.setWordWrap(True)
        self._facts_preview.setStyleSheet(
            "color: #9FB3D1; background: #111827; border: 1px solid #1F2A3D; border-radius: 8px; padding: 7px 10px; font-size: 12px;"
        )
        right.addWidget(self._facts_preview)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._ai_btn = QPushButton("✨ AI 优化文稿")
        self._ai_btn.setObjectName("GhostButton")
        self._ai_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ai_btn.setToolTip("使用 设置 → 视频工坊 中配置的 OpenAI 兼容接口改写口播与文案；失败会保留当前文稿")
        self._ai_btn.clicked.connect(self._on_ai_optimize)
        actions.addWidget(self._ai_btn)

        self._reset_btn = QPushButton("恢复模板文稿")
        self._reset_btn.setObjectName("GhostButton")
        self._reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_btn.clicked.connect(self._on_reset_template)
        actions.addWidget(self._reset_btn)
        actions.addStretch(1)
        self._duration_est = QLabel("")
        self._duration_est.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        actions.addWidget(self._duration_est)
        self._next_preview_btn = QPushButton("预览分镜 →")
        self._next_preview_btn.setObjectName("PrimaryButton")
        self._next_preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._next_preview_btn.clicked.connect(self._go_preview)
        actions.addWidget(self._next_preview_btn)
        right.addLayout(actions)
        right.addStretch(1)

        lay.addLayout(right, 1)
        return page

    # ------------------------------ Tab 2：预览分镜
    def _build_preview_tab(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(14)

        self._preview_image = PreviewImageLabel()
        lay.addWidget(self._preview_image, 1)

        right = QVBoxLayout()
        right.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel("分镜列表")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        self._preview_info = QLabel("")
        self._preview_info.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        head.addWidget(self._preview_info)
        head.addStretch(1)
        right.addLayout(head)

        self._preview_list = QListWidget()
        self._preview_list.setObjectName("PreviewSceneList")
        self._preview_list.setFixedWidth(300)
        self._preview_list.currentRowChanged.connect(self._on_preview_row_changed)
        right.addWidget(self._preview_list, 1)

        foot = QHBoxLayout()
        self._preview_status = QLabel("")
        self._preview_status.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        foot.addWidget(self._preview_status, 1)
        self._refresh_preview_btn = QPushButton("刷新预览")
        self._refresh_preview_btn.setObjectName("GhostButton")
        self._refresh_preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_preview_btn.clicked.connect(lambda: self._ensure_previews(force=True))
        foot.addWidget(self._refresh_preview_btn)
        self._next_render_btn = QPushButton("下一步：合成视频 →")
        self._next_render_btn.setObjectName("PrimaryButton")
        self._next_render_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._next_render_btn.clicked.connect(self._go_render)
        foot.addWidget(self._next_render_btn)
        right.addLayout(foot)

        lay.addLayout(right, 0)
        return page

    # ------------------------------ Tab 3：合成导出
    def _build_render_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        self._env_label = QLabel("")
        self._env_label.setWordWrap(True)
        self._env_label.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        lay.addWidget(self._env_label)

        self._summary_label = QLabel("")
        self._summary_label.setWordWrap(True)
        self._summary_label.setStyleSheet(
            "color: #C8D4E8; background: #111827; border: 1px solid #1F2A3D; border-radius: 8px; padding: 9px 12px; font-size: 12px;"
        )
        lay.addWidget(self._summary_label)

        self._progress = QProgressBar()
        self._progress.setObjectName("VideoProgress")
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(12)
        lay.addWidget(self._progress)

        status_row = QHBoxLayout()
        self._progress_label = QLabel("等待开始：点击“开始生成视频”，将依次完成配音、画面运动渲染与 MP4 合成。")
        self._progress_label.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        status_row.addWidget(self._progress_label, 1)
        self._percent_label = QLabel("0%")
        self._percent_label.setStyleSheet(f"color: {COLORS['text']}; font-size: 13px; font-weight: 700;")
        status_row.addWidget(self._percent_label)
        lay.addLayout(status_row)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._start_btn = QPushButton("开始生成视频")
        self._start_btn.setObjectName("PrimaryButton")
        self._start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._start_btn.clicked.connect(self._start_generation)
        actions.addWidget(self._start_btn)

        self._cancel_btn = QPushButton("取消生成")
        self._cancel_btn.setObjectName("GhostButton")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._cancel_generation)
        actions.addWidget(self._cancel_btn)

        actions.addSpacing(8)
        self._open_dir_btn = QPushButton("打开输出文件夹")
        self._open_dir_btn.setObjectName("GhostButton")
        self._open_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_dir_btn.setEnabled(False)
        self._open_dir_btn.clicked.connect(self._open_output_dir)
        actions.addWidget(self._open_dir_btn)

        self._play_btn = QPushButton("播放视频")
        self._play_btn.setObjectName("GhostButton")
        self._play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._play_btn.setEnabled(False)
        self._play_btn.clicked.connect(self._play_video)
        actions.addWidget(self._play_btn)
        actions.addStretch(1)
        lay.addLayout(actions)

        self._result_view = QTextBrowser()
        self._result_view.setObjectName("VideoResultView")
        self._result_view.setOpenExternalLinks(False)
        self._result_view.setFrameShape(QFrame.Shape.NoFrame)
        self._result_view.setHtml(
            "<div style='color:#7C8AA5; font-size:13px;'>生成完成后，这里会列出视频文件、字幕、文稿与分镜 JSON 的保存位置和提示信息。</div>"
        )
        lay.addWidget(self._result_view, 1)
        return page

    # ------------------------------------------------------------------ 选项初始化与联动
    def _settings_video(self) -> dict:
        return dict((self.ctx.settings.get("video", {}) or {}))

    def _load_options(self) -> None:
        vcfg = self._settings_video()
        q = QSignalBlocker(self.orient_combo)
        idx = self.orient_combo.findData(str(vcfg.get("orientation") or "vertical"))
        self.orient_combo.setCurrentIndex(idx if idx >= 0 else 0)
        del q
        q = QSignalBlocker(self.tts_combo)
        idx = self.tts_combo.findData(str(vcfg.get("tts_engine") or "auto"))
        self.tts_combo.setCurrentIndex(idx if idx >= 0 else 0)
        del q
        if self.spin_events is not None:
            q = QSignalBlocker(self.spin_events)
            self.spin_events.setValue(int(vcfg.get("max_events") or len(self._script.scenes) - 2 or 3))
            del q

    def _current_orientation(self) -> str:
        return str(self.orient_combo.currentData() or "vertical")

    def _current_tts(self) -> str:
        return str(self.tts_combo.currentData() or "auto")

    def _on_orientation_changed(self, *_args) -> None:
        self._preview_dirty = True
        self._prewarm_fonts()
        self._update_all_summaries()
        if self._tabs.currentIndex() == 1:
            self._ensure_previews()

    def _on_tts_changed(self, *_args) -> None:
        self._update_all_summaries()

    def _on_max_events_changed(self, value: int) -> None:
        if self.kind != "daily" or self._loading or self._tabs.currentIndex() == 2 and self._render_worker is not None:
            return
        value = int(value)
        try:
            prior = max(2, len(self._facts))
        except Exception:  # noqa: BLE001
            prior = self._max_events_saved or 3
        if value == prior and self._script and self._script.scenes:
            return
        ans = QMessageBox.question(
            self,
            "调整今日精选条数",
            f"将按最新今日事件重新生成模板文稿（精选 {value} 条，当前分镜 {max(0, len(self._script.scenes) - 2)} 条）。\n"
            "当前对文案的手动修改或 AI 优化结果会被覆盖，是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            q = QSignalBlocker(self.spin_events)
            self.spin_events.setValue(prior)
            del q
            return
        try:
            self._facts, self._meta = collect_daily_facts(self.ctx, max_events=value)
            self._max_events_saved = value
            # 更新头部副标题
            meta = self._meta
            self._header_subtitle.setText(
                f"今日日报视频 · {meta.get('date_label', '')} · 精选 {len(self._facts)} 条事件 · "
                f"今日共 {meta.get('event_count', 0)} 个事件 / {meta.get('item_count', 0)} 条报道 / {meta.get('platform_total', 0)} 个平台"
            )
            self._restart_prep()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "调整精选条数", f"重新生成失败：{exc}")
            q = QSignalBlocker(self.spin_events)
            self.spin_events.setValue(prior)
            del q

    # ------------------------------------------------------------------ 场景列表与编辑
    def _refresh_scene_list(self) -> None:
        self._scene_list.blockSignals(True)
        self._scene_list.clear()
        if self._script:
            for i, scene in enumerate(self._script.scenes):
                item = QListWidgetItem(f"{i + 1:02d}  {scene.kind_label} · {_clip(scene.title or '未命名', 20)}")
                item.setData(Qt.ItemDataRole.UserRole, i)
                self._scene_list.addItem(item)
        self._scene_list.blockSignals(False)
        has = bool(self._script and self._script.scenes)
        for w in (self._heading_edit, self._title_edit, self._narration_edit, self._bullets_edit, self._footnote_edit):
            w.setEnabled(has)
        if hasattr(self, "_ai_btn"):
            self._apply_prep_state()

    def _on_scene_row_changed(self, row: int) -> None:
        if row >= 0:
            self._load_scene(row)

    def _load_scene(self, index: int) -> None:
        if not self._script or not (0 <= index < len(self._script.scenes)):
            return
        scene = self._script.scenes[index]
        self._loading = True
        self._heading_edit.setText(scene.heading)
        self._title_edit.setText(scene.title)
        self._narration_edit.setPlainText(scene.narration)
        self._bullets_edit.setPlainText("\n".join(scene.bullets or []))
        self._footnote_edit.setText(scene.footnote)
        self._loading = False
        if self._scene_list.currentRow() != index:
            self._scene_list.blockSignals(True)
            self._scene_list.setCurrentRow(index)
            self._scene_list.blockSignals(False)
        self._update_editor_meta(index)
        self._update_facts_preview(scene)

    def _update_editor_meta(self, index: int | None = None) -> None:
        if not self._script or not self._script.scenes:
            self._editor_meta.setText("")
            return
        if index is None:
            index = max(0, self._scene_list.currentRow())
        scene = self._script.scenes[index]
        est = scene_duration_for(scene.narration)
        self._editor_meta.setText(
            f"第 {index + 1} / {len(self._script.scenes)} 屏 · {scene.kind_label} · "
            f"口播 {len(scene.narration.strip())} 字 · 预估 {est:.1f} 秒（实际以配音为准）"
        )

    def _update_facts_preview(self, scene) -> None:
        if not self._facts_ready and self._prep_worker is not None:
            self._facts_preview.setText("正在抓取来源文章正文与配图，完成后自动更新口播要点和画面素材…")
            return
        bits = []
        if scene.category:
            bits.append(f"板块 {scene.category}")
        if scene.level:
            bits.append(f"等级 {scene.level}")
        if scene.score:
            bits.append(f"热度 {float(scene.score):.1f}")
        if scene.platforms:
            total_plat = scene.platform_total or len(scene.platforms)
            plat_tail = f" 等共 {total_plat} 个" if total_plat > 5 else ""
            bits.append(f"平台 {total_plat} 个：{'、'.join(scene.platforms[:5])}{plat_tail}")
        src = ""
        for f in self._facts or []:
            if str(f.get("key") or "") == str(scene.event_key or ""):
                art = f.get("article") or {}
                if art.get("ok"):
                    src = f"原文：{art.get('source') or '来源网页'}"
                else:
                    src = "原文：未抓取到正文（使用事件摘要）"
                break
        if src:
            bits.append(src)
        if scene.media_path:
            if scene.media_kind == "video":
                bits.append("画面素材：视频封面已就绪")
            else:
                bits.append(f"画面素材：{scene.media_credit or '配图已就绪'}")
        elif self._facts_ready:
            if scene.kind == "cover":
                bits.append("画面素材：⚠ 封面暂无准确相关配图（建议检查网络后重新生成）")
            else:
                bits.append("画面素材：无合适配图（纯卡片画面）")
        self._facts_preview.setText("事实字段（只读）：" + (" ｜ ".join(bits) if bits else "无"))

    @property
    def script(self) -> VideoScript | None:
        return self._script

    def _on_edit_changed(self) -> None:
        if self._loading or not self._script or not self._script.scenes:
            return
        idx = self._scene_list.currentRow()
        if not (0 <= idx < len(self._script.scenes)):
            return
        scene = self._script.scenes[idx]
        scene.heading = self._heading_edit.text().strip()
        scene.title = self._title_edit.text().strip() or scene.title
        scene.narration = self._narration_edit.toPlainText().strip()
        bullets = [x.strip(" -•·\t") for x in self._bullets_edit.toPlainText().splitlines() if x.strip()]
        scene.bullets = bullets[:4]
        scene.footnote = self._footnote_edit.text().strip()
        self._user_edited = True
        item = self._scene_list.item(idx)
        if item is not None:
            item.setText(f"{idx + 1:02d}  {scene.kind_label} · {_clip(scene.title or '未命名', 20)}")
        self._preview_dirty = True
        self._update_editor_meta(idx)
        self._update_all_summaries()

    def _update_all_summaries(self) -> None:
        if not self._script or not self._script.scenes:
            self._duration_est.setText("")
            return
        total = sum(scene_duration_for(s.narration) for s in self._script.scenes)
        self._duration_est.setText(f"预计总时长：约 {_fmt_duration(total)}（以实际配音为准）")
        self._update_summary_label(total)
        if hasattr(self, "_env_label"):
            self._refresh_env_label()
        if self._tabs.currentIndex() == 2 and self._result is None and self._render_worker is None:
            self._progress_label.setText("等待开始：点击“开始生成视频”，将依次完成配音、画面运动渲染与 MP4 合成。")

    def _update_summary_label(self, total: float | None = None) -> None:
        if not hasattr(self, "_summary_label"):
            return
        if not self._script or not self._script.scenes:
            self._summary_label.setText("暂无可生成的文稿。")
            return
        if total is None:
            total = sum(scene_duration_for(s.narration) for s in self._script.scenes)
        orient = self._current_orientation()
        w, h = ORIENTATION_SIZES.get(orient, ORIENTATION_SIZES["vertical"])
        tts_text = self.tts_combo.currentText()
        gen = "AI 优化文稿" if str(self._script.generator or "").startswith("llm") else "内置模板文稿"
        self._summary_label.setText(
            f"文稿：{self._script.title}（{gen}）｜ 分镜 {len(self._script.scenes)} 屏 ｜ 预计时长 {_fmt_duration(total)} ｜ "
            f"画幅 {ORIENTATION_LABELS.get(orient, orient)} · {w}×{h} ｜ 配音 {tts_text} ｜ 输出到 data/videos/日期/ 下独立文件夹"
        )

    def _refresh_env_label(self) -> None:
        if not hasattr(self, "_env_label"):
            return
        vcfg = self._settings_video()
        opts = options_from_settings(self.ctx.settings)
        ff = find_ffmpeg(opts.ffmpeg_path or str(vcfg.get("ffmpeg_path") or ""))
        llm_cfg = dict(vcfg.get("llm") or {})
        llm_txt = "已配置大模型（可在第①步点击“AI 优化文稿”）" if llm_is_configured(llm_cfg) else "未配置大模型（仅用内置模板，可在 设置 → 视频工坊 启用）"
        if ff:
            ff_html = f"<span style='color:#6FCF9E;'>✓ FFmpeg 已就绪：{ff}</span>"
        else:
            ff_html = ("<span style='color:#FFB45C;'>⚠ 未检测到 FFmpeg：仍可导出文稿 / 分镜 / 字幕 / 画面半成品；"
                       "安装 FFmpeg 或到 设置 → 视频工坊 指定 ffmpeg.exe 路径后可合成 MP4。</span>")
        local_id = opts.local_model or "piper-xiaoya"
        local_meta = local_tts_meta(local_id)
        local_ok = local_tts_installed(local_id)
        if local_ok:
            local_txt = f"本地语音模型 {local_meta['short']} 已下载，离线可用"
        else:
            local_txt = f"本地语音模型 {local_meta['short']} 未下载（可在 设置 → 视频工坊 按需下载）"
        if opts.tts_engine == "local" and not local_ok:
            local_txt += "；当前选了“本地神经语音”，生成时会自动回退其他引擎"
        self._env_label.setText(
            f"{ff_html}<br><span style='color:#93A1BA;'>{llm_txt}；{local_txt}；"
            f"Edge 音色：{opts.voice}（{opts.rate}）</span>"
        )

    def _on_scene_selected_from_preview(self, *_args) -> None:
        pass

    # ------------------------------------------------------------------ 模板 / AI 优化
    def _on_reset_template(self) -> None:
        if not self._facts:
            return
        if not self._facts_ready:
            QMessageBox.information(self, "恢复模板文稿", "仍在抓取来源文章正文与配图，请稍候几秒再试。")
            return
        ans = QMessageBox.question(
            self, "恢复模板文稿",
            "将按当前事实卡重新生成内置模板文稿，你手动修改或 AI 优化过的文案会被覆盖，是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._script = build_template_script(self.kind, self._facts, self._meta)
        assign_scene_media(self._script, self._facts, download=False)
        self._user_edited = False
        self._llm_applied = False
        self._preview_dirty = True
        self._refresh_scene_list()
        if self._script.scenes:
            self._load_scene(0)
        self._update_all_summaries()

    def _on_ai_optimize(self) -> None:
        if not self._script or not self._script.scenes:
            return
        if not self._facts_ready:
            QMessageBox.information(self, "AI 优化文稿", "仍在抓取来源文章正文与配图，请稍候几秒再试，这样口播才能用上原文要点。")
            return
        if self._llm_worker is not None and self._llm_worker.isRunning():
            return
        llm_cfg = dict((self._settings_video().get("llm") or {}))
        if not llm_is_configured(llm_cfg):
            QMessageBox.information(
                self, "AI 优化文稿",
                "尚未启用大模型改写。\n\n请先打开 设置 → 视频工坊：勾选“启用大模型改写”，填写 Base URL、API Key 与模型名，保存后再回来点击此按钮。\n"
                "不启用也完全可以生成视频，当前使用内置模板文稿，所有文案都可以手动修改。",
            )
            return
        self._ai_btn.setEnabled(False)
        self._ai_btn.setText("正在请求大模型…")
        self._llm_worker = ScriptLLMWorker(self.kind, self._facts, self._meta, llm_cfg, self._script, self)
        self._llm_worker.succeeded.connect(self._on_llm_done)
        self._llm_worker.failed.connect(self._on_llm_failed)
        self._llm_worker.finished.connect(self._on_llm_finished)
        self._llm_worker.start()

    def _on_llm_done(self, script: VideoScript) -> None:
        self._script = script
        assign_scene_media(self._script, self._facts, download=False)
        self._llm_applied = True
        self._user_edited = False
        self._preview_dirty = True
        self._refresh_scene_list()
        if self._script.scenes:
            self._load_scene(0)
        self._update_all_summaries()
        QMessageBox.information(
            self, "AI 优化文稿",
            f"文稿已由 {script.generator} 优化完成；事实字段（板块、等级、热度、平台、数据）已按原事实卡回填。\n"
            "你可以继续在左侧逐屏检查并手动修改。",
        )

    def _on_llm_failed(self, error: str) -> None:
        QMessageBox.warning(
            self, "AI 优化文稿",
            f"大模型优化失败，已保留当前文稿（不影响继续生成视频）：\n{error[:600]}",
        )

    def _on_llm_finished(self) -> None:
        worker = self._llm_worker
        self._llm_worker = None
        if worker is not None:
            worker.deleteLater()
        self._apply_prep_state()

    # ------------------------------------------------------------------ 预览
    def _on_tab_changed(self, index: int) -> None:
        if index == 1:
            self._ensure_previews()
        elif index == 2:
            self._update_all_summaries()
            self._refresh_env_label()

    def _go_preview(self) -> None:
        self._preview_dirty = True
        self._tabs.setCurrentIndex(1)
        self._ensure_previews()

    def _go_render(self) -> None:
        self._tabs.setCurrentIndex(2)
        self._update_all_summaries()

    def _ensure_previews(self, force: bool = False) -> None:
        if not self._script or not self._script.scenes:
            self._preview_status.setText("没有可预览的分镜")
            return
        orientation = self._current_orientation()
        if (not force and not self._preview_dirty and self._preview_paths
                and self._preview_orientation == orientation and self._preview_dir):
            return
        self._preview_status.setText("正在渲染分镜预览…")
        QApplication.processEvents()
        try:
            if self._preview_dir:
                shutil.rmtree(self._preview_dir, ignore_errors=True)
            self._preview_dir = tempfile.mkdtemp(prefix="newsradar_video_preview_")
            renderer = FrameRenderer(orientation)
            paths: list[str] = []
            for i, scene in enumerate(self._script.scenes):
                p = renderer.render_scene(scene, i, len(self._script.scenes),
                                          Path(self._preview_dir) / f"preview_{i + 1:02d}.png")
                paths.append(p)
            self._preview_paths = paths
            self._preview_orientation = orientation
            self._preview_dirty = False
            icon_w, icon_h = (64, 112) if orientation == "vertical" else (128, 72)
            self._preview_list.blockSignals(True)
            self._preview_list.clear()
            self._preview_list.setIconSize(QSize(icon_w, icon_h))
            for i, scene in enumerate(self._script.scenes):
                pm = QPixmap(paths[i]).scaled(QSize(icon_w, icon_h), Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation)
                item = QListWidgetItem(QIcon(pm), f"{i + 1:02d} {scene.kind_label}\n{_clip(scene.title or '未命名', 14)}")
                item.setData(Qt.ItemDataRole.UserRole, i)
                item.setToolTip(scene.title)
                self._preview_list.addItem(item)
            self._preview_list.blockSignals(False)
            row = max(0, self._preview_list.currentRow()) if self._preview_list.count() else 0
            self._preview_list.setCurrentRow(min(row, len(paths) - 1))
            self._show_preview(min(row, len(paths) - 1))
            self._preview_status.setText(f"已渲染 {len(paths)} 屏 · {ORIENTATION_LABELS.get(orientation, orientation)}")
        except Exception as exc:  # noqa: BLE001
            self._preview_status.setText("预览渲染失败")
            QMessageBox.warning(self, "预览分镜", f"渲染预览失败：{exc}")

    def _on_preview_row_changed(self, row: int) -> None:
        if row >= 0:
            self._show_preview(row)

    def _show_preview(self, index: int) -> None:
        if not self._script or not self._preview_paths or not (0 <= index < len(self._preview_paths)):
            return
        if self._preview_list.currentRow() != index:
            self._preview_list.blockSignals(True)
            self._preview_list.setCurrentRow(index)
            self._preview_list.blockSignals(False)
        self._preview_image.set_image(self._preview_paths[index])
        scene = self._script.scenes[index]
        self._preview_info.setText(f"第 {index + 1} / {len(self._script.scenes)} 屏 · {scene.kind_label} · 约 {scene_duration_for(scene.narration):.1f} 秒")

    # ------------------------------------------------------------------ 生成
    def _set_busy(self, busy: bool) -> None:
        if busy:
            self._start_btn.setEnabled(False)
            self._start_btn.setText("正在生成…")
            if self.spin_events is not None:
                self.spin_events.setEnabled(False)
        else:
            self._apply_prep_state()
        self._cancel_btn.setEnabled(busy)
        self.orient_combo.setEnabled(not busy)
        self.tts_combo.setEnabled(not busy)
        self._tabs.setTabEnabled(0, not busy)
        self._tabs.setTabEnabled(1, not busy)

    def _start_generation(self) -> None:
        if self._render_worker is not None and self._render_worker.isRunning():
            return
        if not self._script or not self._script.scenes:
            QMessageBox.warning(self, "生成视频", "当前没有可生成的文稿。")
            return
        if not self._facts_ready:
            QMessageBox.information(self, "生成视频", "仍在抓取来源文章正文与配图，请稍候几秒再开始生成，这样口播和画面才会用上原文素材。")
            return
        opts = options_from_settings(self.ctx.settings)
        opts.orientation = self._current_orientation()
        opts.tts_engine = self._current_tts()
        if opts.tts_engine == "local" and not local_tts_installed(opts.local_model):
            meta = local_tts_meta(opts.local_model)
            QMessageBox.information(
                self, "本地语音模型未下载",
                f"尚未下载本地语音模型“{meta['short']}”。\n\n"
                "请先到 设置 → 视频工坊 → 本地神经语音模型 点击“下载”，或把配音方式改回“自动 / Edge 在线 / Windows 本地语音”。\n"
                "也可以继续生成：本地模型不可用时会自动回退到其他可用引擎。",
            )
        if self.kind == "daily" and self.spin_events is not None:
            opts.max_events = int(self.spin_events.value())
        # 将界面上当前编辑后的文稿深拷贝交给后台线程
        self._result = None
        self._open_dir_btn.setEnabled(False)
        self._play_btn.setEnabled(False)
        self._progress.setValue(0)
        self._percent_label.setText("0%")
        self._progress_label.setText("准备开始…")
        self._result_view.setHtml("<div style='color:#8FA0BD; font-size:13px;'>正在生成，请稍候…</div>")
        self._set_busy(True)
        worker = VideoRenderWorker(self.ctx, copy.deepcopy(self._script), opts, facts=copy.deepcopy(self._facts), parent=self)
        self._render_worker = worker
        worker.progress.connect(self._on_render_progress)
        worker.succeeded.connect(self._on_render_succeeded)
        worker.failed.connect(self._on_render_failed)
        worker.cancelled.connect(self._on_render_cancelled)
        worker.finished.connect(self._on_render_finished)
        worker.start()

    def _on_render_progress(self, pct: int, msg: str) -> None:
        self._progress.setValue(max(0, min(100, int(pct))))
        self._percent_label.setText(f"{max(0, min(100, int(pct)))}%")
        self._progress_label.setText(msg)

    def _on_render_succeeded(self, result: VideoResult) -> None:
        self._apply_result(result)

    def _on_render_failed(self, error: str) -> None:
        self._progress_label.setText("生成失败")
        self._result_view.setHtml(
            f"<div style='color:#FF7B7B; font-size:14px; font-weight:700;'>生成失败</div>"
            f"<p style='color:#C8D4E8;'>{error}</p>"
            "<p style='color:#8FA0BD;'>如果已生成部分文件，它们可能保留在 data/videos/日期/ 下的任务目录中；修正问题后可重新生成。</p>"
        )
        QMessageBox.warning(self, "生成视频失败", error[:800])

    def _on_render_cancelled(self) -> None:
        self._progress.setValue(0)
        self._percent_label.setText("0%")
        self._progress_label.setText("已取消生成。")
        self._result_view.setHtml(
            "<div style='color:#FFB45C; font-size:14px; font-weight:700;'>已取消生成</div>"
            "<p style='color:#8FA0BD;'>已中断本次任务；如目录中留有临时文件，可手动清理 data/videos/日期/ 下对应目录。</p>"
        )

    def _on_render_finished(self) -> None:
        worker = self._render_worker
        self._render_worker = None
        if worker is not None:
            worker.deleteLater()
        self._set_busy(False)
        self._refresh_env_label()

    def _apply_result(self, result: VideoResult) -> None:
        """展示生成结果（也在界面截图 / 测试中直接调用）。"""
        self._result = result
        self._progress.setValue(100 if result.ok else 100)
        self._percent_label.setText("100%")
        self._progress_label.setText("生成完成：MP4 已生成。" if result.ok else "已导出半成品（未生成 MP4）。")
        self._open_dir_btn.setEnabled(bool(result.output_dir and Path(result.output_dir).exists()))
        self._play_btn.setEnabled(bool(result.mp4_path and Path(result.mp4_path).exists()))
        self._start_btn.setText("重新生成视频")

        if result.ok:
            head = "<div style='color:#6FCF9E; font-size:15px; font-weight:800;'>✓ 视频生成完成</div>"
        else:
            head = "<div style='color:#FFB45C; font-size:15px; font-weight:800;'>⚠ 已导出半成品（未合成 MP4）</div>"
        rows: list[str] = []
        rows.append(f"输出目录：{result.output_dir}")
        if result.mp4_path and Path(result.mp4_path).exists():
            size_mb = Path(result.mp4_path).stat().st_size / 1024 / 1024
            rows.append(f"视频文件：{result.mp4_path}（{size_mb:.2f} MB）")
        else:
            rows.append("视频文件：未生成")
        rows.append(
            f"时长：{_fmt_duration(result.duration)} ｜ 分镜：{result.scene_count} 屏 ｜ "
            f"配音：{_engine_label(result.engine_used, options_from_settings(self.ctx.settings).local_model)}"
        )
        if result.srt_path:
            rows.append(f"字幕：{result.srt_path}")
        if result.script_md_path:
            rows.append(f"文稿：{result.script_md_path}")
        if result.script_json_path:
            rows.append(f"文稿 JSON：{result.script_json_path}")
        if result.storyboard_path:
            rows.append(f"分镜 JSON：{result.storyboard_path}")
        body = "<br>".join(f"<span style='color:#C8D4E8;'>{r}</span>" for r in rows)
        warns = ""
        if result.warnings:
            items = "".join(f"<li style='margin-bottom:4px;'>{w}</li>" for w in result.warnings)
            warns = (
                "<div style='margin-top:10px; color:#FFB45C; font-weight:700;'>提示 / 警告</div>"
                f"<ul style='color:#D8C49C; margin-top:4px;'>{items}</ul>"
            )
        tip = ("<div style='margin-top:10px; color:#7F8FA9; font-size:12px;'>"
               "视频结尾与画面固定标注“AI 辅助生成 · 信息以原文为准”；请核对事实后再发布。</div>")
        self._result_view.setHtml(head + "<div style='margin-top:8px; line-height:150%;'>" + body + "</div>" + warns + tip)

    def _cancel_generation(self) -> None:
        if self._render_worker is not None and self._render_worker.isRunning():
            self._render_worker.cancel()
            self._cancel_btn.setEnabled(False)
            self._progress_label.setText("正在取消，请稍候…")

    def _open_output_dir(self) -> None:
        if self._result and self._result.output_dir and Path(self._result.output_dir).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._result.output_dir))

    def _play_video(self) -> None:
        if self._result and self._result.mp4_path and Path(self._result.mp4_path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._result.mp4_path))

    # ------------------------------------------------------------------ 关闭清理
    def closeEvent(self, event):  # noqa: N802
        if self._prep_worker is not None and self._prep_worker.isRunning():
            self._prep_worker.cancel()
            if not self._prep_worker.wait(9000):
                QMessageBox.information(self, "正在结束抓取", "正在结束原文抓取任务，请稍候几秒再关闭。")
                event.ignore()
                return
            self._prep_worker = None
        if self._render_worker is not None and self._render_worker.isRunning():
            ans = QMessageBox.question(
                self, "正在生成视频", "视频仍在生成中，确定取消并关闭吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._render_worker.cancel()
            if not self._render_worker.wait(8000):
                QMessageBox.information(self, "正在取消", "正在等待当前步骤结束，请稍候几秒再关闭。")
                event.ignore()
                return
            self._render_worker = None
        if self._llm_worker is not None and self._llm_worker.isRunning():
            QMessageBox.information(self, "正在请求大模型", "大模型请求尚未返回，请稍候完成后再关闭窗口。")
            event.ignore()
            return
        self._cleanup_preview()
        event.accept()

    def _cleanup_preview(self) -> None:
        if self._preview_dir:
            shutil.rmtree(self._preview_dir, ignore_errors=True)
            self._preview_dir = ""
            self._preview_paths = []


class QSignalBlocker:  # 轻量封装，兼容 PySide6 的 QSignalBlocker
    def __init__(self, obj):
        self._obj = obj
        self._old = obj.blockSignals(True)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._obj.blockSignals(self._old)
        return False

    def __del__(self):
        try:
            self._obj.blockSignals(self._old)
        except Exception:  # noqa: BLE001
            pass