"""订阅源管理页：查看内置源与自定义源、启停、删除，以及添加网址/RSS、平台登录入口。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..custom_sources import KIND_LABELS, remove_custom_source
from ..util import format_clock
from .theme import COLORS


class SourcesPage(QWidget):
    sources_changed = Signal()          # 启停 / 删除后通知主窗口重新加载
    add_url_requested = Signal()
    add_platform_requested = Signal()

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._loading = False
        self._rows: list[dict] = []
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
        title = QLabel("订阅源")
        title.setStyleSheet(f"color: {COLORS['text']}; font-size: 21px; font-weight: 800;")
        subtitle = QLabel("查看或停用新闻源；也可以添加任意网址 / RSS，或登录平台粘贴 Cookie 查看你想看的榜单")
        subtitle.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        head.addLayout(title_box)
        head.addStretch(1)

        self.url_btn = QPushButton("＋ 添加网址 / RSS")
        self.url_btn.setObjectName("GhostButton")
        self.url_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.url_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.url_btn.clicked.connect(self.add_url_requested.emit)
        head.addWidget(self.url_btn)

        self.platform_btn = QPushButton("＋ 平台账号登录 / Cookie")
        self.platform_btn.setObjectName("PrimaryButton")
        self.platform_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.platform_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.platform_btn.clicked.connect(self.add_platform_requested.emit)
        head.addWidget(self.platform_btn)
        root.addLayout(head)

        self._info = QLabel("")
        self._info.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        root.addWidget(self._info)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["启用", "名称", "类别", "类型", "权重", "最近状态", "操作"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(40)
        header = self.table.horizontalHeader()
        for col in range(6):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 52)
        self.table.setColumnWidth(1, 190)
        self.table.setColumnWidth(2, 92)
        self.table.setColumnWidth(3, 128)
        self.table.setColumnWidth(4, 64)
        self.table.setColumnWidth(6, 90)
        self.table.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.table, 1)

    # ------------------------------------------------------------------ 数据
    def refresh(self) -> None:
        self._loading = True
        try:
            sources = self.ctx.sources.sources
            runs = self.ctx.repo.get_source_runs()
            self.table.setRowCount(len(sources))
            self._rows = []
            builtin = sum(1 for s in sources if not s.custom)
            custom = sum(1 for s in sources if s.custom)
            enabled = sum(1 for s in sources if s.enabled)
            self._info.setText(
                f"内置源 {builtin} 个 · 自定义源 {custom} 个 · 已启用 {enabled} 个。"
                " 取消勾选即可停用；自定义源可删除（会同时清理其已抓取的数据）。"
            )
            for row, src in enumerate(sources):
                chk = QTableWidgetItem()
                chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                chk.setCheckState(Qt.CheckState.Checked if src.enabled else Qt.CheckState.Unchecked)
                self.table.setItem(row, 0, chk)

                name = QTableWidgetItem(src.name)
                name.setToolTip(f"{src.url or src.id}\nID: {src.id}")
                if src.custom:
                    name.setForeground(Qt.GlobalColor.white)
                self.table.setItem(row, 1, name)

                cat = QTableWidgetItem("自动" if src.category == "auto" else src.category)
                self.table.setItem(row, 2, cat)

                kind_text = KIND_LABELS.get(src.kind, src.kind) + (" · 自定义" if src.custom else "")
                kind = QTableWidgetItem(kind_text)
                if src.custom:
                    kind.setToolTip("用户手动添加的订阅源")
                self.table.setItem(row, 3, kind)

                weight = QTableWidgetItem(f"{src.weight:.2f}")
                weight.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, 4, weight)

                run = runs.get(src.id)
                if not run or not run.get("last_run_at"):
                    status_text, tip = "尚未抓取", ""
                elif run.get("ok"):
                    status_text = f"正常 · {run.get('item_count', 0)} 条 · {format_clock(run.get('last_run_at'))}"
                    tip = f"最近抓取 {format_clock(run.get('last_run_at'))}，耗时 {run.get('duration_ms', 0)} ms"
                else:
                    status_text = f"失败：{str(run.get('error') or '')[:34]}"
                    tip = str(run.get("error") or "")
                status = QTableWidgetItem(status_text)
                status.setToolTip(tip)
                status.setForeground(Qt.GlobalColor.gray if not run else Qt.GlobalColor.white)
                self.table.setItem(row, 5, status)

                if src.custom:
                    del_btn = QPushButton("删除")
                    del_btn.setObjectName("LinkButton")
                    del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    del_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    del_btn.setStyleSheet("color: #FF8585; padding: 2px 6px;")
                    del_btn.clicked.connect(lambda _checked=False, sid=src.id: self._delete_source(sid))
                    self.table.setCellWidget(row, 6, del_btn)
                else:
                    builtin_lab = QLabel("内置")
                    builtin_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    builtin_lab.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
                    self.table.setCellWidget(row, 6, builtin_lab)

                self._rows.append({"source_id": src.id, "check": chk})
        finally:
            self._loading = False

    # ------------------------------------------------------------------ 事件
    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._loading or item.column() != 0:
            return
        row = item.row()
        if row < 0 or row >= len(self.ctx.sources.sources):
            return
        src = self.ctx.sources.sources[row]
        src.enabled = item.checkState() == Qt.CheckState.Checked
        self.ctx.apply_sources()
        self.sources_changed.emit()

    def _delete_source(self, source_id: str) -> None:
        src = self.ctx.sources.get(source_id)
        if src is None or not src.custom:
            return
        ans = QMessageBox.question(
            self, "删除订阅源",
            f"确定删除自定义订阅源「{src.name}」吗？\n它已抓取的新闻也会一并从本地数据库清理。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        if remove_custom_source(self.ctx.sources, source_id):
            try:
                self.ctx.repo.delete_by_source(source_id)
            except Exception:  # noqa: BLE001
                pass
            self.refresh()
            self.sources_changed.emit()

    def reload(self) -> None:
        self.refresh()