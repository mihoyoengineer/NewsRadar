"""日报中心：今日日报 / 三日报 / 关注简报的生成、预览与导出（Markdown / HTML）。"""
from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..reporting import KIND_LABELS, REPORT_KINDS, build_report, export_report, render_html
from .theme import COLORS
from .widgets import PillButton


class ReportView(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._kind = "daily"
        self.report = None
        self.last_export_path = None
        self._build()

    # ------------------------------------------------------------------ 界面
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 16, 28, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("日报中心")
        title.setStyleSheet(f"color: {COLORS['text']}; font-size: 21px; font-weight: 800;")
        subtitle = QLabel("汇总当天 / 近三天的全平台事件，或按你的关注规则生成专属关注简报，可导出为 Markdown 或 HTML")
        subtitle.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        head.addLayout(title_box)
        head.addStretch(1)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._kind_buttons: dict[str, PillButton] = {}
        for kind in ("daily", "three_day", "watch"):
            btn = PillButton(KIND_LABELS[kind])
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _checked=False, k=kind: self.set_kind(k))
            self._group.addButton(btn)
            self._kind_buttons[kind] = btn
            head.addWidget(btn)
        self._kind_buttons["daily"].setChecked(True)
        head.addSpacing(8)

        self._regen_btn = QPushButton("重新生成")
        self._regen_btn.setObjectName("GhostButton")
        self._regen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._regen_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._regen_btn.clicked.connect(self.reload)
        head.addWidget(self._regen_btn)

        self._video_btn = QPushButton("生成今日视频")
        self._video_btn.setObjectName("GhostButton")
        self._video_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._video_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._video_btn.setToolTip("把今日日报精选事件生成带配音、字幕与卡片画面的短视频（本地导出）")
        self._video_btn.clicked.connect(self._open_video_studio)
        head.addWidget(self._video_btn)

        self._md_btn = QPushButton("导出 Markdown")
        self._md_btn.setObjectName("PrimaryButton")
        self._md_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._md_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._md_btn.clicked.connect(lambda: self._export("md"))
        head.addWidget(self._md_btn)

        self._html_btn = QPushButton("导出 HTML")
        self._html_btn.setObjectName("GhostButton")
        self._html_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._html_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._html_btn.clicked.connect(lambda: self._export("html"))
        head.addWidget(self._html_btn)
        root.addLayout(head)

        info_row = QHBoxLayout()
        self._info_label = QLabel("")
        self._info_label.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        info_row.addWidget(self._info_label)
        info_row.addStretch(1)
        self._status_label = QLabel("")
        self._status_label.setStyleSheet("color: #6FCF9E; font-size: 12px;")
        info_row.addWidget(self._status_label)
        root.addLayout(info_row)

        self._browser = QTextBrowser()
        self._browser.setObjectName("ReportBrowser")
        self._browser.setOpenExternalLinks(True)
        self._browser.setFrameShape(QFrame.Shape.NoFrame)
        self._browser.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        root.addWidget(self._browser, 1)

    # ------------------------------------------------------------------ 逻辑
    def set_kind(self, kind: str, reload: bool = True) -> None:
        if kind not in REPORT_KINDS:
            return
        self._kind = kind
        self._kind_buttons[kind].setChecked(True)
        self._video_btn.setEnabled(kind == "daily")
        if kind == "daily":
            self._video_btn.setToolTip("把今日日报精选事件生成带配音、字幕与卡片画面的短视频（本地导出）")
        elif kind == "three_day":
            self._video_btn.setToolTip("视频工坊目前针对“今日日报”；请切换到今日日报后生成")
        else:
            self._video_btn.setToolTip("关注简报聚焦个人关注规则，暂不生成视频；可导出 Markdown / HTML 保存或分享")
        self._status_label.setText("")
        if reload:
            self.reload()

    def reload(self) -> None:
        """按当前类型重新生成报告并刷新预览。"""
        self.report = build_report(self.ctx, self._kind, now=time.time())
        self.last_export_path = None
        self._browser.setHtml(render_html(self.report, standalone=False))
        self._browser.verticalScrollBar().setValue(0)
        gen = datetime.fromtimestamp(self.report.generated_at).strftime("%Y-%m-%d %H:%M:%S")
        if self._kind == "watch":
            stats_text = (f"命中事件 {self.report.event_count} 个 · 关联报道 {self.report.item_count} 条 · "
                          f"平台 {self.report.platform_total} 个")
        else:
            stats_text = (f"事件 {self.report.event_count} 个 · 条目 {self.report.item_count} 条 · "
                          f"平台 {self.report.platform_total} 个")
        self._info_label.setText(
            f"统计窗口：{self.report.period_label} ｜ 生成时间：{gen} ｜ {stats_text}"
        )
        self._status_label.setText("")

    def _export(self, fmt: str) -> None:
        if self.report is None:
            self.reload()
        try:
            path = export_report(self.report, fmt)
        except Exception as exc:  # noqa: BLE001
            self._status_label.setStyleSheet(f"color: {COLORS['red']}; font-size: 12px;")
            self._status_label.setText(f"导出失败：{exc}")
            return
        self.last_export_path = path
        self._status_label.setStyleSheet("color: #6FCF9E; font-size: 12px;")
        self._status_label.setText(f"已导出：{path}")
        self._status_label.setToolTip(str(path))

    def _open_video_studio(self) -> None:
        if self._kind != "daily":
            return
        from .video_studio_dialog import VideoStudioDialog

        dlg = VideoStudioDialog(self.ctx, "daily", parent=self.window())
        dlg.exec()