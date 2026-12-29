# -*- coding: utf-8 -*-
"""核心逻辑单元测试（不联网、不依赖界面）：python -m unittest discover -s tests -v"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from news_radar.config import Settings, load_category_keywords  # noqa: E402
from news_radar.models import HighlightLevel, NewsItem, format_count  # noqa: E402
from news_radar.processing.classifier import NewsClassifier  # noqa: E402
from news_radar.processing.dedupe import cluster_items, normalize_title, similarity  # noqa: E402
from news_radar.processing.scorer import HotScorer  # noqa: E402
from news_radar.collectors.rss import parse_feed  # noqa: E402
from news_radar.storage.repository import Repository  # noqa: E402
from news_radar.util import parse_datetime, to_int  # noqa: E402

RSS_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>测试源</title>
<item>
  <title>央行宣布降息 0.25 个百分点</title>
  <link>https://example.com/news/1.html</link>
  <description><![CDATA[<p>中国人民银行今日宣布<b>降息</b>，市场关注 A 股反应。</p>]]></description>
  <pubDate>Mon, 28 Dec 2026 14:30:50 GMT</pubDate>
  <guid>news-1</guid>
</item>
<item>
  <title>台风“海燕”登陆 沿海启动应急响应</title>
  <link>https://example.com/news/2.html</link>
  <description>多地暴雨</description>
  <pubDate>Mon, 28 Dec 2026 10:00:00 +0800</pubDate>
</item>
</channel></rss>"""

ATOM_SAMPLE = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom 源</title>
<entry>
  <title>某厂商发布新一代 AI 芯片</title>
  <link rel="alternate" href="https://example.com/atom/1"/>
  <summary>性能提升</summary>
  <published>2026-12-28T09:00:00Z</published>
  <id>atom-1</id>
</entry>
</feed>"""


def make_item(item_id="id1", title="测试标题", **kwargs) -> NewsItem:
    base = dict(
        id=item_id, title=title, url=f"https://example.com/{item_id}",
        source_id=kwargs.pop("source_id", "src_a"), source_name="测试源",
        category="科技", summary="", views=None, comments=None, rank=None,
        is_board=False, source_weight=0.8, score=0.0, level=0, breakdown={},
        cluster_key=None, cluster_size=1, hot_terms=[], activity_at=kwargs.pop("activity_at", time.time()),
        first_seen_at=time.time(), last_seen_at=time.time(), published_at=kwargs.pop("published_at", time.time()),
    )
    base.update(kwargs)
    return NewsItem(**base)


class UtilTests(unittest.TestCase):
    def test_to_int(self):
        self.assertEqual(to_int("40259779"), 40259779)
        self.assertEqual(to_int("4026万"), 40260000)
        self.assertEqual(to_int("1.2万"), 12000)
        self.assertEqual(to_int(7.9), 7)
        self.assertIsNone(to_int(None))
        self.assertIsNone(to_int("abc"))

    def test_format_count(self):
        self.assertEqual(format_count(40259779), "4026万")
        self.assertEqual(format_count(7810000), "781万")
        self.assertEqual(format_count(999), "999")
        self.assertEqual(format_count(150_000_000), "1.5亿")
        self.assertEqual(format_count(None), "")

    def test_parse_datetime(self):
        ts = parse_datetime("Mon, 28 Dec 2026 14:30:50 GMT")
        self.assertIsNotNone(ts)
        self.assertAlmostEqual(ts, 1798468250.0, delta=1.0)
        self.assertIsNotNone(parse_datetime("2026-12-28T22:35:46"))
        self.assertIsNotNone(parse_datetime("2026-12-28 22:35:46"))
        self.assertIsNone(parse_datetime("不是时间"))


class RssParserTests(unittest.TestCase):
    def test_parse_rss(self):
        entries = parse_feed(RSS_SAMPLE.encode("utf-8"))
        self.assertEqual(len(entries), 2)
        first = entries[0]
        self.assertEqual(first.title, "央行宣布降息 0.25 个百分点")
        self.assertEqual(first.link, "https://example.com/news/1.html")
        self.assertEqual(first.guid, "news-1")
        self.assertIn("降息", first.summary)
        self.assertNotIn("<b>", first.summary)
        self.assertIsNotNone(first.published_at)

    def test_parse_atom(self):
        entries = parse_feed(ATOM_SAMPLE.encode("utf-8"))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].link, "https://example.com/atom/1")
        self.assertEqual(entries[0].guid, "atom-1")
        self.assertIsNotNone(entries[0].published_at)


class ClassifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        keywords = load_category_keywords(ROOT / "config" / "category_keywords.json")
        cls.clf = NewsClassifier(keywords)

    def test_hint_wins(self):
        self.assertEqual(self.clf.classify("随便一个标题", hint="科技"), "科技")

    def test_keyword_classification(self):
        self.assertEqual(self.clf.classify("央行宣布降息 0.25 个百分点"), "经济金融")
        self.assertEqual(self.clf.classify("某厂商发布新一代 AI 大模型与芯片"), "科技")
        self.assertEqual(self.clf.classify("台风登陆 沿海多地暴雨 紧急救援"), "社会民生")
        self.assertEqual(self.clf.classify("国务院常务会议审议通过新规草案"), "时事政策")

    def test_unknown_title_is_other(self):
        self.assertEqual(self.clf.classify("今天中午吃了三碗米饭"), "其他")


class DedupeTests(unittest.TestCase):
    def test_normalize_and_similarity(self):
        a = normalize_title("【快讯】央行宣布降息 0.25 个百分点！")
        b = normalize_title("央行宣布降息0.25个百分点")
        self.assertIn("央行宣布降息025个百分点", a)
        self.assertGreater(similarity(a, b), 0.6)
        self.assertEqual(
            similarity(normalize_title("央行宣布降息 0.25 个百分点！"), b), 1.0
        )
        self.assertGreater(
            similarity(normalize_title("古巴宣布与美国断交"), normalize_title("古巴宣布与美国断绝外交关系")),
            0.3,
        )

    def test_cluster_cross_source(self):
        now = time.time()
        items = [
            make_item("a1", "古巴宣布与美国断交", source_id="baidu", url="https://x/1", activity_at=now),
            make_item("a2", "古巴宣布与美国断交", source_id="toutiao", url="https://x/2", activity_at=now - 10),
            make_item("a3", "古巴宣布与美国断交！", source_id="douyin", url="https://x/3", activity_at=now - 20),
            make_item("a4", "央行宣布降息 0.25 个百分点", source_id="rss1", url="https://x/4", activity_at=now),
            make_item("a5", "完全不同的一条新闻：某地举办马拉松比赛", source_id="rss2", url="https://x/5", activity_at=now),
        ]
        cluster_items(items)
        self.assertEqual(len({it.cluster_key for it in items[:3]}), 1)
        self.assertEqual({it.cluster_size for it in items[:3]}, {3})
        self.assertEqual(items[3].cluster_size, 1)
        self.assertEqual(items[4].cluster_size, 1)


class ScorerTests(unittest.TestCase):
    def make_scorer(self, **kwargs):
        weights = {"recency": 0.22, "views": 0.30, "source": 0.13, "hot_terms": 0.15, "cross_source": 0.20}
        thresholds = {"notable": 54, "hot": 66, "breaking": 80}
        hot_words = {"突发": 1.6, "降息": 1.2, "重磅": 1.4}
        return HotScorer(weights, thresholds, hot_words, **kwargs)

    def test_missing_views_renormalizes_weights(self):
        scorer = self.make_scorer()
        now = time.time()
        item = make_item(title="普通科技新闻", views=None, source_weight=0.8, activity_at=now)
        res = scorer.score(item, cluster_size=1, now=now)
        self.assertIsNone(res.breakdown["views"]["value"])
        self.assertEqual(res.breakdown["views"]["weight"], 0.0)
        effective = sum(res.breakdown[k]["weight"] for k in ("recency", "source", "hot_terms", "cross_source"))
        self.assertAlmostEqual(effective, 1.0, places=2)
        self.assertGreaterEqual(res.score, 0.0)
        self.assertLessEqual(res.score, 100.0)

    def test_views_and_cross_source_raise_score(self):
        scorer = self.make_scorer()
        now = time.time()
        plain = make_item("p1", "普通科技新闻", views=None, source_weight=0.8, activity_at=now)
        hot = make_item("p2", "普通科技新闻", views=30_000_000, source_weight=0.8, activity_at=now)
        s_plain = scorer.score(plain, 1, now).score
        s_hot = scorer.score(hot, 1, now).score
        s_cross = scorer.score(hot, 4, now).score
        self.assertGreater(s_hot, s_plain)
        self.assertGreater(s_cross, s_hot)
        self.assertEqual(scorer.score(hot, 4, now).level, int(HighlightLevel.BREAKING))

    def test_recency_decay(self):
        scorer = self.make_scorer()
        now = time.time()
        fresh = make_item("f", "普通新闻", views=1_000_000, activity_at=now)
        old = make_item("o", "普通新闻", views=1_000_000, activity_at=now - 24 * 3600)
        self.assertGreater(scorer.score(fresh, 1, now).score, scorer.score(old, 1, now).score)

    def test_hot_terms_and_levels(self):
        scorer = self.make_scorer()
        now = time.time()
        item = make_item("h", "突发：央行宣布降息", views=None, source_weight=0.9, activity_at=now)
        res = scorer.score(item, cluster_size=2, now=now)
        self.assertIn("突发", res.hot_terms)
        self.assertIn("降息", res.hot_terms)
        self.assertGreater(res.breakdown["hot_terms"]["value"], 0.5)
        self.assertEqual(scorer.level_for(10), 0)
        self.assertEqual(scorer.level_for(54), 1)
        self.assertEqual(scorer.level_for(66), 2)
        self.assertEqual(scorer.level_for(80), 3)


class SettingsTests(unittest.TestCase):
    def test_sanitize(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            s = Settings({"weights": {"recency": 2, "views": 2, "source": 0, "hot_terms": 0, "cross_source": 0},
                          "thresholds": {"notable": 90, "hot": 20, "breaking": 10}}, path)
            self.assertAlmostEqual(sum(s.weights.values()), 1.0, places=3)
            self.assertAlmostEqual(s.weights["recency"], 0.5, places=3)
            th = s.thresholds
            self.assertLess(th["notable"], th["hot"])
            self.assertLess(th["hot"], th["breaking"])
            s.save()
            s2 = Settings.load(path)
            self.assertEqual(s2.thresholds, th)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Repository(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.repo.close()
        self.tmp.cleanup()

    def test_upsert_and_score_roundtrip(self):
        now = time.time()
        item = NewsItem(
            id="i1", title="标题一", url="https://e/1", source_id="s1", source_name="源一",
            category="科技", summary="摘要", published_at=now - 100, first_seen_at=now, last_seen_at=now,
            views=1000, is_board=False, source_weight=0.8,
        )
        inserted, updated = self.repo.upsert_raw([item])
        self.assertEqual((inserted, updated), (1, 0))
        self.assertEqual(self.repo.existing_ids(["i1", "nope"]), {"i1"})

        # 第二轮：同 id 更新，first_seen 保留、last_seen 刷新、views 更新
        again = NewsItem(
            id="i1", title="标题一(更新)", url="https://e/1", source_id="s1", source_name="源一",
            category="科技", summary="新摘要", published_at=now - 100, first_seen_at=now + 999, last_seen_at=now + 50,
            views=5000, is_board=False, source_weight=0.8,
        )
        inserted, updated = self.repo.upsert_raw([again])
        self.assertEqual((inserted, updated), (0, 1))
        saved = self.repo.get_article("i1")
        self.assertEqual(saved.title, "标题一(更新)")
        self.assertEqual(saved.views, 5000)
        self.assertAlmostEqual(saved.first_seen_at, now, delta=1.0)
        self.assertAlmostEqual(saved.last_seen_at, now + 50, delta=1.0)

        # 回写评分
        saved.score = 77.5
        saved.level = 2
        saved.cluster_key = "ck"
        saved.cluster_size = 3
        saved.hot_terms = ["突发"]
        saved.breakdown = {"total": 77.5}
        saved.activity_at = now
        self.repo.update_scored([saved])
        got = self.repo.get_article("i1")
        self.assertEqual(got.score, 77.5)
        self.assertEqual(got.level, 2)
        self.assertEqual(got.cluster_size, 3)
        self.assertEqual(got.hot_terms, ["突发"])

        # 展示窗口查询
        displayed = self.repo.fetch_display(now - 3600)
        self.assertEqual([it.id for it in displayed], ["i1"])
        self.assertEqual(self.repo.fetch_display(now + 10), [])

        # 过期清理
        deleted = self.repo.purge(now + 1000)
        self.assertEqual(deleted, 1)
        self.assertIsNone(self.repo.get_article("i1"))

    def test_source_runs(self):
        self.repo.record_source_run("s1", 100.0, True, 30, 120)
        self.repo.record_source_run("s2", 101.0, False, 0, 5000, "timeout")
        runs = self.repo.get_source_runs()
        self.assertEqual(runs["s1"]["item_count"], 30)
        self.assertEqual(runs["s1"]["ok"], 1)
        self.assertEqual(runs["s2"]["ok"], 0)
        self.assertIn("timeout", runs["s2"]["error"])


if __name__ == "__main__":
    unittest.main()