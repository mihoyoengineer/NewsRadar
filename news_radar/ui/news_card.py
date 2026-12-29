"""事件卡片：同一事件的多平台报道合并为一张卡片。

卡片上：
- 左侧色条 / 徽章 / 标题字号随热度等级（普通/关注/热点/爆点）增强；
- 逐一列出报道该事件的全部平台（主导平台金色，其余蓝色）；
- “N 平台火爆”徽章显示共有多少平台同时报道。
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..models import HighlightLevel, NewsEvent, format_count
from ..processing.scorer import SIGNAL_KEYS, SIGNAL_LABELS
from ..util import format_relative
from .theme import COLORS, category_style, level_style
from .widgets import ClickableFrame, FlowLayout, ScoreBar, make_chip


class EventCard(ClickableFrame):
    """一张事件卡片。整卡可点击（查看详情），“原文 ↗”按钮打开代表报道链接。"""

    open_requested = Signal(str)

    def __init__(self, event: NewsEvent, parent=None):
        super().__init__(parent)
        self.news_event = event
        self._level = int(event.level_enum)
        self._st = level_style(self._level)
        self.setObjectName("NewsCard")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setStyleSheet(
            f"""
            QFrame#NewsCard {{
                background-color: {self._st['bg']};
                border: 1px solid {self._st['border']};
                border-radius: {self._st['radius']}px;
            }}
            QFrame#NewsCard:hover {{
                background-color: {self._st['hover']};
                border: 1px solid {self._st['border_hover']};
            }}
            """
        )
        self._build()
        self.setToolTip(self._tooltip_text())

    # ------------------------------------------------------------------ 构建界面
    def _build(self) -> None:
        ev = self.news_event
        st = self._st
        lvl = self._level

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 左侧强调色条：等级越高越粗，爆点为红橙渐变
        bar = QFrame(self)
        bar.setFixedWidth(st["bar_width"])
        bar.setStyleSheet(
            f"background: {st['bar']}; border: none; "
            f"border-top-left-radius: {st['radius']}px; border-bottom-left-radius: {st['radius']}px;"
        )
        outer.addWidget(bar)

        body = QVBoxLayout()
        body.setContentsMargins(st["pad_h"], st["pad_v"], st["pad_h"], st["pad_v"])
        body.setSpacing(st["gap"])
        outer.addLayout(body, 1)

        # ---------------- 头部信息行 ----------------
        head = QHBoxLayout()
        head.setSpacing(7)

        if lvl >= int(HighlightLevel.NOTABLE):
            badge_text = ("● " if lvl == int(HighlightLevel.BREAKING) else "") + st["name"]
            head.addWidget(make_chip(
                badge_text, st["badge_fg"], st["badge_bg"], border=st["badge_border"],
                size=12 if lvl == int(HighlightLevel.BREAKING) else 11,
                weight=700, padding="2px 9px", radius=9,
            ))

        cat = category_style(ev.category)
        head.addWidget(make_chip(ev.category, cat["fg"], cat["bg"], padding="2px 8px", weight=600))

        if ev.platform_count >= 2:
            head.addWidget(make_chip(
                f"{ev.platform_count} 平台火爆", "#FFD08A", "#4A2D10", border="#8A5A20",
                padding="2px 9px", weight=700, radius=9,
            ))

        head.addStretch(1)

        if ev.views_total:
            views_text = f"全平台热度 {format_count(ev.views_total)}" if ev.platform_count >= 2 else f"热度 {format_count(ev.views_max)}"
            views = QLabel(views_text)
            views.setStyleSheet(f"color: {st['score_fg']}; font-size: 12px; font-weight: 700;")
            head.addWidget(views)

        when = QLabel(format_relative(ev.activity_at, time.time()))
        when.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        head.addWidget(when)
        body.addLayout(head)

        # ---------------- 标题 ----------------
        title = QLabel(ev.title)
        title.setWordWrap(True)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setStyleSheet(
            f"color: {COLORS['text']}; font-size: {st['title_px']}px; "
            f"font-weight: {st['title_weight']}; background: transparent;"
        )
        body.addWidget(title)

        # ---------------- 摘要 ----------------
        if ev.summary:
            text = ev.summary
            limit = st["summary_chars"]
            if len(text) > limit:
                text = text[:limit].rstrip("，。；：、,.;: ") + "…"
            summary = QLabel(text)
            summary.setWordWrap(True)
            summary.setTextFormat(Qt.TextFormat.PlainText)
            summary.setStyleSheet(
                f"color: {st['summary_fg']}; font-size: 13px; background: transparent;"
            )
            body.addWidget(summary)

        # ---------------- 报道平台（全部一一列出，自动换行） ----------------
        plat_wrap = QWidget()
        plat_wrap.setStyleSheet("background: transparent;")
        flow = FlowLayout(plat_wrap, margin=0, h_spacing=6, v_spacing=5)
        prefix = QLabel("报道平台")
        prefix.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
        flow.addWidget(prefix)
        for idx, pname in enumerate(ev.platforms):
            if idx == 0:
                flow.addWidget(make_chip(
                    pname, "#FFD9A0", "#3A2713", border="#6E4A1F",
                    padding="1px 8px", weight=600, radius=8, size=11,
                ))
            else:
                flow.addWidget(make_chip(
                    pname, "#B8D0FF", "#1B2C4D", border="#2B4573",
                    padding="1px 8px", weight=500, radius=8, size=11,
                ))
        body.addWidget(plat_wrap)

        # ---------------- 底部信息行 ----------------
        foot = QHBoxLayout()
        foot.setSpacing(6)

        for term in ev.hot_terms[:3]:
            foot.addWidget(make_chip(
                f"#{term}",
                "#FFC182" if lvl >= 2 else "#B9A27C",
                "#3D2712" if lvl >= 2 else "#262218",
                padding="1px 7px", weight=500, radius=7, size=11,
            ))

        foot.addStretch(1)

        score = QLabel(f"热度 {ev.score:.0f}")
        score.setStyleSheet(f"color: {st['score_fg']}; font-size: {st['score_px']}px; font-weight: 700;")
        foot.addWidget(score)

        foot.addWidget(ScoreBar(ev.score, st["score_bar"]))

        if ev.url:
            link = QPushButton("原文 ↗")
            link.setObjectName("LinkButton")
            link.setCursor(Qt.CursorShape.PointingHandCursor)
            link.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            link.setFixedHeight(24)
            link.setStyleSheet("padding: 0px 4px; font-size: 12px;")
            link.clicked.connect(lambda: self.open_requested.emit(ev.url))
            foot.addWidget(link)

        body.addLayout(foot)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

    # ------------------------------------------------------------------ 提示信息
    def _tooltip_text(self) -> str:
        ev = self.news_event
        lines = [f"综合热度 {ev.score:.1f} / 100（{ev.level_enum.label}）"]
        breakdown = ev.breakdown or {}
        for key in SIGNAL_KEYS:
            data = breakdown.get(key) or {}
            if data.get("value") is None:
                lines.append(f"· {SIGNAL_LABELS[key]}：无数据（权重已分摊到其它项）")
            else:
                lines.append(f"· {SIGNAL_LABELS[key]}：{data.get('points', 0):.1f} 分")
        lines.append(f"· 共 {ev.platform_count} 个平台报道：" + "、".join(ev.platforms))
        lines.append("点击卡片查看各平台报道与详情")
        return "\n".join(lines)