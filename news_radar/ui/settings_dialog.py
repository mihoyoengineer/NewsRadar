"""设置弹窗：常规/评分参数（刷新间隔、权重、阈值）+ 新闻源管理（启用、类别、权重、状态）。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import DEFAULT_SETTINGS, WEIGHT_KEYS
from ..custom_sources import KIND_LABELS
from ..models import AUTO_CATEGORY, Category
from ..util import format_clock
from ..video import local_tts
from ..video.tts import EDGE_VOICES
from .theme import COLORS
from .widgets import StyledComboBox

WEIGHT_LABELS = [
    ("recency", "时效性"),
    ("views", "点击/热度值"),
    ("source", "来源权重"),
    ("hot_terms", "热词命中"),
    ("cross_source", "跨源共振"),
]


class LocalModelDownloadWorker(QThread):
    progress = Signal(int, str)
    succeeded = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, model_id: str, parent=None):
        super().__init__(parent)
        self.model_id = model_id
        import threading
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:  # noqa: D401
        try:
            path = local_tts.download_model(
                self.model_id,
                progress=lambda pct, msg: self.progress.emit(int(pct), str(msg)),
                cancel=self.cancel_event.is_set,
            )
            self.succeeded.emit(path)
        except local_tts.DownloadCancelled:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class VoicePreviewWorker(QThread):
    """后台合成一小段试听音频，避免本地模型首次加载/合成阻塞设置界面。"""
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, model_id: str, voice: str = "", rate: str = "+0%", parent=None):
        super().__init__(parent)
        self.model_id = model_id
        self.voice = voice
        self.rate = rate

    def run(self) -> None:  # noqa: D401
        try:
            res = local_tts.preview_voice(self.model_id, voice=self.voice, rate=self.rate)
            self.succeeded.emit(res)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class SettingsDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.sources_changed = False
        self._local_worker: LocalModelDownloadWorker | None = None
        self._local_active_model = ""
        self._local_rows: dict[str, dict] = {}
        self._preview_worker: VoicePreviewWorker | None = None
        self._preview_playing = False
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._on_preview_timeout)
        self.finished.connect(lambda _r: self._stop_voice_preview())
        self.setWindowTitle("设置 · 热点雷达")
        self.resize(900, 660)
        self.setModal(True)
        self._build()
        self._load_values()
        self._refresh_local_models()
        self.tabs.setCurrentIndex(0)

    # ------------------------------------------------------------------ 界面
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("SettingsTabs")
        self.tabs.addTab(self._build_general_tab(), "常规与评分")
        self.tabs.addTab(self._build_sources_tab(), "新闻源")
        self.tabs.addTab(self._build_tracking_tab(), "追踪与提醒")
        self.tabs.addTab(self._build_video_tab(), "视频工坊")
        root.addWidget(self.tabs, 1)

        bottom = QHBoxLayout()
        self.reset_btn = QPushButton("恢复默认参数")
        self.reset_btn.setObjectName("GhostButton")
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.clicked.connect(self._reset_general_defaults)
        bottom.addWidget(self.reset_btn)
        bottom.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("GhostButton")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        self.save_btn = QPushButton("保存设置")
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self._save)
        bottom.addWidget(self.save_btn)
        root.addLayout(bottom)

    # ------------------------------ Tab 1
    def _build_general_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(14)

        # ---- 基础数字项
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)

        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(1, 180)
        self.spin_interval.setSuffix(" 分钟")
        self.spin_interval.setFixedWidth(130)
        self.spin_retention = QSpinBox()
        self.spin_retention.setRange(1, 30)
        self.spin_retention.setSuffix(" 天")
        self.spin_retention.setFixedWidth(130)
        self.spin_half_life = QDoubleSpinBox()
        self.spin_half_life.setRange(1.0, 48.0)
        self.spin_half_life.setDecimals(0)
        self.spin_half_life.setSuffix(" 小时")
        self.spin_half_life.setFixedWidth(130)
        self.spin_views_ref = QDoubleSpinBox()
        self.spin_views_ref.setRange(10, 20000)
        self.spin_views_ref.setDecimals(0)
        self.spin_views_ref.setSuffix(" 万")
        self.spin_views_ref.setFixedWidth(130)

        rows = [
            ("自动刷新间隔", self.spin_interval, "每个新闻源每隔多久重新抓取一次"),
            ("数据保留时长", self.spin_retention, "超过该时间且不再出现的条目会被清理"),
            ("时效性半衰期", self.spin_half_life, "新闻越旧得分越低：经过一个半衰期，“时效性”信号衰减为一半"),
            ("热度值满分基准", self.spin_views_ref, "热榜热度值/点击量达到该数值时，“点击/热度值”信号记满分"),
        ]
        for i, (label, widget, tip) in enumerate(rows):
            lab = QLabel(label)
            lab.setStyleSheet(f"color: {COLORS['text_dim']};")
            lab.setToolTip(tip)
            widget.setToolTip(tip)
            grid.addWidget(lab, i, 0)
            grid.addWidget(widget, i, 1)
            note = QLabel(tip)
            note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
            grid.addWidget(note, i, 2)
        grid.setColumnStretch(2, 1)
        layout.addLayout(grid)

        # ---- 权重
        sec1 = QLabel("评分权重（保存时自动归一化为 100%）")
        sec1.setObjectName("SectionTitle")
        layout.addWidget(sec1)

        weights_panel = QFrame()
        weights_panel.setObjectName("Panel")
        wl = QGridLayout(weights_panel)
        wl.setContentsMargins(16, 12, 16, 12)
        wl.setHorizontalSpacing(12)
        wl.setVerticalSpacing(8)
        self.weight_sliders: dict[str, QSlider] = {}
        self.weight_labels: dict[str, QLabel] = {}
        for i, (key, label) in enumerate(WEIGHT_LABELS):
            lab = QLabel(label)
            lab.setStyleSheet(f"color: {COLORS['text_dim']};")
            lab.setFixedWidth(92)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            slider.setCursor(Qt.CursorShape.PointingHandCursor)
            slider.valueChanged.connect(self._update_weight_labels)
            val = QLabel("0%")
            val.setFixedWidth(44)
            val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            val.setStyleSheet(f"color: {COLORS['text']}; font-weight: 600;")
            wl.addWidget(lab, i, 0)
            wl.addWidget(slider, i, 1)
            wl.addWidget(val, i, 2)
            self.weight_sliders[key] = slider
            self.weight_labels[key] = val
        wl.setColumnStretch(1, 1)
        layout.addWidget(weights_panel)

        # ---- 阈值
        sec2 = QLabel("分级阈值（综合热度 0~100，命中即进入对应突出等级）")
        sec2.setObjectName("SectionTitle")
        layout.addWidget(sec2)

        th_panel = QFrame()
        th_panel.setObjectName("Panel")
        tl = QHBoxLayout(th_panel)
        tl.setContentsMargins(16, 12, 16, 12)
        tl.setSpacing(10)
        self.spin_notable = QSpinBox()
        self.spin_hot = QSpinBox()
        self.spin_breaking = QSpinBox()
        for spin in (self.spin_notable, self.spin_hot, self.spin_breaking):
            spin.setRange(1, 100)
            spin.setFixedWidth(72)
            spin.setSuffix(" 分")
        for label, spin, color in (
            ("关注 ≥", self.spin_notable, "#6FA6FF"),
            ("热点 ≥", self.spin_hot, "#FF9A3C"),
            ("爆点 ≥", self.spin_breaking, "#FF6565"),
        ):
            lab = QLabel(label)
            lab.setStyleSheet(f"color: {color}; font-weight: 600;")
            tl.addWidget(lab)
            tl.addWidget(spin)
            tl.addSpacing(14)
        tl.addStretch(1)
        layout.addWidget(th_panel)

        tip = QLabel(
            "提示：热词表在 config/hot_words.json，分类关键词在 config/category_keywords.json，"
            "新闻源在 config/sources.json 或本窗口“新闻源”页调整。"
        )
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        layout.addWidget(tip)
        layout.addStretch(1)

        scroll.setWidget(content)
        return scroll

    # ------------------------------ Tab 追踪与提醒
    def _build_tracking_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(14)

        intro = QLabel(
            "每轮抓取完成后，应用会为综合榜前列的事件记录一条热度快照，用于识别“正在升温 / 新晋上榜”，"
            "并按下方规则给关注的事件、关键词或板块生成提醒。"
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        layout.addWidget(intro)

        self.chk_tracking_enabled = QCheckBox("启用关注与提醒（关闭后仍会记录热度快照，但不再生成新提醒）")
        self.chk_tracking_enabled.setStyleSheet(f"color: {COLORS['text']}; font-weight: 600;")
        layout.addWidget(self.chk_tracking_enabled)
        self.chk_tracking_desktop = QCheckBox("同时弹出系统托盘桌面通知（需要操作系统支持托盘图标）")
        self.chk_tracking_desktop.setStyleSheet(f"color: {COLORS['text_dim']};")
        layout.addWidget(self.chk_tracking_desktop)
        self.chk_tracking_enabled.toggled.connect(self.chk_tracking_desktop.setEnabled)

        sec = QLabel("触发条件")
        sec.setObjectName("SectionTitle")
        layout.addWidget(sec)

        panel = QFrame()
        panel.setObjectName("Panel")
        grid = QGridLayout(panel)
        grid.setContentsMargins(16, 12, 16, 12)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)

        self.spin_track_top_n = QSpinBox()
        self.spin_track_top_n.setRange(3, 30)
        self.spin_track_top_n.setSuffix(" 名")
        self.spin_track_top_n.setFixedWidth(130)
        self.spin_track_jump = QDoubleSpinBox()
        self.spin_track_jump.setRange(1.0, 30.0)
        self.spin_track_jump.setDecimals(1)
        self.spin_track_jump.setSingleStep(0.5)
        self.spin_track_jump.setSuffix(" 分")
        self.spin_track_jump.setFixedWidth(130)
        self.spin_track_spread = QSpinBox()
        self.spin_track_spread.setRange(2, 10)
        self.spin_track_spread.setSuffix(" 个平台")
        self.spin_track_spread.setFixedWidth(130)
        self.spin_track_rank_jump = QSpinBox()
        self.spin_track_rank_jump.setRange(1, 30)
        self.spin_track_rank_jump.setSuffix(" 位")
        self.spin_track_rank_jump.setFixedWidth(130)

        rows = [
            ("全站 TOP N 提醒", self.spin_track_top_n, "关注的事件进入综合榜前 N 名，或关键词/板块关联的新事件进入前 N 名时提醒"),
            ("热度快速上涨", self.spin_track_jump, "关注事件本轮综合热度比上一轮上涨达到该分值即提醒"),
            ("跨平台扩散", self.spin_track_spread, "关注事件的报道平台数增加到该数量（且比上一轮更多）时提醒"),
            ("排名快速上升", self.spin_track_rank_jump, "关注事件一轮内排名提升达到该名次时提醒"),
        ]
        for i, (label, widget, tip) in enumerate(rows):
            lab = QLabel(label)
            lab.setStyleSheet(f"color: {COLORS['text_dim']};")
            lab.setToolTip(tip)
            widget.setToolTip(tip)
            grid.addWidget(lab, i, 0)
            grid.addWidget(widget, i, 1)
            note = QLabel(tip)
            note.setWordWrap(True)
            note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
            grid.addWidget(note, i, 2)
        grid.setColumnStretch(2, 1)
        layout.addWidget(panel)

        tips = QLabel(
            "说明：提醒会在主窗口顶部横幅、“追踪”页提醒中心显示，并在导航栏显示未读数；"
            "点开“追踪”页后未读提醒自动标记为已读。同一事件同一分钟内不会重复提醒。"
        )
        tips.setWordWrap(True)
        tips.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        layout.addWidget(tips)
        layout.addStretch(1)

        scroll.setWidget(content)
        return scroll

    # ------------------------------ Tab 2
    def _build_sources_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        info = QLabel(
            "勾选启用；权重（0~1）影响该来源条目“来源权重”信号的高低；类别默认“自动”由内容关键词判断，"
            "手动指定类别也只作为兜底提示（内容明显属于其它类别时仍以内容为准）。"
        )
        info.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.sources = self.ctx.sources.sources
        runs = self.ctx.repo.get_source_runs()
        table = QTableWidget(len(self.sources), 6)
        table.setHorizontalHeaderLabels(["启用", "名称", "类别", "类型", "权重", "最近状态"])
        table.verticalHeader().setVisible(False)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setDefaultSectionSize(38)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        table.setColumnWidth(0, 52)
        table.setColumnWidth(1, 150)
        table.setColumnWidth(2, 138)
        table.setColumnWidth(3, 96)
        table.setColumnWidth(4, 100)

        self._source_rows: list[dict] = []
        for row, src in enumerate(self.sources):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            chk.setCheckState(Qt.CheckState.Checked if src.enabled else Qt.CheckState.Unchecked)
            table.setItem(row, 0, chk)

            name = QTableWidgetItem(src.name)
            name.setToolTip(src.url or src.id)
            table.setItem(row, 1, name)

            combo = StyledComboBox()
            combo.setFixedWidth(124)
            combo.addItem("自动", AUTO_CATEGORY)
            for cat in Category.values():
                combo.addItem(cat, cat)
            idx = combo.findData(src.category)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            table.setCellWidget(row, 2, combo)

            kind = QTableWidgetItem(KIND_LABELS.get(src.kind, src.kind))
            table.setItem(row, 3, kind)

            weight = QDoubleSpinBox()
            weight.setRange(0.0, 1.0)
            weight.setSingleStep(0.05)
            weight.setDecimals(2)
            weight.setValue(src.weight)
            weight.setFixedWidth(88)
            table.setCellWidget(row, 4, weight)

            run = runs.get(src.id)
            if not run:
                status_text = "尚未抓取"
                status_tip = ""
            elif run.get("ok"):
                status_text = f"正常 · {run.get('item_count', 0)} 条 · {format_clock(run.get('last_run_at'))}"
                status_tip = f"最近抓取 {format_clock(run.get('last_run_at'))}，耗时 {run.get('duration_ms', 0)} ms"
            else:
                status_text = f"失败：{str(run.get('error') or '')[:36]}"
                status_tip = str(run.get("error") or "")
            status = QTableWidgetItem(status_text)
            status.setToolTip(status_tip)
            status.setForeground(Qt.GlobalColor.gray if not run else Qt.GlobalColor.white)
            table.setItem(row, 5, status)

            self._source_rows.append({
                "check": chk, "category": combo, "weight": weight,
            })

        layout.addWidget(table, 1)
        return page

    # ------------------------------ Tab 3
    def _build_video_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 14, 20, 16)
        layout.setSpacing(12)

        # ---- 大模型改写
        sec_llm = QLabel("大模型改写（可选）")
        sec_llm.setObjectName("SectionTitle")
        layout.addWidget(sec_llm)

        llm_panel = QFrame()
        llm_panel.setObjectName("Panel")
        llm_lay = QVBoxLayout(llm_panel)
        llm_lay.setContentsMargins(16, 12, 16, 12)
        llm_lay.setSpacing(8)

        self.chk_llm_enabled = QCheckBox("启用大模型改写（OpenAI 兼容接口：DeepSeek / 通义 / Kimi / 本地 Ollama 等）")
        llm_lay.addWidget(self.chk_llm_enabled)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.llm_base_url = QLineEdit()
        self.llm_base_url.setPlaceholderText("https://api.deepseek.com/v1")
        self.llm_api_key = QLineEdit()
        self.llm_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.llm_api_key.setPlaceholderText("sk-…（仅保存在本机 config/settings.json）")
        self.llm_model = QLineEdit()
        self.llm_model.setPlaceholderText("deepseek-chat")
        self.spin_llm_timeout = QSpinBox()
        self.spin_llm_timeout.setRange(10, 180)
        self.spin_llm_timeout.setSuffix(" 秒")
        self.spin_llm_timeout.setFixedWidth(96)

        fields = [
            ("Base URL", self.llm_base_url, "对话接口地址（形如 …/v1，程序会调用 /chat/completions）"),
            ("API Key", self.llm_api_key, "明文保存在本机 settings.json，请不要把该文件发给他人"),
            ("模型名", self.llm_model, "例如 deepseek-chat、qwen-plus、llama3 等"),
            ("请求超时", self.spin_llm_timeout, "大模型返回超时时间"),
        ]
        for i, (label, widget, note) in enumerate(fields):
            lab = QLabel(label)
            lab.setStyleSheet(f"color: {COLORS['text_dim']};")
            lab.setFixedWidth(70)
            grid.addWidget(lab, i, 0)
            grid.addWidget(widget, i, 1)
            nl = QLabel(note)
            nl.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
            grid.addWidget(nl, i, 2)
        grid.setColumnStretch(1, 1)
        llm_lay.addLayout(grid)

        llm_hint = QLabel(
            "不启用也能正常生成视频：默认使用内置模板文稿，且所有文案都可以在视频工坊里手动修改。"
            "启用后，视频工坊第①步会出现可用的“✨ AI 优化文稿”按钮；大模型只改写口播与文案，"
            "分数、平台、板块等事实字段会按原事实卡回填，不会交给模型编造。"
        )
        llm_hint.setWordWrap(True)
        llm_hint.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        llm_lay.addWidget(llm_hint)
        layout.addWidget(llm_panel)

        # ---- 配音
        sec_tts = QLabel("配音与字幕")
        sec_tts.setObjectName("SectionTitle")
        layout.addWidget(sec_tts)

        tts_panel = QFrame()
        tts_panel.setObjectName("Panel")
        tts_grid = QGridLayout(tts_panel)
        tts_grid.setContentsMargins(16, 12, 16, 12)
        tts_grid.setHorizontalSpacing(10)
        tts_grid.setVerticalSpacing(8)

        self.video_tts_engine = StyledComboBox()
        self.video_tts_engine.addItem("自动：本地模型已下载时优先本地，其次 Edge 在线，最后 Windows 本地语音", "auto")
        self.video_tts_engine.addItem("只用本地神经语音模型（离线，需先下载模型）", "local")
        self.video_tts_engine.addItem("只用 Edge 在线语音（更自然，需要联网）", "edge")
        self.video_tts_engine.addItem("只用 Windows 本地语音（离线，音色较机械）", "sapi")
        self.video_tts_engine.addItem("不配音：仅画面 + SRT 字幕文件", "none")
        self.video_tts_engine.setFixedWidth(460)

        self.video_voice = StyledComboBox()
        self.video_voice.setEditable(True)
        for vid, label in EDGE_VOICES:
            self.video_voice.addItem(label, vid)
            self.video_voice.setItemData(self.video_voice.count() - 1, f"voice 名称：{vid}", Qt.ItemDataRole.ToolTipRole)
        self.video_voice.setFixedWidth(280)
        self.video_voice.lineEdit().setPlaceholderText("选择音色，或直接输入 voice 名称")

        self.video_rate = StyledComboBox()
        self.video_rate.setEditable(True)
        for r in ("-10%", "+0%", "+10%", "+20%"):
            self.video_rate.addItem(r, r)
        self.video_rate.setFixedWidth(100)

        tts_rows = [
            ("配音引擎", self.video_tts_engine, "自动：本地模型已下载时用本地神经语音，否则用 Edge 在线语音，失败回退 Windows 系统语音并整片统一，避免音色混用"),
            ("Edge 音色", self.video_voice, "仅在 Edge 在线语音生效；可在下拉框中直接输入其它 voice 名称"),
            ("语速", self.video_rate, "例如 +10% 更快、-10% 更慢；对本地模型与 Edge 均生效"),
        ]
        for i, (label, widget, note) in enumerate(tts_rows):
            lab = QLabel(label)
            lab.setStyleSheet(f"color: {COLORS['text_dim']};")
            lab.setFixedWidth(70)
            tts_grid.addWidget(lab, i, 0)
            tts_grid.addWidget(widget, i, 1)
            nl = QLabel(note)
            nl.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
            nl.setWordWrap(True)
            tts_grid.addWidget(nl, i, 2)
        tts_grid.setColumnStretch(2, 1)
        layout.addWidget(tts_panel)

        # ---- 本地神经语音模型（由用户决定是否下载）
        sec_local = QLabel("本地神经语音模型（可选下载）")
        sec_local.setObjectName("SectionTitle")
        layout.addWidget(sec_local)

        local_panel = QFrame()
        local_panel.setObjectName("Panel")
        local_lay = QVBoxLayout(local_panel)
        local_lay.setContentsMargins(16, 12, 16, 12)
        local_lay.setSpacing(9)

        top = QGridLayout()
        top.setHorizontalSpacing(10)
        top.setVerticalSpacing(8)
        self.local_model_combo = StyledComboBox()
        for mid, spec in local_tts.LOCAL_TTS_MODELS.items():
            self.local_model_combo.addItem(spec["name"], mid)
        self.local_model_combo.setMinimumWidth(360)
        self.local_model_combo.currentIndexChanged.connect(self._on_local_model_changed)
        top.addWidget(QLabel("默认模型"), 0, 0)
        top.addWidget(self.local_model_combo, 0, 1)
        self.local_voice_combo = StyledComboBox()
        self.local_voice_combo.setMinimumWidth(230)
        self.local_voice_combo.currentIndexChanged.connect(self._on_local_voice_changed)
        top.addWidget(QLabel("默认音色"), 0, 2)
        top.addWidget(self.local_voice_combo, 0, 3)
        self.local_preview_btn = QPushButton("▶ 试听")
        self.local_preview_btn.setObjectName("GhostButton")
        self.local_preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.local_preview_btn.setFixedWidth(92)
        self.local_preview_btn.setToolTip("用上面选择的模型与音色试听一段示例口播（需先下载该模型）")
        self.local_preview_btn.clicked.connect(self._on_preview_clicked)
        top.addWidget(self.local_preview_btn, 0, 4)
        top.setColumnStretch(1, 1)
        local_lay.addLayout(top)

        self._local_runtime_label = QLabel("")
        self._local_runtime_label.setWordWrap(True)
        self._local_runtime_label.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        local_lay.addWidget(self._local_runtime_label)

        for mid, spec in local_tts.LOCAL_TTS_MODELS.items():
            row_frame = QFrame()
            row_frame.setStyleSheet("QFrame{background:#0E1628; border:1px solid #1F2A3D; border-radius:10px;}")
            row_lay = QGridLayout(row_frame)
            row_lay.setContentsMargins(12, 9, 12, 9)
            row_lay.setHorizontalSpacing(10)
            row_lay.setVerticalSpacing(4)
            name = QLabel(spec["short"])
            name.setStyleSheet("color:#EAF1FF; font-size:13px; font-weight:700; border:none; background:transparent;")
            desc = QLabel(spec["desc"] + f"  建议磁盘预留约 {int(spec['download_mb'] * 1.6)} MB")
            desc.setWordWrap(True)
            desc.setStyleSheet(f"color:{COLORS['text_faint']}; font-size:12px; border:none; background:transparent;")
            status = QLabel("")
            status.setStyleSheet("color:#B7C3D9; font-size:12px; border:none; background:transparent;")
            btn = QPushButton("下载")
            btn.setObjectName("GhostButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedWidth(104)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            bar.setFixedHeight(6)
            bar.setStyleSheet("QProgressBar{background:#1B263B; border:none; border-radius:3px;}"
                              "QProgressBar::chunk{background:#4D8DFF; border-radius:3px;}")
            bar.setVisible(False)
            prog = QLabel("")
            prog.setStyleSheet(f"color:{COLORS['text_faint']}; font-size:11px; border:none; background:transparent;")
            row_lay.addWidget(name, 0, 0)
            row_lay.addWidget(status, 0, 1)
            row_lay.addWidget(btn, 0, 2, Qt.AlignmentFlag.AlignRight)
            row_lay.addWidget(desc, 1, 0, 1, 2)
            row_lay.addWidget(bar, 2, 0, 1, 2)
            row_lay.addWidget(prog, 3, 0, 1, 2)
            row_lay.setColumnStretch(1, 1)
            local_lay.addWidget(row_frame)
            self._local_rows[mid] = {"status": status, "btn": btn, "bar": bar, "prog": prog, "name": name}
            btn.clicked.connect(lambda _checked=False, m=mid: self._on_local_button(m))

        local_hint = QLabel(
            "模型完全由你决定是否下载：不下载也能正常生成视频（自动使用 Edge 在线语音或 Windows 系统语音）。"
            "下载后离线可用，路径为 data/tts_models/；推理依赖 sherpa-onnx（pip install sherpa-onnx）。"
            "模型下载完成后，可点击上方「▶ 试听」用当前选中的模型与音色试听一段示例口播。"
            "模型资源来自 sherpa-onnx 官方发布，程序会优先直连 GitHub，失败时自动切换国内镜像。"
        )
        local_hint.setWordWrap(True)
        local_hint.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        local_lay.addWidget(local_hint)
        layout.addWidget(local_panel)

        # ---- 默认输出
        sec_out = QLabel("默认输出设置")
        sec_out.setObjectName("SectionTitle")
        layout.addWidget(sec_out)

        out_panel = QFrame()
        out_panel.setObjectName("Panel")
        out_grid = QGridLayout(out_panel)
        out_grid.setContentsMargins(16, 12, 16, 12)
        out_grid.setHorizontalSpacing(10)
        out_grid.setVerticalSpacing(8)

        self.video_orientation = StyledComboBox()
        self.video_orientation.addItem("竖屏 9:16 · 1080×1920（短视频平台）", "vertical")
        self.video_orientation.addItem("横屏 16:9 · 1920×1080（B 站 / 公众号 / 大屏）", "horizontal")
        self.video_orientation.setFixedWidth(300)

        self.spin_video_events = QSpinBox()
        self.spin_video_events.setRange(2, 8)
        self.spin_video_events.setSuffix(" 条")
        self.spin_video_events.setFixedWidth(90)
        self.spin_video_events.setToolTip("今日日报视频默认精选几条事件（建议 3 条，约 60~80 秒）")

        self.video_bgm_path = QLineEdit()
        self.video_bgm_path.setPlaceholderText("可选：本地 MP3 / WAV 背景音乐（请使用无版权或自有音乐）")
        bgm_btn = QPushButton("浏览…")
        bgm_btn.setObjectName("GhostButton")
        bgm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        bgm_btn.clicked.connect(self._browse_bgm)
        bgm_box = QWidget()
        bgm_lay = QHBoxLayout(bgm_box)
        bgm_lay.setContentsMargins(0, 0, 0, 0)
        bgm_lay.setSpacing(6)
        bgm_lay.addWidget(self.video_bgm_path, 1)
        bgm_lay.addWidget(bgm_btn)

        self.spin_bgm_volume = QDoubleSpinBox()
        self.spin_bgm_volume.setRange(0.0, 0.5)
        self.spin_bgm_volume.setSingleStep(0.02)
        self.spin_bgm_volume.setDecimals(2)
        self.spin_bgm_volume.setFixedWidth(90)

        self.video_ffmpeg_path = QLineEdit()
        self.video_ffmpeg_path.setPlaceholderText("留空自动查找 PATH / NEWS_RADAR_FFMPEG；也可手动选择 ffmpeg.exe")
        ff_btn = QPushButton("浏览…")
        ff_btn.setObjectName("GhostButton")
        ff_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ff_btn.clicked.connect(self._browse_ffmpeg)
        ff_box = QWidget()
        ff_lay = QHBoxLayout(ff_box)
        ff_lay.setContentsMargins(0, 0, 0, 0)
        ff_lay.setSpacing(6)
        ff_lay.addWidget(self.video_ffmpeg_path, 1)
        ff_lay.addWidget(ff_btn)

        out_rows = [
            ("默认画幅", self.video_orientation, "视频工坊里也可以临时切换"),
            ("日报精选", self.spin_video_events, "今日日报视频默认挑选的事件条数；每条事件占 1 屏"),
            ("背景音乐", bgm_box, "可选；与口播混合时会自动压低背景音量"),
            ("背景音量", self.spin_bgm_volume, "0~0.5，0 表示静音背景乐"),
            ("FFmpeg", ff_box, "合成 MP4 需要 FFmpeg；未安装时仍可导出文稿 / 分镜 / 字幕 / 画面半成品"),
        ]
        for i, (label, widget, note) in enumerate(out_rows):
            lab = QLabel(label)
            lab.setStyleSheet(f"color: {COLORS['text_dim']};")
            lab.setFixedWidth(70)
            out_grid.addWidget(lab, i, 0)
            out_grid.addWidget(widget, i, 1)
            nl = QLabel(note)
            nl.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
            nl.setWordWrap(True)
            out_grid.addWidget(nl, i, 2)
        out_grid.setColumnStretch(1, 1)
        layout.addWidget(out_panel)

        tip = QLabel("提示：视频成品默认输出到 data/videos/<日期>/<任务名>/，包含 video.mp4、subtitles.srt、script.md / script.json、storyboard.json 与每屏 PNG；只导出本地文件，不自动发布。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        layout.addWidget(tip)
        layout.addStretch(1)
        scroll.setWidget(content)
        return scroll

    # ------------------------------ 本地神经语音模型下载管理
    def _populate_local_voices(self, model_id: str, select_voice: str = "") -> None:
        spec = local_tts.LOCAL_TTS_MODELS.get(str(model_id or "")) or local_tts.LOCAL_TTS_MODELS["piper-xiaoya"]
        self.local_voice_combo.blockSignals(True)
        self.local_voice_combo.clear()
        for vid, label in spec["voices"]:
            self.local_voice_combo.addItem(label, vid)
        idx = self.local_voice_combo.findData(select_voice) if select_voice else -1
        self.local_voice_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.local_voice_combo.blockSignals(False)

    def _on_local_model_changed(self, *_args) -> None:
        self._stop_voice_preview()
        self._populate_local_voices(str(self.local_model_combo.currentData() or "piper-xiaoya"))
        self._refresh_local_models()

    def _on_local_voice_changed(self, *_args) -> None:
        self._stop_voice_preview()

    def _winsound(self):
        try:
            import winsound  # Windows 标准库；非 Windows 返回 None
            return winsound
        except Exception:  # noqa: BLE001
            return None

    def _stop_voice_preview(self, update_ui: bool = True) -> None:
        ws = self._winsound()
        if ws is not None and self._preview_playing:
            try:
                ws.PlaySound(None, 0)
            except Exception:  # noqa: BLE001
                pass
        if hasattr(self, "_preview_timer"):
            self._preview_timer.stop()
        self._preview_playing = False
        btn = getattr(self, "local_preview_btn", None)
        if update_ui and btn is not None:
            busy = self._preview_worker is not None and self._preview_worker.isRunning()
            if not busy:
                btn.setText("▶ 试听")
                btn.setToolTip("用上面选择的模型与音色试听一段示例口播（需先下载该模型）")

    def _on_preview_timeout(self) -> None:
        self._preview_playing = False
        if hasattr(self, "local_preview_btn"):
            self.local_preview_btn.setText("▶ 试听")
            self._refresh_local_models()

    def _on_preview_clicked(self) -> None:
        if self._preview_worker is not None and self._preview_worker.isRunning():
            return
        if self._preview_playing:
            self._stop_voice_preview()
            self._refresh_local_models()
            return
        mid = str(self.local_model_combo.currentData() or local_tts.DEFAULT_LOCAL_MODEL)
        spec = local_tts.LOCAL_TTS_MODELS.get(mid) or {}
        if not local_tts.is_installed(mid):
            QMessageBox.information(
                self, "试听本地音色",
                f"本地模型「{spec.get('short', mid)}」尚未下载。\n请先点击下方该模型右侧的「下载」按钮，下载完成后再试听。",
            )
            return
        if not local_tts.sherpa_available():
            QMessageBox.warning(
                self, "试听本地音色",
                "尚未安装推理库 sherpa-onnx，暂时无法试听本地模型。\n\n请在终端执行：pip install sherpa-onnx 后重试。",
            )
            return
        self._stop_voice_preview()
        voice = str(self.local_voice_combo.currentData() or "")
        rate = self.video_rate.currentText().strip() or "+0%"
        self.local_preview_btn.setText("合成中…")
        self.local_preview_btn.setEnabled(False)
        worker = VoicePreviewWorker(mid, voice, rate, self)
        self._preview_worker = worker
        worker.succeeded.connect(self._on_preview_ready)
        worker.failed.connect(self._on_preview_failed)
        worker.finished.connect(self._on_preview_finished)
        worker.start()

    def _on_preview_ready(self, result: object) -> None:
        res = result if isinstance(result, dict) else {}
        path = str(res.get("path") or "")
        duration = float(res.get("duration") or 0.0)
        label = str(res.get("voice_label") or "")
        ws = self._winsound()
        ok = False
        if path and ws is not None:
            try:
                ws.PlaySound(path, ws.SND_FILENAME | ws.SND_ASYNC | ws.SND_NODEFAULT)
                ok = True
            except Exception:  # noqa: BLE001
                ok = False
        if not ok:
            self._preview_playing = False
            QMessageBox.information(
                self, "试听本地音色",
                f"试听音频已生成（{label}，约 {duration:.1f} 秒）：\n{path}\n\n当前环境无法自动播放，可直接打开该 WAV 文件收听。",
            )
            self._refresh_local_models()
            return
        self._preview_playing = True
        self.local_preview_btn.setText("■ 停止")
        self.local_preview_btn.setEnabled(True)
        self.local_preview_btn.setToolTip(f"正在试听：{label}（约 {duration:.1f} 秒）")
        self._preview_timer.start(int(max(1.0, duration + 0.35) * 1000))

    def _on_preview_failed(self, error: str) -> None:
        self._preview_playing = False
        self._refresh_local_models()
        QMessageBox.warning(self, "试听失败", f"本地音色试听合成失败：\n{error[:400]}")

    def _on_preview_finished(self) -> None:
        worker = self._preview_worker
        self._preview_worker = None
        if worker is not None:
            worker.deleteLater()
        self._refresh_local_models()

    def _refresh_local_models(self) -> None:
        runtime_ok = local_tts.sherpa_available()
        if runtime_ok:
            self._local_runtime_label.setText(
                "✓ 推理库 sherpa-onnx 已安装，可直接使用本地模型合成语音。"
            )
            self._local_runtime_label.setStyleSheet("color:#6FCF9E; font-size:12px;")
        else:
            self._local_runtime_label.setText(
                "⚠ 尚未安装推理库 sherpa-onnx：暂时无法使用本地模型。请在终端执行 pip install sherpa-onnx 后重新打开设置。"
            )
            self._local_runtime_label.setStyleSheet("color:#FFB45C; font-size:12px;")
        worker_busy = self._local_worker is not None and self._local_worker.isRunning()
        preview_busy = self._preview_worker is not None and self._preview_worker.isRunning()
        cur_mid = str(self.local_model_combo.currentData() or local_tts.DEFAULT_LOCAL_MODEL)
        cur_installed = local_tts.is_installed(cur_mid)
        pbtn = getattr(self, "local_preview_btn", None)
        if pbtn is not None:
            if preview_busy:
                pbtn.setText("合成中…")
                pbtn.setEnabled(False)
            elif self._preview_playing:
                pbtn.setText("■ 停止")
                pbtn.setEnabled(True)
            else:
                pbtn.setText("▶ 试听")
                pbtn.setEnabled(bool(cur_installed and runtime_ok and not worker_busy))
                pbtn.setToolTip(
                    "用上面选择的模型与音色试听一段示例口播" if cur_installed
                    else "请先下载当前选择的模型，再点击试听"
                )
        for mid, spec in local_tts.LOCAL_TTS_MODELS.items():
            row = self._local_rows.get(mid)
            if not row:
                continue
            installed = local_tts.is_installed(mid)
            active = worker_busy and self._local_active_model == mid
            if active:
                row["status"].setText("下载 / 解压中…")
                row["status"].setStyleSheet("color:#FFD08A; font-size:12px; border:none; background:transparent;")
                row["btn"].setText("取消下载")
                row["btn"].setEnabled(True)
                row["bar"].setVisible(True)
            elif installed:
                row["status"].setText(f"✓ 已下载（占用 {local_tts.model_size_mb(mid):.1f} MB）")
                row["status"].setStyleSheet("color:#6FCF9E; font-size:12px; border:none; background:transparent;")
                row["btn"].setText("删除")
                row["btn"].setEnabled(not worker_busy)
                row["bar"].setVisible(False)
                row["prog"].setText("")
            else:
                row["status"].setText(f"未下载（下载约 {spec['download_mb']:.1f} MB）")
                row["status"].setStyleSheet("color:#B7C3D9; font-size:12px; border:none; background:transparent;")
                row["btn"].setText("下载")
                row["btn"].setEnabled(runtime_ok and not worker_busy)
                row["bar"].setVisible(False)
                row["prog"].setText("")

    def _on_local_button(self, model_id: str) -> None:
        self._stop_voice_preview()
        if self._local_worker is not None and self._local_worker.isRunning():
            if self._local_active_model == model_id:
                self._local_worker.cancel()
                row = self._local_rows.get(model_id) or {}
                if row:
                    row["btn"].setText("正在取消…")
                    row["btn"].setEnabled(False)
            return
        if local_tts.is_installed(model_id):
            spec = local_tts.LOCAL_TTS_MODELS.get(model_id) or {}
            ans = QMessageBox.question(
                self, "删除本地语音模型",
                f"确定删除本地语音模型“{spec.get('short', model_id)}”吗？\n删除后不影响生成视频（会自动改用 Edge / 系统语音），以后也可以重新下载。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            local_tts.remove_model(model_id)
            self._refresh_local_models()
            return
        if not local_tts.sherpa_available():
            QMessageBox.warning(
                self, "本地语音模型",
                "尚未安装推理库 sherpa-onnx，暂时无法使用本地模型。\n\n请在终端执行：pip install sherpa-onnx\n（或 pip install -r requirements.txt）后重试。",
            )
            return
        self._local_active_model = model_id
        row = self._local_rows.get(model_id) or {}
        if row:
            row["bar"].setValue(0)
            row["bar"].setVisible(True)
            row["prog"].setText("准备下载…")
            row["status"].setText("下载 / 解压中…")
        worker = LocalModelDownloadWorker(model_id, self)
        self._local_worker = worker
        worker.progress.connect(self._on_local_progress)
        worker.succeeded.connect(self._on_local_succeeded)
        worker.failed.connect(self._on_local_failed)
        worker.cancelled.connect(self._on_local_cancelled)
        worker.finished.connect(self._on_local_finished)
        self._refresh_local_models()
        worker.start()

    def _on_local_progress(self, pct: int, msg: str) -> None:
        row = self._local_rows.get(self._local_active_model)
        if not row:
            return
        row["bar"].setVisible(True)
        row["bar"].setValue(max(0, min(100, int(pct))))
        row["prog"].setText(str(msg))

    def _on_local_succeeded(self, path: str) -> None:
        row = self._local_rows.get(self._local_active_model)
        if row:
            row["bar"].setValue(100)
            row["prog"].setText(f"已下载到 {path}")
        self._refresh_local_models()
        QMessageBox.information(
            self, "本地语音模型",
            "本地语音模型下载并解压完成。\n保存设置后，可把配音引擎设为“自动”或“只用本地神经语音模型”。",
        )

    def _on_local_failed(self, error: str) -> None:
        self._refresh_local_models()
        QMessageBox.warning(self, "本地语音模型下载失败", f"{error[:500]}\n\n可稍后重试，或继续使用 Edge 在线语音 / Windows 系统语音。")

    def _on_local_cancelled(self) -> None:
        row = self._local_rows.get(self._local_active_model)
        if row:
            row["bar"].setVisible(False)
            row["prog"].setText("已取消下载")
        self._refresh_local_models()

    def _on_local_finished(self) -> None:
        worker = self._local_worker
        self._local_worker = None
        self._local_active_model = ""
        if worker is not None:
            worker.deleteLater()
        self._refresh_local_models()

    def reject(self) -> None:  # noqa: D401
        self._stop_voice_preview()
        if self._preview_worker is not None and self._preview_worker.isRunning():
            if not self._preview_worker.wait(500):
                QMessageBox.information(self, "正在合成试听", "试听音频正在合成，请稍候片刻再关闭设置。")
                return
        if self._local_worker is not None and self._local_worker.isRunning():
            ans = QMessageBox.question(
                self, "正在下载语音模型",
                "本地语音模型仍在下载 / 解压，关闭设置会取消本次下载，确定继续吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            self._local_worker.cancel()
            if not self._local_worker.wait(4000):
                QMessageBox.information(self, "正在取消下载", "正在取消模型下载，请稍候几秒再关闭设置。")
                return
            self._local_worker = None
            self._local_active_model = ""
        super().reject()

    def _browse_bgm(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择背景音乐", self.video_bgm_path.text().strip(),
            "音频文件 (*.mp3 *.wav *.m4a *.aac *.flac *.ogg);;所有文件 (*)",
        )
        if path:
            self.video_bgm_path.setText(path)

    def _browse_ffmpeg(self) -> None:
        start = self.video_ffmpeg_path.text().strip()
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 ffmpeg 可执行文件", start,
            "FFmpeg (ffmpeg.exe ffmpeg);;所有文件 (*)",
        )
        if path:
            self.video_ffmpeg_path.setText(path)

    # ------------------------------------------------------------------ 数据填充
    def _load_values(self) -> None:
        s = self.ctx.settings
        self.spin_interval.setValue(int(round(s.refresh_interval / 60)))
        self.spin_retention.setValue(int(s.get("retention_days", 7)))
        self.spin_half_life.setValue(float(s.get("recency_half_life_hours", 10.0)))
        self.spin_views_ref.setValue(float(s.get("views_ref", 30_000_000)) / 10_000)
        for key, slider in self.weight_sliders.items():
            slider.setValue(int(round(float(s.weights.get(key, 0.0)) * 100)))
        th = s.thresholds
        self.spin_notable.setValue(int(th["notable"]))
        self.spin_hot.setValue(int(th["hot"]))
        self.spin_breaking.setValue(int(th["breaking"]))
        self._update_weight_labels()

        tr = s.get("tracking") or DEFAULT_SETTINGS["tracking"]
        tr = {**DEFAULT_SETTINGS["tracking"], **(tr if isinstance(tr, dict) else {})}
        enabled = bool(tr.get("notifications", True))
        self.chk_tracking_enabled.setChecked(enabled)
        self.chk_tracking_desktop.setChecked(bool(tr.get("desktop_notifications", True)))
        self.chk_tracking_desktop.setEnabled(enabled)
        self.spin_track_top_n.setValue(int(tr.get("top_n", 10)))
        self.spin_track_jump.setValue(float(tr.get("score_jump", 6.0)))
        self.spin_track_spread.setValue(int(tr.get("platform_spread", 3)))
        self.spin_track_rank_jump.setValue(int(tr.get("rank_jump", 4)))

        v = s.get("video") or DEFAULT_SETTINGS["video"]
        llm = v.get("llm") or DEFAULT_SETTINGS["video"]["llm"]
        self.chk_llm_enabled.setChecked(bool(llm.get("enabled", False)))
        self.llm_base_url.setText(str(llm.get("base_url") or ""))
        self.llm_api_key.setText(str(llm.get("api_key") or ""))
        self.llm_model.setText(str(llm.get("model") or ""))
        self.spin_llm_timeout.setValue(int(round(float(llm.get("timeout") or 60))))
        idx = self.video_tts_engine.findData(str(v.get("tts_engine") or "auto"))
        self.video_tts_engine.setCurrentIndex(idx if idx >= 0 else 0)
        local_mid = str(v.get("local_model") or "piper-xiaoya")
        idx_local = self.local_model_combo.findData(local_mid)
        self.local_model_combo.setCurrentIndex(idx_local if idx_local >= 0 else 0)
        self._populate_local_voices(local_mid, str(v.get("local_voice") or ""))
        voice = str(v.get("voice") or "zh-CN-XiaoxiaoNeural")
        idx = self.video_voice.findData(voice)
        if idx >= 0:
            self.video_voice.setCurrentIndex(idx)
        else:
            self.video_voice.setEditText(voice)
        self.video_rate.setEditText(str(v.get("rate") or "+0%"))
        idx = self.video_orientation.findData(str(v.get("orientation") or "vertical"))
        self.video_orientation.setCurrentIndex(idx if idx >= 0 else 0)
        self.spin_video_events.setValue(int(v.get("max_events") or 3))
        self.video_bgm_path.setText(str(v.get("bgm_path") or ""))
        self.spin_bgm_volume.setValue(float(v.get("bgm_volume", 0.12)))
        self.video_ffmpeg_path.setText(str(v.get("ffmpeg_path") or ""))

    def _update_weight_labels(self, *_args) -> None:
        total = sum(max(0, slider.value()) for slider in self.weight_sliders.values())
        for key, slider in self.weight_sliders.items():
            val = slider.value()
            pct = round(val / total * 100) if total > 0 else 0
            self.weight_labels[key].setText(f"{pct}%")

    def _reset_general_defaults(self) -> None:
        d = DEFAULT_SETTINGS
        self.spin_interval.setValue(int(d["refresh_interval"] / 60))
        self.spin_retention.setValue(int(d["retention_days"]))
        self.spin_half_life.setValue(float(d["recency_half_life_hours"]))
        self.spin_views_ref.setValue(float(d["views_ref"]) / 10_000)
        for key, slider in self.weight_sliders.items():
            slider.setValue(int(round(d["weights"][key] * 100)))
        self.spin_notable.setValue(int(d["thresholds"]["notable"]))
        self.spin_hot.setValue(int(d["thresholds"]["hot"]))
        self.spin_breaking.setValue(int(d["thresholds"]["breaking"]))
        tr = d["tracking"]
        self.chk_tracking_enabled.setChecked(bool(tr["notifications"]))
        self.chk_tracking_desktop.setChecked(bool(tr["desktop_notifications"]))
        self.chk_tracking_desktop.setEnabled(bool(tr["notifications"]))
        self.spin_track_top_n.setValue(int(tr["top_n"]))
        self.spin_track_jump.setValue(float(tr["score_jump"]))
        self.spin_track_spread.setValue(int(tr["platform_spread"]))
        self.spin_track_rank_jump.setValue(int(tr["rank_jump"]))
        self._update_weight_labels()

    # ------------------------------------------------------------------ 保存
    def _save(self) -> None:
        if self._preview_worker is not None and self._preview_worker.isRunning():
            QMessageBox.information(self, "正在合成试听", "试听音频正在合成，请稍候片刻再保存。")
            return
        self._stop_voice_preview()
        notable = self.spin_notable.value()
        hot = self.spin_hot.value()
        breaking = self.spin_breaking.value()
        if not (notable < hot < breaking):
            QMessageBox.warning(self, "阈值设置", "阈值需要满足：关注 < 热点 < 爆点，请重新调整。")
            return

        llm_enabled = self.chk_llm_enabled.isChecked()
        llm_base = self.llm_base_url.text().strip()
        llm_model = self.llm_model.text().strip()
        if llm_enabled and (not llm_base or not llm_model):
            QMessageBox.warning(self, "视频工坊", "启用大模型改写需要填写 Base URL 和模型名。")
            return

        s = self.ctx.settings
        s.data["refresh_interval"] = self.spin_interval.value() * 60
        s.data["retention_days"] = self.spin_retention.value()
        s.data["recency_half_life_hours"] = float(self.spin_half_life.value())
        s.data["views_ref"] = float(self.spin_views_ref.value()) * 10_000
        s.data["weights"] = {key: float(slider.value()) for key, slider in self.weight_sliders.items()}
        if sum(s.data["weights"].values()) <= 0:
            s.data["weights"] = dict(DEFAULT_SETTINGS["weights"])
        s.data["thresholds"] = {"notable": notable, "hot": hot, "breaking": breaking}

        old_tracking = dict(s.data.get("tracking") or {})
        old_tracking.update({
            "notifications": bool(self.chk_tracking_enabled.isChecked()),
            "desktop_notifications": bool(self.chk_tracking_desktop.isChecked()),
            "top_n": int(self.spin_track_top_n.value()),
            "score_jump": float(self.spin_track_jump.value()),
            "platform_spread": int(self.spin_track_spread.value()),
            "rank_jump": int(self.spin_track_rank_jump.value()),
        })
        s.data["tracking"] = old_tracking

        old_video = dict(s.data.get("video") or {})
        voice_text = self.video_voice.currentText().strip()
        v_idx = self.video_voice.findText(voice_text)
        voice_value = self.video_voice.itemData(v_idx) if v_idx >= 0 else voice_text
        old_video.update({
            "orientation": str(self.video_orientation.currentData() or "vertical"),
            "tts_engine": str(self.video_tts_engine.currentData() or "auto"),
            "voice": str(voice_value or "zh-CN-XiaoxiaoNeural"),
            "local_model": str(self.local_model_combo.currentData() or "piper-xiaoya"),
            "local_voice": str(self.local_voice_combo.currentData() or ""),
            "rate": self.video_rate.currentText().strip() or "+0%",
            "max_events": int(self.spin_video_events.value()),
            "bgm_path": self.video_bgm_path.text().strip(),
            "bgm_volume": float(self.spin_bgm_volume.value()),
            "ffmpeg_path": self.video_ffmpeg_path.text().strip(),
            "llm": {
                "enabled": llm_enabled,
                "base_url": llm_base,
                "api_key": self.llm_api_key.text().strip(),
                "model": llm_model,
                "timeout": float(self.spin_llm_timeout.value()),
            },
        })
        s.data["video"] = old_video

        for src, row in zip(self.sources, self._source_rows):
            src.enabled = row["check"].checkState() == Qt.CheckState.Checked
            src.category = str(row["category"].currentData() or AUTO_CATEGORY)
            src.weight = round(float(row["weight"].value()), 2)

        self.ctx.apply_settings()
        self.ctx.apply_sources()
        self.sources_changed = True
        self.accept()