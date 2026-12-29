"""把 NewsEvent / 今日日报整理成“事实卡”，供文稿生成（模板或大模型）使用。

原则：只使用已抓取到的事实字段（标题、摘要、平台、热度、板块、分级、热词），
不做外部抓取，不补充未经提供的数字，避免视频文案编造。
"""
from __future__ import annotations

import re
import time
from datetime import datetime

from ..models import NewsEvent, format_count
from ..reporting import build_report

WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
_SENT_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])|\n+")


def date_label(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts if ts is not None else time.time())
    return f"{dt.year}年{dt.month}月{dt.day}日 {WEEKDAYS[dt.weekday()]}"


def clip_text(text: str, limit: int) -> str:
    """按字符数截断并保留可读结尾。"""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if limit <= 0 or len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip("，,、；;：: ") + "…"


def split_summary(text: str | None, max_items: int = 3, max_chars: int = 44) -> list[str]:
    """把摘要拆成 1~N 条适合画面展示的要点，每条不超过 max_chars。"""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    parts = [p.strip() for p in _SENT_SPLIT_RE.split(text) if p and p.strip()]
    out: list[str] = []
    for part in parts:
        # 太长的一句话优先按逗号/分号拆开
        if len(part) > max_chars:
            sub = [s.strip() for s in re.split(r"(?<=[，,、：:])", part) if s.strip()]
            buf = ""
            for piece in sub:
                if buf and len(buf) + len(piece) > max_chars:
                    out.append(buf.rstrip("，,、；;：:"))
                    buf = piece
                else:
                    buf += piece
            if buf:
                out.append(buf.rstrip("，,、；;：:"))
        else:
            out.append(part.rstrip("。！？!?；;"))
        if len(out) >= max_items:
            break
    cleaned = [clip_text(x.rstrip("。；;，, "), max_chars) for x in out if x.strip()]
    return [x for x in cleaned if x][:max_items]


def summary_brief(text: str | None, limit: int = 72) -> str:
    """给口播用的简短摘要：按句子截取前 1~2 句。"""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return ""
    parts = [p.strip() for p in _SENT_SPLIT_RE.split(text) if p and p.strip()]
    buf = ""
    for part in parts:
        if buf and len(buf) + len(part) > limit:
            break
        buf += part
    if not buf:
        buf = text
    return clip_text(buf.rstrip("。 "), limit)


def build_event_fact(ev: NewsEvent) -> dict:
    """把一个 NewsEvent 转为纯事实字典。"""
    lead = ev.lead
    member_titles: list[str] = []
    seen = {ev.title.strip()}
    for m in ev.members:
        t = (m.title or "").strip()
        if not t or t in seen:
            continue
        seen.add(t)
        member_titles.append(t)
        if len(member_titles) >= 5:
            break
    ts = lead.published_at or ev.activity_at or ev.first_seen_at
    when = ""
    if ts:
        when = datetime.fromtimestamp(ts).strftime("%m-%d %H:%M")
    views_label = format_count(ev.views_total) if ev.views_total else ""
    urls: list[str] = []
    for u in [ev.url, lead.url] + [m.url for m in ev.members]:
        u = str(u or "").strip()
        if u.startswith(("http://", "https://")) and u not in urls:
            urls.append(u)
        if len(urls) >= 8:
            break
    return {
        "key": ev.key,
        "title": (ev.title or "").strip(),
        "summary": (ev.summary or "").strip(),
        "category": ev.category or "其他",
        "level": ev.level_enum.label,
        "level_int": int(ev.level),
        "score": round(float(ev.score or 0.0), 1),
        "platform_count": ev.platform_count,
        "platforms": list(ev.platforms[:12]),
        "views_total": ev.views_total,
        "views_total_label": views_label,
        "hot_terms": list(ev.hot_terms[:6]),
        "lead_source": lead.source_name or "",
        "url": ev.url or lead.url or "",
        "urls": urls,
        "when": when,
        "member_titles": member_titles,
    }


def select_daily_events(events: list[NewsEvent], max_events: int = 4) -> list[NewsEvent]:
    """从当日事件中选出 TOP N：优先头条，同时尽量让不同板块都有代表。"""
    max_events = max(1, int(max_events))
    pool = sorted(events, key=lambda e: (e.score, e.activity_at or 0.0), reverse=True)
    chosen: list[NewsEvent] = []
    chosen_keys: set[str] = set()
    used_cat: set[str] = set()
    # 第一轮：在前 20 条里优先选择不同板块
    for ev in pool[: max(20, max_events * 3)]:
        if len(chosen) >= max_events:
            break
        if ev.key in chosen_keys:
            continue
        if ev.category not in used_cat:
            chosen.append(ev)
            chosen_keys.add(ev.key)
            used_cat.add(ev.category)
    # 第二轮：不足则按热度补足
    for ev in pool:
        if len(chosen) >= max_events:
            break
        if ev.key not in chosen_keys:
            chosen.append(ev)
            chosen_keys.add(ev.key)
    chosen.sort(key=lambda e: (e.score, e.activity_at or 0.0), reverse=True)
    return chosen[:max_events]


def collect_daily_facts(ctx, now: float | None = None, max_events: int = 4) -> tuple[list[dict], dict]:
    """读取今日日报窗口，返回 (facts, meta)。"""
    now = now or time.time()
    rep = build_report(ctx, "daily", now=now)
    if not rep.events:
        raise ValueError("今日暂无可用新闻事件，请先抓取一轮新闻后再生成视频。")
    selected = select_daily_events(rep.events, max_events=max_events)
    facts = [build_event_fact(ev) for ev in selected]
    ts = now
    meta = {
        "kind": "daily",
        "date_label": date_label(ts),
        "date_short": datetime.fromtimestamp(ts).strftime("%m月%d日"),
        "period_label": rep.period_label,
        "event_count": rep.event_count,
        "item_count": rep.item_count,
        "platform_total": rep.platform_total,
        "multi_platform_count": rep.multi_platform_count,
    }
    return facts, meta


def single_meta(ev: NewsEvent, now: float | None = None) -> dict:
    return {
        "kind": "single",
        "date_label": date_label(now),
        "date_short": datetime.fromtimestamp(now or time.time()).strftime("%m月%d日"),
        "period_label": "单条事件视频",
        "event_count": 1,
        "item_count": len(ev.members) or 1,
        "platform_total": ev.platform_count,
        "multi_platform_count": 1 if ev.platform_count >= 2 else 0,
    }