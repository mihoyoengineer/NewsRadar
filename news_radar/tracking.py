"""事件追踪：稳定事件轨道、时间线、热度快照、关注规则与提醒。

设计要点：
- 事件轨道（track_id）通过“成员文章 id 重叠”在多次抓取间保持稳定，避免聚类代表条目变化后
  把同一件事识别成新事件；
- 每轮抓取为 Top 事件（以及已关注事件）记录一条热度快照，用于绘制趋势图和判断升温/降温；
- 关注规则支持事件、关键词、板块三种；满足阈值时生成提醒并写入 alerts 表；
- 纯函数 analyze_trend / build_timeline 可单独测试。
"""
from __future__ import annotations

import hashlib
import logging
import time
from collections import Counter
from dataclasses import dataclass, field

from .models import Category, HighlightLevel, NewsEvent

log = logging.getLogger(__name__)

TREND_NEW = "new"
TREND_SURGE = "surge"
TREND_RISING = "rising"
TREND_STEADY = "steady"
TREND_COOLING = "cooling"

SNAPSHOT_LIMIT = 120
DEFAULT_TRACKING_CONFIG = {
    "notifications": True,
    "desktop_notifications": True,
    "top_n": 10,
    "score_jump": 6.0,
    "platform_spread": 3,
    "rank_jump": 4,
}


@dataclass
class TimelineEntry:
    time: float
    source_name: str
    title: str
    url: str
    score: float
    stage: str
    member_id: str = ""
    is_first: bool = False
    is_peak: bool = False
    is_latest: bool = False


@dataclass
class EventTimeline:
    entries: list[TimelineEntry] = field(default_factory=list)
    first_at: float = 0.0
    latest_at: float = 0.0
    duration_hours: float = 0.0
    stage_counts: dict[str, int] = field(default_factory=dict)


@dataclass
class TrendInfo:
    state: str = TREND_NEW
    label: str = "首次上榜"
    delta: float = 0.0
    delta_pct: float = 0.0
    recent_delta: float = 0.0
    points: list[float] = field(default_factory=list)
    timestamps: list[float] = field(default_factory=list)
    latest: float = 0.0
    peak: float = 0.0

    def to_dict(self) -> dict:
        return {
            "state": self.state,
            "label": self.label,
            "delta": round(self.delta, 2),
            "delta_pct": round(self.delta_pct, 1),
            "recent_delta": round(self.recent_delta, 2),
            "points": self.points,
            "timestamps": self.timestamps,
            "latest": round(self.latest, 2),
            "peak": round(self.peak, 2),
        }

    @property
    def is_hot_moving(self) -> bool:
        return self.state in (TREND_RISING, TREND_SURGE)


def _member_time(m) -> float:
    return float(m.published_at or m.first_seen_at or m.activity_at or 0.0)


def build_timeline(event: NewsEvent) -> EventTimeline:
    """把同一事件的多平台报道排成时间线，并标出 首发/扩散/峰值/最新进展。"""
    members = list(event.members) or ([event.lead] if event.lead is not None else [])
    if not members:
        return EventTimeline()
    ordered = sorted(members, key=lambda m: (_member_time(m), m.id or ""))
    n = len(ordered)
    peak_idx: int | None = None
    if n >= 3:
        peak_idx = max(range(1, n - 1), key=lambda i: (float(ordered[i].score or 0.0), _member_time(ordered[i])))
    elif n == 2 and float(ordered[1].score or 0.0) > float(ordered[0].score or 0.0):
        peak_idx = 1

    entries: list[TimelineEntry] = []
    counts: dict[str, int] = {}
    for i, m in enumerate(ordered):
        is_first = i == 0
        is_latest = i == n - 1 and n > 1
        is_peak = peak_idx is not None and i == peak_idx
        if is_first:
            stage = "首发"
        elif is_peak and is_latest:
            stage = "峰值 · 最新进展"
        elif is_peak:
            stage = "峰值"
        elif is_latest:
            stage = "最新进展"
        else:
            stage = "扩散"
        entries.append(TimelineEntry(
            time=_member_time(m),
            source_name=m.source_name or m.source_id or "未知来源",
            title=m.title or "",
            url=m.url or "",
            score=float(m.score or 0.0),
            stage=stage,
            member_id=m.id or "",
            is_first=is_first,
            is_peak=is_peak,
            is_latest=is_latest,
        ))
        counts[stage] = counts.get(stage, 0) + 1

    first_at = entries[0].time
    latest_at = entries[-1].time
    return EventTimeline(
        entries=entries,
        first_at=first_at,
        latest_at=latest_at,
        duration_hours=max(0.0, (latest_at - first_at) / 3600.0),
        stage_counts=counts,
    )


def analyze_trend(snapshots: list[dict] | None, now: float | None = None,
                  window_hours: float = 72.0) -> TrendInfo:
    """根据按时间升序的快照判断趋势方向：首次上榜 / 平稳 / 升温 / 快速升温 / 降温。"""
    rows = [s for s in (snapshots or []) if s.get("score") is not None]
    if not rows:
        return TrendInfo(state=TREND_NEW, label="暂无趋势")
    rows = sorted(rows, key=lambda s: (float(s.get("ts") or 0.0), int(s.get("id") or 0)))
    if now is not None and window_hours > 0:
        cutoff = float(now) - float(window_hours) * 3600.0
        scoped = [s for s in rows if float(s.get("ts") or 0.0) >= cutoff]
        if len(scoped) >= 2:
            rows = scoped
        elif len(rows) > 2:
            # 窗口内不足两个点（数据太旧）：保留最近一段历史，避免曲线上只剩一个点
            rows = rows[-12:]

    points = [round(float(s.get("score") or 0.0), 2) for s in rows]
    timestamps = [float(s.get("ts") or 0.0) for s in rows]
    latest = points[-1]
    peak = max(points)
    if len(points) == 1:
        return TrendInfo(
            state=TREND_NEW, label="首次上榜", delta=0.0, delta_pct=0.0, recent_delta=0.0,
            points=points, timestamps=timestamps, latest=latest, peak=peak,
        )

    prev = points[-2]
    first = points[0]
    delta = latest - prev
    latest_ts = timestamps[-1]
    base_idx = 0
    for idx, ts in enumerate(timestamps[:-1]):
        if ts <= latest_ts - 2.0 * 3600.0:
            base_idx = idx
    recent_delta = latest - points[base_idx]
    if base_idx == 0 and len(points) >= 4:
        # 没有 2 小时前的快照时（例如频繁刷新），使用前三分之一处的点作基线
        recent_delta = latest - points[max(0, len(points) - 4)]

    if delta >= 4.0 or recent_delta >= 8.0:
        state = TREND_SURGE
    elif delta >= 1.5 or recent_delta >= 3.0:
        state = TREND_RISING
    elif delta <= -4.0 or recent_delta <= -8.0:
        state = TREND_COOLING
    elif delta <= -1.5 or recent_delta <= -3.0:
        state = TREND_COOLING
    else:
        state = TREND_STEADY

    shown = delta if abs(delta) >= 0.05 else recent_delta
    if state == TREND_SURGE:
        label = f"快速升温 +{max(shown, recent_delta):.1f}"
    elif state == TREND_RISING:
        label = f"升温 +{max(shown, recent_delta):.1f}"
    elif state == TREND_COOLING:
        label = f"降温 -{abs(min(shown, recent_delta)):.1f}"
    else:
        label = "平稳"
    pct = (delta / prev * 100.0) if prev else 0.0
    return TrendInfo(
        state=state,
        label=label,
        delta=delta,
        delta_pct=pct,
        recent_delta=recent_delta,
        points=points,
        timestamps=timestamps,
        latest=latest,
        peak=peak,
    )


def compute_new_entries(events: list[NewsEvent], track_for_key: dict[str, str],
                        snapshots: dict[str, list[dict]], top_n: int = 10) -> list[str]:
    """当前 Top N 中，上一个快照还在榜外（或从未进榜）的事件 key 列表。"""
    new_keys: list[str] = []
    ordered = sorted(events, key=lambda e: float(e.score or 0.0), reverse=True)
    for ev in ordered[:top_n]:
        tid = track_for_key.get(ev.key)
        snaps = sorted(
            snapshots.get(tid) or [],
            key=lambda s: (float(s.get("ts") or 0.0), int(s.get("id") or 0)),
        )
        if len(snaps) < 2:
            continue
        prev = snaps[-2]
        prev_rank = int(prev.get("rank") or 0)
        if prev_rank <= 0 or prev_rank > top_n:
            new_keys.append(ev.key)
    return new_keys


class TrackingService:
    """应用内的事件追踪服务（由 AppContext 持有）。"""

    def __init__(self, ctx):
        self.ctx = ctx
        self.repo = ctx.repo

    # ------------------------------------------------------------------ 配置
    def _cfg(self) -> dict:
        raw = self.ctx.settings.get("tracking", {}) if hasattr(self.ctx, "settings") else {}
        merged = dict(DEFAULT_TRACKING_CONFIG)
        if isinstance(raw, dict):
            merged.update({k: v for k, v in raw.items() if v is not None})
        return merged

    # ------------------------------------------------------------------ 轨道
    @staticmethod
    def _new_track_id(event: NewsEvent) -> str:
        ids = sorted(m.id for m in (event.members or [event.lead]) if m is not None and m.id)
        raw = "|".join(ids) or event.key or event.title
        return "tr_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

    def _pick_matched(self, matched: dict[str, int]) -> str | None:
        if not matched:
            return None
        return sorted(matched.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    def resolve_track_ids(self, events: list[NewsEvent], mapping: dict[str, str] | None = None) -> dict[str, str]:
        """不写库，按成员映射解析当前每个事件对应的轨道 id。"""
        mapping = mapping if mapping is not None else self.repo.get_member_track_map()
        out: dict[str, str] = {}
        for ev in events:
            counts: Counter[str] = Counter()
            for m in (ev.members or [ev.lead]):
                if m is not None:
                    tid = mapping.get(m.id)
                    if tid:
                        counts[tid] += 1
            if counts:
                out[ev.key] = counts.most_common(1)[0][0]
        return out

    def ensure_track_for_event(self, event: NewsEvent, now: float | None = None,
                               matched: dict[str, int] | None = None) -> str:
        """找到或创建事件轨道，更新元数据并登记成员文章。"""
        now = time.time() if now is None else float(now)
        if matched is None:
            matched = self.repo.find_tracks_for_articles([m.id for m in event.members if m.id])
        track_id = self._pick_matched(matched)
        if track_id is None:
            track_id = self._new_track_id(event)
            if self.repo.get_track(track_id) is not None:
                track_id = track_id  # 同一批成员再次出现，复用已有轨道
        other_ids = [tid for tid in matched if tid != track_id]
        if other_ids:
            self.repo.merge_tracks(other_ids, track_id)

        existing = self.repo.get_track(track_id) or {}
        peak = max(float(existing.get("peak_score") or 0.0), float(event.score or 0.0))
        first_seen = float(event.first_seen_at or min((_member_time(m) for m in event.members), default=now))
        self.repo.upsert_track({
            "track_id": track_id,
            "last_key": event.key,
            "title": event.title,
            "category": event.category,
            "first_seen_at": first_seen,
            "created_at": float(existing.get("created_at") or now),
            "updated_at": now,
            "last_score": float(event.score or 0.0),
            "peak_score": peak,
            "level": int(event.level or 0),
            "platform_count": int(event.platform_count or 0),
            "views_total": int(event.views_total or 0),
        })
        member_ids = [m.id for m in event.members if m.id]
        if member_ids:
            self.repo.map_track_members(track_id, member_ids)
        return track_id

    def track_id_for_event(self, event: NewsEvent, create: bool = False,
                           now: float | None = None) -> str | None:
        matched = self.repo.find_tracks_for_articles([m.id for m in event.members if m.id])
        track_id = self._pick_matched(matched)
        if track_id is not None:
            if len(matched) > 1:
                # 发现多个历史轨道被当前事件合并：合并到主轨道
                self.repo.merge_tracks([tid for tid in matched if tid != track_id], track_id)
            return track_id
        if create:
            return self.ensure_track_for_event(event, now=now, matched={})
        return None

    # ------------------------------------------------------------------ 快照
    def snapshot_from_repo(self, now: float | None = None) -> list[dict]:
        """从数据库读取展示窗口内的条目，合并为事件并记录快照/评估提醒。"""
        from .processing.events import group_events

        now = time.time() if now is None else float(now)
        window_s = float(self.ctx.settings.get("display_window_hours", 72)) * 3600.0
        items = self.repo.fetch_display(now - window_s, limit=6000)
        events = group_events(items)
        return self.snapshot_events(events, now=now)

    def snapshot_events(self, events: list[NewsEvent], now: float | None = None) -> list[dict]:
        """记录一轮事件快照并评估关注提醒；返回本轮新生成的提醒列表。"""
        now = time.time() if now is None else float(now)
        cfg = self._cfg()
        watched_event_ids = {
            w["value"] for w in self.repo.list_watches() if w.get("kind") == "event"
        }
        mapping = self.repo.get_member_track_map()
        candidates: list[tuple[int, NewsEvent, str]] = []
        ordered = sorted(events, key=lambda e: float(e.score or 0.0), reverse=True)
        for rank, ev in enumerate(ordered, 1):
            counts: Counter[str] = Counter()
            for m in (ev.members or [ev.lead]):
                if m is not None:
                    tid = mapping.get(m.id)
                    if tid:
                        counts[tid] += 1
            matched = dict(counts)
            if rank > SNAPSHOT_LIMIT and not (set(matched) & watched_event_ids):
                continue
            tid = self.ensure_track_for_event(ev, now=now, matched=matched)
            candidates.append((rank, ev, tid))

        track_for_key: dict[str, str] = {}
        for rank, ev, tid in candidates:
            track_for_key[ev.key] = tid
            self.repo.record_snapshot(
                tid, now, float(ev.score or 0.0), int(ev.level or 0),
                int(ev.platform_count or 0), int(ev.views_total or 0), rank,
            )

        alerts: list[dict] = []
        if cfg.get("notifications", True):
            try:
                alerts = self.evaluate_watches(ordered, track_for_key, now=now)
            except Exception:  # noqa: BLE001 提醒失败不能影响抓取主流程
                log.exception("评估关注提醒失败")
        try:
            retention = int(self.ctx.settings.get("retention_days", 7))
            self.repo.purge_tracking(now - max(30, retention * 4) * 86400, keep_track_ids=list(track_for_key.values()))
        except Exception:  # noqa: BLE001
            log.exception("清理追踪历史失败")
        return alerts

    # ------------------------------------------------------------------ 关注规则
    def add_event_watch(self, track_id: str, title: str, now: float | None = None) -> int:
        now = time.time() if now is None else float(now)
        snaps = self.repo.get_snapshots(track_ids=[track_id]).get(track_id) or []
        if snaps:
            last = snaps[-1]
            baseline = {
                "last_score": float(last.get("score") or 0.0),
                "last_platform_count": int(last.get("platform_count") or 0),
                "last_level": int(last.get("level") or 0),
                "last_rank": int(last.get("rank") or 0),
            }
        else:
            track = self.repo.get_track(track_id) or {}
            baseline = {
                "last_score": float(track.get("last_score") or 0.0),
                "last_platform_count": int(track.get("platform_count") or 0),
                "last_level": int(track.get("level") or 0),
                "last_rank": 0,
            }
        return self.repo.add_watch("event", track_id, title, now, baseline=baseline)

    def remove_event_watch(self, track_id: str) -> bool:
        watch = self.repo.find_watch("event", track_id)
        if not watch:
            return False
        return self.repo.remove_watch(int(watch["id"]))

    def is_watching_event(self, track_id: str | None) -> bool:
        if not track_id:
            return False
        watch = self.repo.find_watch("event", track_id)
        return bool(watch and watch.get("enabled"))

    def toggle_event_watch(self, track_id: str, title: str, now: float | None = None) -> bool:
        if self.is_watching_event(track_id):
            self.remove_event_watch(track_id)
            return False
        self.add_event_watch(track_id, title, now=now)
        return True

    def add_watch(self, kind: str, value: str, label: str | None = None,
                  now: float | None = None) -> int:
        kind = (kind or "").strip().lower()
        value = (value or "").strip()
        if kind not in ("keyword", "category"):
            raise ValueError("仅支持 keyword 或 category 关注类型")
        if not value:
            raise ValueError("关注内容不能为空")
        if kind == "category" and value not in Category.values():
            raise ValueError(f"未知板块：{value}")
        now = time.time() if now is None else float(now)
        return self.repo.add_watch(kind, value, label or value, now)

    def remove_watch(self, watch_id: int) -> bool:
        return self.repo.remove_watch(watch_id)

    # ------------------------------------------------------------------ 提醒评估
    def evaluate_watches(self, events: list[NewsEvent], track_for_key: dict[str, str],
                         now: float | None = None) -> list[dict]:
        now = time.time() if now is None else float(now)
        cfg = self._cfg()
        top_n = int(cfg.get("top_n", 10))
        jump = float(cfg.get("score_jump", 6.0))
        spread = int(cfg.get("platform_spread", 3))
        rank_jump = int(cfg.get("rank_jump", 4))

        current_by_track: dict[str, dict] = {}
        for rank, ev in enumerate(events, 1):
            tid = track_for_key.get(ev.key)
            if tid and tid not in current_by_track:
                current_by_track[tid] = {"rank": rank, "event": ev}

        new_alerts: list[dict] = []
        for watch in self.repo.list_watches():
            kind = watch.get("kind")
            wid = int(watch["id"])
            if kind == "event":
                alert = self._eval_event_watch(watch, current_by_track, now, top_n, jump, spread, rank_jump)
                if alert:
                    new_alerts.append(alert)
            elif kind in ("keyword", "category"):
                new_alerts.extend(self._eval_match_watch(watch, current_by_track, now, top_n, jump))
        return new_alerts

    def _eval_event_watch(self, watch: dict, current_by_track: dict[str, dict], now: float,
                          top_n: int, jump: float, spread: int, rank_jump: int) -> dict | None:
        wid = int(watch["id"])
        tid = watch["value"]
        info = current_by_track.get(tid)
        if not info:
            return None
        ev: NewsEvent = info["event"]
        rank = int(info["rank"])
        cur_score = float(ev.score or 0.0)
        cur_plat = int(ev.platform_count or 0)
        cur_level = int(ev.level or 0)
        last_score = float(watch.get("last_score") or 0.0)
        last_plat = int(watch.get("last_platform_count") or 0)
        last_level = int(watch.get("last_level") or 0)
        last_rank = int(watch.get("last_rank") or 0)

        if last_score <= 0 and last_plat <= 0 and last_level <= 0 and last_rank <= 0:
            # 刚关注、此前还没有基线：静默记录第一条基线，不误报
            self.repo.update_watch_state(
                wid, label=ev.title, last_score=cur_score, last_platform_count=cur_plat,
                last_level=cur_level, last_rank=rank,
            )
            return None

        triggers: list[tuple[str, str]] = []
        if rank <= top_n and (last_rank <= 0 or last_rank > top_n):
            triggers.append(("进入全站 TOP 10", f"当前排名第 {rank} 位"))
        elif last_rank > 0 and rank <= last_rank - rank_jump:
            triggers.append(("排名快速上升", f"从第 {last_rank} 位升至第 {rank} 位"))
        if cur_plat > last_plat and cur_plat >= spread:
            triggers.append(("跨平台扩散", f"报道平台从 {last_plat} 个增至 {cur_plat} 个"))
        if cur_level > last_level:
            triggers.append(("等级升级", f"升级为「{ev.level_enum.label}」"))
        score_delta = cur_score - last_score
        if score_delta >= jump:
            triggers.append(("热度快速上涨", f"综合热度 {last_score:.1f} → {cur_score:.1f}（+{score_delta:.1f}）"))

        alert = None
        last_alert_at = float(watch.get("last_alert_at") or 0.0)
        if triggers:
            rule = triggers[0][0] if len(triggers) == 1 else "多重触发"
            detail = "；".join(f"{r}：{d}" for r, d in triggers)
            alert = self.repo.add_alert(
                now, wid, tid, "event", rule, ev.title, detail,
                dedup_key=f"event:{wid}:{tid}:{int(now // 60)}",
            )
            if alert:
                last_alert_at = now
        self.repo.update_watch_state(
            wid, label=ev.title, last_score=cur_score, last_platform_count=cur_plat,
            last_level=cur_level, last_rank=rank, last_alert_at=last_alert_at,
        )
        return alert

    def event_matches_watch(self, watch: dict, ev: NewsEvent) -> bool:
        """公开规则匹配：供关注简报、命中事件列表等展示查询复用同一套判定。"""
        return self._matches_watch(watch, ev)

    def _matches_watch(self, watch: dict, ev: NewsEvent) -> bool:
        kind = watch.get("kind")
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

    def _eval_match_watch(self, watch: dict, current_by_track: dict[str, dict], now: float,
                          top_n: int, jump: float) -> list[dict]:
        wid = int(watch["id"])
        value = str(watch.get("value") or "")
        kind = str(watch.get("kind") or "")
        matches: list[tuple[int, NewsEvent, str]] = []
        for tid, info in current_by_track.items():
            ev: NewsEvent = info["event"]
            if self._matches_watch(watch, ev):
                matches.append((int(info["rank"]), ev, tid))
        matches.sort(key=lambda item: (item[0], -float(item[1].score or 0.0)))

        produced: list[dict] = []
        for rank, ev, tid in matches[:30]:
            prev, is_new = self.repo.upsert_watch_match(wid, tid, now, ev.score, rank, ev.level)
            triggers: list[tuple[str, str]] = []
            if is_new:
                if rank <= top_n:
                    triggers.append(("新事件进入 TOP 10", f"「{value}」相关事件排名第 {rank}，综合热度 {ev.score:.1f}"))
                elif int(ev.level) >= int(HighlightLevel.HOT):
                    triggers.append(("相关事件达到热点", f"「{value}」相关事件达到「{ev.level_enum.label}」，综合热度 {ev.score:.1f}"))
            else:
                prev_rank = int((prev or {}).get("last_rank") or 0)
                prev_level = int((prev or {}).get("last_level") or 0)
                prev_score = float((prev or {}).get("last_score") or 0.0)
                if rank <= top_n and (prev_rank <= 0 or prev_rank > top_n):
                    triggers.append(("进入全站 TOP 10", f"相关事件升至第 {rank} 位"))
                if int(ev.level) > prev_level:
                    triggers.append(("等级升级", f"升至「{ev.level_enum.label}」"))
                if float(ev.score or 0.0) - prev_score >= jump:
                    triggers.append(("热度快速上涨", f"综合热度 {prev_score:.1f} → {float(ev.score or 0.0):.1f}"))
            if triggers and len(produced) < 3:
                rule = triggers[0][0] if len(triggers) == 1 else "多重触发"
                detail = "；".join(f"{r}：{d}" for r, d in triggers)
                alert = self.repo.add_alert(
                    now, wid, tid, kind, rule, ev.title, detail,
                    dedup_key=f"match:{wid}:{tid}:{int(now // 60)}",
                )
                if alert:
                    produced.append(alert)
                    self.repo.update_watch_state(wid, last_alert_at=now)
        return produced

    # ------------------------------------------------------------------ 展示查询
    def timeline_for(self, event: NewsEvent) -> EventTimeline:
        return build_timeline(event)

    def trend_for_event(self, event: NewsEvent, now: float | None = None,
                        window_hours: float = 72.0, create: bool = False) -> dict | None:
        tid = self.track_id_for_event(event, create=create, now=now)
        if not tid:
            return None
        snaps = self.repo.get_snapshots(track_ids=[tid]).get(tid) or []
        info = analyze_trend(snaps, now=now, window_hours=window_hours)
        payload = info.to_dict()
        payload["track_id"] = tid
        payload["snapshot_count"] = len(snaps)
        return payload

    def front_trend_data(self, events: list[NewsEvent], now: float | None = None
                         ) -> tuple[dict[str, dict], list[str]]:
        """头版使用：返回 {事件 key: 趋势字典} 和“新晋上榜”事件 key 列表。"""
        if not events:
            return {}, []
        now = time.time() if now is None else float(now)
        mapping = self.repo.get_member_track_map()
        track_for_key = self.resolve_track_ids(events, mapping)
        window_hours = float(self.ctx.settings.get("display_window_hours", 72))
        snapshots = self.repo.get_snapshots(since_ts=now - max(window_hours, 12.0) * 3600.0)
        trend_map: dict[str, dict] = {}
        for ev in events:
            tid = track_for_key.get(ev.key)
            snaps = snapshots.get(tid) or []
            if snaps:
                info = analyze_trend(snaps, now=now, window_hours=window_hours)
                trend_map[ev.key] = info.to_dict()
        new_keys = compute_new_entries(
            events, track_for_key, snapshots, top_n=int(self._cfg().get("top_n", 10)),
        )
        return trend_map, new_keys