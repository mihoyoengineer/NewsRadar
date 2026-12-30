"""事件详情弹窗：完整摘要、逐一列出所有报道平台、热度构成拆解、命中热词。"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..models import HighlightLevel, NewsEvent, format_count
from ..processing.scorer import SIGNAL_KEYS, SIGNAL_LABELS
from ..tracking import build_timeline
from ..util import format_clock
from .theme import COLORS, category_style, level_style
from .widgets import MeterBar, Sparkline, make_chip

SIGNAL_COLORS = {
    "recency": "#4D8DFF",
    "views": "#FF9A3C",
    "source": "#9D7BFF",
    "hot_terms": "#FFC857",
    "cross_source": "#3DDC97",
}


class DetailDialog(QDialog):
    def __init__(self, event: NewsEvent, ctx, parent=None):
        super().__init__(parent)
        self.news_event = event
        self.ctx = ctx
        self.watch_changed = False
        self._track_id: str | None = None
        self._watching = False
        self.setWindowTitle("事件详情 · 热点雷达")
        self.resize(840, 780)
        self.setModal(True)
        self._build()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        ev = self.news_event
        lvl = int(ev.level_enum)
        st = level_style(lvl)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        scroll = QScrollArea()
        scroll.setObjectName("ScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("ScrollBody")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(28, 22, 28, 16)
        lay.setSpacing(12)

        # ---- 顶部标签行
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(make_chip(
            ("● " if lvl == int(HighlightLevel.BREAKING) else "") + st["name"],
            st["badge_fg"], st["badge_bg"], border=st["badge_border"], size=12, weight=700, padding="2px 10px", radius=9,
        ))
        cat = category_style(ev.category)
        top.addWidget(make_chip(ev.category, cat["fg"], cat["bg"], weight=600))
        if ev.platform_count >= 2:
            top.addWidget(make_chip(
                f"{ev.platform_count} 平台火爆", "#FFD08A", "#4A2D10", border="#8A5A20",
                size=12, weight=700, padding="2px 10px", radius=9,
            ))
        top.addStretch(1)
        if ev.views_total:
            views = QLabel(f"全平台热度 {format_count(ev.views_total)}")
            views.setStyleSheet(f"color: {st['score_fg']}; font-size: 12px; font-weight: 700;")
            top.addWidget(views)
        lay.addLayout(top)

        # ---- 标题
        title = QLabel(ev.title)
        title.setWordWrap(True)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title.setStyleSheet(f"color: {COLORS['text']}; font-size: 22px; font-weight: 700;")
        lay.addWidget(title)

        # ---- 元信息
        lead = ev.lead
        when_prefix = "最近上榜" if lead.is_board else "发布时间"
        meta_bits = [
            f"主导来源 {lead.source_name}",
            f"{when_prefix} {format_clock(lead.activity_at if lead.is_board else (lead.published_at or lead.first_seen_at))}",
            f"共 {ev.platform_count} 个平台 · {len(ev.members)} 条报道",
        ]
        meta = QLabel(" · ".join(meta_bits))
        meta.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        lay.addWidget(meta)

        # ---- 摘要
        if ev.summary:
            summary = QLabel(ev.summary)
            summary.setWordWrap(True)
            summary.setTextFormat(Qt.TextFormat.PlainText)
            summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            summary.setStyleSheet("color: #BAC5D8; font-size: 14px; line-height: 150%;")
            lay.addWidget(summary)

        # ---- 热度趋势（每次刷新自动记录的快照）
        trend_widget = self._build_trend_section()
        if trend_widget is not None:
            lay.addWidget(trend_widget)

        # ---- 事件时间线（首发 → 扩散 → 峰值 → 最新进展）
        lay.addWidget(self._build_timeline_section())

        # ---- 全平台报道列表
        sec_plat = QHBoxLayout()
        sec_plat.setSpacing(8)
        sp_title = QLabel("全平台报道")
        sp_title.setObjectName("SectionTitle")
        sec_plat.addWidget(sp_title)
        sp_note = QLabel("同一事件由多平台报道自动合并；点击右侧按钮可打开各平台原文")
        sp_note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px;")
        sec_plat.addWidget(sp_note)
        sec_plat.addStretch(1)
        lay.addLayout(sec_plat)

        # 按平台归并（同一平台可能有多条，取分数最高的一条为主，其余计入“另 N 条”）
        groups: dict[str, list] = {}
        for m in ev.members:
            pid = m.source_id or m.source_name or m.id
            groups.setdefault(pid, []).append(m)
        ordered_pids = [pid for pid in ev.platform_ids if pid in groups] + [pid for pid in groups if pid not in ev.platform_ids]

        for idx, pid in enumerate(ordered_pids):
            members = sorted(groups[pid], key=lambda m: (m.score, m.activity_at or 0.0), reverse=True)
            primary = members[0]
            row_frame = QFrame()
            row_frame.setObjectName("PlatformRow")
            row = QHBoxLayout(row_frame)
            row.setContentsMargins(12, 7, 8, 7)
            row.setSpacing(8)

            is_lead = idx == 0
            name_lab = QLabel(primary.source_name or pid)
            name_lab.setStyleSheet(
                f"color: {'#FFD9A0' if is_lead else '#DCE6F8'}; font-size: 13px; font-weight: 700; background: transparent;"
            )
            name_lab.setMinimumWidth(118)
            row.addWidget(name_lab)

            if is_lead:
                row.addWidget(make_chip("主导来源", "#FFD9A0", "#3A2713", border="#6E4A1F",
                                        size=10, weight=600, padding="1px 6px", radius=6))

            bits: list[str] = []
            if primary.rank:
                bits.append(f"榜第 {primary.rank} 位")
            if primary.views is not None:
                bits.append(f"热度值 {format_count(primary.views)}")
            bits.append(f"综合 {primary.score:.1f} 分")
            if len(members) > 1:
                bits.append(f"另 {len(members) - 1} 条")
            metric_lab = QLabel(" · ".join(bits))
            metric_lab.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px; background: transparent;")
            row.addWidget(metric_lab)

            if primary.title and primary.title != ev.title:
                t_lab = QLabel(primary.title)
                t_lab.setTextFormat(Qt.TextFormat.PlainText)
                t_lab.setToolTip(primary.title)
                t_lab.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px; background: transparent;")
                t_lab.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                # 过长标题截断显示，避免挤压右侧按钮
                fm = t_lab.fontMetrics()
                t_lab.setText(fm.elidedText(primary.title, Qt.TextElideMode.ElideRight, 230))
                row.addWidget(t_lab)
            row.addStretch(1)

            if primary.url:
                open_btn = QPushButton("打开 ↗")
                open_btn.setObjectName("LinkButton")
                open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                open_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                open_btn.setFixedHeight(24)
                open_btn.setStyleSheet("padding: 0px 4px; font-size: 12px; background: transparent;")
                open_btn.clicked.connect(lambda _checked=False, url=primary.url: QDesktopServices.openUrl(QUrl(url)))
                row.addWidget(open_btn)

            lay.addWidget(row_frame)

        # ---- 热度构成
        panel = QFrame()
        panel.setObjectName("Panel")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(18, 14, 18, 14)
        pv.setSpacing(9)

        pv_head = QHBoxLayout()
        sec = QLabel("热度构成")
        sec.setObjectName("SectionTitle")
        pv_head.addWidget(sec)
        pv_head.addStretch(1)
        score_big = QLabel(f"{ev.score:.1f}")
        score_big.setStyleSheet(f"color: {st['score_fg']}; font-size: 26px; font-weight: 800;")
        pv_head.addWidget(score_big)
        unit = QLabel("/ 100")
        unit.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px; padding-top: 8px;")
        pv_head.addWidget(unit)
        pv.addLayout(pv_head)

        breakdown = ev.breakdown or {}
        for key in SIGNAL_KEYS:
            data = breakdown.get(key) or {}
            row = QHBoxLayout()
            row.setSpacing(10)

            name = QLabel(SIGNAL_LABELS[key])
            name.setFixedWidth(92)
            name.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
            row.addWidget(name)

            value = data.get("value")
            row.addWidget(MeterBar(value, SIGNAL_COLORS[key]), 1)

            points = QLabel("无数据" if value is None else f"{data.get('points', 0.0):.1f} 分")
            points.setFixedWidth(72)
            points.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            points.setStyleSheet(
                f"color: {COLORS['text_faint'] if value is None else '#D5DDEC'}; font-size: 12px; "
                f"font-weight: {500 if value is None else 600};"
            )
            row.addWidget(points)

            weight = data.get("weight") or 0.0
            tip = "该来源没有此项指标，权重已按比例分摊到其它信号" if value is None else f"归一化权重 {weight * 100:.0f}%"
            for widget in (name, points):
                widget.setToolTip(tip)
            pv.addLayout(row)

        note = QLabel("评分 = 五个信号归一化后加权平均 × 100；没有点击/热度值的来源（如 RSS）该项不参与，权重按比例分摊。")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px;")
        pv.addWidget(note)
        lay.addWidget(panel)

        # ---- 命中热词
        if ev.hot_terms:
            terms_row = QHBoxLayout()
            terms_row.setSpacing(6)
            terms_title = QLabel("命中热词")
            terms_title.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
            terms_row.addWidget(terms_title)
            for term in ev.hot_terms:
                terms_row.addWidget(make_chip(f"#{term}", "#FFC182", "#3D2712", padding="1px 8px", weight=500, radius=7, size=11))
            terms_row.addStretch(1)
            lay.addLayout(terms_row)

        lay.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # ---- 底部按钮
        buttons = QHBoxLayout()
        buttons.setContentsMargins(28, 10, 28, 16)
        self._watch_btn = QPushButton()
        self._watch_btn.setObjectName("GhostButton")
        self._watch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._watch_btn.setToolTip(
            "关注后，当该事件进入全站 TOP 10、跨平台扩散或热度快速上涨时提醒你"
        )
        self._watch_btn.clicked.connect(self._toggle_watch)
        self._refresh_watch_button()
        buttons.addWidget(self._watch_btn)
        buttons.addStretch(1)
        video_btn = QPushButton("🎬 生成视频")
        video_btn.setObjectName("GhostButton")
        video_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        video_btn.setToolTip("把这条事件生成带配音、字幕与卡片画面的短视频（本地导出）")
        video_btn.clicked.connect(self._open_video_studio)
        buttons.addWidget(video_btn)

        open_btn = QPushButton("打开主导来源原文")
        open_btn.setObjectName("PrimaryButton")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.setEnabled(bool(ev.url))
        open_btn.clicked.connect(self._open_url)
        buttons.addWidget(open_btn)

        close_btn = QPushButton("关闭")
        close_btn.setObjectName("GhostButton")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(close_btn)
        root.addLayout(buttons)

    # ------------------------------------------------------------------ 追踪区块
    def _build_trend_section(self) -> QWidget | None:
        tracker = getattr(self.ctx, "tracking", None)
        if tracker is None:
            return None
        trend = tracker.trend_for_event(self.news_event, create=False)
        panel = QFrame()
        panel.setObjectName("Panel")
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(18, 11, 18, 12)
        outer.setSpacing(7)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("热度趋势")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        hint = QLabel("每轮抓取自动记录事件综合热度，判断正在升温还是降温")
        hint.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px;")
        head.addWidget(hint)
        head.addStretch(1)
        outer.addLayout(head)

        snapshot_count = int((trend or {}).get("snapshot_count") or 0)
        if not trend or snapshot_count <= 0:
            empty = QLabel("还没有历史快照。完成下一轮刷新后，这里会出现趋势线和升降判断。")
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
            outer.addWidget(empty)
            return panel

        state = str(trend.get("state") or "new")
        color_map = {
            "surge": "#FF8A4C", "rising": "#FFB25C", "cooling": "#6FA6FF",
            "steady": "#7E8CA6", "new": "#7E8CA6",
        }
        color = color_map.get(state, "#4D8DFF")
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(Sparkline(trend.get("points") or [], color, width=220, height=46))

        right = QVBoxLayout()
        right.setSpacing(2)
        state_lab = QLabel(str(trend.get("label") or "—"))
        state_lab.setStyleSheet(f"color: {color}; font-size: 16px; font-weight: 800;")
        right.addWidget(state_lab)
        latest = float(trend.get("latest") or 0.0)
        peak = float(trend.get("peak") or 0.0)
        if snapshot_count >= 2:
            pct = float(trend.get("delta_pct") or 0.0)
            note_text = f"最新 {latest:.1f} · 峰值 {peak:.1f} · 较上次 {pct:+.1f}% · 已记录 {snapshot_count} 次"
        else:
            note_text = f"最新 {latest:.1f} · 已记录首个快照，下一轮刷新后生成曲线"
        note = QLabel(note_text)
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        right.addWidget(note)
        body.addLayout(right, 1)
        outer.addLayout(body)
        return panel

    def _build_timeline_section(self) -> QWidget:
        tracker = getattr(self.ctx, "tracking", None)
        timeline = tracker.timeline_for(self.news_event) if tracker is not None else build_timeline(self.news_event)
        wrap = QWidget()
        wrap.setStyleSheet("background: transparent;")
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("事件时间线")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        total = len(timeline.entries)
        if total > 1:
            span = timeline.duration_hours
            span_text = f"{max(1, int(round(span * 60)))} 分钟" if span < 1 else f"{span:.1f} 小时"
            meta_text = f"共 {total} 条报道 · 时间跨度 {span_text} · 首发 → 扩散 → 峰值 → 最新进展"
        else:
            meta_text = "同事件仅 1 条报道；多平台跟进后会自动扩展时间线"
        meta = QLabel(meta_text)
        meta.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px;")
        head.addWidget(meta)
        head.addStretch(1)
        v.addLayout(head)

        stage_styles = {
            "首发": ("#FFD166", "#3A2C0E", "#6E541F"),
            "扩散": ("#9CC8FF", "#172B4A", "#2B4B7A"),
            "峰值": ("#FFBC6E", "#4B2C0F", "#80501F"),
            "峰值 · 最新进展": ("#FFD9A0", "#4A2414", "#8A4A24"),
            "最新进展": ("#8CE9C2", "#0F3026", "#1F5C47"),
        }
        for entry in timeline.entries:
            frame = QFrame()
            frame.setObjectName("PlatformRow")
            row = QHBoxLayout(frame)
            row.setContentsMargins(10, 6, 8, 6)
            row.setSpacing(7)
            when = datetime.fromtimestamp(entry.time).strftime("%m-%d %H:%M") if entry.time > 0 else "--"
            time_lab = QLabel(when)
            time_lab.setFixedWidth(80)
            time_lab.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 11px; background: transparent;")
            row.addWidget(time_lab)

            fg, bg, border = stage_styles.get(entry.stage, ("#B8C4DA", "#243044", "#33425E"))
            row.addWidget(make_chip(entry.stage, fg, bg, border=border, size=10, weight=700, padding="1px 7px", radius=7))

            src_lab = QLabel()
            src_lab.setToolTip(entry.source_name)
            src_lab.setFixedWidth(90)
            src_text = src_lab.fontMetrics().elidedText(entry.source_name, Qt.TextElideMode.ElideRight, 88)
            src_lab.setText(src_text)
            src_lab.setStyleSheet("color: #9CC2FF; font-size: 12px; background: transparent;")
            row.addWidget(src_lab)

            t_lab = QLabel(entry.title)
            t_lab.setWordWrap(True)
            t_lab.setTextFormat(Qt.TextFormat.PlainText)
            t_lab.setStyleSheet("color: #D5DDEC; font-size: 12px; background: transparent;")
            t_lab.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            row.addWidget(t_lab, 1)

            sc = QLabel(f"{entry.score:.0f} 分")
            sc.setStyleSheet("color: #E8C27A; font-size: 11px; font-weight: 600; background: transparent;")
            row.addWidget(sc)
            if entry.url:
                open_btn = QPushButton("原文 ↗")
                open_btn.setObjectName("LinkButton")
                open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                open_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                open_btn.setFixedHeight(24)
                open_btn.setStyleSheet("padding: 0px 4px; font-size: 12px; background: transparent;")
                open_btn.clicked.connect(lambda _checked=False, url=entry.url: QDesktopServices.openUrl(QUrl(url)))
                row.addWidget(open_btn)
            v.addWidget(frame)
        return wrap

    def _refresh_watch_button(self) -> None:
        tracker = getattr(self.ctx, "tracking", None)
        if tracker is None:
            self._watch_btn.setEnabled(False)
            self._watch_btn.setText("☆ 关注事件")
            return
        if self._track_id is None:
            self._track_id = tracker.track_id_for_event(self.news_event, create=False)
        self._watching = tracker.is_watching_event(self._track_id)
        if self._watching:
            self._watch_btn.setText("★ 已关注 · 点击取消")
            self._watch_btn.setStyleSheet("color: #FFD08A; border-color: #80501F; background: #2A1B0E;")
        else:
            self._watch_btn.setText("☆ 关注事件")
            self._watch_btn.setStyleSheet("")

    def _toggle_watch(self) -> None:
        tracker = getattr(self.ctx, "tracking", None)
        if tracker is None:
            return
        if self._track_id is None:
            self._track_id = tracker.track_id_for_event(self.news_event, create=True)
        if not self._track_id:
            return
        self._watching = tracker.toggle_event_watch(self._track_id, self.news_event.title)
        self.watch_changed = True
        self._refresh_watch_button()

    def _open_url(self) -> None:
        if self.news_event.url:
            QDesktopServices.openUrl(QUrl(self.news_event.url))

    def _open_video_studio(self) -> None:
        from .video_studio_dialog import VideoStudioDialog

        dlg = VideoStudioDialog(self.ctx, "single", event=self.news_event, parent=self)
        dlg.exec()