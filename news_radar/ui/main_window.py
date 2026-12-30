"""主窗口：头部（搜索 / 刷新 / 添加订阅 / 设置）、页面（头版 / 资讯流 / 日报 / 追踪 / 订阅源）、底部状态栏。"""
from __future__ import annotations

import logging
import os
import time

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..core.scheduler import FetchScheduler
from ..models import Category, HighlightLevel, NewsEvent, NewsItem
from ..processing.events import group_events
from ..util import format_clock, format_mmss
from .add_source_dialog import AddSourceDialog
from .detail_dialog import DetailDialog
from .front_page import FrontPageView
from .news_card import EventCard
from .report_view import ReportView
from .settings_dialog import SettingsDialog
from .sources_page import SourcesPage
from .theme import COLORS, make_app_icon
from .tracking_view import TrackingView
from .widgets import PillButton, StyledComboBox

log = logging.getLogger(__name__)

ALL_CATEGORY = "全部"
LEVEL_FILTERS = [("全部", -1), ("爆点", 3), ("热点+", 2), ("关注+", 1)]
SORT_OPTIONS = [("综合热度", "score"), ("最新发布", "time"), ("点击/热度值", "views")]
NAV_TABS = [("头版", "front"), ("资讯流", "feed"), ("日报", "report"), ("追踪", "track"), ("订阅源", "sources")]
PAGE_FRONT, PAGE_FEED, PAGE_REPORT, PAGE_TRACK, PAGE_SOURCES = 0, 1, 2, 3, 4


class MainWindow(QMainWindow):
    def __init__(self, ctx, auto_fetch: bool = True, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._all_items: list[NewsItem] = []
        self._all_events: list[NewsEvent] = []
        self._filtered: list[NewsEvent] = []
        self._category = ALL_CATEGORY
        self._level_filter = -1
        self._sort_mode = "score"
        self._search_text = ""
        self._shown = 30
        self._page_size = 30
        self._busy = False
        self._auto_fetch = auto_fetch
        self._last_report = None
        self._tray: QSystemTrayIcon | None = None
        self._pending_alerts: list[dict] = []
        self._front_trend_map: dict[str, dict] = {}
        self._front_new_keys: list[str] = []

        self.setWindowTitle(f"{APP_NAME} · 头版与实时热点聚合")
        self.setWindowIcon(make_app_icon(64))
        win = ctx.settings.get("window") or {}
        self.resize(int(win.get("width", 1200)), int(win.get("height", 840)))
        self.setMinimumSize(1000, 680)

        self._build_ui()
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(220)
        self._search_timer.timeout.connect(self._apply_search)

        self.reload()
        self._update_footer_stats()

        self.scheduler = FetchScheduler(ctx, self)
        self.scheduler.cycle_started.connect(self._on_cycle_started)
        self.scheduler.cycle_finished.connect(self._on_cycle_finished)
        self.scheduler.cycle_failed.connect(self._on_cycle_failed)
        self.scheduler.countdown.connect(self._on_countdown)

        self._init_tray()
        self._update_nav_badges()

        if auto_fetch:
            self.scheduler.start()
            self._status_label.setText("启动中，马上开始首轮抓取…")
        else:
            self._status_label.setText("已就绪")
            self._refresh_countdown()

    # ================================================================== 界面构建
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        self._progress = QProgressBar()
        self._progress.setObjectName("TopProgress")
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(3)
        self._progress.setVisible(False)
        root.addWidget(self._progress)
        root.addWidget(self._build_alert_banner())

        self._stack = QStackedWidget()
        self._front_page = FrontPageView()
        self._front_page.event_clicked.connect(self._open_detail)
        self._front_page.open_url.connect(self._open_url)
        self._front_page.refresh_requested.connect(self._on_refresh_clicked)
        self._front_page.goto_feed_requested.connect(lambda: self._switch_page(PAGE_FEED))
        self._feed_page = self._build_feed_page()
        self._report_view = ReportView(self.ctx)
        self._tracking_view = TrackingView(self.ctx)
        self._tracking_view.event_clicked.connect(self._open_detail)
        self._tracking_view.digest_requested.connect(self._open_watch_digest)
        self._sources_page = SourcesPage(self.ctx)
        self._sources_page.sources_changed.connect(self._on_sources_changed)
        self._sources_page.add_url_requested.connect(lambda: self._open_add_source(0))
        self._sources_page.add_platform_requested.connect(lambda: self._open_add_source(1))
        self._stack.addWidget(self._front_page)
        self._stack.addWidget(self._feed_page)
        self._stack.addWidget(self._report_view)
        self._stack.addWidget(self._tracking_view)
        self._stack.addWidget(self._sources_page)
        root.addWidget(self._stack, 1)

        root.addWidget(self._build_footer())

        # 快捷键
        shortcut_refresh = QShortcut(QKeySequence("F5"), self)
        shortcut_refresh.activated.connect(self._on_refresh_clicked)
        shortcut_search = QShortcut(QKeySequence("Ctrl+F"), self)
        shortcut_search.activated.connect(self._search.setFocus)

    # ------------------------------ 提醒横幅与托盘
    def _build_alert_banner(self) -> QFrame:
        banner = QFrame()
        banner.setObjectName("AlertBanner")
        banner.setVisible(False)
        h = QHBoxLayout(banner)
        h.setContentsMargins(28, 6, 28, 6)
        h.setSpacing(10)
        mark = QLabel("◉")
        mark.setStyleSheet("color: #FFB25C; font-size: 13px; background: transparent;")
        h.addWidget(mark)
        self._alert_label = QLabel("")
        self._alert_label.setTextFormat(Qt.TextFormat.PlainText)
        self._alert_label.setStyleSheet("color: #FFE0B8; font-size: 12px; font-weight: 600; background: transparent;")
        self._alert_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        h.addWidget(self._alert_label, 1)
        view_btn = QPushButton("查看提醒")
        view_btn.setObjectName("PrimaryButton")
        view_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        view_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        view_btn.setFixedHeight(25)
        view_btn.setStyleSheet("padding: 0px 12px; font-size: 12px;")
        view_btn.clicked.connect(lambda: self._switch_page(PAGE_TRACK))
        h.addWidget(view_btn)
        close_btn = QPushButton("×")
        close_btn.setObjectName("GhostButton")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close_btn.setFixedSize(25, 25)
        close_btn.setToolTip("收起提醒横幅（可在「追踪」页查看提醒）")
        close_btn.setStyleSheet("padding: 0px; font-size: 14px;")
        close_btn.clicked.connect(lambda: self._alert_banner.setVisible(False))
        h.addWidget(close_btn)
        self._alert_banner = banner
        return banner

    def _init_tray(self) -> None:
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            tray = QSystemTrayIcon(make_app_icon(64), self)
            tray.setToolTip("热点雷达 NewsRadar")
            tray.messageClicked.connect(lambda: self._switch_page(PAGE_TRACK))
            tray.show()
            self._tray = tray
        except Exception:  # noqa: BLE001
            log.exception("初始化系统托盘失败")
            self._tray = None

    def _update_nav_badges(self) -> None:
        try:
            unread = self.ctx.repo.count_unread_alerts()
        except Exception:  # noqa: BLE001
            unread = 0
        btn = self._nav_buttons.get("track")
        if btn is not None:
            btn.setText(f"追踪 ●{unread}" if unread else "追踪")
        if unread <= 0:
            self._pending_alerts = []
            if hasattr(self, "_alert_banner"):
                self._alert_banner.setVisible(False)

    def _handle_alerts(self, alerts: list[dict]) -> None:
        if not alerts:
            self._update_nav_badges()
            return
        self._pending_alerts = list(alerts)
        first = alerts[0]
        title = str(first.get("title") or "")
        if len(title) > 42:
            title = title[:42] + "…"
        detail = str(first.get("detail") or "")
        if len(detail) > 56:
            detail = detail[:56] + "…"
        self._alert_label.setText(
            f"关注提醒 · 新增 {len(alerts)} 条：{title}" + (f"　—　{detail}" if detail else "")
        )
        self._alert_banner.setVisible(True)
        self._update_nav_badges()
        cfg = self.ctx.settings.get("tracking", {}) or {}
        if self._tray is not None and cfg.get("desktop_notifications", True):
            try:
                for alert in alerts[:3]:
                    self._tray.showMessage(
                        "热点雷达 · 关注提醒",
                        f"{alert.get('rule', '')}｜{alert.get('title', '')}\n{alert.get('detail', '')}",
                        QSystemTrayIcon.MessageIcon.Information,
                        7000,
                    )
            except Exception:  # noqa: BLE001
                log.exception("显示托盘提醒失败")

    # ------------------------------ 头部
    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("Header")
        hv = QVBoxLayout(header)
        hv.setContentsMargins(28, 12, 28, 0)
        hv.setSpacing(4)

        row1 = QHBoxLayout()
        row1.setSpacing(10)

        logo = QLabel()
        logo.setPixmap(make_app_icon(96).pixmap(36, 36))
        logo.setFixedSize(38, 38)
        row1.addWidget(logo)

        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        title = QLabel(APP_NAME)
        title.setStyleSheet(f"color: {COLORS['text']}; font-size: 19px; font-weight: 800; letter-spacing: 1px;")
        subtitle = QLabel("NEWS RADAR  ·  实时抓取 · 多平台合并 · 头版综合榜")
        subtitle.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px;")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        row1.addLayout(title_box)
        row1.addStretch(1)

        self._search = QLineEdit()
        self._search.setPlaceholderText("搜索事件 / 平台 / 热词…")
        self._search.setClearButtonEnabled(True)
        self._search.setFixedWidth(236)
        self._search.setFixedHeight(34)
        self._search.textChanged.connect(lambda _text: self._search_timer.start())
        row1.addWidget(self._search)

        self._refresh_btn = QPushButton("立即刷新")
        self._refresh_btn.setObjectName("PrimaryButton")
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.setFixedHeight(34)
        self._refresh_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._refresh_btn.setToolTip("立即抓取一轮全部启用的新闻源（F5）")
        self._refresh_btn.clicked.connect(self._on_refresh_clicked)
        row1.addWidget(self._refresh_btn)

        self._add_btn = QPushButton("＋ 添加订阅")
        self._add_btn.setObjectName("GhostButton")
        self._add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_btn.setFixedHeight(34)
        self._add_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._add_btn.setToolTip("手动添加网址 / RSS，或登录平台（微博 / 知乎）粘贴 Cookie 查看想看的榜单")
        self._add_btn.clicked.connect(lambda: self._open_add_source(0))
        row1.addWidget(self._add_btn)

        self._settings_btn = QPushButton("设置")
        self._settings_btn.setObjectName("GhostButton")
        self._settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._settings_btn.setFixedHeight(34)
        self._settings_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._settings_btn.clicked.connect(self._open_settings)
        row1.addWidget(self._settings_btn)

        hv.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(4)
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons: dict[str, QPushButton] = {}
        for idx, (label, key) in enumerate(NAV_TABS):
            btn = QPushButton(label)
            btn.setObjectName("NavTab")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _checked=False, i=idx: self._switch_page(i))
            self._nav_group.addButton(btn)
            self._nav_buttons[key] = btn
            row2.addWidget(btn)
        self._nav_buttons["front"].setChecked(True)

        row2.addStretch(1)

        self._dot = QLabel("●")
        self._dot.setStyleSheet(f"color: {COLORS['green']}; font-size: 11px;")
        row2.addWidget(self._dot)

        self._status_label = QLabel("准备就绪")
        self._status_label.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        row2.addWidget(self._status_label)

        self._countdown_label = QLabel("")
        self._countdown_label.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px; padding-left: 6px;")
        row2.addWidget(self._countdown_label)

        hv.addLayout(row2)
        return header

    # ------------------------------ 资讯流页面
    def _build_feed_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # 分类标签行
        cat_bar = QFrame()
        cat_bar.setObjectName("SubHeader")
        cat_row = QHBoxLayout(cat_bar)
        cat_row.setContentsMargins(28, 8, 28, 4)
        cat_row.setSpacing(2)
        self._cat_group = QButtonGroup(self)
        self._cat_group.setExclusive(True)
        self._cat_buttons: dict[str, PillButton] = {}
        for name in [ALL_CATEGORY] + Category.values():
            btn = PillButton(name)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _checked=False, n=name: self._on_category_clicked(n))
            self._cat_group.addButton(btn)
            self._cat_buttons[name] = btn
            cat_row.addWidget(btn)
        self._cat_buttons[ALL_CATEGORY].setChecked(True)
        cat_row.addStretch(1)
        v.addWidget(cat_bar)

        # 突出程度 + 排序行
        bar = QFrame()
        bar.setObjectName("SubHeader")
        row = QHBoxLayout(bar)
        row.setContentsMargins(28, 5, 28, 8)
        row.setSpacing(6)

        hint = QLabel("突出程度")
        hint.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        row.addWidget(hint)

        self._level_group = QButtonGroup(self)
        self._level_group.setExclusive(True)
        self._level_buttons: dict[int, PillButton] = {}
        for label, value in LEVEL_FILTERS:
            btn = PillButton(label, level_pill=True)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _checked=False, v=value: self._on_level_clicked(v))
            self._level_group.addButton(btn)
            self._level_buttons[value] = btn
            row.addWidget(btn)
        self._level_buttons[-1].setChecked(True)

        row.addStretch(1)

        self._shown_label = QLabel("")
        self._shown_label.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        row.addWidget(self._shown_label)

        row.addSpacing(10)
        sort_hint = QLabel("排序")
        sort_hint.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        row.addWidget(sort_hint)

        self._sort_combo = StyledComboBox()
        for label, _key in SORT_OPTIONS:
            self._sort_combo.addItem(label)
        self._sort_combo.setFixedHeight(30)
        self._sort_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        row.addWidget(self._sort_combo)
        v.addWidget(bar)

        v.addWidget(self._build_scroll_area(), 1)
        return page

    def _build_scroll_area(self) -> QWidget:
        self._scroll = QScrollArea()
        self._scroll.setObjectName("ScrollArea")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        body = QWidget()
        body.setObjectName("ScrollBody")
        h = QHBoxLayout(body)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addStretch(1)

        column = QWidget()
        column.setObjectName("CardColumn")
        column.setMaximumWidth(1120)
        column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._cards_layout = QVBoxLayout(column)
        self._cards_layout.setContentsMargins(24, 16, 24, 26)
        self._cards_layout.setSpacing(10)
        self._cards_layout.addStretch(1)
        h.addWidget(column, 12)
        h.addStretch(1)

        self._scroll.setWidget(body)
        return self._scroll

    # ------------------------------ 底部状态栏
    def _build_footer(self) -> QWidget:
        footer = QFrame()
        footer.setObjectName("Footer")
        row = QHBoxLayout(footer)
        row.setContentsMargins(28, 7, 28, 7)
        row.setSpacing(8)

        self._footer_stats = QLabel("")
        self._footer_stats.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        row.addWidget(self._footer_stats)
        row.addStretch(1)

        self._footer_sources = QLabel("")
        self._footer_sources.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        row.addWidget(self._footer_sources)

        sep1 = QLabel("·")
        sep1.setStyleSheet(f"color: {COLORS['text_faint']};")
        row.addWidget(sep1)

        self._footer_last = QLabel("")
        self._footer_last.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        row.addWidget(self._footer_last)
        return footer

    # ================================================================== 数据刷新
    def reload(self, keep_shown: bool = False) -> None:
        ctx = self.ctx
        now = time.time()
        window_s = float(ctx.settings.get("display_window_hours", 72)) * 3600
        try:
            self._all_items = ctx.repo.fetch_display(now - window_s, limit=6000)
        except Exception:  # noqa: BLE001
            log.exception("读取数据库失败")
            self._all_items = []
        self._all_events = group_events(self._all_items)
        tracker = getattr(ctx, "tracking", None)
        if tracker is not None:
            try:
                self._front_trend_map, self._front_new_keys = tracker.front_trend_data(self._all_events)
            except Exception:  # noqa: BLE001
                log.exception("计算事件趋势失败")
                self._front_trend_map, self._front_new_keys = {}, []
        else:
            self._front_trend_map, self._front_new_keys = {}, []
        self._front_page.set_events(self._all_events, self._front_trend_map, self._front_new_keys)
        self._update_category_tabs()
        self._apply_filters(reset_page=not keep_shown)
        if self._stack.currentIndex() == PAGE_REPORT:
            self._report_view.reload()
        elif self._stack.currentIndex() == PAGE_TRACK:
            self._tracking_view.reload(self._all_events, mark_read=False)
        elif self._stack.currentIndex() == PAGE_SOURCES:
            self._sources_page.refresh()

    def _match_event(self, ev: NewsEvent, q: str) -> bool:
        if q in ev.title.lower() or q in ev.summary.lower():
            return True
        if q in ev.category.lower():
            return True
        if any(q in p.lower() for p in ev.platforms):
            return True
        if any(q in str(t).lower() for t in ev.hot_terms):
            return True
        for m in ev.members:
            if q in (m.title or "").lower() or q in (m.summary or "").lower():
                return True
        return False

    def _base_events(self) -> list[NewsEvent]:
        events = self._all_events
        if self._category != ALL_CATEGORY:
            events = [ev for ev in events if ev.category == self._category]
        q = self._search_text.strip().lower()
        if q:
            events = [ev for ev in events if self._match_event(ev, q)]
        return events

    def _apply_filters(self, reset_page: bool = True) -> None:
        events = self._base_events()
        self._update_level_pills(events)

        lf = self._level_filter
        if lf == 3:
            events = [ev for ev in events if ev.level >= 3]
        elif lf == 2:
            events = [ev for ev in events if ev.level >= 2]
        elif lf == 1:
            events = [ev for ev in events if ev.level >= 1]

        if self._sort_mode == "time":
            events = sorted(events, key=lambda ev: (ev.activity_at or 0.0, ev.score), reverse=True)
        elif self._sort_mode == "views":
            events = sorted(
                events,
                key=lambda ev: (ev.views_max if ev.views_max is not None else -1, ev.views_total or 0, ev.score),
                reverse=True,
            )
        else:
            events = sorted(events, key=lambda ev: (ev.score, ev.activity_at or 0.0), reverse=True)

        self._filtered = events
        if reset_page:
            self._shown = self._page_size
        self._rebuild_cards()

    def _update_category_tabs(self) -> None:
        counts: dict[str, int] = {c: 0 for c in Category.values()}
        for ev in self._all_events:
            counts[ev.category] = counts.get(ev.category, 0) + 1
        self._cat_buttons[ALL_CATEGORY].setText(f"全部 {len(self._all_events)}")
        for name in Category.values():
            self._cat_buttons[name].setText(f"{name} {counts.get(name, 0)}")

    def _update_level_pills(self, base: list[NewsEvent]) -> None:
        n_all = len(base)
        n_breaking = sum(1 for ev in base if ev.level >= int(HighlightLevel.BREAKING))
        n_hot = sum(1 for ev in base if ev.level >= int(HighlightLevel.HOT))
        n_notable = sum(1 for ev in base if ev.level >= int(HighlightLevel.NOTABLE))
        texts = {-1: f"全部 {n_all}", 3: f"爆点 {n_breaking}", 2: f"热点+ {n_hot}", 1: f"关注+ {n_notable}"}
        for value, text in texts.items():
            self._level_buttons[value].setText(text)

    # ------------------------------ 卡片列表
    def _clear_cards(self) -> None:
        while self._cards_layout.count() > 1:  # 保留末尾的 stretch
            item = self._cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _rebuild_cards(self) -> None:
        self.setUpdatesEnabled(False)
        try:
            self._clear_cards()
            total = len(self._filtered)
            if total == 0:
                self._cards_layout.insertWidget(0, self._build_empty_state())
            else:
                for ev in self._filtered[: self._shown]:
                    card = EventCard(ev)
                    card.clicked.connect(lambda key=ev.key: self._open_detail(key))
                    card.open_requested.connect(self._open_url)
                    self._cards_layout.insertWidget(self._cards_layout.count() - 1, card)
                if total > self._shown:
                    more = QPushButton(f"加载更多（还有 {total - self._shown} 个事件）")
                    more.setObjectName("LoadMoreButton")
                    more.setCursor(Qt.CursorShape.PointingHandCursor)
                    more.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    more.clicked.connect(self._load_more)
                    self._cards_layout.insertWidget(
                        self._cards_layout.count() - 1, more, 0, Qt.AlignmentFlag.AlignHCenter
                    )
            self._shown_label.setText(f"显示 {min(self._shown, total)} / {total} 个事件")
        finally:
            self.setUpdatesEnabled(True)

    def _build_empty_state(self) -> QWidget:
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 70, 0, 70)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        icon = QLabel()
        icon.setPixmap(make_app_icon(128).pixmap(68, 68))
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(icon)

        if not self._all_events:
            title_text = "正在抓取首批新闻…" if self._busy else "还没有新闻数据"
            desc_text = (
                "首轮抓取完成后这里会自动出现内容。"
                if self._busy
                else "点击右上角「立即刷新」开始抓取；若全部失败，请检查网络或到「设置 → 新闻源」查看状态。"
            )
        else:
            title_text = "没有符合条件的事件"
            desc_text = "换个分类、降低突出程度要求，或清空搜索关键词试试。"

        t = QLabel(title_text)
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 16px; font-weight: 600;")
        lay.addWidget(t)

        d = QLabel(desc_text)
        d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        d.setWordWrap(True)
        d.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 13px;")
        lay.addWidget(d)

        if not self._all_events and not self._busy:
            btn = QPushButton("立即刷新")
            btn.setObjectName("PrimaryButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(self._on_refresh_clicked)
            lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
        return wrap

    def _load_more(self) -> None:
        self._shown += self._page_size
        self._rebuild_cards()
        self._scroll.verticalScrollBar().setValue(self._scroll.verticalScrollBar().value())

    def _open_watch_digest(self) -> None:
        """从追踪页跳到日报中心并打开「关注简报」。"""
        self._report_view.set_kind("watch", reload=False)
        self._switch_page(PAGE_REPORT)

    # ================================================================== 交互事件
    def _switch_page(self, index: int) -> None:
        if index < 0 or index >= self._stack.count():
            return
        self._stack.setCurrentIndex(index)
        for i, (_label, key) in enumerate(NAV_TABS):
            self._nav_buttons[key].setChecked(i == index)
        if index == PAGE_REPORT:
            self._report_view.reload()
        elif index == PAGE_TRACK:
            self._tracking_view.reload(self._all_events, mark_read=True)
            self._update_nav_badges()
        elif index == PAGE_SOURCES:
            self._sources_page.refresh()

    def _on_category_clicked(self, name: str) -> None:
        self._category = name
        self._apply_filters(reset_page=True)
        self._scroll.verticalScrollBar().setValue(0)

    def _on_level_clicked(self, value: int) -> None:
        self._level_filter = value
        self._apply_filters(reset_page=True)
        self._scroll.verticalScrollBar().setValue(0)

    def _on_sort_changed(self, index: int) -> None:
        if 0 <= index < len(SORT_OPTIONS):
            self._sort_mode = SORT_OPTIONS[index][1]
            self._apply_filters(reset_page=True)

    def _apply_search(self) -> None:
        self._search_text = self._search.text().strip()
        if self._search_text and self._stack.currentIndex() != PAGE_FEED:
            self._switch_page(PAGE_FEED)
        self._apply_filters(reset_page=True)

    def _open_detail(self, event_key: str) -> None:
        ev = next((e for e in self._all_events if e.key == event_key), None)
        if ev is None:
            return
        dlg = DetailDialog(ev, self.ctx, self)
        dlg.exec()
        if dlg.watch_changed:
            self.reload(keep_shown=True)
            self._update_nav_badges()

    @staticmethod
    def _open_url(url: str) -> None:
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _on_refresh_clicked(self) -> None:
        if self._busy:
            return
        self.scheduler.trigger_now()

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.ctx, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.ctx.rescore()
        except Exception:  # noqa: BLE001
            log.exception("重新评分失败")
        self.reload()
        self._update_footer_stats()
        self._status_label.setText("设置已保存 · 已按新参数重新评分")
        self._refresh_countdown()

    def _open_add_source(self, tab_index: int) -> None:
        dlg = AddSourceDialog(self.ctx, self, initial_tab=tab_index)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._sources_page.refresh()
        if not dlg.added_source_id:
            return
        self._switch_page(PAGE_SOURCES)
        verb = "已添加" if dlg.added_created else "已更新"
        if self._busy:
            self._status_label.setText(f"{verb}订阅源「{dlg.added_source_name}」，本轮结束后生效")
            return
        self._status_label.setText(f"{verb}订阅源「{dlg.added_source_name}」，正在抓取…")
        QTimer.singleShot(80, lambda sid=dlg.added_source_id: self.scheduler.trigger_now([sid]))

    def _on_sources_changed(self) -> None:
        self.reload()
        self._update_footer_stats()

    # ================================================================== 调度回调
    def _on_cycle_started(self, source_ids) -> None:
        self._busy = True
        count = len(source_ids) if source_ids else len(self.ctx.pipeline.enabled_sources())
        self._progress.setVisible(True)
        self._progress.setRange(0, 0)
        self._refresh_btn.setEnabled(False)
        self._refresh_btn.setText("抓取中…")
        self._dot.setStyleSheet(f"color: {COLORS['accent']}; font-size: 11px;")
        self._status_label.setText(f"正在抓取 {count} 个新闻源…")
        self._countdown_label.setText("")
        if not self._all_events:
            self._rebuild_cards()

    def _on_cycle_finished(self, report) -> None:
        self._busy = False
        self._last_report = report
        self._progress.setVisible(False)
        self._refresh_btn.setEnabled(True)
        self._refresh_btn.setText("立即刷新")

        if report.failed_count == 0:
            self._dot.setStyleSheet(f"color: {COLORS['green']}; font-size: 11px;")
        else:
            self._dot.setStyleSheet(f"color: {COLORS['orange']}; font-size: 11px;")
        self._status_label.setText(
            f"更新完成 · 新增 {report.new_count} 条 · {format_clock(report.finished_at)}"
        )
        self._status_label.setToolTip(
            f"本轮收到 {report.total_received} 条，用时 {report.duration_s:.1f} 秒，"
            f"成功 {report.ok_count} 个源，失败 {report.failed_count} 个源"
        )
        self.reload(keep_shown=False)
        self._update_footer_stats()
        self._refresh_countdown()
        alerts = list(getattr(report, "alerts", []) or [])
        if alerts:
            self._status_label.setText(
                f"更新完成 · 新增 {report.new_count} 条 · 新提醒 {len(alerts)} 条 · {format_clock(report.finished_at)}"
            )
        self._handle_alerts(alerts)

    def _on_cycle_failed(self, message: str) -> None:
        self._busy = False
        self._progress.setVisible(False)
        self._refresh_btn.setEnabled(True)
        self._refresh_btn.setText("立即刷新")
        self._dot.setStyleSheet(f"color: {COLORS['red']}; font-size: 11px;")
        short = message if len(message) <= 48 else message[:48] + "…"
        self._status_label.setText(f"抓取异常：{short}")
        self._status_label.setToolTip(message)
        log.error("抓取异常：%s", message)

    def _on_countdown(self, seconds: int) -> None:
        if self._busy:
            return
        if seconds < 0:
            self._countdown_label.setText("")
        else:
            self._countdown_label.setText(f"下一轮 {format_mmss(seconds)}")

    def _refresh_countdown(self) -> None:
        try:
            seconds = self.ctx.pipeline.seconds_to_next_due(time.time())
        except Exception:  # noqa: BLE001
            seconds = None
        if self._busy or seconds is None:
            self._countdown_label.setText("")
        else:
            self._countdown_label.setText(f"下一轮 {format_mmss(seconds)}")

    # ================================================================== 底部状态
    def _update_footer_stats(self) -> None:
        try:
            stats = self.ctx.repo.stats()
        except Exception:  # noqa: BLE001
            stats = {"total": 0, "new_24h": 0, "last_run_at": None}
        self._footer_stats.setText(
            f"窗口内 {len(self._all_items)} 条 → 合并为 {len(self._all_events)} 个事件 · "
            f"库内 {stats['total']} 条 · 24h 新增 {stats['new_24h']} 条"
        )
        last = stats.get("last_run_at")
        self._footer_last.setText(f"上次更新 {format_clock(last) if last else '—'}")
        self._update_source_health()

    def _update_source_health(self) -> None:
        enabled = [s for s in self.ctx.sources.sources if s.enabled]
        runs = self.ctx.repo.get_source_runs()
        ok = 0
        failures: list[str] = []
        for s in enabled:
            run = runs.get(s.id) or {}
            if not run.get("last_run_at"):
                failures.append(f"{s.name}：尚未抓取")
            elif run.get("ok"):
                ok += 1
            else:
                failures.append(f"{s.name}：{run.get('error') or '未知错误'}")
        text = f"源 {ok}/{len(enabled)} 正常"
        if failures:
            text += f" · {len(failures)} 个异常"
        self._footer_sources.setText(text)
        self._footer_sources.setToolTip("\n".join(failures) if failures else "所有启用的新闻源工作正常")
        if ok == len(enabled) and len(enabled) > 0:
            self._footer_sources.setStyleSheet("color: #6FCF9E; font-size: 12px;")
        elif ok > 0:
            self._footer_sources.setStyleSheet(f"color: {COLORS['orange']}; font-size: 12px;")
        else:
            self._footer_sources.setStyleSheet(f"color: {COLORS['red']}; font-size: 12px;")

    # ================================================================== 关闭
    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self.scheduler.stop()
        except Exception:  # noqa: BLE001
            log.exception("停止调度器失败")
        try:
            self.ctx.settings.data["window"] = {"width": self.width(), "height": self.height()}
            self.ctx.settings.save()
        except Exception:  # noqa: BLE001
            log.exception("保存窗口尺寸失败")
        super().closeEvent(event)