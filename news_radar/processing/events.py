"""把同一事件的多条新闻合并成一个“事件”（NewsEvent）。

聚类在 dedupe.cluster_items 中完成（同簇共享 cluster_key）；
展示层再按 cluster_key 合并：一条事件只出一张卡片，卡片上逐一列出
报道该事件的平台，并给出“N 平台火爆”的计数。
"""
from __future__ import annotations

from typing import Iterable

from ..models import NewsEvent, NewsItem


def group_events(items: Iterable[NewsItem]) -> list[NewsEvent]:
    """按 cluster_key（未聚类时退回单条 id）合并为事件，默认按热度降序返回。"""
    groups: dict[str, list[NewsItem]] = {}
    for it in items:
        key = it.cluster_key or it.id
        groups.setdefault(key, []).append(it)

    events: list[NewsEvent] = []
    for key, members in groups.items():
        members = sorted(
            members,
            key=lambda it: (it.score, it.activity_at or 0.0, it.last_seen_at or 0.0),
            reverse=True,
        )
        lead = members[0]

        platforms: list[str] = []
        platform_ids: list[str] = []
        seen: set[str] = set()
        for m in members:
            pid = m.source_id or m.source_name or m.id
            if pid in seen:
                continue
            seen.add(pid)
            platform_ids.append(pid)
            platforms.append(m.source_name or pid)

        # 事件类别：按簇内各条目的热度加权投票（内容分类），平票时取代表条目
        cat_weight: dict[str, float] = {}
        for m in members:
            w = max(0.5, float(m.score or 0.0))
            cat_weight[m.category] = cat_weight.get(m.category, 0.0) + w
        if cat_weight:
            category = max(cat_weight.items(), key=lambda kv: (kv[1], kv[0] == lead.category))[0]
        else:
            category = lead.category

        summary = lead.summary or next((m.summary for m in members if m.summary), "")
        hot_terms = lead.hot_terms or next((m.hot_terms for m in members if m.hot_terms), [])
        views = [m.views for m in members if m.views is not None]
        events.append(NewsEvent(
            key=key,
            lead=lead,
            members=members,
            title=lead.title,
            summary=summary,
            url=lead.url,
            category=category,
            score=float(lead.score or 0.0),
            level=int(lead.level or 0),
            breakdown=lead.breakdown or {},
            hot_terms=list(hot_terms),
            platforms=platforms,
            platform_ids=platform_ids,
            views_total=sum(views) if views else None,
            views_max=max(views) if views else None,
            activity_at=max((m.activity_at or 0.0) for m in members),
            first_seen_at=min((m.first_seen_at or 0.0) for m in members) or 0.0,
        ))

    events.sort(key=lambda e: (e.score, e.activity_at), reverse=True)
    return events