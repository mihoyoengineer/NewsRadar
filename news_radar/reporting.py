"""日报 / 三日报：对全平台信息做事件合并、统计汇总，生成 Markdown 与 HTML 简报。

- 今日日报（kind="daily"）：统计当天 00:00 至当前时间的全部事件；
- 三日报（kind="three_day"）：统计最近 72 小时（滚动三天）的全部事件，并带分日走势。
"""
from __future__ import annotations

import html
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

from . import paths
from .models import Category, HighlightLevel, NewsEvent
from .processing.events import group_events
from .tracking import EventTimeline, analyze_trend, build_timeline

WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
REPORT_KINDS = ("daily", "three_day", "watch")
KIND_LABELS = {"daily": "今日日报", "three_day": "三日报", "watch": "关注简报"}
WATCH_WINDOW_HOURS = 24.0

LEVEL_COLORS = {0: "#8E9BB3", 1: "#6FA6FF", 2: "#FF9A3C", 3: "#FF6565"}
CATEGORY_COLORS = {
    "经济金融": "#F0C36B",
    "社会民生": "#5FD9BD",
    "时事政策": "#84B4FF",
    "科技": "#B79CFF",
    "体育": "#8CE27A",
    "娱乐": "#FF8FC7",
    "文化教育": "#F5A65B",
    "健康医疗": "#6ED6E8",
    "汽车出行": "#C2D45E",
    "房产家居": "#D9A88C",
    "国际": "#7FD1FF",
    "军事": "#E08E8E",
    "其他": "#A7B0C2",
}


@dataclass
class ReportData:
    kind: str
    kind_label: str
    title: str
    date_label: str
    period_label: str
    generated_at: float
    start_ts: float
    end_ts: float
    events: list[NewsEvent] = field(default_factory=list)
    item_count: int = 0
    platform_total: int = 0
    level_counts: dict[int, int] = field(default_factory=dict)
    category_counts: dict[str, int] = field(default_factory=dict)
    category_events: dict[str, list[NewsEvent]] = field(default_factory=dict)
    platform_rank: list[tuple[str, int, str, float]] = field(default_factory=list)
    hot_words: list[tuple[str, int]] = field(default_factory=list)
    day_stats: list[tuple[str, int, int]] = field(default_factory=list)
    lead_events: list[NewsEvent] = field(default_factory=list)
    breaking_events: list[NewsEvent] = field(default_factory=list)
    hot_events: list[NewsEvent] = field(default_factory=list)
    watch: "WatchDigest | None" = None

    @property
    def event_count(self) -> int:
        return len(self.events)

    @property
    def multi_platform_count(self) -> int:
        return sum(1 for e in self.events if e.platform_count >= 2)


@dataclass
class WatchHit:
    """一条命中关注规则的事件，以及命中的全部原因。"""

    event: NewsEvent
    reasons: list[str] = field(default_factory=list)
    trend: dict | None = None
    is_new: bool = False


@dataclass
class WatchGroup:
    """关键词 / 板块关注规则在统计窗口内的命中事件。"""

    watch: dict
    events: list[NewsEvent] = field(default_factory=list)
    total: int = 0


@dataclass
class WatchDigest:
    """关注简报的专属数据。"""

    watches: list[dict] = field(default_factory=list)
    event_watches: list[dict] = field(default_factory=list)
    hits: list[WatchHit] = field(default_factory=list)
    groups: list[WatchGroup] = field(default_factory=list)
    alerts: list[dict] = field(default_factory=list)

    @property
    def rule_counts(self) -> dict[str, int]:
        counts = {"event": 0, "keyword": 0, "category": 0}
        for watch in self.watches:
            kind = str(watch.get("kind") or "")
            if kind in counts:
                counts[kind] += 1
        return counts


def _date_label(ts: float) -> str:
    dt = datetime.fromtimestamp(ts)
    return f"{dt.year}年{dt.month}月{dt.day}日 {WEEKDAYS[dt.weekday()]}"


def _fmt_hm(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def build_watch_report(ctx, now: float | None = None) -> ReportData:
    """按用户关注规则（事件 / 关键词 / 板块）汇总近 24 小时的专属关注简报。"""
    now = float(time.time() if now is None else now)
    local = datetime.fromtimestamp(now)
    start = now - WATCH_WINDOW_HOURS * 3600.0
    s_dt = datetime.fromtimestamp(start)
    period_label = f"近 24 小时（{s_dt:%m-%d %H:%M} — {local:%m-%d %H:%M}，滚动窗口）"

    items = ctx.repo.fetch_display(start, limit=8000)
    events = sorted(
        group_events(items),
        key=lambda e: (float(e.score or 0.0), float(e.activity_at or 0.0)),
        reverse=True,
    )
    repo = ctx.repo
    watches = repo.list_watches()
    tracker = getattr(ctx, "tracking", None)

    track_for_key: dict[str, str] = {}
    trend_map: dict[str, dict] = {}
    new_keys: set[str] = set()
    if tracker is not None:
        try:
            track_for_key = tracker.resolve_track_ids(events)
        except Exception:  # noqa: BLE001
            track_for_key = {}
        try:
            trend_map, new_list = tracker.front_trend_data(events, now=now)
            new_keys = set(new_list)
        except Exception:  # noqa: BLE001
            trend_map, new_keys = {}, set()

    event_for_track: dict[str, NewsEvent] = {}
    for ev in events:
        tid = track_for_key.get(ev.key)
        if tid and tid not in event_for_track:
            event_for_track[tid] = ev

    def matches(watch: dict, ev: NewsEvent) -> bool:
        if tracker is not None and hasattr(tracker, "event_matches_watch"):
            return tracker.event_matches_watch(watch, ev)
        kind = str(watch.get("kind") or "")
        value = str(watch.get("value") or "")
        if kind == "category":
            return ev.category == value
        q = value.lower()
        if not q:
            return False
        parts = [ev.title or "", ev.summary or "", ev.category or "", " ".join(ev.platforms or [])]
        parts.extend(str(t) for t in (ev.hot_terms or []))
        parts.extend((m.title or "") for m in ev.members)
        parts.extend((m.summary or "") for m in ev.members)
        return q in " ".join(parts).lower()

    reasons_by_key: dict[str, list[str]] = {}
    for ev in events:
        tid = track_for_key.get(ev.key)
        for watch in watches:
            kind = str(watch.get("kind") or "")
            if kind == "event":
                if tid and tid == str(watch.get("value") or ""):
                    reasons_by_key.setdefault(ev.key, []).append("关注事件")
            elif kind in ("keyword", "category") and matches(watch, ev):
                label = str(watch.get("label") or watch.get("value") or "")
                prefix = "关键词" if kind == "keyword" else "板块"
                text = f"{prefix}「{label}」"
                bucket = reasons_by_key.setdefault(ev.key, [])
                if text not in bucket:
                    bucket.append(text)

    hits: list[WatchHit] = []
    for ev in events:
        reasons = reasons_by_key.get(ev.key)
        if reasons:
            hits.append(WatchHit(
                event=ev,
                reasons=reasons,
                trend=trend_map.get(ev.key),
                is_new=ev.key in new_keys,
            ))
    hits.sort(key=lambda h: (float(h.event.score or 0.0), float(h.event.activity_at or 0.0)), reverse=True)

    groups: list[WatchGroup] = []
    for watch in watches:
        kind = str(watch.get("kind") or "")
        if kind not in ("keyword", "category"):
            continue
        matched = [ev for ev in events if matches(watch, ev)]
        matched.sort(key=lambda e: (float(e.score or 0.0), float(e.activity_at or 0.0)), reverse=True)
        groups.append(WatchGroup(watch=watch, events=matched[:8], total=len(matched)))

    event_watches: list[dict] = []
    for watch in watches:
        if str(watch.get("kind") or "") != "event":
            continue
        tid = str(watch.get("value") or "")
        ev = event_for_track.get(tid)
        track = repo.get_track(tid) or {}
        trend = trend_map.get(ev.key) if ev is not None else None
        if trend is None:
            snaps = repo.get_snapshots(track_ids=[tid]).get(tid) or []
            if snaps:
                trend = analyze_trend(snaps, now=now, window_hours=72.0).to_dict()
                trend["snapshot_count"] = len(snaps)
                trend["track_id"] = tid
        timeline: EventTimeline | None = build_timeline(ev) if ev is not None else None
        event_watches.append({
            "watch": watch,
            "track": track,
            "event": ev,
            "trend": trend,
            "timeline": timeline,
        })

    active_ids = {int(w["id"]) for w in watches if w.get("id") is not None}
    try:
        raw_alerts = repo.list_alerts(limit=200)
    except Exception:  # noqa: BLE001
        raw_alerts = []
    alerts = [
        a for a in raw_alerts
        if float(a.get("created_at") or 0.0) >= start and int(a.get("watch_id") or 0) in active_ids
    ][:12]

    # 与常规日报共用的统计口径（只统计命中关注规则的事件）
    hit_events = [h.event for h in hits]
    level_counts: dict[int, int] = {0: 0, 1: 0, 2: 0, 3: 0}
    category_counts: dict[str, int] = {c: 0 for c in Category.values()}
    platform_map: dict[str, dict] = {}
    word_counts: dict[str, int] = {}
    for ev in hit_events:
        level_counts[int(ev.level)] = level_counts.get(int(ev.level), 0) + 1
        category_counts[ev.category] = category_counts.get(ev.category, 0) + 1
        for pname in ev.platforms:
            info = platform_map.setdefault(pname, {"count": 0, "best": None, "best_score": -1.0})
            info["count"] += 1
            if ev.score > info["best_score"]:
                info["best_score"] = ev.score
                info["best"] = ev
        for w in ev.hot_terms[:4]:
            word_counts[w] = word_counts.get(w, 0) + 1

    platform_rank = sorted(
        (
            (pname, info["count"], info["best"].title if info["best"] else "", float(info["best_score"]))
            for pname, info in platform_map.items()
        ),
        key=lambda t: (-t[1], -t[3], t[0]),
    )
    hot_words = sorted(word_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:14]
    item_count = sum(len(ev.members or [ev.lead]) for ev in hit_events)
    digest = WatchDigest(
        watches=watches,
        event_watches=event_watches,
        hits=hits,
        groups=groups,
        alerts=alerts,
    )
    return ReportData(
        kind="watch",
        kind_label=KIND_LABELS["watch"],
        title="热点雷达 · 我的关注简报",
        date_label=_date_label(now),
        period_label=period_label,
        generated_at=now,
        start_ts=start,
        end_ts=now,
        events=hit_events,
        item_count=item_count,
        platform_total=len(platform_map),
        level_counts=level_counts,
        category_counts=category_counts,
        category_events={},
        platform_rank=platform_rank,
        hot_words=hot_words,
        day_stats=[],
        lead_events=hit_events[:3],
        breaking_events=[e for e in hit_events if e.level >= int(HighlightLevel.BREAKING)][:15],
        hot_events=[e for e in hit_events if e.level == int(HighlightLevel.HOT)][:20],
        watch=digest,
    )


def build_report(ctx, kind: str = "daily", now: float | None = None) -> ReportData:
    """从数据库读取窗口内条目，合并为事件并汇总成报告数据。"""
    if kind not in REPORT_KINDS:
        raise ValueError(f"未知的报告类型: {kind}")
    if kind == "watch":
        return build_watch_report(ctx, now=now)
    now = now or time.time()
    local = datetime.fromtimestamp(now)
    today_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "daily":
        start = today_start.timestamp()
        kind_label = KIND_LABELS["daily"]
        period_label = f"今日 00:00 — {local:%H:%M}"
        title = "热点雷达 · 今日日报"
    else:
        start = now - 3 * 86400
        kind_label = KIND_LABELS["three_day"]
        s_dt = datetime.fromtimestamp(start)
        period_label = f"近三日（{s_dt:%m-%d %H:%M} — {local:%m-%d %H:%M}，滚动 72 小时）"
        title = "热点雷达 · 三日报"

    items = ctx.repo.fetch_display(start, limit=8000)
    events = group_events(items)

    level_counts: dict[int, int] = {0: 0, 1: 0, 2: 0, 3: 0}
    category_counts: dict[str, int] = {c: 0 for c in Category.values()}
    category_events: dict[str, list[NewsEvent]] = {c: [] for c in Category.values()}
    platform_map: dict[str, dict] = {}
    word_counts: dict[str, int] = {}

    for ev in events:
        level_counts[int(ev.level)] = level_counts.get(int(ev.level), 0) + 1
        category_counts[ev.category] = category_counts.get(ev.category, 0) + 1
        category_events.setdefault(ev.category, []).append(ev)
        for pname in ev.platforms:
            info = platform_map.setdefault(pname, {"count": 0, "best": None, "best_score": -1.0})
            info["count"] += 1
            if ev.score > info["best_score"]:
                info["best_score"] = ev.score
                info["best"] = ev
        for w in ev.hot_terms[:4]:
            word_counts[w] = word_counts.get(w, 0) + 1

    for cat in category_events:
        category_events[cat] = category_events[cat][:4]

    platform_rank = sorted(
        (
            (pname, info["count"], info["best"].title if info["best"] else "", float(info["best_score"]))
            for pname, info in platform_map.items()
        ),
        key=lambda t: (-t[1], -t[3], t[0]),
    )
    hot_words = sorted(word_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:14]

    day_stats: list[tuple[str, int, int]] = []
    if kind == "three_day":
        day_starts = [today_start - timedelta(days=i) for i in (2, 1, 0)]
        for d0 in day_starts:
            d1 = d0 + timedelta(days=1)
            s0, s1 = d0.timestamp(), min(d1.timestamp(), now + 1)
            ev_count = sum(1 for e in events if s0 <= (e.activity_at or 0) < s1)
            it_count = sum(1 for it in items if s0 <= (it.activity_at or 0) < s1)
            label = f"{d0.month:02d}-{d0.day:02d}" + ("（今日）" if d0.date() == local.date() else "")
            day_stats.append((label, ev_count, it_count))

    return ReportData(
        kind=kind,
        kind_label=kind_label,
        title=title,
        date_label=_date_label(now),
        period_label=period_label,
        generated_at=now,
        start_ts=start,
        end_ts=now,
        events=events,
        item_count=len(items),
        platform_total=len(platform_map),
        level_counts=level_counts,
        category_counts=category_counts,
        category_events=category_events,
        platform_rank=platform_rank,
        hot_words=hot_words,
        day_stats=day_stats,
        lead_events=events[:3],
        breaking_events=[e for e in events if e.level >= int(HighlightLevel.BREAKING)][:15],
        hot_events=[e for e in events if e.level == int(HighlightLevel.HOT)][:20],
    )


# ---------------------------------------------------------------------- Markdown
def _md_escape(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def _platform_line(ev: NewsEvent) -> str:
    if ev.platform_count >= 2:
        return f"**{ev.platform_count} 个平台火爆**：" + "、".join(ev.platforms)
    return f"**1 个平台**：" + "、".join(ev.platforms)


def _event_brief_md(ev: NewsEvent) -> str:
    return (f"**{_md_escape(ev.title)}**（{ev.platform_count} 平台 · {ev.score:.1f} 分 · "
            f"{ev.category} · {ev.level_enum.label}）")


def _fmt_stamp(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "—"


def _trend_text(trend: dict | None) -> str:
    if not trend:
        return ""
    return str(trend.get("label") or "").strip()


def _watch_sections_md(rep: ReportData) -> list[tuple[str, list[str]]]:
    w = rep.watch
    if w is None:
        return []
    sections: list[tuple[str, list[str]]] = []

    # 事件关注
    ev_lines: list[str] = []
    if w.event_watches:
        for i, item in enumerate(w.event_watches, 1):
            watch = item.get("watch") or {}
            ev: NewsEvent | None = item.get("event")
            trend = item.get("trend") or {}
            tl: EventTimeline | None = item.get("timeline")
            track = item.get("track") or {}
            label = str(watch.get("label") or watch.get("value") or "")
            if ev is None:
                ev_lines.append(f"### {i}. {_md_escape(label)}")
                ev_lines.append("")
                peak = float(track.get("peak_score") or 0.0)
                ev_lines.append(
                    f"- 当前 24 小时窗口内暂无新报道；历史最高热度 {peak:.1f} 分，"
                    f"最后更新于 {_fmt_stamp(track.get('updated_at'))}。"
                )
                ev_lines.append("")
                continue
            ev_lines.append(f"### {i}. {_md_escape(ev.title)}")
            ev_lines.append("")
            meta = f"- **{ev.score:.1f} 分 · {ev.platform_count} 个平台 · {ev.category} · {ev.level_enum.label}**"
            tt = _trend_text(trend)
            if tt:
                meta += f" · 趋势：**{tt}**"
            ev_lines.append(meta)
            ev_lines.append(f"- {_platform_line(ev)}")
            if tl is not None and tl.entries:
                ev_lines.append(f"- 事件时间线（共 {len(tl.entries)} 条报道，跨度 {tl.duration_hours:.1f} 小时）：")
                seen: set[str] = set()
                for entry in tl.entries:
                    if not (entry.is_first or entry.is_peak or entry.is_latest):
                        continue
                    mark = entry.member_id or f"{entry.time}:{entry.title}"
                    if mark in seen:
                        continue
                    seen.add(mark)
                    ev_lines.append(
                        f"  - {entry.stage}：{_fmt_stamp(entry.time)} · {_md_escape(entry.source_name)} · "
                        f"{_md_escape(entry.title)}"
                    )
            if ev.url:
                ev_lines.append(f"- [查看最新报道]({ev.url})")
            ev_lines.append("")
    else:
        ev_lines.append("还没有关注具体事件。打开任意事件详情，点击左下角「☆ 关注事件」即可在这里追踪它的时间线和热度趋势。")
    sections.append(("重点关注（事件关注）", ev_lines))

    # 关注命中事件
    hit_lines: list[str] = []
    if w.hits:
        for hit in w.hits[:20]:
            ev = hit.event
            bits = [_event_brief_md(ev), "命中：" + "、".join(hit.reasons)]
            tt = _trend_text(hit.trend)
            if tt:
                bits.append(f"趋势：{tt}")
            if hit.is_new:
                bits.append("新晋上榜")
            hit_lines.append("- " + " ｜ ".join(bits))
    else:
        hit_lines.append("本时段没有命中关注规则的事件。")
    sections.append(("关注命中事件", hit_lines))

    # 关键词与板块观察
    group_lines: list[str] = []
    if w.groups:
        for grp in w.groups:
            watch = grp.watch or {}
            kind = str(watch.get("kind") or "")
            label = str(watch.get("label") or watch.get("value") or "")
            prefix = "关键词" if kind == "keyword" else "板块"
            group_lines.append(f"### {prefix}「{_md_escape(label)}」（{grp.total} 个命中）")
            group_lines.append("")
            if grp.events:
                for ev in grp.events[:5]:
                    group_lines.append(f"- {_event_brief_md(ev)}")
            else:
                group_lines.append("- 本时段暂无命中。")
            group_lines.append("")
    else:
        group_lines.append("还没有添加关键词或板块关注；可在「追踪」页添加后再生成关注简报。")
    sections.append(("关键词与板块观察", group_lines))

    # 本时段提醒
    alert_lines: list[str] = []
    if w.alerts:
        for alert in w.alerts:
            alert_lines.append(
                f"- **{_fmt_stamp(alert.get('created_at'))}** ｜ {_md_escape(alert.get('rule') or '提醒')} ｜ "
                f"{_md_escape(alert.get('title') or '')} — {_md_escape(alert.get('detail') or '')}"
            )
    else:
        alert_lines.append("本时段暂无新提醒。")
    sections.append(("本时段提醒", alert_lines))
    return sections


def _render_watch_markdown(rep: ReportData) -> str:
    w = rep.watch or WatchDigest()
    counts = w.rule_counts
    lines: list[str] = []
    lines.append(f"# {rep.title}")
    lines.append("")
    lines.append(
        f"> {rep.date_label} ｜ 生成时间 {datetime.fromtimestamp(rep.generated_at):%Y-%m-%d %H:%M} ｜ "
        f"统计窗口：{rep.period_label}"
    )
    lines.append("")

    overview = [
        f"- **关注规则**：事件 {counts['event']} · 关键词 {counts['keyword']} · 板块 {counts['category']}"
        f"（共 {len(w.watches)} 条）",
        f"- **命中情况**：{rep.event_count} 个事件命中关注规则（关联 {rep.item_count} 条报道，"
        f"其中 {rep.multi_platform_count} 个事件被 2 个及以上平台报道）",
        "- **命中事件分级**：" + " · ".join(
            f"{HighlightLevel(i).label} {rep.level_counts.get(i, 0)}" for i in range(4)
        ),
        "- **命中事件类别**：" + " · ".join(
            f"{c} {rep.category_counts.get(c, 0)}" for c in Category.values()
        ),
        f"- **覆盖平台**：{rep.platform_total} 个",
    ]
    if not w.watches:
        overview.insert(
            0,
            "- **还没有设置关注规则**：请先到「追踪」页添加关键词或板块关注，或在事件详情左下角点击"
            "「☆ 关注事件」，再重新生成这份简报。",
        )
    sections: list[tuple[str, list[str]]] = [("关注简报总览", overview)]
    sections.extend(_watch_sections_md(rep))

    plat_lines = ["| 排名 | 平台 | 上榜事件数 | 代表作（最高分） |", "| ---: | --- | ---: | --- |"]
    for i, (pname, cnt, best_title, best_score) in enumerate(rep.platform_rank[:15], 1):
        plat_lines.append(f"| {i} | {_md_escape(pname)} | {cnt} | {_md_escape(best_title)}（{best_score:.1f}） |")
    if not rep.platform_rank:
        plat_lines = ["暂无平台数据。"]
    sections.append(("命中事件平台榜", plat_lines))

    if rep.hot_words:
        sections.append(("命中事件热词", [" · ".join(f"`#{html.unescape(word)}` ×{n}" for word, n in rep.hot_words)]))
    else:
        sections.append(("命中事件热词", ["本时段命中事件没有命中热词。"]))

    cn_nums = "一二三四五六七八九十"
    for idx, (heading, body) in enumerate(sections):
        lines.append(f"## {cn_nums[idx]}. {heading}")
        lines.append("")
        lines.extend(body)
        lines.append("")
    lines.append("---")
    lines.append("*由 热点雷达 NewsRadar 根据你的关注规则自动生成。关注规则来自「追踪」页添加的关键词/板块"
                 "以及事件详情中点击「☆ 关注事件」的事件。*")
    lines.append("")
    return "\n".join(lines)


def render_markdown(rep: ReportData) -> str:
    if rep.kind == "watch" and rep.watch is not None:
        return _render_watch_markdown(rep)
    lines: list[str] = []
    lines.append(f"# {rep.title}")
    lines.append("")
    lines.append(f"> {rep.date_label} ｜ 生成时间 {datetime.fromtimestamp(rep.generated_at):%Y-%m-%d %H:%M} ｜ "
                 f"统计窗口：{rep.period_label}")
    lines.append("")

    sections: list[tuple[str, list[str]]] = []

    # 一、总览
    overview = [
        f"- **收录信息**：{rep.item_count} 条，合并为 **{rep.event_count} 个事件**"
        f"（其中 {rep.multi_platform_count} 个事件被 2 个及以上平台同时报道）",
        "- **热度分级**：" + " · ".join(
            f"{HighlightLevel(i).label} {rep.level_counts.get(i, 0)}" for i in range(4)
        ),
        "- **类别分布**：" + " · ".join(
            f"{c} {rep.category_counts.get(c, 0)}" for c in Category.values()
        ),
        f"- **覆盖平台**：{rep.platform_total} 个",
    ]
    sections.append((f"{rep.kind_label}总览", overview))

    # 三日报：分日走势
    if rep.kind == "three_day" and rep.day_stats:
        rows = ["| 日期 | 事件数 | 条目数 |", "| --- | ---: | ---: |"]
        for label, ev_n, it_n in rep.day_stats:
            rows.append(f"| {label} | {ev_n} | {it_n} |")
        sections.append(("分日走势", rows))

    # 头条事件
    lead_lines: list[str] = []
    if rep.lead_events:
        for i, ev in enumerate(rep.lead_events, 1):
            lead_lines.append(f"### {i}. {_md_escape(ev.title)}")
            lead_lines.append("")
            lead_lines.append(f"**[{ev.level_enum.label} · {ev.category} · 综合热度 {ev.score:.1f}]**")
            lead_lines.append("")
            lead_lines.append(_platform_line(ev))
            if ev.summary:
                lead_lines.append("")
                lead_lines.append(f"> {_md_escape(ev.summary)}")
            if ev.url:
                lead_lines.append("")
                lead_lines.append(f"[查看代表报道]({ev.url})")
            lead_lines.append("")
    else:
        lead_lines.append("本时段暂无事件。")
    sections.append(("头条事件", lead_lines))

    # 爆点与热点
    hot_lines: list[str] = []
    if rep.breaking_events:
        hot_lines.append("**爆点**")
        hot_lines.append("")
        for ev in rep.breaking_events:
            hot_lines.append(f"- {_event_brief_md(ev)}")
        hot_lines.append("")
    if rep.hot_events:
        hot_lines.append("**热点**")
        hot_lines.append("")
        for ev in rep.hot_events:
            hot_lines.append(f"- {_event_brief_md(ev)}")
        hot_lines.append("")
    if not hot_lines:
        hot_lines.append("本时段暂无爆点 / 热点事件。")
    sections.append(("爆点与热点", hot_lines))

    # 分类观察
    cat_lines: list[str] = []
    for cat in Category.values():
        evs = rep.category_events.get(cat, [])
        cat_lines.append(f"### {cat}（{rep.category_counts.get(cat, 0)} 个事件）")
        cat_lines.append("")
        if evs:
            for ev in evs:
                cat_lines.append(f"- {_event_brief_md(ev)}")
        else:
            cat_lines.append("- 本时段该类暂无事件。")
        cat_lines.append("")
    sections.append(("分类观察", cat_lines))

    # 平台热度榜
    plat_lines = ["| 排名 | 平台 | 上榜事件数 | 代表作（最高分） |", "| ---: | --- | ---: | --- |"]
    for i, (pname, cnt, best_title, best_score) in enumerate(rep.platform_rank[:15], 1):
        plat_lines.append(f"| {i} | {_md_escape(pname)} | {cnt} | {_md_escape(best_title)}（{best_score:.1f}） |")
    if not rep.platform_rank:
        plat_lines = ["暂无平台数据。"]
    sections.append(("平台热度榜", plat_lines))

    # 热词榜
    if rep.hot_words:
        sections.append(("热词榜", [" · ".join(f"`#{html.unescape(w)}` ×{n}" for w, n in rep.hot_words)]))
    else:
        sections.append(("热词榜", ["本时段没有命中热词。"]))

    cn_nums = "一二三四五六七八九十"
    for idx, (heading, body) in enumerate(sections):
        lines.append(f"## {cn_nums[idx]}. {heading}")
        lines.append("")
        lines.extend(body)
        lines.append("")

    lines.append("---")
    lines.append("*由 热点雷达 NewsRadar 自动生成。综合热度 = 时效性、点击/热度值、来源权重、热词命中、跨源共振五项加权评分，"
                 "仅供参考；事件为多平台报道自动聚类合并的结果。*")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------- HTML
def _e(text: str) -> str:
    return html.escape(str(text or ""), quote=True)


def _chips_html(ev: NewsEvent) -> str:
    color = CATEGORY_COLORS.get(ev.category, "#A7B0C2")
    lvl_color = LEVEL_COLORS.get(int(ev.level), "#8E9BB3")
    parts = [
        f'<span style="color:{lvl_color}; font-weight:700;">{_e(ev.level_enum.label)}</span>',
        f'<span style="color:{color}; font-weight:600;">{_e(ev.category)}</span>',
        f'<span style="color:#8E9BB3;">{ev.platform_count} 平台 · {ev.score:.1f} 分</span>',
    ]
    return " &nbsp;·&nbsp; ".join(parts)


def _platforms_html(ev: NewsEvent, limit: int = 10) -> str:
    chips = []
    for p in ev.platforms[:limit]:
        chips.append(
            f'<span style="color:#9CC2FF; background-color:#1A3055;">&nbsp;{_e(p)}&nbsp;</span>'
        )
    if ev.platform_count > limit:
        chips.append(f'<span style="color:#8E9BB3;">&nbsp;+{ev.platform_count - limit}&nbsp;</span>')
    head = f'<span style="color:#FF9A3C; font-weight:700;">{ev.platform_count} 个平台火爆：</span>' \
        if ev.platform_count >= 2 else '<span style="color:#8E9BB3;">平台：</span>'
    return head + " ".join(chips)


def _watch_sections_html(rep: ReportData) -> list[tuple[str, list[str]]]:
    w = rep.watch or WatchDigest()
    sections: list[tuple[str, list[str]]] = []

    # 事件关注
    ev_html: list[str] = []
    if w.event_watches:
        for i, item in enumerate(w.event_watches, 1):
            watch = item.get("watch") or {}
            ev: NewsEvent | None = item.get("event")
            trend = item.get("trend") or {}
            tl: EventTimeline | None = item.get("timeline")
            track = item.get("track") or {}
            block: list[str] = ['<table width="100%" cellspacing="0" cellpadding="10" bgcolor="#151B27"><tr><td>']
            if ev is None:
                label = str(watch.get("label") or watch.get("value") or "")
                peak = float(track.get("peak_score") or 0.0)
                block.append(f'<div style="color:#E9EDF5; font-size:15px; font-weight:700;">{_e(label)}</div>')
                block.append(
                    f'<div style="color:#8E9BB3; font-size:12px; margin-top:4px;">当前 24 小时窗口内暂无新报道；'
                    f'历史最高热度 {peak:.1f} 分，最后更新于 {_e(_fmt_stamp(track.get("updated_at")))}。</div>'
                )
            else:
                tt = _trend_text(trend)
                trend_html = (
                    f' &nbsp;·&nbsp; <span style="color:#FFB25C; font-weight:700;">趋势：{_e(tt)}</span>'
                    if tt else ""
                )
                block.append(
                    f'<div style="color:#8E9BB3; font-size:11px;">关注事件 {i} &nbsp; {_chips_html(ev)}{trend_html}</div>'
                )
                block.append(
                    f'<div style="color:#E9EDF5; font-size:16px; font-weight:700; margin-top:4px;">{_e(ev.title)}</div>'
                )
                block.append(f'<div style="font-size:12px; margin-top:5px;">{_platforms_html(ev)}</div>')
                if tl is not None and tl.entries:
                    rows: list[str] = []
                    seen: set[str] = set()
                    for entry in tl.entries:
                        if not (entry.is_first or entry.is_peak or entry.is_latest):
                            continue
                        mark = entry.member_id or f"{entry.time}:{entry.title}"
                        if mark in seen:
                            continue
                        seen.add(mark)
                        rows.append(
                            f'<div style="color:#C5CEE0; font-size:12px; margin-top:3px;">'
                            f'<span style="color:#84B4FF; font-weight:700;">{_e(entry.stage)}</span> &nbsp;'
                            f'{_e(_fmt_stamp(entry.time))} · {_e(entry.source_name)} · {_e(entry.title)}</div>'
                        )
                    block.append(
                        f'<div style="color:#8E9BB3; font-size:11px; margin-top:6px;">事件时间线（共 {len(tl.entries)} 条报道，'
                        f'跨度 {tl.duration_hours:.1f} 小时）</div>' + "".join(rows)
                    )
            block.append('</td></tr></table>')
            ev_html.append("".join(block))
    else:
        ev_html.append(
            '<div style="color:#8E9BB3;">还没有关注具体事件。打开任意事件详情，点击左下角「☆ 关注事件」即可在这里追踪它的时间线和热度趋势。</div>'
        )
    sections.append(("重点关注（事件关注）", ev_html))

    # 关注命中事件
    hit_html: list[str] = []
    for hit in w.hits[:20]:
        ev = hit.event
        tt = _trend_text(hit.trend)
        extra = ""
        if tt:
            extra += f" · 趋势：{_e(tt)}"
        if hit.is_new:
            extra += " · 新晋上榜"
        hit_html.append(
            f'<div style="color:#D5DDEC; font-size:13px; margin-top:3px;">'
            f'<span style="color:#FF9A3C;">▍</span>{_e(ev.title)} '
            f'<span style="color:#8E9BB3; font-size:12px;">（{ev.platform_count} 平台 · {ev.score:.1f} 分 · '
            f'{_e(ev.category)} · 命中：{_e("、".join(hit.reasons))}{extra}）</span></div>'
        )
    if not hit_html:
        hit_html = ['<div style="color:#8E9BB3;">本时段没有命中关注规则的事件。</div>']
    sections.append(("关注命中事件", hit_html))

    # 关键词与板块观察
    group_html: list[str] = []
    if w.groups:
        for grp in w.groups:
            watch = grp.watch or {}
            kind = str(watch.get("kind") or "")
            label = str(watch.get("label") or watch.get("value") or "")
            prefix = "关键词" if kind == "keyword" else "板块"
            col = "#9CC8FF" if kind == "keyword" else "#B79CFF"
            group_html.append(
                f'<div style="color:{col}; font-weight:700; font-size:13px; margin-top:6px;">'
                f'{prefix}「{_e(label)}」 <span style="color:#8E9BB3; font-weight:400;">（{grp.total} 个命中）</span></div>'
            )
            if grp.events:
                for ev in grp.events[:5]:
                    group_html.append(
                        f'<div style="color:#C5CEE0; font-size:13px; margin-left:6px; margin-top:2px;">· {_e(ev.title)} '
                        f'<span style="color:#8E9BB3; font-size:12px;">（{ev.platform_count} 平台 · {ev.score:.1f} 分）</span></div>'
                    )
            else:
                group_html.append('<div style="color:#606B83; font-size:12px; margin-left:6px;">本时段暂无命中</div>')
    else:
        group_html.append('<div style="color:#8E9BB3;">还没有添加关键词或板块关注；可在「追踪」页添加后再生成关注简报。</div>')
    sections.append(("关键词与板块观察", group_html))

    # 本时段提醒
    alert_html: list[str] = []
    if w.alerts:
        for alert in w.alerts:
            alert_html.append(
                f'<div style="color:#D5DDEC; font-size:13px; margin-top:3px;">'
                f'<span style="color:#8E9BB3; font-size:12px;">{_e(_fmt_stamp(alert.get("created_at")))}</span> '
                f'<span style="color:#FFC182; background-color:#3D2712;">&nbsp;{_e(alert.get("rule") or "提醒")}&nbsp;</span> '
                f'{_e(alert.get("title") or "")} '
                f'<span style="color:#8E9BB3; font-size:12px;">— {_e(alert.get("detail") or "")}</span></div>'
            )
    else:
        alert_html = ['<div style="color:#8E9BB3;">本时段暂无新提醒。</div>']
    sections.append(("本时段提醒", alert_html))
    return sections


def _render_watch_html(rep: ReportData, standalone: bool = False) -> str:
    w = rep.watch or WatchDigest()
    counts = w.rule_counts
    body: list[str] = []
    gold = "#E8C27A"

    body.append(f'<div style="color:{gold}; font-size:24px; font-weight:800;">{_e(rep.title)}</div>')
    body.append(
        f'<div style="color:#8E9BB3; font-size:12px; margin-top:4px;">{_e(rep.date_label)} &nbsp;｜&nbsp; '
        f'生成时间 {datetime.fromtimestamp(rep.generated_at):%Y-%m-%d %H:%M} &nbsp;｜&nbsp; '
        f'统计窗口：{_e(rep.period_label)}</div>'
    )
    body.append('<hr style="border:1px solid #2A3245;">')

    def section(title: str, inner: list[str]) -> None:
        body.append(f'<div style="color:{gold}; font-size:16px; font-weight:700; margin-top:16px;">{_e(title)}</div>')
        body.extend(inner)
        body.append('<div style="height:6px;"></div>')

    overview = [
        f'<table width="100%" cellspacing="0" cellpadding="8" bgcolor="#121824"><tr>'
        f'<td align="center"><div style="color:#E9EDF5; font-size:20px; font-weight:800;">{len(w.watches)}</div>'
        f'<div style="color:#8E9BB3; font-size:11px;">关注规则</div></td>'
        f'<td align="center"><div style="color:#FF9A3C; font-size:20px; font-weight:800;">{rep.event_count}</div>'
        f'<div style="color:#8E9BB3; font-size:11px;">命中事件</div></td>'
        f'<td align="center"><div style="color:#E9EDF5; font-size:20px; font-weight:800;">{rep.item_count}</div>'
        f'<div style="color:#8E9BB3; font-size:11px;">关联报道</div></td>'
        f'<td align="center"><div style="color:#84B4FF; font-size:20px; font-weight:800;">{rep.platform_total}</div>'
        f'<div style="color:#8E9BB3; font-size:11px;">覆盖平台</div></td>'
        f'</tr></table>',
        f'<div style="color:#C5CEE0; font-size:13px; margin-top:6px;">事件关注 <span style="color:#FFD9A0; font-weight:700;">{counts["event"]}</span>'
        f' &nbsp;·&nbsp; 关键词关注 <span style="color:#9CC8FF; font-weight:700;">{counts["keyword"]}</span>'
        f' &nbsp;·&nbsp; 板块关注 <span style="color:#B79CFF; font-weight:700;">{counts["category"]}</span>'
        f' &nbsp;·&nbsp; 多平台命中事件 <span style="color:#FF9A3C; font-weight:700;">{rep.multi_platform_count}</span></div>',
        '<div style="color:#C5CEE0; font-size:13px; margin-top:4px;">命中事件分级：'
        + "&nbsp;&nbsp;·&nbsp;&nbsp;".join(
            f'{HighlightLevel(i).label} <span style="color:{LEVEL_COLORS[i]}; font-weight:700;">{rep.level_counts.get(i, 0)}</span>'
            for i in range(4)
        ) + '</div>',
    ]
    if not w.watches:
        overview.insert(
            0,
            '<div style="color:#FFC182; background-color:#2A1D10; padding:8px 10px; font-size:13px;">'
            '还没有设置关注规则：请先到「追踪」页添加关键词或板块关注，或在事件详情左下角点击「☆ 关注事件」，'
            '再重新生成这份简报。</div>',
        )
    section("一、关注简报总览", overview)

    cn_nums = "一二三四五六七八九十"
    for idx, (title, inner) in enumerate(_watch_sections_html(rep), 1):
        if idx < len(cn_nums):
            section(f"{cn_nums[idx]}. {title}", inner)
        else:
            section(title, inner)

    # 平台榜
    rows = "".join(
        f'<tr><td align="center" style="color:#E8C27A; font-weight:700;">{i}</td>'
        f'<td style="color:#E9EDF5;">{_e(pname)}</td>'
        f'<td align="center" style="color:#9CC2FF; font-weight:600;">{cnt}</td>'
        f'<td style="color:#96A0B5; font-size:12px;">{_e(best_title[:26])}（{best_score:.1f}）</td></tr>'
        for i, (pname, cnt, best_title, best_score) in enumerate(rep.platform_rank[:12], 1)
    )
    if rows:
        section("命中事件平台榜", [
            '<table width="100%" cellspacing="0" cellpadding="6" bgcolor="#121824">'
            '<tr><td align="center" style="color:#8E9BB3; font-size:12px;">#</td>'
            '<td style="color:#8E9BB3; font-size:12px;">平台</td>'
            '<td align="center" style="color:#8E9BB3; font-size:12px;">事件数</td>'
            '<td style="color:#8E9BB3; font-size:12px;">代表作（最高分）</td></tr>'
            + rows + '</table>',
        ])

    if rep.hot_words:
        words = " &nbsp; ".join(
            f'<span style="color:#FFC182; background-color:#3D2712;">&nbsp;#{_e(word)} ×{n}&nbsp;</span>'
            for word, n in rep.hot_words
        )
        section("命中事件热词", [f'<div style="font-size:12px;">{words}</div>'])

    body.append('<hr style="border:1px solid #2A3245;">')
    body.append('<div style="color:#606B83; font-size:11px;">由 热点雷达 NewsRadar 根据你的关注规则自动生成；'
                '关注规则来自「追踪」页的关键词/板块关注与事件详情中点击「☆ 关注事件」的事件，仅供参考。</div>')

    fragment = "\n".join(body)
    if not standalone:
        return f'<div style="color:#E9EDF5;">{fragment}</div>'

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{_e(rep.title)} · {_e(rep.date_label)}</title>
<style>
body {{ background:#0D1016; color:#E9EDF5; font-family:"Microsoft YaHei UI","Microsoft YaHei",sans-serif; margin:0; padding:24px; }}
.page {{ max-width:900px; margin:0 auto; background:#10141D; border:1px solid #222A3A; border-radius:14px; padding:28px 32px; }}
</style></head>
<body><div class="page">{fragment}</div></body></html>"""


def render_html(rep: ReportData, standalone: bool = False) -> str:
    """生成 HTML 报告。standalone=True 用于导出独立文件；否则作为 QTextBrowser 的片段。"""
    if rep.kind == "watch" and rep.watch is not None:
        return _render_watch_html(rep, standalone=standalone)
    body: list[str] = []
    gold = "#E8C27A"

    body.append(f'<div style="color:{gold}; font-size:24px; font-weight:800;">{_e(rep.title)}</div>')
    body.append(f'<div style="color:#8E9BB3; font-size:12px; margin-top:4px;">{_e(rep.date_label)} &nbsp;｜&nbsp; '
                f'生成时间 {datetime.fromtimestamp(rep.generated_at):%Y-%m-%d %H:%M} &nbsp;｜&nbsp; '
                f'统计窗口：{_e(rep.period_label)}</div>')
    body.append('<hr style="border:1px solid #2A3245;">')

    def section(title: str, inner: list[str]) -> None:
        body.append(f'<div style="color:{gold}; font-size:16px; font-weight:700; margin-top:16px;">{_e(title)}</div>')
        body.extend(inner)
        body.append('<div style="height:6px;"></div>')

    # 总览卡片
    overview = [
        f'<table width="100%" cellspacing="0" cellpadding="8" bgcolor="#121824"><tr>'
        f'<td align="center"><div style="color:#E9EDF5; font-size:20px; font-weight:800;">{rep.event_count}</div>'
        f'<div style="color:#8E9BB3; font-size:11px;">合并后事件</div></td>'
        f'<td align="center"><div style="color:#E9EDF5; font-size:20px; font-weight:800;">{rep.item_count}</div>'
        f'<div style="color:#8E9BB3; font-size:11px;">收录条目</div></td>'
        f'<td align="center"><div style="color:#FF9A3C; font-size:20px; font-weight:800;">{rep.multi_platform_count}</div>'
        f'<div style="color:#8E9BB3; font-size:11px;">多平台火爆事件</div></td>'
        f'<td align="center"><div style="color:#84B4FF; font-size:20px; font-weight:800;">{rep.platform_total}</div>'
        f'<div style="color:#8E9BB3; font-size:11px;">覆盖平台</div></td>'
        f'</tr></table>',
        '<div style="color:#C5CEE0; font-size:13px; margin-top:6px;">'
        + "&nbsp;&nbsp;·&nbsp;&nbsp;".join(
            f'{HighlightLevel(i).label} <span style="color:{LEVEL_COLORS[i]}; font-weight:700;">{rep.level_counts.get(i, 0)}</span>'
            for i in range(4)
        ) + '</div>',
        '<div style="color:#96A0B5; font-size:13px; margin-top:4px;">类别：'
        + "&nbsp;&nbsp;·&nbsp;&nbsp;".join(
            f'<span style="color:{CATEGORY_COLORS.get(c, "#A7B0C2")};">{_e(c)}</span> {rep.category_counts.get(c, 0)}'
            for c in Category.values()
        ) + '</div>',
    ]
    section(f"一、{rep.kind_label}总览", overview)

    if rep.kind == "three_day" and rep.day_stats:
        rows = "".join(
            f'<tr><td style="color:#D5DDEC;">{_e(label)}</td>'
            f'<td align="center" style="color:#FF9A3C; font-weight:700;">{ev_n}</td>'
            f'<td align="center" style="color:#C5CEE0;">{it_n}</td></tr>'
            for label, ev_n, it_n in rep.day_stats
        )
        section("二、分日走势", [
            '<table width="100%" cellspacing="0" cellpadding="6" bgcolor="#121824">'
            '<tr><td style="color:#8E9BB3; font-size:12px;">日期</td>'
            '<td align="center" style="color:#8E9BB3; font-size:12px;">事件数</td>'
            '<td align="center" style="color:#8E9BB3; font-size:12px;">条目数</td></tr>'
            + rows + '</table>',
        ])

    # 头条事件
    lead_html: list[str] = []
    for i, ev in enumerate(rep.lead_events, 1):
        color = "#FF6565" if ev.level >= 3 else ("#FF9A3C" if ev.level == 2 else "#E9EDF5")
        block = [
            f'<table width="100%" cellspacing="0" cellpadding="10" bgcolor="#151B27"><tr><td>'
            f'<div style="color:#8E9BB3; font-size:11px;">TOP {i} &nbsp; {_chips_html(ev)}</div>'
            f'<div style="color:{color}; font-size:17px; font-weight:700; margin-top:4px;">{_e(ev.title)}</div>'
        ]
        if ev.summary:
            block.append(f'<div style="color:#AEB9CC; font-size:13px; margin-top:4px;">{_e(ev.summary)}</div>')
        block.append(f'<div style="font-size:12px; margin-top:6px;">{_platforms_html(ev)}</div>')
        block.append('</td></tr></table>')
        lead_html.append("".join(block))
    if not lead_html:
        lead_html = ['<div style="color:#8E9BB3;">本时段暂无事件。</div>']
    section("头条事件" if rep.kind == "daily" else "三日头条", lead_html)

    # 爆点与热点
    hot_html: list[str] = []
    for label, evs, col in (("爆点", rep.breaking_events, "#FF6565"), ("热点", rep.hot_events, "#FF9A3C")):
        if not evs:
            continue
        hot_html.append(f'<div style="color:{col}; font-weight:700; font-size:13px; margin-top:6px;">{label}</div>')
        for ev in evs[:12]:
            hot_html.append(
                f'<div style="color:#D5DDEC; font-size:13px; margin-top:3px;">'
                f'<span style="color:{col};">▍</span>{_e(ev.title)} '
                f'<span style="color:#8E9BB3; font-size:12px;">（{ev.platform_count} 平台 · {ev.score:.1f} 分 · {_e(ev.category)}）</span></div>'
            )
    if not hot_html:
        hot_html = ['<div style="color:#8E9BB3;">本时段暂无爆点 / 热点事件。</div>']
    section("爆点与热点", hot_html)

    # 分类观察
    cat_html: list[str] = []
    for cat in Category.values():
        col = CATEGORY_COLORS.get(cat, "#A7B0C2")
        evs = rep.category_events.get(cat, [])
        cat_html.append(
            f'<div style="color:{col}; font-weight:700; font-size:13px; margin-top:8px;">'
            f'{_e(cat)} <span style="color:#8E9BB3; font-weight:400;">（{rep.category_counts.get(cat, 0)} 个事件）</span></div>'
        )
        if evs:
            for ev in evs:
                cat_html.append(
                    f'<div style="color:#C5CEE0; font-size:12px; margin-left:6px;">· {_e(ev.title)} '
                    f'<span style="color:#8E9BB3;">（{ev.platform_count} 平台 · {ev.score:.1f} 分）</span></div>'
                )
        else:
            cat_html.append('<div style="color:#606B83; font-size:12px; margin-left:6px;">本时段暂无事件</div>')
    section("分类观察", cat_html)

    # 平台热度榜
    rows = "".join(
        f'<tr><td align="center" style="color:#E8C27A; font-weight:700;">{i}</td>'
        f'<td style="color:#E9EDF5;">{_e(pname)}</td>'
        f'<td align="center" style="color:#9CC2FF; font-weight:600;">{cnt}</td>'
        f'<td style="color:#96A0B5; font-size:12px;">{_e(best_title[:26])}（{best_score:.1f}）</td></tr>'
        for i, (pname, cnt, best_title, best_score) in enumerate(rep.platform_rank[:12], 1)
    )
    if rows:
        section("平台热度榜", [
            '<table width="100%" cellspacing="0" cellpadding="6" bgcolor="#121824">'
            '<tr><td align="center" style="color:#8E9BB3; font-size:12px;">#</td>'
            '<td style="color:#8E9BB3; font-size:12px;">平台</td>'
            '<td align="center" style="color:#8E9BB3; font-size:12px;">上榜事件</td>'
            '<td style="color:#8E9BB3; font-size:12px;">代表作（最高分）</td></tr>'
            + rows + '</table>',
        ])

    # 热词榜
    if rep.hot_words:
        words = " &nbsp; ".join(
            f'<span style="color:#FFC182; background-color:#3D2712;">&nbsp;#{_e(w)} ×{n}&nbsp;</span>'
            for w, n in rep.hot_words
        )
        section("热词榜", [f'<div style="font-size:12px;">{words}</div>'])

    body.append('<hr style="border:1px solid #2A3245;">')
    body.append('<div style="color:#606B83; font-size:11px;">由 热点雷达 NewsRadar 自动生成；综合热度为五项信号加权评分，'
                '事件为多平台报道自动聚类合并的结果，仅供参考。</div>')

    fragment = "\n".join(body)
    if not standalone:
        return f'<div style="color:#E9EDF5;">{fragment}</div>'

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{_e(rep.title)} · {_e(rep.date_label)}</title>
<style>
body {{ background:#0D1016; color:#E9EDF5; font-family:"Microsoft YaHei UI","Microsoft YaHei",sans-serif; margin:0; padding:24px; }}
.page {{ max-width:900px; margin:0 auto; background:#10141D; border:1px solid #222A3A; border-radius:14px; padding:28px 32px; }}
</style></head>
<body><div class="page">{fragment}</div></body></html>"""


def export_report(rep: ReportData, fmt: str = "md", out_dir: str | Path | None = None) -> Path:
    """把报告导出到 reports/（或指定目录），返回文件路径。"""
    out = Path(out_dir) if out_dir else paths.reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp(rep.generated_at).strftime("%Y-%m-%d")
    suffix = {"daily": "今日日报", "three_day": "三日报", "watch": "关注简报"}.get(rep.kind, "报告")
    fmt = fmt.lower().lstrip(".")
    if fmt not in ("md", "html"):
        raise ValueError("仅支持导出 md 或 html")
    path = out / f"热点雷达_{suffix}_{stamp}.{fmt}"
    text = render_markdown(rep) if fmt == "md" else render_html(rep, standalone=True)
    path.write_text(text, encoding="utf-8")
    return path


__all__ = [
    "ReportData",
    "WatchDigest",
    "WatchGroup",
    "WatchHit",
    "REPORT_KINDS",
    "KIND_LABELS",
    "WATCH_WINDOW_HOURS",
    "build_report",
    "build_watch_report",
    "render_markdown",
    "render_html",
    "export_report",
]