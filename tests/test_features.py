# -*- coding: utf-8 -*-
"""本轮新增能力的单元测试：事件合并、去重改写、内容优先分类、自定义订阅、日报。

不联网、不依赖界面：python -m unittest discover -s tests -v
"""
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

from news_radar.collectors.base import CollectorError  # noqa: E402
from news_radar.collectors.custom import WebListCollector, WeiboHotCollector, ZhihuHotCollector  # noqa: E402
from news_radar.config import SourceStore, load_category_keywords  # noqa: E402
from news_radar.custom_sources import (  # noqa: E402
    add_custom_source,
    header_options,
    remove_custom_source,
)
from news_radar.models import NewsItem, SourceConfig  # noqa: E402
from news_radar.processing.classifier import NewsClassifier  # noqa: E402
from news_radar.processing.dedupe import cluster_items, normalize_title, similarity  # noqa: E402
from news_radar.processing.events import group_events  # noqa: E402
from news_radar.reporting import build_report, export_report, render_html, render_markdown  # noqa: E402
from news_radar.storage.repository import Repository  # noqa: E402


def make_item(item_id="id1", title="测试标题", **kwargs) -> NewsItem:
    now = time.time()
    base = dict(
        id=item_id, title=title, url=f"https://example.com/{item_id}",
        source_id=kwargs.pop("source_id", "src_a"), source_name=kwargs.pop("source_name", "测试源"),
        category=kwargs.pop("category", "科技"), summary=kwargs.pop("summary", ""),
        views=kwargs.pop("views", None), comments=None, rank=kwargs.pop("rank", None),
        is_board=kwargs.pop("is_board", False), source_weight=0.8,
        score=kwargs.pop("score", 0.0), level=kwargs.pop("level", 0),
        breakdown=kwargs.pop("breakdown", {}),
        cluster_key=kwargs.pop("cluster_key", None), cluster_size=kwargs.pop("cluster_size", 1),
        hot_terms=kwargs.pop("hot_terms", []),
        activity_at=kwargs.pop("activity_at", now), first_seen_at=now, last_seen_at=now,
        published_at=kwargs.pop("published_at", now),
    )
    base.update(kwargs)
    return NewsItem(**base)


class EventGroupTests(unittest.TestCase):
    def test_group_events_merges_platforms_and_votes_category(self):
        now = time.time()
        items = [
            make_item("a1", "古巴宣布与美国断交", source_id="toutiao", source_name="今日头条热榜",
                      category="时事政策", score=88.0, views=12_240_000, cluster_key="c1",
                      activity_at=now, hot_terms=["断交"], summary="古巴外交部宣布"),
            make_item("a2", "古巴宣布与美国断交", source_id="douyin", source_name="抖音热榜",
                      category="时事政策", score=86.5, views=11_230_000, cluster_key="c1",
                      activity_at=now - 5),
            make_item("a3", "古巴宣布与美国断交！", source_id="eastmoney", source_name="东方财富·7×24快讯",
                      category="经济金融", score=67.1, views=None, cluster_key="c1",
                      activity_at=now - 10),
            make_item("a4", "东方财富同一来源的第二条", source_id="eastmoney", source_name="东方财富·7×24快讯",
                      category="经济金融", score=60.0, cluster_key="c1", activity_at=now - 20),
            make_item("b1", "另一件独立事件", source_id="baidu", source_name="百度热搜",
                      category="社会民生", score=50.0, cluster_key="c2", activity_at=now - 30),
        ]
        events = group_events(items)
        self.assertEqual(len(events), 2)
        top = events[0]
        self.assertEqual(top.key, "c1")
        self.assertEqual(top.title, "古巴宣布与美国断交")
        # 4 条报道，但只有 3 个不同平台（东方财富两条只算一个平台，且排在前面平台之后）
        self.assertEqual(len(top.members), 4)
        self.assertEqual(top.platform_count, 3)
        self.assertEqual(top.platforms, ["今日头条热榜", "抖音热榜", "东方财富·7×24快讯"])
        self.assertEqual(top.views_total, 12_240_000 + 11_230_000)
        self.assertEqual(top.views_max, 12_240_000)
        self.assertEqual(top.category, "时事政策")
        self.assertEqual(top.score, 88.0)
        self.assertEqual(events[1].platform_count, 1)
        self.assertGreaterEqual(events[0].score, events[1].score)

    def test_unclustered_items_fall_back_to_id(self):
        events = group_events([make_item("x1"), make_item("x2")])
        self.assertEqual({e.key for e in events}, {"x1", "x2"})


class DedupeOverlapTests(unittest.TestCase):
    def test_overlap_rule_merges_rewritten_titles(self):
        a = normalize_title("中方强烈谴责美国对古巴发动打击")
        b = normalize_title("中方强烈谴责美对古巴动武")
        self.assertGreater(similarity(a, b), 0.65)

        now = time.time()
        items = [
            make_item("r1", "中方强烈谴责美国对古巴发动打击", source_id="s1", activity_at=now),
            make_item("r2", "中方强烈谴责美对古巴动武", source_id="s2", activity_at=now - 5),
            make_item("r3", "央行宣布降息 0.25 个百分点", source_id="s3", activity_at=now - 10),
        ]
        cluster_items(items)
        self.assertEqual(items[0].cluster_key, items[1].cluster_key)
        self.assertEqual(items[0].cluster_size, 2)
        self.assertNotEqual(items[0].cluster_key, items[2].cluster_key)


class ClassifierContentFirstTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clf = NewsClassifier(load_category_keywords(ROOT / "config" / "category_keywords.json"))

    def test_content_overrides_source_hint(self):
        # 来源是经济金融（东方财富），但内容明显是时政/科技 → 以内容为准
        self.assertEqual(
            self.clf.classify("美国将长鑫存储从涉军企业名单移除 商务部回应", hint="经济金融"),
            "时事政策",
        )
        self.assertEqual(
            self.clf.classify("某厂商发布新一代 AI 大模型与芯片", hint="经济金融"),
            "科技",
        )

    def test_hint_only_as_fallback(self):
        self.assertEqual(self.clf.classify("随便一个标题", hint="科技"), "科技")
        self.assertEqual(self.clf.classify("随便一个标题"), "其他")

    def test_custom_keyword_map_and_hint_bonus(self):
        clf = NewsClassifier({"科技": {"芯片": 2.0}, "经济金融": {"降息": 2.0}}, hint_bonus=1.0)
        # 标题命中权重×3=6 >= 2 → 科技，即使 hint 是经济金融
        self.assertEqual(clf.classify("国产芯片重大突破", hint="科技" and "经济金融"), "科技")
        scores = clf.category_scores("国产芯片重大突破", hint="经济金融")
        self.assertAlmostEqual(scores["科技"], 6.0, places=2)
        self.assertAlmostEqual(scores["经济金融"], 1.0, places=2)


class FakeHttp:
    """最小化的 HttpClient 替身：只实现采集器用到的方法。"""

    def __init__(self, text="", json_payload=None):
        self.text = text
        self.json_payload = json_payload
        self.headers_seen: list[dict | None] = []

    def get_text(self, url, headers=None, **kwargs):
        self.headers_seen.append(headers)
        return self.text

    def get_json(self, url, headers=None, **kwargs):
        self.headers_seen.append(headers)
        if isinstance(self.json_payload, Exception):
            raise self.json_payload
        return self.json_payload


class CustomSourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "sources.json"
        builtin = SourceConfig(id="builtin_1", name="内置源", kind="rss", url="https://builtin.example/feed",
                               category="自动", weight=0.8, enabled=True)
        self.store = SourceStore([builtin], self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_update_remove_custom_source(self):
        src, created = add_custom_source(
            self.store, name="我的博客", kind="rss", url="https://blog.example/feed.xml",
            weight=0.6, options={"cookie": "a=1"},
        )
        self.assertTrue(created)
        self.assertTrue(src.custom)
        self.assertTrue(src.id.startswith("custom_"))
        self.assertEqual(src.options, {"cookie": "a=1"})

        # 同一网址再次添加 → 更新而不是新增
        again, created2 = add_custom_source(
            self.store, name="我的博客（改名）", kind="web_list", url="https://blog.example/feed.xml", weight=0.9,
        )
        self.assertFalse(created2)
        self.assertEqual(again.id, src.id)
        self.assertEqual(again.name, "我的博客（改名）")
        self.assertEqual(again.weight, 0.9)
        self.assertEqual(len(self.store.sources), 2)

        # 预设平台同 kind 去重
        p1, c1 = add_custom_source(
            self.store, name="微博热搜", kind="weibo_hot",
            url="https://weibo.com/ajax/side/hotSearch", weight=0.85, options={"cookie": "SUB=xx"},
        )
        p2, c2 = add_custom_source(
            self.store, name="微博热搜", kind="weibo_hot",
            url="https://weibo.com/ajax/side/hotSearch", weight=0.8, options={"cookie": "SUB=yy"},
        )
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(p1.id, p2.id)
        self.assertEqual(p1.options["cookie"], "SUB=yy")

        # 删除：内置源不可删、自定义源可删
        self.assertFalse(remove_custom_source(self.store, "builtin_1"))
        self.assertTrue(remove_custom_source(self.store, src.id))
        self.assertEqual(len(self.store.sources), 2)

        # 持久化：重新读取仍带着 custom 标记与 Cookie
        reloaded = SourceStore.load(self.path)
        wb = reloaded.get("custom_" + p1.id.split("_", 1)[1])
        self.assertIsNotNone(wb)
        self.assertTrue(wb.custom)
        self.assertEqual(wb.options["cookie"], "SUB=yy")

    def test_validation_and_header_options(self):
        with self.assertRaises(ValueError):
            add_custom_source(self.store, name="", kind="rss", url="https://a.example")
        with self.assertRaises(ValueError):
            add_custom_source(self.store, name="x", kind="rss", url="ftp://a.example")
        w, _ = add_custom_source(self.store, name="x", kind="rss", url="https://a.example/feed", weight=5)
        self.assertEqual(w.weight, 1.0)

        opts = header_options(cookie=" SUB=1; ", user_agent="UA", referer="", include="/news/", exclude="")
        self.assertEqual(opts, {"cookie": "SUB=1;", "user_agent": "UA", "include": "/news/"})
        self.assertEqual(header_options("  ", "", "", "", ""), {})


class CustomCollectorTests(unittest.TestCase):
    def test_web_list_extracts_links_and_filters(self):
        html = """
        <html><body>
          <a href="/">首页</a>
          <a href="javascript:void(0)">点击</a>
          <a href="/news/101.html">央行宣布降息 0.25 个百分点 市场关注</a>
          <a href="/news/102.html">某厂商发布新一代 AI 大模型与芯片</a>
          <a href="/sports/103.html">某地举办马拉松比赛 报名开启</a>
          <a href="/news/104.html">短</a>
          <a href="/news/101.html">央行宣布降息 0.25 个百分点 市场关注</a>
        </body></html>
        """
        src = SourceConfig(id="c1", name="测试网页", kind="web_list", url="https://example.com/list/index.html",
                           category="自动", weight=0.7, enabled=True, custom=True,
                           options={"include": "/news/", "cookie": "sid=1"})
        http = FakeHttp(text=html)
        items = WebListCollector(src, http, max_items=10).fetch()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].title, "央行宣布降息 0.25 个百分点 市场关注")
        self.assertEqual(items[0].url, "https://example.com/news/101.html")
        self.assertEqual(items[0].rank, 1)
        self.assertEqual(items[0].item_id, "https://example.com/news/101.html")
        self.assertEqual(http.headers_seen[0].get("Cookie"), "sid=1")

    def test_web_list_empty_raises(self):
        src = SourceConfig(id="c1", name="空", kind="web_list", url="https://example.com/",
                           category="自动", weight=0.7, enabled=True, custom=True)
        with self.assertRaises(CollectorError):
            WebListCollector(src, FakeHttp(text="<html><a href='/'>首页</a></html>")).fetch()

    def test_zhihu_requires_cookie(self):
        src = SourceConfig(id="z1", name="知乎热榜", kind="zhihu_hot",
                           url="https://www.zhihu.com/api/v3/feed/topstory/hot-lists/total",
                           category="自动", weight=0.8, enabled=True, custom=True)
        with self.assertRaises(CollectorError):
            ZhihuHotCollector(src, FakeHttp()).fetch()

    def test_zhihu_parses_with_cookie(self):
        payload = {"data": [
            {"target": {"id": 123, "title": "<b>如何看待</b>今日热点事件？"},
             "detail_text": "2345 万热度"},
            {"target": {"id": 456, "title": "第二热门问题", "excerpt": "摘录"},
             "detail_text": "987 热度"},
        ]}
        src = SourceConfig(id="z1", name="知乎热榜", kind="zhihu_hot",
                           url="https://www.zhihu.com/api/v3/feed/topstory/hot-lists/total",
                           category="自动", weight=0.8, enabled=True, custom=True,
                           options={"cookie": "z_c0=abc"})
        http = FakeHttp(json_payload=payload)
        items = ZhihuHotCollector(src, http).fetch()
        self.assertEqual([i.title for i in items], ["如何看待 今日热点事件？", "第二热门问题"])
        self.assertEqual(items[0].views, 23_450_000)
        self.assertEqual(items[1].views, 987)
        self.assertEqual(items[0].url, "https://www.zhihu.com/question/123")
        self.assertEqual(items[0].rank, 1)
        self.assertEqual(http.headers_seen[0].get("Cookie"), "z_c0=abc")

    def test_weibo_parses_web_payload(self):
        payload = {"data": {"realtime": [
            {"word": "某事件冲上热搜", "num": 1234567, "realpos": 1},
            {"word": "第二条热搜", "num": 45678, "realpos": 2},
        ]}}
        src = SourceConfig(id="w1", name="微博热搜", kind="weibo_hot",
                           url="https://weibo.com/ajax/side/hotSearch",
                           category="自动", weight=0.85, enabled=True, custom=True)
        items = WeiboHotCollector(src, FakeHttp(json_payload=payload)).fetch()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].title, "某事件冲上热搜")
        self.assertEqual(items[0].views, 1234567)
        self.assertEqual(items[0].rank, 1)
        self.assertIn("s.weibo.com", items[0].url)


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Repository(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.repo.close()
        self.tmp.cleanup()

    def _seed(self, now: float) -> None:
        rows = [
            make_item("r1", "古巴宣布与美国断交", source_id="toutiao", source_name="今日头条热榜",
                      category="时事政策", score=88.0, level=3, views=12_240_000, cluster_key="c1",
                      activity_at=now - 60, hot_terms=["断交"],
                      breakdown={"total": 88.0}),
            make_item("r2", "古巴宣布与美国断交", source_id="douyin", source_name="抖音热榜",
                      category="时事政策", score=86.5, level=3, views=11_230_000, cluster_key="c1",
                      activity_at=now - 120, breakdown={"total": 86.5}),
            make_item("r3", "某地举办马拉松比赛", source_id="baidu", source_name="百度热搜",
                      category="社会民生", score=45.0, level=0, views=100_000, cluster_key="c2",
                      activity_at=now - 180, breakdown={"total": 45.0}),
            # 昨天的条目：不计入今日日报，但计入三日报
            make_item("old", "昨天的旧闻", source_id="baidu", source_name="百度热搜",
                      category="科技", score=71.0, level=2, views=500_000, cluster_key="c3",
                      activity_at=now - 26 * 3600, breakdown={"total": 71.0}),
        ]
        # 仓储按 published_at（榜单类按 last_seen_at）重算 activity_at，这里保持一致
        for r in rows:
            r.published_at = r.activity_at
        self.repo.upsert_raw(rows)
        for r in rows:
            r.last_seen_at = now
        self.repo.update_scored(rows)

    def test_daily_report_build_render_export(self):
        now = time.time()
        self._seed(now)
        ctx = SimpleNamespace(repo=self.repo)
        rep = build_report(ctx, "daily", now=now)
        self.assertEqual(rep.kind_label, "今日日报")
        self.assertEqual(rep.event_count, 2)       # 今日两条事件
        self.assertEqual(rep.item_count, 3)
        self.assertEqual(rep.multi_platform_count, 1)
        self.assertEqual(rep.platform_total, 3)
        self.assertEqual(rep.category_counts["时事政策"], 1)
        self.assertEqual(rep.category_counts["社会民生"], 1)
        self.assertEqual(rep.lead_events[0].platform_count, 2)
        self.assertIn("2 个平台火爆", render_markdown(rep))

        md = render_markdown(rep)
        self.assertIn("# 热点雷达 · 今日日报", md)
        self.assertIn("古巴宣布与美国断交", md)
        self.assertIn("今日头条热榜", md)
        html = render_html(rep, standalone=False)
        self.assertIn("热点雷达 · 今日日报", html)
        self.assertIn("平台火爆", html)
        self.assertIn("<html", render_html(rep, standalone=True).lower())

        md_path = export_report(rep, "md", self.tmp.name)
        html_path = export_report(rep, "html", self.tmp.name)
        self.assertEqual(md_path.name, f"热点雷达_今日日报_{time.strftime('%Y-%m-%d', time.localtime(now))}.md")
        self.assertTrue(md_path.exists())
        self.assertTrue(html_path.exists())
        self.assertIn("今日日报", md_path.read_text(encoding="utf-8"))
        self.assertIn("<html", html_path.read_text(encoding="utf-8").lower())
        with self.assertRaises(ValueError):
            export_report(rep, "pdf", self.tmp.name)

    def test_three_day_report_has_day_stats(self):
        now = time.time()
        self._seed(now)
        ctx = SimpleNamespace(repo=self.repo)
        rep = build_report(ctx, "three_day", now=now)
        self.assertEqual(rep.kind, "three_day")
        self.assertEqual(rep.title, "热点雷达 · 三日报")
        self.assertEqual(rep.event_count, 3)   # 今日 2 个 + 昨天 1 个
        self.assertEqual(rep.item_count, 4)
        self.assertEqual(len(rep.day_stats), 3)
        labels = [d[0] for d in rep.day_stats]
        self.assertIn("（今日）", labels[-1])
        self.assertEqual(rep.day_stats[-1][1], 2)   # 今日事件数
        self.assertEqual(rep.day_stats[-1][2], 3)   # 今日条目数
        md = render_markdown(rep)
        self.assertIn("分日走势", md)
        self.assertIn("三日报总览", md)
        self.assertIn("昨天的旧闻", md)


class CategoryExpansionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clf = NewsClassifier(load_category_keywords(ROOT / "config" / "category_keywords.json"))

    def test_every_category_has_keywords_and_theme_style(self):
        import json
        from news_radar.models import Category
        from news_radar.ui.theme import CATEGORY_STYLES
        from news_radar.reporting import CATEGORY_COLORS

        kw = json.loads((ROOT / "config" / "category_keywords.json").read_text(encoding="utf-8"))["keywords"]
        self.assertGreaterEqual(len(Category.values()), 13)
        for cat in Category.values():
            self.assertIn(cat, kw, f"{cat} 缺少关键词表")
            self.assertIn(cat, CATEGORY_STYLES, f"{cat} 缺少主题色")
            self.assertIn(cat, CATEGORY_COLORS, f"{cat} 缺少报告颜色")
            self.assertGreater(len(kw[cat]), 10)

    def test_new_category_representative_titles(self):
        cases = {
            "体育": "国足世预赛主场憾平 球迷赛后高呼换帅",
            "娱乐": "春节档电影票房突破50亿 多部新片定档",
            "文化教育": "多地中小学开学第一课聚焦传统文化教育",
            "健康医疗": "流感高发期儿科门诊排长队 医生提醒及时接种疫苗",
            "汽车出行": "多家车企公布新能源车销量 智能驾驶成竞争焦点",
            "房产家居": "多地优化楼市限购政策 二手房挂牌量上升",
            "国际": "联合国安理会就中东局势召开紧急会议 多方呼吁停火",
            "军事": "解放军东部战区开展实弹军演 航母编队参与演训",
        }
        for expected, title in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(self.clf.classify(title), expected)


class HotBoardExpansionTests(unittest.TestCase):
    def test_tencent_hot_parses_and_skips_tip(self):
        from news_radar.collectors.hot_boards import TencentHotCollector

        payload = {
            "ret": 0,
            "idlist": [{
                "newslist": [
                    {"id": "TIP42", "title": "以下为腾讯新闻热点排行榜", "url": ""},
                    {
                        "id": "20261229A001",
                        "title": "<em>特朗普</em>宣布新关税措施",
                        "url": "https://view.inews.qq.com/a/20261229A001",
                        "abstract": "<p>白宫发布声明</p>",
                        "time": "2026-12-29 09:30:00",
                        "hotEvent": {"hotScore": "1234567", "ranking": "1"},
                    },
                ],
            }],
        }
        src = SourceConfig(id="tencent_hot", name="腾讯热榜", kind="tencent_hot", category="auto")
        http = FakeHttp(json_payload=payload)
        items = TencentHotCollector(src, http).fetch()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "特朗普 宣布新关税措施")
        self.assertEqual(items[0].summary, "白宫发布声明")
        self.assertEqual(items[0].views, 1_234_567)
        self.assertEqual(items[0].rank, 1)
        self.assertIsNotNone(items[0].published_at)
        self.assertTrue(http.headers_seen[0].get("Referer"))

    def test_netease_hot_parses_and_builds_url(self):
        from news_radar.collectors.hot_boards import NetEaseHotCollector

        payload = {
            "data": {
                "list": [
                    {
                        "title": "网易热榜第一条新闻",
                        "docid": "ABC123",
                        "source": "网易新闻",
                        "publishTime": "2026-12-29 10:13:55",
                        "url": "https://m.163.com/news/article/ABC123.html",
                    },
                    {"title": "只带 docid 的条目", "docid": "XYZ789"},
                ],
            },
        }
        src = SourceConfig(id="netease_hot", name="网易热榜", kind="netease_hot", category="auto")
        items = NetEaseHotCollector(src, FakeHttp(json_payload=payload)).fetch()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].item_id, "ABC123")
        self.assertEqual(items[0].rank, 1)
        self.assertIsNotNone(items[0].published_at)
        self.assertEqual(items[1].url, "https://m.163.com/news/article/XYZ789.html")
        self.assertIsNone(items[1].published_at)

    def test_builtin_sources_config_is_valid(self):
        import json
        from news_radar.collectors import COLLECTOR_REGISTRY
        from news_radar.models import AUTO_CATEGORY, Category

        data = json.loads((ROOT / "config" / "sources.json").read_text(encoding="utf-8"))
        sources = data["sources"]
        ids = [s["id"] for s in sources]
        self.assertEqual(len(ids), len(set(ids)), "源 id 不能重复")
        self.assertGreaterEqual(len(sources), 30)
        valid_cats = set(Category.values()) | {AUTO_CATEGORY}
        for s in sources:
            self.assertIn(s["kind"], COLLECTOR_REGISTRY, f"{s['id']} 的采集器未注册")
            self.assertIn(s["category"], valid_cats, f"{s['id']} 的分类非法")
            self.assertTrue(s["url"].startswith("http"))
            if s.get("options", {}).get("max_items") is not None:
                self.assertGreater(int(s["options"]["max_items"]), 0)
        for required in ("tencent_hot", "netease_hot", "jiemian", "qbitai", "solidot",
                         "chinanews_world", "chinanews_sports", "chinanews_culture",
                         "chinanews_edu", "chinanews_health"):
            self.assertIn(required, ids)


if __name__ == "__main__":
    unittest.main()