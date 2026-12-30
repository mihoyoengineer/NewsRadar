# -*- coding: utf-8 -*-
"""v0.6.0 事件追踪测试：时间线、趋势判断、稳定轨道、关注规则与提醒。"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from news_radar.config import Settings  # noqa: E402
from news_radar.models import NewsItem  # noqa: E402
from news_radar.processing.events import group_events  # noqa: E402
from news_radar.storage.repository import Repository  # noqa: E402
from news_radar.tracking import (  # noqa: E402
    TREND_COOLING,
    TREND_NEW,
    TREND_RISING,
    TREND_STEADY,
    TREND_SURGE,
    TrackingService,
    analyze_trend,
    build_timeline,
    compute_new_entries,
)


def make_item(item_id: str, title: str, *, source_id: str = "src_a", source_name: str = "测试源",
              score: float = 60.0, level: int = 1, category: str = "科技",
              cluster_key: str = "c1", views: int | None = None,
              published_at: float | None = None, summary: str = "") -> NewsItem:
    ts = time.time() if published_at is None else published_at
    return NewsItem(
        id=item_id, title=title, url=f"https://example.com/{item_id}",
        source_id=source_id, source_name=source_name, category=category, summary=summary,
        views=views, comments=None, rank=None, is_board=False, source_weight=0.8,
        score=score, level=level, breakdown={}, cluster_key=cluster_key, cluster_size=1,
        hot_terms=[], activity_at=ts, first_seen_at=ts, last_seen_at=ts, published_at=ts,
    )


class TrackingBase(unittest.TestCase):
    tracking_cfg = {"top_n": 10, "score_jump": 6.0, "platform_spread": 3, "rank_jump": 4}

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Repository(Path(self.tmp.name) / "tracking.db")
        self.settings = Settings({"tracking": dict(self.tracking_cfg)})
        self.ctx = SimpleNamespace(repo=self.repo, settings=self.settings)
        self.tracker = TrackingService(self.ctx)

    def tearDown(self) -> None:
        self.repo.close()
        self.tmp.cleanup()


class TimelineTests(unittest.TestCase):
    def test_build_timeline_orders_and_marks_stages(self) -> None:
        base = 1_700_000_000.0
        items = [
            make_item("m4", "最新跟进", source_name="平台D", score=55, cluster_key="ev", published_at=base + 3 * 3600),
            make_item("m2", "第一次扩散", source_name="平台B", score=60, cluster_key="ev", published_at=base + 1 * 3600),
            make_item("m1", "首发报道", source_name="平台A", score=50, cluster_key="ev", published_at=base),
            make_item("m3", "峰值报道", source_name="平台C", score=88, cluster_key="ev", published_at=base + 2 * 3600),
        ]
        ev = group_events(items)[0]
        tl = build_timeline(ev)
        self.assertEqual([e.member_id for e in tl.entries], ["m1", "m2", "m3", "m4"])
        self.assertEqual([e.stage for e in tl.entries], ["首发", "扩散", "峰值", "最新进展"])
        self.assertTrue(tl.entries[0].is_first)
        self.assertTrue(tl.entries[2].is_peak)
        self.assertTrue(tl.entries[3].is_latest)
        self.assertAlmostEqual(tl.duration_hours, 3.0, places=3)
        self.assertEqual(tl.stage_counts["首发"], 1)
        self.assertEqual(tl.stage_counts["扩散"], 1)

    def test_two_member_timeline_marks_latest_peak(self) -> None:
        base = 1_700_000_000.0
        items = [
            make_item("a", "首发", cluster_key="ev", score=50, published_at=base),
            make_item("b", "后续高峰", source_id="src_b", cluster_key="ev", score=79, published_at=base + 600),
        ]
        tl = build_timeline(group_events(items)[0])
        self.assertEqual([e.stage for e in tl.entries], ["首发", "峰值 · 最新进展"])

    def test_single_member_timeline(self) -> None:
        ev = group_events([make_item("only", "只有一条", cluster_key="solo")])[0]
        tl = build_timeline(ev)
        self.assertEqual(len(tl.entries), 1)
        self.assertEqual(tl.entries[0].stage, "首发")
        self.assertEqual(tl.duration_hours, 0.0)


class TrendTests(unittest.TestCase):
    def _snaps(self, scores: list[float], now: float) -> list[dict]:
        step = 1800.0
        return [
            {"ts": now - (len(scores) - 1 - i) * step, "score": s}
            for i, s in enumerate(scores)
        ]

    def test_trend_states(self) -> None:
        now = 1_700_000_000.0
        self.assertEqual(analyze_trend([], now=now).state, TREND_NEW)
        self.assertEqual(analyze_trend(self._snaps([60], now), now=now).state, TREND_NEW)

        steady = analyze_trend(self._snaps([60.0, 60.4, 60.6], now), now=now)
        self.assertEqual(steady.state, TREND_STEADY)
        self.assertIn("平稳", steady.label)

        rising = analyze_trend(self._snaps([60.0, 61.0, 62.5, 64.0], now), now=now)
        self.assertEqual(rising.state, TREND_RISING)
        self.assertIn("升温", rising.label)
        self.assertGreater(rising.delta, 0)

        surge = analyze_trend(self._snaps([60.0, 62.0, 68.0], now), now=now)
        self.assertEqual(surge.state, TREND_SURGE)
        self.assertIn("快速升温", surge.label)

        cooling = analyze_trend(self._snaps([72.0, 70.0, 64.0], now), now=now)
        self.assertEqual(cooling.state, TREND_COOLING)
        self.assertIn("降温", cooling.label)

    def test_trend_window_drops_old_points(self) -> None:
        now = 1_700_000_000.0
        snaps = [
            {"ts": now - 100 * 3600, "score": 95.0},
            {"ts": now - 2 * 3600, "score": 60.0},
            {"ts": now - 1 * 3600, "score": 61.0},
            {"ts": now, "score": 66.0},
        ]
        info = analyze_trend(snaps, now=now, window_hours=72.0)
        self.assertEqual(len(info.points), 3)
        self.assertEqual(info.state, TREND_SURGE)

    def test_compute_new_entries_uses_previous_rank(self) -> None:
        now = 1_700_000_000.0
        events = [
            group_events([make_item("a", "事件A", cluster_key="A", score=90, published_at=now)])[0],
            group_events([make_item("b", "事件B", cluster_key="B", score=80, published_at=now)])[0],
        ]
        track_for_key = {"A": "tr_a", "B": "tr_b"}
        snapshots = {
            "tr_a": [{"ts": now - 300, "score": 85, "rank": 3}, {"ts": now, "score": 90, "rank": 1}],
            "tr_b": [{"ts": now - 300, "score": 80, "rank": 1}, {"ts": now, "score": 80, "rank": 2}],
        }
        new_keys = compute_new_entries(events, track_for_key, snapshots, top_n=2)
        self.assertEqual(new_keys, ["A"])
        self.assertEqual(compute_new_entries(events, track_for_key, snapshots, top_n=1), ["A"])


class SnapshotAndWatchTests(TrackingBase):
    def _events(self, *, score: float = 60.0, extra_member: bool = False,
                title: str = "人工智能芯片发布", category: str = "科技",
                cluster_key: str = "c1", ts: float | None = None) -> list:
        ts = time.time() if ts is None else ts
        items = [
            make_item("a1", title, source_id="src_a", source_name="平台A", score=score,
                      category=category, cluster_key=cluster_key, published_at=ts),
            make_item("a2", title + "（跟进）", source_id="src_b", source_name="平台B", score=score - 4,
                      category=category, cluster_key=cluster_key, published_at=ts - 60),
        ]
        if extra_member:
            items.append(make_item("a3", title + "（热议）", source_id="src_c", source_name="平台C",
                                   score=score - 8, category=category, cluster_key=cluster_key,
                                   published_at=ts - 120))
        return group_events(items)

    def test_track_is_stable_when_event_key_changes(self) -> None:
        now = 1_700_000_000.0
        ev1 = self._events(score=70.0, cluster_key="k1", ts=now)[0]
        self.tracker.snapshot_events([ev1], now=now)
        tid = self.tracker.track_id_for_event(ev1)
        self.assertIsNotNone(tid)
        ev2 = self._events(score=73.0, extra_member=True, cluster_key="k2", ts=now + 300)[0]
        self.assertNotEqual(ev1.key, ev2.key)
        self.tracker.snapshot_events([ev2], now=now + 300)
        self.assertEqual(self.tracker.track_id_for_event(ev2), tid)
        snaps = self.repo.get_snapshots(track_ids=[tid]).get(tid) or []
        self.assertEqual(len(snaps), 2)
        self.assertEqual([round(s["score"], 1) for s in snaps], [70.0, 73.0])
        track = self.repo.get_track(tid)
        self.assertEqual(track["last_key"], ev2.key)
        self.assertAlmostEqual(track["peak_score"], 73.0)

    def test_event_watch_alerts_on_score_jump_and_platform_spread(self) -> None:
        now = 1_700_000_000.0
        ev1 = self._events(score=60.0, cluster_key="k1", ts=now)[0]
        self.tracker.snapshot_events([ev1], now=now)
        tid = self.tracker.track_id_for_event(ev1)
        self.tracker.add_event_watch(tid, ev1.title, now=now)
        self.assertTrue(self.tracker.is_watching_event(tid))
        self.assertEqual(self.repo.list_alerts(), [])

        ev2 = self._events(score=70.0, extra_member=True, cluster_key="k2", ts=now + 300)[0]
        self.assertEqual(ev2.platform_count, 3)
        alerts = self.tracker.snapshot_events([ev2], now=now + 300)
        self.assertEqual(len(alerts), 1)
        alert = alerts[0]
        self.assertEqual(alert["kind"], "event")
        self.assertEqual(alert["track_id"], tid)
        self.assertIn("跨平台扩散", alert["detail"])
        self.assertIn("热度快速上涨", alert["detail"])
        self.assertEqual(self.repo.count_unread_alerts(), 1)

        # 同一状态再次快照（没有新的变化）不应重复提醒
        again = self.tracker.snapshot_events([ev2], now=now + 600)
        self.assertEqual(again, [])
        self.assertEqual(self.repo.count_unread_alerts(), 1)

        self.tracker.toggle_event_watch(tid, ev2.title, now=now + 900)
        self.assertFalse(self.tracker.is_watching_event(tid))

    def test_keyword_and_category_watches(self) -> None:
        now = 1_700_000_000.0
        ev = self._events(score=78.0, cluster_key="ai", title="人工智能芯片新品发布", ts=now)[0]
        kw_id = self.tracker.add_watch("keyword", "人工智能", now=now)
        self.assertEqual(self.tracker.add_watch("keyword", "人工智能", now=now), kw_id)
        cat_id = self.tracker.add_watch("category", "科技", now=now)
        with self.assertRaises(ValueError):
            self.tracker.add_watch("keyword", "   ")
        with self.assertRaises(ValueError):
            self.tracker.add_watch("category", "不存在板块")

        alerts = self.tracker.snapshot_events([ev], now=now)
        kinds = {a["kind"] for a in alerts}
        self.assertIn("keyword", kinds)
        self.assertIn("category", kinds)
        self.assertTrue(any("TOP 10" in a["rule"] for a in alerts if a["kind"] == "keyword"))
        self.assertEqual(len(self.repo.list_watch_matches(kw_id)), 1)
        self.assertEqual(len(self.repo.list_watch_matches(cat_id)), 1)

        # 没有变化的下一轮不应重复提醒
        alerts2 = self.tracker.snapshot_events([ev], now=now + 300)
        self.assertEqual(alerts2, [])

        self.assertTrue(self.tracker.remove_watch(kw_id))
        self.assertFalse(self.repo.find_watch("keyword", "人工智能"))
        self.assertTrue(self.repo.mark_alerts_read(now=now + 500) > 0)
        self.assertEqual(self.repo.count_unread_alerts(), 0)

    def test_front_trend_data_and_new_entries(self) -> None:
        now = 1_700_000_000.0
        self.settings._sanitize()
        self.settings.data["tracking"]["top_n"] = 2  # 绕过界面下限，验证“上一轮榜外→本轮榜内”判定

        def events(sa: float, sb: float, sc: float, ts: float):
            a = group_events([make_item("a1", "事件甲", source_id="sa", cluster_key="A", score=sa,
                                        published_at=ts, category="科技")])[0]
            b = group_events([make_item("b1", "事件乙", source_id="sb", cluster_key="B", score=sb,
                                        published_at=ts, category="经济金融")])[0]
            c = group_events([make_item("c1", "事件丙", source_id="sc", cluster_key="C", score=sc,
                                        published_at=ts, category="社会民生")])[0]
            return [a, b, c]

        evs1 = events(90, 80, 70, now)
        self.tracker.snapshot_events(evs1, now=now)
        evs2 = events(80, 88, 96, now + 300)
        self.tracker.snapshot_events(evs2, now=now + 300)

        trend_map, new_keys = self.tracker.front_trend_data(evs2, now=now + 300)
        self.assertIn("C", new_keys)
        self.assertNotIn("B", new_keys)  # 上一轮第 2，仍在 TOP 2，不是新晋
        self.assertEqual(trend_map["C"]["state"], TREND_SURGE)
        self.assertEqual(len(trend_map["C"]["points"]), 2)
        self.assertEqual(trend_map["A"]["state"], TREND_COOLING)

    def test_purge_keeps_watched_track_mapping(self) -> None:
        now = 1_700_000_000.0
        items = [make_item("keep1", "关注事件", cluster_key="keep", score=70, published_at=now)]
        ev = group_events(items)[0]
        self.tracker.snapshot_events([ev], now=now)
        tid = self.tracker.track_id_for_event(ev)
        self.tracker.add_event_watch(tid, ev.title, now=now)
        # 模拟文章被清理、快照过期：被关注轨道的成员映射仍应保留
        self.repo.purge_tracking(now + 100 * 86400)
        self.assertEqual(self.repo.find_tracks_for_articles(["keep1"]), {tid: 1})
        self.assertIsNotNone(self.repo.get_track(tid))


if __name__ == "__main__":
    unittest.main()