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

WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
REPORT_KINDS = ("daily", "three_day")
KIND_LABELS = {"daily": "今日日报", "three_day": "三日报"}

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

    @property
    def event_count(self) -> int:
        return len(self.events)

    @property
    def multi_platform_count(self) -> int:
        return sum(1 for e in self.events if e.platform_count >= 2)


def _date_label(ts: float) -> str:
    dt = datetime.fromtimestamp(ts)
    return f"{dt.year}年{dt.month}月{dt.day}日 {WEEKDAYS[dt.weekday()]}"


def _fmt_hm(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def build_report(ctx, kind: str = "daily", now: float | None = None) -> ReportData:
    """从数据库读取窗口内条目，合并为事件并汇总成报告数据。"""
    if kind not in REPORT_KINDS:
        raise ValueError(f"未知的报告类型: {kind}")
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


def render_markdown(rep: ReportData) -> str:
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


def render_html(rep: ReportData, standalone: bool = False) -> str:
    """生成 HTML 报告。standalone=True 用于导出独立文件；否则作为 QTextBrowser 的片段。"""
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
    suffix = "今日日报" if rep.kind == "daily" else "三日报"
    fmt = fmt.lower().lstrip(".")
    if fmt not in ("md", "html"):
        raise ValueError("仅支持导出 md 或 html")
    path = out / f"热点雷达_{suffix}_{stamp}.{fmt}"
    text = render_markdown(rep) if fmt == "md" else render_html(rep, standalone=True)
    path.write_text(text, encoding="utf-8")
    return path


__all__ = [
    "ReportData",
    "REPORT_KINDS",
    "KIND_LABELS",
    "build_report",
    "render_markdown",
    "render_html",
    "export_report",
]