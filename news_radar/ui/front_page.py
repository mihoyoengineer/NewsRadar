"""头版：全平台、全内容的综合榜单发布界面。

设计思路（区别于资讯流卡片）：
- 仿报纸头版：金色报头 + 日期期号 + “号外·爆点”印章；
- 头版头条：最高热度事件的大标题、摘要、全部报道平台与综合热度；
- 右侧「综合榜 TOP 10」：跨平台跨类别的总榜单，可点击查看详情；
- 「要闻精选」双栏卡片 + 底部「板块热度」「平台贡献榜」；
- 整体采用金 / 暗红 / 墨蓝的“报纸印刷”配色，暗色底上做视觉区分。
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..models import Category, HighlightLevel, NewsEvent, format_count
from ..reporting import WEEKDAYS
from ..util import format_relative
from .theme import COLORS, category_style, level_style, make_app_icon
from .widgets import ClickableFrame, FlowLayout, MeterBar, ScoreBar, clear_layout, make_chip

GOLD = "#E8C27A"
GOLD_DIM = "#A68B5B"
GOLD_BORDER = "#5C4A28"
CRIMSON = "#C8413F"
PAPER_TEXT = "#F2E7D5"


class FrontPageView(QWidget):
    event_clicked = Signal(str)
    open_url = Signal(str)
    refresh_requested = Signal()
    goto_feed_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._events: list[NewsEvent] = []
        self._trend_map: dict[str, dict] = {}
        self._new_keys: set[str] = set()
        self._build_skeleton()

    # ------------------------------------------------------------------ 骨架
    def _build_skeleton(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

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
        self._col = QVBoxLayout(column)
        self._col.setContentsMargins(24, 16, 24, 26)
        self._col.setSpacing(14)
        self._col.addStretch(1)
        h.addWidget(column, 12)
        h.addStretch(1)

        self._scroll.setWidget(body)
        root.addWidget(self._scroll)

    def _add(self, widget: QWidget) -> None:
        self._col.insertWidget(self._col.count() - 1, widget)

    # ------------------------------------------------------------------ 数据
    def set_events(self, events: list[NewsEvent], trend_map: dict[str, dict] | None = None,
                   new_keys: list[str] | set[str] | None = None) -> None:
        self._events = list(events)
        self._trend_map = dict(trend_map or {})
        self._new_keys = set(new_keys or [])
        self.setUpdatesEnabled(False)
        try:
            clear_layout(self._col, keep_last=1)
            if not self._events:
                self._add(self._build_empty_state())
            else:
                self._add(self._build_masthead())
                self._add(self._build_hero_row())
                self._add(self._build_momentum_strip())
                briefs = self._build_brief_grid()
                if briefs is not None:
                    self._add(briefs)
                self._add(self._build_bottom_panels())
        finally:
            self.setUpdatesEnabled(True)
        self._scroll.verticalScrollBar().setValue(0)

    # ------------------------------------------------------------------ 报头
    def _build_masthead(self) -> QWidget:
        now = datetime.now()
        date_label = f"{now.year}年{now.month}月{now.day}日 {WEEKDAYS[now.weekday()]}"
        platforms = {p for ev in self._events for p in ev.platforms}
        breaking = sum(1 for ev in self._events if ev.level >= int(HighlightLevel.BREAKING))
        hot = sum(1 for ev in self._events if ev.level == int(HighlightLevel.HOT))
        rising = sum(
            1 for ev in self._events
            if (self._trend_map.get(ev.key) or {}).get("state") in ("rising", "surge")
        )
        new_count = len(self._new_keys & {ev.key for ev in self._events})

        m = QFrame()
        m.setObjectName("Masthead")
        v = QVBoxLayout(m)
        v.setContentsMargins(2, 2, 2, 4)
        v.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(14)

        title = QLabel("热点雷达 · 头版")
        title.setStyleSheet(
            f'color: {GOLD}; font-family: "STZhongsong", "SimSun", "Songti SC", "Microsoft YaHei", serif; '
            "font-size: 31px; font-weight: 800; letter-spacing: 2px; background: transparent;"
        )
        top.addWidget(title)

        sub_box = QVBoxLayout()
        sub_box.setSpacing(2)
        sub1 = QLabel("FRONT PAGE  ·  全平台 · 全内容 · 综合榜")
        sub1.setStyleSheet(f"color: {GOLD_DIM}; font-size: 10px; letter-spacing: 1px; background: transparent;")
        sub2 = QLabel(
            f"{date_label}  ·  本期共 {len(self._events)} 个事件 · 覆盖 {len(platforms)} 个平台 · "
            f"更新 {now:%H:%M}"
            + (f"  ·  升温 {rising}" if rising else "")
            + (f"  ·  新晋 {new_count}" if new_count else "")
        )
        sub2.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px; background: transparent;")
        sub_box.addWidget(sub1)
        sub_box.addWidget(sub2)
        top.addSpacing(4)
        top.addLayout(sub_box)
        top.addStretch(1)

        if hot:
            hot_chip = QLabel(f"热点 {hot}")
            hot_chip.setStyleSheet(
                "color: #FFB25C; border: 1px solid #8A5220; padding: 4px 11px; border-radius: 4px; "
                "font-size: 12px; font-weight: 700; background: #2A1B0E;"
            )
            top.addWidget(hot_chip)
        if breaking:
            stamp = QLabel(f"号外 · 爆点 {breaking}")
            stamp.setStyleSheet(
                f"color: #FFF3E8; background-color: {CRIMSON}; padding: 4px 13px; border-radius: 4px; "
                "font-size: 13px; font-weight: 800; letter-spacing: 2px;"
            )
            top.addWidget(stamp)
        v.addLayout(top)

        # 双线报头分隔
        rule = QFrame()
        rule.setFixedHeight(5)
        rule.setStyleSheet(f"border-top: 2px solid {GOLD}; border-bottom: 1px solid {GOLD_BORDER}; background: transparent;")
        v.addWidget(rule)
        return m

    # ------------------------------------------------------------------ 头条 + 综合榜
    def _build_hero_row(self) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        lead = self._events[0]
        lay.addWidget(self._build_lead_card(lead), 5)
        lay.addWidget(self._build_rank_panel(self._events[:10]), 3)
        return row

    def _build_lead_card(self, ev: NewsEvent) -> QWidget:
        st = level_style(int(ev.level))
        lvl = int(ev.level_enum)
        card = ClickableFrame()
        card.setObjectName("LeadCard")
        card.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        card.clicked.connect(lambda: self.event_clicked.emit(ev.key))

        v = QVBoxLayout(card)
        v.setContentsMargins(24, 18, 24, 18)
        v.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        tag = QLabel("头版头条")
        tag.setStyleSheet(
            f"color: #1A130A; background-color: {GOLD}; padding: 2px 10px; border-radius: 3px; "
            "font-size: 11px; font-weight: 800; letter-spacing: 1px;"
        )
        top.addWidget(tag)
        if lvl >= int(HighlightLevel.NOTABLE):
            badge_text = ("● " if lvl == int(HighlightLevel.BREAKING) else "") + st["name"]
            top.addWidget(make_chip(
                badge_text, st["badge_fg"], st["badge_bg"], border=st["badge_border"],
                size=12, weight=700, padding="2px 9px", radius=8,
            ))
        cat = category_style(ev.category)
        top.addWidget(make_chip(ev.category, cat["fg"], cat["bg"], weight=600, padding="2px 8px"))
        trend = self._trend_map.get(ev.key) or {}
        if trend.get("state") in ("rising", "surge"):
            trend_text = str(trend.get("label") or "正在升温")
            top.addWidget(make_chip(
                f"↑ {trend_text}", "#FFE0B8", "#4A2414", border="#8A4A24",
                size=11, weight=700, padding="2px 9px", radius=8,
            ))
        if ev.key in self._new_keys:
            top.addWidget(make_chip(
                "新晋上榜", "#1B1608", "#E8C27A", border="#F3D69A",
                size=11, weight=800, padding="2px 9px", radius=8,
            ))
        if ev.platform_count >= 2:
            top.addWidget(make_chip(
                f"{ev.platform_count} 平台火爆", "#FFD08A", "#4A2D10", border="#8A5A20",
                size=12, weight=700, padding="2px 10px", radius=8,
            ))
        top.addStretch(1)
        when = QLabel(format_relative(ev.activity_at, datetime.now().timestamp()))
        when.setStyleSheet(f"color: {GOLD_DIM}; font-size: 12px; background: transparent;")
        top.addWidget(when)
        v.addLayout(top)

        title = QLabel(ev.title)
        title.setWordWrap(True)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setStyleSheet(
            f"color: {PAPER_TEXT}; font-family: \"STZhongsong\", \"SimSun\", \"Microsoft YaHei\", serif; "
            f"font-size: 28px; font-weight: 800; background: transparent;"
        )
        v.addWidget(title)

        if ev.summary:
            summary = QLabel(ev.summary)
            summary.setWordWrap(True)
            summary.setTextFormat(Qt.TextFormat.PlainText)
            summary.setStyleSheet("color: #C9BBA8; font-size: 14px; background: transparent;")
            v.addWidget(summary)

        # 全部报道平台
        plat_wrap = QWidget()
        plat_wrap.setStyleSheet("background: transparent;")
        flow = FlowLayout(plat_wrap, margin=0, h_spacing=6, v_spacing=5)
        prefix = QLabel("报道平台")
        prefix.setStyleSheet(f"color: {GOLD_DIM}; font-size: 11px; background: transparent;")
        flow.addWidget(prefix)
        for idx, pname in enumerate(ev.platforms):
            if idx == 0:
                flow.addWidget(make_chip(
                    pname, "#FFD9A0", "#3A2713", border="#6E4A1F",
                    padding="1px 8px", weight=600, radius=8, size=11,
                ))
            else:
                flow.addWidget(make_chip(
                    pname, "#D9C6A5", "#2A2418", border="#4A3D25",
                    padding="1px 8px", weight=500, radius=8, size=11,
                ))
        v.addWidget(plat_wrap)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        score = QLabel(f"{ev.score:.1f}")
        score.setStyleSheet(f"color: {st['score_fg']}; font-size: 34px; font-weight: 800; background: transparent;")
        foot.addWidget(score)
        unit = QLabel("/ 100 综合热度")
        unit.setStyleSheet(f"color: {GOLD_DIM}; font-size: 12px; background: transparent;")
        foot.addWidget(unit)
        foot.addSpacing(4)
        foot.addWidget(ScoreBar(ev.score, st["score_bar"], width=110, height=8))
        if ev.views_total:
            views = QLabel(f"全平台热度 {format_count(ev.views_total)}")
            views.setStyleSheet(f"color: {GOLD_DIM}; font-size: 12px; background: transparent;")
            foot.addSpacing(8)
            foot.addWidget(views)
        foot.addStretch(1)

        detail_btn = QPushButton("查看详情")
        detail_btn.setObjectName("PrimaryButton")
        detail_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        detail_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        detail_btn.setFixedHeight(32)
        detail_btn.clicked.connect(lambda: self.event_clicked.emit(ev.key))
        foot.addWidget(detail_btn)

        if ev.url:
            open_btn = QPushButton("打开原文 ↗")
            open_btn.setObjectName("GhostButton")
            open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            open_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            open_btn.setFixedHeight(32)
            open_btn.clicked.connect(lambda: self.open_url.emit(ev.url))
            foot.addWidget(open_btn)
        v.addLayout(foot)
        return card

    def _build_rank_panel(self, events: list[NewsEvent]) -> QWidget:
        panel = QFrame()
        panel.setObjectName("RankPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(14, 13, 14, 10)
        v.setSpacing(2)

        head = QHBoxLayout()
        title = QLabel("综合榜 TOP 10")
        title.setStyleSheet(f"color: {GOLD}; font-size: 15px; font-weight: 800; letter-spacing: 1px; background: transparent;")
        head.addWidget(title)
        head.addStretch(1)
        hint = QLabel("全平台 · 全内容")
        hint.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
        head.addWidget(hint)
        v.addLayout(head)

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {GOLD_BORDER};")
        v.addWidget(line)
        v.addSpacing(4)

        rank_colors = {0: "#FFD166", 1: "#C9D3E6", 2: "#D79A6A"}
        for i, ev in enumerate(events):
            row = ClickableFrame()
            row.setObjectName("RankRow")
            row.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
            row.setToolTip(f"{ev.title}\n{ev.platform_count} 个平台火爆 · {ev.category} · 综合热度 {ev.score:.1f}")
            row.clicked.connect(lambda key=ev.key: self.event_clicked.emit(key))
            h = QHBoxLayout(row)
            h.setContentsMargins(6, 5, 6, 5)
            h.setSpacing(8)

            num = QLabel(f"{i + 1:02d}")
            num.setFixedWidth(26)
            num.setStyleSheet(
                f"color: {rank_colors.get(i, '#5C6880')}; font-size: 15px; font-weight: 800; background: transparent;"
            )
            h.addWidget(num)

            col = QVBoxLayout()
            col.setSpacing(0)
            fm = row.fontMetrics()
            short_title = fm.elidedText(ev.title, Qt.TextElideMode.ElideRight, 236)
            t = QLabel(short_title)
            t.setTextFormat(Qt.TextFormat.PlainText)
            t.setStyleSheet("color: #E2E8F3; font-size: 13px; font-weight: 600; background: transparent;")
            col.addWidget(t)
            sub_bits = [f"{ev.platform_count} 平台 · {ev.category}"]
            trend = self._trend_map.get(ev.key) or {}
            if trend.get("state") in ("rising", "surge"):
                sub_bits.append("↑ " + ("快速升温" if trend.get("state") == "surge" else "升温"))
            if ev.key in self._new_keys:
                sub_bits.append("新晋上榜")
            sub = QLabel(" · ".join(sub_bits))
            sub.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
            col.addWidget(sub)
            h.addLayout(col, 1)

            st = level_style(int(ev.level))
            sc = QLabel(f"{ev.score:.0f}")
            sc.setStyleSheet(f"color: {st['score_fg']}; font-size: 14px; font-weight: 800; background: transparent;")
            h.addWidget(sc)
            v.addWidget(row)
        v.addStretch(1)
        return panel

    # ------------------------------------------------------------------ 热点动向
    def _build_momentum_strip(self) -> QWidget:
        """头版“正在升温 / 新晋上榜”双栏动态条。"""
        rising = [
            ev for ev in self._events
            if (self._trend_map.get(ev.key) or {}).get("state") in ("rising", "surge")
        ][:3]
        new_events = [ev for ev in self._events if ev.key in self._new_keys][:3]
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        lay.addWidget(self._build_momentum_panel(
            "正在升温", "对比近 2 小时热度变化", rising, mode="rising",
            empty_text="暂未发现明显升温事件；积累两轮以上快照后自动识别。",
        ), 1)
        lay.addWidget(self._build_momentum_panel(
            "新晋上榜", "新进入综合榜 TOP 10", new_events, mode="new",
            empty_text="暂无新晋事件；下一轮刷新后若冲进 TOP 10 会出现在这里。",
        ), 1)
        return row

    def _build_momentum_panel(self, title_text: str, hint_text: str, events: list[NewsEvent],
                              mode: str, empty_text: str) -> QWidget:
        panel = QFrame()
        panel.setObjectName("FrontPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 11, 16, 12)
        v.setSpacing(5)

        head = QHBoxLayout()
        head.setSpacing(7)
        accent = "#FF9A3C" if mode == "rising" else GOLD
        bar = QFrame()
        bar.setFixedSize(4, 15)
        bar.setStyleSheet(f"background-color: {accent}; border-radius: 2px;")
        head.addWidget(bar)
        title = QLabel(title_text)
        title.setStyleSheet(f"color: {accent}; font-size: 14px; font-weight: 800; background: transparent;")
        head.addWidget(title)
        hint = QLabel(hint_text)
        hint.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
        head.addWidget(hint)
        head.addStretch(1)
        v.addLayout(head)

        if not events:
            empty = QLabel(empty_text)
            empty.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px; padding: 4px 0 2px 0; background: transparent;")
            v.addWidget(empty)
            return panel

        for ev in events:
            row = ClickableFrame()
            row.setObjectName("RankRow")
            row.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
            row.clicked.connect(lambda key=ev.key: self.event_clicked.emit(key))
            h = QHBoxLayout(row)
            h.setContentsMargins(6, 4, 6, 4)
            h.setSpacing(8)

            mark = QLabel("↑" if mode == "rising" else "新")
            mark.setFixedWidth(16)
            mark.setStyleSheet(
                f"color: {'#FF9A3C' if mode == 'rising' else GOLD}; font-size: 13px; font-weight: 800; background: transparent;"
            )
            h.addWidget(mark)

            col = QVBoxLayout()
            col.setSpacing(0)
            fm = row.fontMetrics()
            short_title = fm.elidedText(ev.title, Qt.TextElideMode.ElideRight, 310)
            t = QLabel(short_title)
            t.setTextFormat(Qt.TextFormat.PlainText)
            t.setStyleSheet("color: #E2E8F3; font-size: 12px; font-weight: 600; background: transparent;")
            col.addWidget(t)
            sub_bits = [f"{ev.score:.1f} 分", f"{ev.platform_count} 平台", ev.category]
            sub = QLabel(" · ".join(sub_bits))
            sub.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
            col.addWidget(sub)
            h.addLayout(col, 1)

            trend = self._trend_map.get(ev.key) or {}
            if mode == "rising" and trend:
                badge = QLabel(str(trend.get("label") or "升温"))
                badge.setStyleSheet("color: #FFB25C; font-size: 11px; font-weight: 700; background: transparent;")
                h.addWidget(badge)
            elif mode == "new":
                badge = QLabel("新晋")
                badge.setStyleSheet(f"color: {GOLD}; font-size: 11px; font-weight: 700; background: transparent;")
                h.addWidget(badge)
            v.addWidget(row)
        return panel

    # ------------------------------------------------------------------ 要闻精选
    def _build_brief_grid(self) -> QWidget | None:
        rest = self._events[1:7]
        if not rest:
            return None
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 2, 0, 0)
        v.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        bar = QFrame()
        bar.setFixedSize(4, 17)
        bar.setStyleSheet(f"background-color: {GOLD}; border-radius: 2px;")
        head.addWidget(bar)
        title = QLabel("要闻精选")
        title.setStyleSheet(f"color: {PAPER_TEXT}; font-size: 17px; font-weight: 800; letter-spacing: 1px;")
        head.addWidget(title)
        hint = QLabel("按综合热度排序 · 点击卡片查看全部平台报道")
        hint.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        head.addWidget(hint)
        head.addStretch(1)
        more = QPushButton("进入资讯流查看全部 →")
        more.setObjectName("LinkButton")
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        more.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        more.clicked.connect(self.goto_feed_requested.emit)
        head.addWidget(more)
        v.addLayout(head)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        for idx, ev in enumerate(rest):
            card = self._build_front_card(idx + 2, ev)
            grid.addWidget(card, idx // 2, idx % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)
        return wrap

    def _build_front_card(self, rank: int, ev: NewsEvent) -> QWidget:
        st = level_style(int(ev.level))
        lvl = int(ev.level_enum)
        card = ClickableFrame()
        card.setObjectName("FrontCard")
        card.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        card.setToolTip(f"{ev.title}\n{ev.platform_count} 个平台火爆 · {ev.category} · 综合热度 {ev.score:.1f}")
        card.clicked.connect(lambda: self.event_clicked.emit(ev.key))

        h = QHBoxLayout(card)
        h.setContentsMargins(14, 12, 14, 12)
        h.setSpacing(12)

        num = QLabel(f"{rank:02d}")
        num.setStyleSheet("color: #44516B; font-size: 24px; font-weight: 800; background: transparent;")
        num.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        num.setFixedWidth(36)
        h.addWidget(num)

        col = QVBoxLayout()
        col.setSpacing(5)

        chips = QHBoxLayout()
        chips.setSpacing(6)
        if lvl >= int(HighlightLevel.NOTABLE):
            chips.addWidget(make_chip(st["name"], st["badge_fg"], st["badge_bg"], border=st["badge_border"],
                                      size=10, weight=700, padding="1px 7px", radius=7))
        cat = category_style(ev.category)
        chips.addWidget(make_chip(ev.category, cat["fg"], cat["bg"], size=10, weight=600, padding="1px 7px", radius=7))
        trend = self._trend_map.get(ev.key) or {}
        if trend.get("state") in ("rising", "surge"):
            chips.addWidget(make_chip(
                "↑ " + ("快升" if trend.get("state") == "surge" else "升温"),
                "#FFE0B8", "#4A2414", border="#8A4A24", size=10, weight=700, padding="1px 6px", radius=7,
            ))
        if ev.key in self._new_keys:
            chips.addWidget(make_chip(
                "新晋上榜", "#1B1608", "#E8C27A", size=10, weight=800, padding="1px 6px", radius=7,
            ))
        chips.addStretch(1)
        sc = QLabel(f"{ev.score:.1f}")
        sc.setStyleSheet(f"color: {st['score_fg']}; font-size: 14px; font-weight: 800; background: transparent;")
        chips.addWidget(sc)
        col.addLayout(chips)

        title = QLabel(ev.title)
        title.setWordWrap(True)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setStyleSheet("color: #E9EDF5; font-size: 15px; font-weight: 700; background: transparent;")
        col.addWidget(title)

        plat_text = f"{ev.platform_count} 平台火爆 · " if ev.platform_count >= 2 else ""
        plat_text += " / ".join(ev.platforms)
        plat = QLabel(plat_text)
        plat.setWordWrap(True)
        plat.setTextFormat(Qt.TextFormat.PlainText)
        plat.setStyleSheet("color: #8FB4F0; font-size: 12px; background: transparent;")
        col.addWidget(plat)

        meta_bits = [f"更新 {format_relative(ev.activity_at, datetime.now().timestamp())}"]
        if ev.views_total:
            meta_bits.append(f"全平台热度 {format_count(ev.views_total)}")
        meta = QLabel(" · ".join(meta_bits))
        meta.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
        col.addWidget(meta)

        h.addLayout(col, 1)
        return card

    # ------------------------------------------------------------------ 底部统计面板
    def _build_bottom_panels(self) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        lay.addWidget(self._build_category_panel(), 1)
        lay.addWidget(self._build_platform_panel(), 1)
        return row

    def _build_category_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("FrontPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 13, 16, 14)
        v.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("板块热度")
        title.setStyleSheet(f"color: {GOLD}; font-size: 14px; font-weight: 800; background: transparent;")
        head.addWidget(title)
        head.addStretch(1)
        hint = QLabel("事件数")
        hint.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px;")
        head.addWidget(hint)
        v.addLayout(head)

        counts = {c: 0 for c in Category.values()}
        for ev in self._events:
            counts[ev.category] = counts.get(ev.category, 0) + 1
        max_count = max(counts.values()) if counts else 0
        total = len(self._events) or 1

        # 多板块：两列网格展示，避免单列过长与右侧平台榜失衡
        cats = list(Category.values())
        half = (len(cats) + 1) // 2
        grid = QHBoxLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(20)
        for column in (cats[:half], cats[half:]):
            col = QVBoxLayout()
            col.setSpacing(8)
            for cat in column:
                cnt = counts.get(cat, 0)
                st = category_style(cat)
                r = QHBoxLayout()
                r.setSpacing(8)
                name = QLabel(cat)
                name.setFixedWidth(56)
                name.setStyleSheet(f"color: {st['fg']}; font-size: 12px; font-weight: 600; background: transparent;")
                r.addWidget(name)
                bar = MeterBar(cnt / max_count if max_count else 0.0, st["fg"])
                r.addWidget(bar, 1)
                num = QLabel(f"{cnt}")
                num.setFixedWidth(30)
                num.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                num.setStyleSheet("color: #D5DDEC; font-size: 12px; font-weight: 700; background: transparent;")
                r.addWidget(num)
                pct = QLabel(f"{cnt / total * 100:.0f}%")
                pct.setFixedWidth(32)
                pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                pct.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
                r.addWidget(pct)
                col.addLayout(r)
            grid.addLayout(col, 1)
        v.addLayout(grid)
        return panel

    def _build_platform_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("FrontPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 13, 16, 14)
        v.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("平台贡献榜")
        title.setStyleSheet(f"color: {GOLD}; font-size: 14px; font-weight: 800; background: transparent;")
        head.addWidget(title)
        head.addStretch(1)
        hint = QLabel("上榜事件数（前 6）")
        hint.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px;")
        head.addWidget(hint)
        v.addLayout(head)

        counts: dict[str, int] = {}
        for ev in self._events:
            for p in ev.platforms:
                counts[p] = counts.get(p, 0) + 1
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]
        max_count = top[0][1] if top else 0

        for idx, (pname, cnt) in enumerate(top):
            r = QHBoxLayout()
            r.setSpacing(8)
            rank = QLabel(f"{idx + 1}")
            rank.setFixedWidth(14)
            rank.setStyleSheet(f"color: {GOLD_DIM if idx >= 3 else GOLD}; font-size: 12px; font-weight: 800; background: transparent;")
            r.addWidget(rank)
            name = QLabel(pname)
            name.setFixedWidth(132)
            name.setToolTip(pname)
            name.setStyleSheet("color: #D5DDEC; font-size: 12px; background: transparent;")
            r.addWidget(name)
            bar = MeterBar(cnt / max_count if max_count else 0.0, "#4D8DFF")
            r.addWidget(bar, 1)
            num = QLabel(f"{cnt}")
            num.setFixedWidth(34)
            num.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            num.setStyleSheet("color: #9CC2FF; font-size: 12px; font-weight: 700; background: transparent;")
            r.addWidget(num)
            v.addLayout(r)
        return panel

    # ------------------------------------------------------------------ 空状态
    def _build_empty_state(self) -> QWidget:
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 90, 0, 90)
        lay.setSpacing(12)
        lay.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        icon = QLabel()
        icon.setPixmap(make_app_icon(128).pixmap(96, 96))
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(icon)

        t = QLabel("头版正在排版中…")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t.setStyleSheet(f"color: {GOLD}; font-size: 20px; font-weight: 700;")
        lay.addWidget(t)

        d = QLabel("首轮抓取完成后，这里会出现全平台综合榜与头版头条。")
        d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        d.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 13px;")
        lay.addWidget(d)

        btn = QPushButton("立即刷新")
        btn.setObjectName("PrimaryButton")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self.refresh_requested.emit)
        lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
        return wrap