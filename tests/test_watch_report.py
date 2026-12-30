# -*- coding: utf-8 -*-
"""v0.7.0 关注简报测试：按事件 / 关键词 / 板块关注规则生成专属简报与导出。"""
from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from news_radar.config import Settings  # noqa: E402
from news_radar.processing.events import group_events  # noqa: E402
from news_radar.reporting import (  # noqa: E402
    REPORT_KINDS,
    build_report,
    export_report,
    render_html,
    render_markdown,
)
from news_radar.storage.repository import Repository  # noqa: E402
from news_radar.tracking import TrackingService  # noqa: E402
from tests.test_tracking import make_item  # noqa: E402


class WatchReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Repository(Path(self.tmp.name) / "watch_report.db")
        self.settings = Settings({"display_window_hours": 72, "tracking": {"top_n": 10}})
        self.ctx = SimpleNamespace(repo=self.repo, settings=self.settings)
        self.tracker = TrackingService(self.ctx)
        self.ctx.tracking = self.tracker
        self.now = 1_700_000_000.0

    def tearDown(self) -> None:
        self.repo.close()
        self.tmp.cleanup()

    def _seed_items(self) -> None:
        ts = self.now
        items = [
            make_item("ai1", "某公司发布人工智能大模型", source_id="src_a", source_name="科技日报",
                      category="科技", cluster_key="ai", score=82, level=2, published_at=ts - 1800,
                      summary="新模型在推理能力上大幅提升。"),
            make_item("ai2", "人工智能大模型引发行业热议", source_id="src_b", source_name="财经快讯",
                      category="科技", cluster_key="ai", score=76, level=2, published_at=ts - 900),
            make_item("fin1", "央行宣布降息支持实体经济", source_id="src_c", source_name="经济观察",
                      category="经济金融", cluster_key="fin", score=70, level=2, published_at=ts - 1000),
            make_item("sport1", "足球联赛决赛落幕", source_id="src_d", source_name="体育晨报",
                      category="体育", cluster_key="sport", score=65, level=1, published_at=ts - 700),
        ]
        self.repo.upsert_raw(items)
        return group_events(self.repo.fetch_display(ts - 86400, limit=100))

    def test_watch_report_without_rules_is_graceful(self) -> None:
        self.assertIn("watch", REPORT_KINDS)
        rep = build_report(self.ctx, "watch", now=self.now)
        self.assertEqual(rep.kind, "watch")
        self.assertIn("关注简报", rep.title)
        self.assertEqual(rep.event_count, 0)
        self.assertIsNotNone(rep.watch)
        md = render_markdown(rep)
        self.assertIn("还没有设置关注规则", md)
        html = render_html(rep, standalone=True)
        self.assertIn("关注简报总览", html)

    def test_watch_report_collects_event_keyword_category_and_alerts(self) -> None:
        events = self._seed_items()
        self.assertTrue(events)
        # 第一轮快照建立轨道
        self.tracker.snapshot_events(events, now=self.now - 600)

        ai_event = next(ev for ev in events if ev.title.startswith("某公司"))
        ai_tid = self.tracker.track_id_for_event(ai_event)
        self.assertIsNotNone(ai_tid)
        self.tracker.add_watch("keyword", "人工智能", "人工智能", now=self.now - 500)
        self.tracker.add_watch("category", "经济金融", "经济金融", now=self.now - 500)
        self.tracker.add_event_watch(ai_tid, ai_event.title, now=self.now - 500)

        # 第二轮：关注事件热度 +10，触发提醒
        boosted = copy.deepcopy(events)
        for ev in boosted:
            if ev.title.startswith("某公司"):
                ev.score = float(ev.score) + 10.0
        self.tracker.snapshot_events(boosted, now=self.now)

        rep = build_report(self.ctx, "watch", now=self.now)
        self.assertEqual(rep.kind, "watch")
        digest = rep.watch
        self.assertIsNotNone(digest)
        self.assertEqual(len(digest.watches), 3)
        self.assertEqual(digest.rule_counts, {"event": 1, "keyword": 1, "category": 1})

        hit_by_title = {h.event.title: h for h in digest.hits}
        self.assertIn("某公司发布人工智能大模型", hit_by_title)
        ai_hit = hit_by_title["某公司发布人工智能大模型"]
        self.assertIn("关注事件", ai_hit.reasons)
        self.assertIn("关键词「人工智能」", ai_hit.reasons)
        self.assertTrue(ai_hit.trend is not None)
        self.assertGreater(float(ai_hit.trend.get("delta") or 0.0), 0.0)
        self.assertIn("央行宣布降息支持实体经济", hit_by_title)
        self.assertIn("板块「经济金融」", hit_by_title["央行宣布降息支持实体经济"].reasons)
        self.assertNotIn("足球联赛决赛落幕", hit_by_title)

        self.assertEqual(len(digest.event_watches), 1)
        ew = digest.event_watches[0]
        self.assertIsNotNone(ew["event"])
        self.assertIsNotNone(ew["timeline"])
        self.assertGreaterEqual(len(ew["timeline"].entries), 2)
        self.assertTrue(digest.alerts)
        group_by_kind = {g.watch["kind"]: g for g in digest.groups}
        self.assertEqual(group_by_kind["keyword"].total, 1)
        self.assertEqual(group_by_kind["category"].total, 1)

        md = render_markdown(rep)
        self.assertIn("我的关注简报", md)
        self.assertIn("重点关注（事件关注）", md)
        self.assertIn("关注命中事件", md)
        self.assertIn("关键词「人工智能」", md)
        self.assertIn("本时段提醒", md)
        self.assertNotIn("None", md)

        html = render_html(rep, standalone=True)
        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("关注简报总览", html)
        self.assertIn("重点关注（事件关注）", html)
        self.assertIn("人工智能", html)

        out_md = export_report(rep, "md", out_dir=self.tmp.name)
        out_html = export_report(rep, "html", out_dir=self.tmp.name)
        self.assertIn("关注简报", out_md.name)
        self.assertTrue(out_md.exists() and out_md.stat().st_size > 100)
        self.assertTrue(out_html.exists() and out_html.stat().st_size > 100)

    def test_regular_reports_still_build(self) -> None:
        self._seed_items()
        daily = build_report(self.ctx, "daily", now=self.now)
        self.assertEqual(daily.kind, "daily")
        self.assertGreaterEqual(daily.event_count, 1)
        self.assertIn("# 热点雷达 · 今日日报", render_markdown(daily))
        three = build_report(self.ctx, "three_day", now=self.now)
        self.assertEqual(three.kind, "three_day")
        self.assertIn("三日报", three.title)


if __name__ == "__main__":
    unittest.main()