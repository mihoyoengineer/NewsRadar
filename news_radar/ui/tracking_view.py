"""事件追踪台：关注规则、提醒中心与正在升温事件。

页面把 v0.6.0 的闭环集中呈现：
发现升温事件 → 点进详情看时间线/趋势 → 关注事件/关键词/板块 → 条件触发后在这里收到提醒。
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..models import Category
from ..util import format_relative
from .theme import COLORS
from .widgets import ClickableFrame, Sparkline, clear_layout, make_chip

KIND_LABELS = {"event": "事件", "keyword": "关键词", "category": "板块"}
KIND_STYLES = {
    "event": ("#FFD9A0", "#3A2713", "#6E4A1F"),
    "keyword": ("#9CC8FF", "#17294A", "#2B4B7A"),
    "category": ("#B79CFF", "#251E47", "#41356F"),
}


class RuleMatchesDialog(QDialog):
    """关键词 / 板块关注规则的命中事件列表；点击某条事件打开详情。"""

    def __init__(self, watch: dict, hits: list[dict], parent=None):
        super().__init__(parent)
        self.selected_key = ""
        label = str(watch.get("label") or watch.get("value") or "")
        kind = str(watch.get("kind") or "keyword")
        self.setWindowTitle(f"关注命中 · {label}")
        self.resize(780, 600)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(8)

        title = QLabel(f"{KIND_LABELS.get(kind, kind)}关注「{label}」的命中事件")
        title.setStyleSheet(f"color: {COLORS['text']}; font-size: 17px; font-weight: 800;")
        root.addWidget(title)
        sub = QLabel(f"近 72 小时展示窗口内共 {len(hits)} 个关联事件；点击任意事件可查看详情、时间线与原文。")
        sub.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        root.addWidget(sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 4, 0, 4)
        v.setSpacing(6)

        if not hits:
            empty = QLabel("这个关注规则在展示窗口内还没有命中事件。下一轮抓取后若有匹配报道会出现在这里。")
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
            v.addWidget(empty)
        for hit in hits:
            ev = hit.get("event")
            row = ClickableFrame()
            row.setObjectName("RankRow")
            row.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
            if ev is not None:
                row.setCursor(Qt.CursorShape.PointingHandCursor)
                row.clicked.connect(lambda key=ev.key: self._choose(key))
            h = QHBoxLayout(row)
            h.setContentsMargins(10, 7, 10, 7)
            h.setSpacing(8)

            col = QVBoxLayout()
            col.setSpacing(2)
            raw_title = str(hit.get("title") or "")
            t = QLabel()
            t.setTextFormat(Qt.TextFormat.PlainText)
            t.setToolTip(raw_title)
            t.setText(t.fontMetrics().elidedText(raw_title, Qt.TextElideMode.ElideRight, 500))
            t.setStyleSheet("color: #E2E8F3; font-size: 13px; font-weight: 600; background: transparent;")
            col.addWidget(t)
            score = float(hit.get("score") or 0.0)
            meta_bits = [f"综合热度 {score:.1f}"]
            if hit.get("platform_count"):
                meta_bits.append(f"{int(hit.get('platform_count'))} 个平台")
            if hit.get("category"):
                meta_bits.append(str(hit.get("category")))
            if hit.get("level_label"):
                meta_bits.append(str(hit.get("level_label")))
            if hit.get("last_rank"):
                meta_bits.append(f"最高第 {int(hit.get('last_rank'))} 位")
            if hit.get("first_matched_at"):
                meta_bits.append(f"首次命中 {format_relative(hit.get('first_matched_at'), time.time())}")
            meta = QLabel(" · ".join(meta_bits))
            meta.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
            col.addWidget(meta)
            h.addLayout(col, 1)

            is_current = ev is not None
            h.addWidget(make_chip(
                "当前窗口" if is_current else "历史命中",
                "#9CC8FF" if is_current else "#9AA7BE",
                "#17294A" if is_current else "#202838",
                border="#2B4B7A" if is_current else "#2E3A52",
                size=10, weight=700, padding="1px 7px", radius=6,
            ))
            v.addWidget(row)
        v.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("GhostButton")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        close_row.addWidget(close_btn)
        root.addLayout(close_row)

    def _choose(self, key: str) -> None:
        self.selected_key = key
        self.accept()


class TrackingView(QWidget):
    event_clicked = Signal(str)
    digest_requested = Signal()

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._events: list = []
        self._trend_map: dict[str, dict] = {}
        self._new_keys: set[str] = set()
        self._track_to_key: dict[str, str] = {}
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
    def reload(self, events: list | None = None, mark_read: bool = False) -> None:
        if events is not None:
            self._events = list(events)
        tracker = getattr(self.ctx, "tracking", None)
        trend_map: dict[str, dict] = {}
        new_keys: set[str] = set()
        self._track_to_key = {}
        if tracker is not None:
            try:
                trend_map, new_list = tracker.front_trend_data(self._events)
                new_keys = set(new_list)
                track_ids = tracker.resolve_track_ids(self._events)
                self._track_to_key = {tid: key for key, tid in track_ids.items()}
            except Exception:  # noqa: BLE001
                trend_map, new_keys = {}, set()
        self._trend_map = trend_map
        self._new_keys = new_keys

        alerts = self.ctx.repo.list_alerts(limit=40)
        unread = sum(1 for a in alerts if not a.get("read_at"))
        if mark_read and unread:
            self.ctx.repo.mark_alerts_read()
            unread = 0
        watches = self.ctx.repo.list_watches()

        self.setUpdatesEnabled(False)
        try:
            clear_layout(self._col, keep_last=1)
            self._add(self._build_header(watches, unread))
            self._add(self._build_add_panel())
            self._add(self._build_watches_panel(watches))
            self._add(self._build_alerts_panel(alerts))
            self._add(self._build_rising_panel())
        finally:
            self.setUpdatesEnabled(True)

    def _event_for_track(self, track_id: str):
        key = self._track_to_key.get(track_id)
        if not key:
            return None
        return next((ev for ev in self._events if ev.key == key), None)

    # ------------------------------------------------------------------ 顶部
    def _build_header(self, watches: list[dict], unread: int) -> QWidget:
        rising = sum(
            1 for ev in self._events
            if (self._trend_map.get(ev.key) or {}).get("state") in ("rising", "surge")
        )
        panel = QFrame()
        panel.setObjectName("FrontPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(7)

        top = QHBoxLayout()
        top.setSpacing(10)
        title = QLabel("事件追踪台")
        title.setStyleSheet(
            "color: #E8C27A; font-family: \"STZhongsong\", \"SimSun\", \"Microsoft YaHei\", serif; "
            "font-size: 25px; font-weight: 800; letter-spacing: 1px; background: transparent;"
        )
        top.addWidget(title)
        sub = QLabel("发现升温  →  查看时间线  →  设置关注  →  收到提醒")
        sub.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px; background: transparent;")
        top.addWidget(sub)
        top.addStretch(1)

        chips = [
            (f"关注 {len(watches)}", "#B8D0FF", "#1B2C4D", "#2B4573"),
            (f"未读提醒 {unread}" if unread else "提醒已读", "#FFD9A0" if unread else "#9AA7BE",
             "#3A2713" if unread else "#202838", "#6E4A1F" if unread else "#2E3A52"),
            (f"正在升温 {rising}", "#FFE0B8", "#4A2414", "#8A4A24"),
        ]
        for text, fg, bg, border in chips:
            top.addWidget(make_chip(text, fg, bg, border=border, size=11, weight=700, padding="3px 10px", radius=8))
        digest_btn = QPushButton("生成关注简报 →")
        digest_btn.setObjectName("GhostButton")
        digest_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        digest_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        digest_btn.setFixedHeight(28)
        digest_btn.setStyleSheet("padding: 0px 10px; font-size: 12px;")
        digest_btn.setToolTip("按当前关注规则汇总近 24 小时的专属关注简报，可在日报中心预览并导出 Markdown / HTML")
        digest_btn.clicked.connect(self.digest_requested.emit)
        top.addWidget(digest_btn)
        v.addLayout(top)

        note = QLabel(
            "每轮抓取自动记录 TOP 事件的热度快照；关注事件、关键词或板块后，"
            "当它进入全站 TOP 10、跨 3 个平台扩散或热度快速上涨时，会在这里与桌面托盘提醒你。"
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px; background: transparent;")
        v.addWidget(note)
        return panel

    # ------------------------------------------------------------------ 添加关注
    def _build_add_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("FrontPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 12, 16, 13)
        v.setSpacing(8)
        title = QLabel("添加关注")
        title.setStyleSheet("color: #E8C27A; font-size: 14px; font-weight: 800; background: transparent;")
        v.addWidget(title)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self._kw_input = QLineEdit()
        self._kw_input.setPlaceholderText("输入关键词，如：人工智能、降息、某公司名…")
        self._kw_input.setFixedHeight(32)
        self._kw_input.returnPressed.connect(self._add_keyword)
        row1.addWidget(self._kw_input, 1)
        kw_btn = QPushButton("＋ 关注关键词")
        kw_btn.setObjectName("PrimaryButton")
        kw_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        kw_btn.setFixedHeight(32)
        kw_btn.clicked.connect(self._add_keyword)
        row1.addWidget(kw_btn)
        v.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        hint = QLabel("或直接关注某个板块：")
        hint.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px; background: transparent;")
        row2.addWidget(hint)
        self._cat_combo = QComboBox()
        self._cat_combo.addItems(Category.values())
        self._cat_combo.setFixedHeight(30)
        self._cat_combo.setFixedWidth(140)
        row2.addWidget(self._cat_combo)
        cat_btn = QPushButton("＋ 关注板块")
        cat_btn.setObjectName("GhostButton")
        cat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cat_btn.setFixedHeight(30)
        cat_btn.clicked.connect(self._add_category)
        row2.addWidget(cat_btn)
        row2.addStretch(1)
        v.addLayout(row2)
        return panel

    # ------------------------------------------------------------------ 我的关注
    def _build_watches_panel(self, watches: list[dict]) -> QWidget:
        panel = QFrame()
        panel.setObjectName("FrontPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 12, 16, 13)
        v.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel("我的关注")
        title.setStyleSheet("color: #E8C27A; font-size: 14px; font-weight: 800; background: transparent;")
        head.addWidget(title)
        note = QLabel(f"{len(watches)} 条规则 · 事件关注请在事件详情左下角点击「☆ 关注事件」· 关键词/板块可点「查看命中」")
        note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
        head.addWidget(note)
        head.addStretch(1)
        v.addLayout(head)

        if not watches:
            empty = QLabel(
                "还没有关注任何内容。在上方添加关键词或板块，或者打开任意事件详情，点击左下角的「☆ 关注事件」。"
            )
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px; padding: 4px 0; background: transparent;")
            v.addWidget(empty)
            return panel

        now = time.time()
        for watch in watches:
            wid = int(watch["id"])
            kind = str(watch.get("kind") or "keyword")
            frame = QFrame()
            frame.setObjectName("PlatformRow")
            h = QHBoxLayout(frame)
            h.setContentsMargins(12, 6, 8, 6)
            h.setSpacing(8)
            fg, bg, border = KIND_STYLES.get(kind, ("#B8C4DA", "#243044", "#33425E"))
            h.addWidget(make_chip(KIND_LABELS.get(kind, kind), fg, bg, border=border,
                                  size=10, weight=700, padding="1px 7px", radius=7))

            label_text = str(watch.get("label") or watch.get("value") or "")
            lab = QLabel()
            lab.setToolTip(label_text)
            lab.setText(lab.fontMetrics().elidedText(label_text, Qt.TextElideMode.ElideRight, 280))
            lab.setMinimumWidth(160)
            lab.setStyleSheet("color: #E2E8F3; font-size: 13px; font-weight: 600; background: transparent;")
            h.addWidget(lab)

            rule_hits = self._rule_hits(watch) if kind in ("keyword", "category") else []
            info = QLabel(self._watch_sub_info(watch, rule_hits))
            info.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 11px; background: transparent;")
            info.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            h.addWidget(info, 1)

            if kind == "event":
                ev = self._event_for_track(str(watch.get("value") or ""))
                view_btn = QPushButton("查看事件")
                view_btn.setObjectName("LinkButton")
                view_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                view_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                view_btn.setFixedHeight(24)
                view_btn.setEnabled(ev is not None)
                if ev is not None:
                    view_btn.clicked.connect(lambda _checked=False, key=ev.key: self.event_clicked.emit(key))
                h.addWidget(view_btn)
            elif rule_hits:
                hit_btn = QPushButton(f"查看命中 {len(rule_hits)}")
                hit_btn.setObjectName("LinkButton")
                hit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                hit_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                hit_btn.setFixedHeight(24)
                hit_btn.clicked.connect(lambda _checked=False, w=watch: self._show_matches(w))
                h.addWidget(hit_btn)

            remove_btn = QPushButton("取消关注")
            remove_btn.setObjectName("GhostButton")
            remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            remove_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            remove_btn.setFixedHeight(25)
            remove_btn.setStyleSheet("padding: 0px 9px; font-size: 11px;")
            remove_btn.clicked.connect(lambda _checked=False, watch_id=wid: self._remove_watch(watch_id))
            h.addWidget(remove_btn)
            v.addWidget(frame)
        return panel

    def _watch_sub_info(self, watch: dict, rule_hits: list[dict] | None = None) -> str:
        kind = watch.get("kind")
        if kind == "event":
            ev = self._event_for_track(str(watch.get("value") or ""))
            if ev is not None:
                bits = [f"当前热度 {ev.score:.1f}", f"{ev.platform_count} 个平台", ev.category]
                trend = self._trend_map.get(ev.key) or {}
                if trend and trend.get("state") in ("rising", "surge"):
                    bits.append(f"↑ {trend.get('label') or '正在升温'}")
                return " · ".join(bits)
            track = self.repo_track(str(watch.get("value") or ""))
            if track:
                return f"当前窗口内暂无新报道 · 历史最高 {float(track.get('peak_score') or 0):.1f}"
            return "当前窗口内暂无新报道"
        hits = self._rule_hits(watch) if rule_hits is None else rule_hits
        if not hits:
            return "尚未命中事件"
        top_score = max(float(h.get("score") or 0.0) for h in hits)
        return f"已命中 {len(hits)} 个事件 · 最高热度 {top_score:.1f}"

    def _rule_hits(self, watch: dict) -> list[dict]:
        """汇总关键词/板块规则在当前展示窗口与历史命中记录中的关联事件。"""
        kind = str(watch.get("kind") or "")
        if kind not in ("keyword", "category"):
            return []
        tracker = getattr(self.ctx, "tracking", None)
        hits: list[dict] = []
        seen_keys: set[str] = set()
        event_by_key = {ev.key: ev for ev in self._events}
        current: list = []
        if tracker is not None:
            for ev in self._events:
                try:
                    if tracker.event_matches_watch(watch, ev):
                        current.append(ev)
                except Exception:  # noqa: BLE001
                    continue
        current.sort(key=lambda e: (float(e.score or 0.0), float(e.activity_at or 0.0)), reverse=True)
        for ev in current:
            seen_keys.add(ev.key)
            hits.append({
                "event": ev,
                "key": ev.key,
                "title": ev.title,
                "score": float(ev.score or 0.0),
                "platform_count": int(ev.platform_count or 0),
                "category": ev.category,
                "level_label": ev.level_enum.label,
                "first_matched_at": 0.0,
                "last_rank": 0,
            })
        tracker_by_key = {}
        if tracker is not None:
            try:
                tracker_by_key = tracker.resolve_track_ids(self._events)
            except Exception:  # noqa: BLE001
                tracker_by_key = {}
        event_by_track = {}
        for key, tid in tracker_by_key.items():
            ev = event_by_key.get(key)
            if ev is not None and tid not in event_by_track:
                event_by_track[tid] = ev
        try:
            matches = self.ctx.repo.list_watch_matches(int(watch["id"]))
        except Exception:  # noqa: BLE001
            matches = []
        for match in matches:
            tid = str(match.get("track_id") or "")
            ev = self._event_for_track(tid) or event_by_track.get(tid)
            if ev is not None:
                if ev.key in seen_keys:
                    # 当前窗口已出现：补充首次命中时间与历史最高排名
                    for hit in hits:
                        if hit["key"] == ev.key:
                            hit["first_matched_at"] = float(match.get("first_matched_at") or 0.0)
                            hit["last_rank"] = int(match.get("last_rank") or 0)
                            break
                    continue
                seen_keys.add(ev.key)
                hits.append({
                    "event": ev,
                    "key": ev.key,
                    "title": ev.title,
                    "score": float(ev.score or 0.0),
                    "platform_count": int(ev.platform_count or 0),
                    "category": ev.category,
                    "level_label": ev.level_enum.label,
                    "first_matched_at": float(match.get("first_matched_at") or 0.0),
                    "last_rank": int(match.get("last_rank") or 0),
                })
            else:
                track = self.repo_track(tid) or {}
                title = str(track.get("title") or "（已过期事件）")
                if not title or title in seen_keys:
                    continue
                seen_keys.add(title)
                hits.append({
                    "event": None,
                    "key": "",
                    "title": title,
                    "score": float(match.get("last_score") or track.get("peak_score") or 0.0),
                    "platform_count": int(track.get("platform_count") or 0),
                    "category": str(track.get("category") or ""),
                    "level_label": "",
                    "first_matched_at": float(match.get("first_matched_at") or 0.0),
                    "last_rank": int(match.get("last_rank") or 0),
                })
        hits.sort(key=lambda h: float(h.get("score") or 0.0), reverse=True)
        return hits

    def _show_matches(self, watch: dict) -> None:
        hits = self._rule_hits(watch)
        dlg = RuleMatchesDialog(watch, hits, self)
        dlg.exec()
        if dlg.selected_key:
            self.event_clicked.emit(dlg.selected_key)

    def repo_track(self, track_id: str) -> dict | None:
        try:
            return self.ctx.repo.get_track(track_id)
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------ 提醒中心
    def _build_alerts_panel(self, alerts: list[dict]) -> QWidget:
        panel = QFrame()
        panel.setObjectName("FrontPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 12, 16, 13)
        v.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel("提醒中心")
        title.setStyleSheet("color: #E8C27A; font-size: 14px; font-weight: 800; background: transparent;")
        head.addWidget(title)
        note = QLabel("最新 40 条 · 点击提醒可打开对应事件详情")
        note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
        head.addWidget(note)
        head.addStretch(1)
        v.addLayout(head)

        if not alerts:
            empty = QLabel(
                "暂时没有提醒。关注事件后，当它进入全站 TOP 10、跨平台扩散、等级升级或热度快速上涨时，"
                "这里会生成提醒，桌面托盘也会弹窗提示。"
            )
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px; padding: 4px 0; background: transparent;")
            v.addWidget(empty)
            return panel

        now = time.time()
        for alert in alerts[:20]:
            kind = str(alert.get("kind") or "event")
            fg, bg, border = KIND_STYLES.get(kind, ("#B8C4DA", "#243044", "#33425E"))
            row = ClickableFrame()
            row.setObjectName("RankRow")
            row.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
            ev = self._event_for_track(str(alert.get("track_id") or ""))
            if ev is not None:
                row.clicked.connect(lambda key=ev.key: self.event_clicked.emit(key))
            h = QHBoxLayout(row)
            h.setContentsMargins(8, 6, 8, 6)
            h.setSpacing(8)

            dot = QLabel("●" if not alert.get("read_at") else "○")
            dot.setFixedWidth(12)
            dot.setStyleSheet(
                f"color: {'#6FA6FF' if not alert.get('read_at') else '#39465F'}; font-size: 10px; background: transparent;"
            )
            h.addWidget(dot)

            when = QLabel(format_relative(alert.get("created_at"), now))
            when.setFixedWidth(64)
            when.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
            h.addWidget(when)

            h.addWidget(make_chip(KIND_LABELS.get(kind, kind), fg, bg, border=border,
                                  size=10, weight=700, padding="1px 6px", radius=6))
            h.addWidget(make_chip(str(alert.get("rule") or "提醒"), "#FFD9A0", "#3A2713", border="#6E4A1F",
                                  size=10, weight=700, padding="1px 7px", radius=6))

            col = QVBoxLayout()
            col.setSpacing(0)
            t = QLabel(str(alert.get("title") or ""))
            t.setTextFormat(Qt.TextFormat.PlainText)
            t.setStyleSheet("color: #E2E8F3; font-size: 12px; font-weight: 600; background: transparent;")
            col.addWidget(t)
            d = QLabel(str(alert.get("detail") or ""))
            d.setWordWrap(True)
            d.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 11px; background: transparent;")
            col.addWidget(d)
            h.addLayout(col, 1)
            v.addWidget(row)
        return panel

    # ------------------------------------------------------------------ 正在升温
    def _build_rising_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("FrontPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 12, 16, 13)
        v.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel("正在升温")
        title.setStyleSheet("color: #FF9A3C; font-size: 14px; font-weight: 800; background: transparent;")
        head.addWidget(title)
        note = QLabel("按本轮热度涨幅排序 · 点击查看时间线与趋势")
        note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
        head.addWidget(note)
        head.addStretch(1)
        v.addLayout(head)

        rising = []
        for ev in self._events:
            trend = self._trend_map.get(ev.key) or {}
            if trend.get("state") in ("rising", "surge"):
                rising.append((ev, trend))
        rising.sort(key=lambda pair: float(pair[1].get("delta") or pair[1].get("recent_delta") or 0.0), reverse=True)
        if not rising:
            empty = QLabel("暂未发现明显升温事件。完成两轮以上刷新后，这里会按热度涨幅列出升温中的事件。")
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px; padding: 4px 0; background: transparent;")
            v.addWidget(empty)
            return panel

        for ev, trend in rising[:5]:
            row = ClickableFrame()
            row.setObjectName("RankRow")
            row.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
            row.clicked.connect(lambda key=ev.key: self.event_clicked.emit(key))
            h = QHBoxLayout(row)
            h.setContentsMargins(8, 6, 8, 6)
            h.setSpacing(8)
            mark = QLabel("↑")
            mark.setStyleSheet("color: #FF9A3C; font-size: 15px; font-weight: 800; background: transparent;")
            h.addWidget(mark)

            col = QVBoxLayout()
            col.setSpacing(0)
            t = QLabel(ev.title)
            t.setTextFormat(Qt.TextFormat.PlainText)
            t.setToolTip(ev.title)
            t.setText(t.fontMetrics().elidedText(ev.title, Qt.TextElideMode.ElideRight, 520))
            t.setStyleSheet("color: #E2E8F3; font-size: 13px; font-weight: 600; background: transparent;")
            col.addWidget(t)
            score = QLabel(f"综合热度 {ev.score:.1f} · {ev.platform_count} 平台 · {ev.category}")
            score.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px; background: transparent;")
            col.addWidget(score)
            h.addLayout(col, 1)

            h.addWidget(Sparkline(trend.get("points") or [], "#FF9A3C", width=140, height=36))
            label = QLabel(str(trend.get("label") or "升温"))
            label.setStyleSheet("color: #FFB25C; font-size: 12px; font-weight: 700; background: transparent;")
            label.setFixedWidth(112)
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            h.addWidget(label)
            v.addWidget(row)
        return panel

    # ------------------------------------------------------------------ 操作
    def _add_keyword(self) -> None:
        text = self._kw_input.text().strip()
        if not text:
            return
        tracker = getattr(self.ctx, "tracking", None)
        if tracker is None:
            return
        try:
            tracker.add_watch("keyword", text, text)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "无法添加关注", str(exc))
            return
        self._kw_input.clear()
        self.reload(self._events)

    def _add_category(self) -> None:
        tracker = getattr(self.ctx, "tracking", None)
        if tracker is None:
            return
        cat = self._cat_combo.currentText().strip()
        if not cat:
            return
        try:
            tracker.add_watch("category", cat, cat)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "无法添加关注", str(exc))
            return
        self.reload(self._events)

    def _remove_watch(self, watch_id: int) -> None:
        tracker = getattr(self.ctx, "tracking", None)
        if tracker is not None:
            tracker.remove_watch(watch_id)
        self.reload(self._events)