# -*- coding: utf-8 -*-
"""视频工坊单元测试：事实卡、文稿模板、大模型回填校验、字幕、画面渲染、管线降级与 FFmpeg 合成。

不联网（大模型与 Edge TTS 不实际请求）；画面渲染使用 Qt offscreen，不依赖桌面窗口。
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from news_radar.config import DEFAULT_SETTINGS, Settings  # noqa: E402
from news_radar.models import NewsItem  # noqa: E402
from news_radar.processing.events import group_events  # noqa: E402
from news_radar.storage.repository import Repository  # noqa: E402
from news_radar.video import (  # noqa: E402
    DISCLAIMER,
    ORIENTATION_SIZES,
    FrameRenderer,
    ScriptGenerationError,
    VideoOptions,
    VideoResult,
    VideoScene,
    VideoScript,
    build_event_fact,
    build_llm_messages,
    build_srt,
    build_template_script,
    collect_daily_facts,
    estimate_speech_seconds,
    find_ffmpeg,
    generate_video,
    llm_is_configured,
    options_from_settings,
    parse_llm_response,
    scene_duration_for,
    script_to_markdown,
    select_daily_events,
    single_meta,
    write_srt,
)
from news_radar.video.facts import clip_text, date_label, split_summary, summary_brief  # noqa: E402
from news_radar.video.pipeline import sanitize_filename  # noqa: E402
from news_radar.video.tts import split_subtitle_chunks  # noqa: E402


def make_item(item_id: str, title: str, category: str, score: float, cluster_key: str,
              source_id: str = "src_a", source_name: str = "测试平台A", **kwargs) -> NewsItem:
    now = time.time()
    return NewsItem(
        id=item_id,
        title=title,
        url=f"https://example.com/{item_id}",
        source_id=source_id,
        source_name=source_name,
        category=category,
        summary=kwargs.pop("summary", f"{title}的摘要说明。"),
        views=kwargs.pop("views", 1_000_000),
        cluster_key=cluster_key,
        score=score,
        hot_terms=kwargs.pop("hot_terms", ["热点"]),
        activity_at=now,
        first_seen_at=now,
        last_seen_at=now,
        published_at=now,
        **kwargs,
    )


def sample_events():
    now = time.time()
    items = [
        make_item("a1", "古巴宣布与美国断交", "国际", 88.5, "c1", source_id="toutiao", source_name="今日头条热榜",
                  views=23_000_000, summary="当地时间28日，古巴外交部在古巴国家饭店举行记者会。古巴外长罗德里格斯宣布与美国断绝外交关系。"),
        make_item("a2", "古巴宣布与美国断交", "国际", 82.0, "c1", source_id="douyin", source_name="抖音热榜",
                  views=15_000_000),
        make_item("a3", "东方财富：古巴断交消息引发市场关注", "经济金融", 72.0, "c1", source_id="eastmoney",
                  source_name="东方财富·7×24快讯", views=None),
        make_item("b1", "宁波地铁发生爆炸？官方辟谣", "社会民生", 79.0, "c2", source_id="weibo", source_name="微博热搜"),
        make_item("c1", "山姆499元羊毛大衣被抢断货", "经济金融", 76.4, "c3", source_id="toutiao2", source_name="今日头条热榜"),
        make_item("d1", "新模型发布：推理成本下降一半", "科技", 74.0, "c4", source_id="qbit", source_name="量子位"),
    ]
    for it in items:
        it.activity_at = now
    return group_events(items)


class VideoModelAndConfigTests(unittest.TestCase):
    def test_video_options_defaults_and_mask(self):
        opt = VideoOptions()
        self.assertEqual(opt.orientation, "vertical")
        self.assertEqual((opt.width, opt.height), ORIENTATION_SIZES["vertical"])
        self.assertEqual(opt.max_events, 3)
        d = opt.to_dict()
        self.assertEqual(d["orientation"], "vertical")
        opt2 = VideoOptions(orientation="horizontal", llm={"api_key": "sk-secret", "model": "m"})
        self.assertEqual((opt2.width, opt2.height), (1920, 1080))
        self.assertEqual(opt2.to_dict()["llm"]["api_key"], "***")

    def test_scene_and_script_roundtrip(self):
        scene = VideoScene(kind="cover", title="标题", narration="口播内容。", bullets=["a", "b"],
                           metrics=[{"label": "综合热度", "value": "88.5"}], platforms=["平台A"],
                           category="国际", level="爆点", score=88.5, duration=3.5)
        self.assertEqual(scene.kind_label, "封面")
        d = scene.to_dict()
        self.assertEqual(VideoScene.from_dict(d).title, "标题")
        script = VideoScript(kind="single", title="标题", scenes=[scene, VideoScene(duration=2.5)])
        self.assertAlmostEqual(script.total_duration, 6.0)
        back = VideoScript.from_dict(script.to_dict())
        self.assertEqual(len(back.scenes), 2)
        self.assertEqual(back.scenes[0].metrics[0]["value"], "88.5")

    def test_config_video_defaults_and_sanitize(self):
        settings = Settings(copy.deepcopy(DEFAULT_SETTINGS))
        video = settings.data["video"]
        self.assertEqual(video["orientation"], "vertical")
        self.assertEqual(video["max_events"], 3)
        self.assertEqual(video["llm"]["base_url"], "https://api.deepseek.com/v1")
        self.assertFalse(video["llm"]["enabled"])
        bad = copy.deepcopy(DEFAULT_SETTINGS)
        bad["video"].update({
            "orientation": "square", "fps": 999, "tts_engine": "weird", "max_events": 100,
            "bgm_volume": 9, "llm": {"enabled": True, "timeout": 1, "base_url": "http://x", "api_key": "k"},
        })
        s2 = Settings(bad)
        v2 = s2.data["video"]
        self.assertEqual(v2["orientation"], "vertical")
        self.assertEqual(v2["fps"], 60)
        self.assertEqual(v2["tts_engine"], "auto")
        self.assertEqual(v2["max_events"], 8)
        self.assertEqual(v2["bgm_volume"], 0.5)
        self.assertEqual(v2["llm"]["timeout"], 10.0)
        self.assertTrue(v2["llm"]["enabled"])

    def test_options_from_settings(self):
        data = copy.deepcopy(DEFAULT_SETTINGS)
        data["video"].update({"orientation": "horizontal", "tts_engine": "sapi", "max_events": 5,
                              "voice": "zh-CN-YunxiNeural", "rate": "+10%", "bgm_volume": 0.2})
        opt = options_from_settings(Settings(data))
        self.assertEqual(opt.orientation, "horizontal")
        self.assertEqual(opt.tts_engine, "sapi")
        self.assertEqual(opt.max_events, 5)
        self.assertEqual(opt.voice, "zh-CN-YunxiNeural")
        self.assertEqual(opt.rate, "+10%")
        self.assertAlmostEqual(opt.bgm_volume, 0.2)
        self.assertEqual(sanitize_filename('a/b:c*?"<>| 测试'), "abc_测试")


class VideoFactsAndScriptTests(unittest.TestCase):
    def test_fact_helpers(self):
        self.assertIn("年", date_label())
        self.assertEqual(clip_text("一二三四五六", 4), "一二三…")
        self.assertEqual(len(split_summary("第一句。第二句。第三句。第四句。", max_items=2)), 2)
        self.assertTrue(summary_brief("这是一段摘要。还有第二句。", 20).startswith("这是一段摘要"))
        ev = sample_events()[0]
        fact = build_event_fact(ev)
        self.assertEqual(fact["platform_count"], 3)
        self.assertEqual(fact["category"], "国际")
        self.assertGreater(fact["score"], 70)
        self.assertEqual(len(fact["member_titles"]), 1)  # 前两条标题相同，第三条原标题不同
        self.assertIn("今日头条热榜", fact["platforms"])

    def test_select_daily_events_diversifies(self):
        events = sample_events()
        chosen = select_daily_events(events, max_events=3)
        self.assertEqual(len(chosen), 3)
        self.assertEqual(len({e.category for e in chosen}), 3)
        self.assertEqual(chosen[0].score, max(e.score for e in chosen))

    def test_single_template_contains_facts_and_disclaimer(self):
        ev = sample_events()[0]
        fact = build_event_fact(ev)
        meta = single_meta(ev)
        script = build_template_script("single", [fact], meta)
        self.assertEqual(script.kind, "single")
        self.assertEqual([s.kind for s in script.scenes], ["cover", "point", "data", "outro"])
        self.assertTrue(all("跟进报道" not in s.heading and "多方跟进" not in s.heading for s in script.scenes))
        self.assertEqual(script.scenes[-1].footnote, DISCLAIMER)
        data_scene = script.scenes[2]
        self.assertEqual(data_scene.kind, "data")
        self.assertNotIn("跟进", data_scene.narration)
        for s in script.scenes:
            self.assertTrue(s.narration.endswith(("。", "！", "？", "”")), s.narration)
            for b in s.bullets:
                self.assertFalse(b.rstrip().endswith(("…", "...")), b)
        self.assertEqual(data_scene.event_key, ev.key)
        labels = [m["label"] for m in data_scene.metrics]
        self.assertIn("综合热度", labels)
        self.assertIn(f"{ev.platform_count} 个", [m["value"] for m in data_scene.metrics])
        self.assertEqual(data_scene.platforms[:3], fact["platforms"][:3])
        self.assertTrue(script.scenes[0].bullets)
        self.assertEqual(script.scenes[0].platform_total, ev.platform_count)
        md = script_to_markdown(script)
        self.assertIn(script.title, md)
        self.assertIn("原文为准", md)
        self.assertIn("综合热度", md)

    def test_daily_template_cover_and_scene_count(self):
        events = select_daily_events(sample_events(), 3)
        facts = [build_event_fact(e) for e in events]
        meta = {"kind": "daily", "date_label": "2026年12月29日 星期二", "date_short": "12月29日",
                "period_label": "今日 00:00 — 12:00", "event_count": 120, "item_count": 150,
                "platform_total": 26, "multi_platform_count": 30}
        script = build_template_script("daily", facts, meta)
        self.assertEqual(len(script.scenes), 5)
        self.assertEqual(script.scenes[0].kind, "cover")
        self.assertEqual(len(script.scenes[0].bullets), 3)
        self.assertEqual(script.scenes[0].platform_total, 26)
        self.assertIn("12月29日", script.scenes[0].title)
        self.assertEqual(script.scenes[-1].kind, "outro")
        self.assertIn("120", " ".join(script.scenes[-1].bullets))
        # 2 条时 4 个场景
        script2 = build_template_script("daily", facts[:2], meta)
        self.assertEqual(len(script2.scenes), 4)

    def test_llm_config_and_parse_backfills_facts(self):
        self.assertFalse(llm_is_configured({"enabled": False, "api_key": "k", "base_url": "u", "model": "m"}))
        self.assertFalse(llm_is_configured({"enabled": True, "api_key": "", "base_url": "u", "model": "m"}))
        cfg = {"enabled": True, "api_key": "k", "base_url": "https://example.com/v1", "model": "demo-model"}
        self.assertTrue(llm_is_configured(cfg))
        ev = sample_events()[0]
        fact = build_event_fact(ev)
        template = build_template_script("single", [fact], single_meta(ev))
        messages = build_llm_messages("single", [fact], single_meta(ev), template)
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn(ev.title, messages[1]["content"])
        self.assertIn("scenes", messages[1]["content"])

        raw_scenes = []
        for s in template.scenes:
            raw_scenes.append({
                "kind": "cover" if s.kind != "point" else "point",  # 即使 kind 乱写也以模板为准
                "title": "改写标题：" + s.title[:10],
                "heading": "改写小标题",
                "narration": "这是大模型改写后的口播内容，保留事实。",
                "bullets": ["改写要点一", "改写要点二"],
                "footnote": "改写注脚",
            })
        content = "```json\n" + json.dumps({"title": "改写总标题", "subtitle": "改写副标题", "scenes": raw_scenes},
                                           ensure_ascii=False) + "\n```"
        merged = parse_llm_response(content, template, model="demo-model")
        self.assertEqual(merged.generator, "llm:demo-model")
        self.assertEqual(merged.title, "改写总标题")
        self.assertEqual([s.kind for s in merged.scenes], [s.kind for s in template.scenes])
        self.assertEqual(merged.scenes[0].platform_total, template.scenes[0].platform_total)
        self.assertEqual(merged.scenes[0].platforms, template.scenes[0].platforms)
        self.assertEqual(merged.scenes[2].metrics, template.scenes[2].metrics)
        self.assertEqual(merged.scenes[1].platforms, template.scenes[1].platforms)
        self.assertEqual(merged.scenes[0].score, template.scenes[0].score)
        self.assertEqual(merged.scenes[1].category, template.scenes[1].category)
        self.assertEqual(merged.scenes[0].bullets, template.scenes[0].bullets)  # 封面要点仍来自模板
        self.assertTrue(all(s.narration.endswith("。") for s in merged.scenes))
        # 大模型口播/要点用省略号截断时，回退到完整模板句子，保证成片没有半句
        truncated = [dict(s, narration="这是被截断的口播……", bullets=["半截要点…", "另一个半截..."])
                     for s in raw_scenes]
        merged2 = parse_llm_response(
            json.dumps({"title": "t", "subtitle": "s", "scenes": truncated}, ensure_ascii=False), template)
        for got, base in zip(merged2.scenes, template.scenes):
            self.assertEqual(got.narration, base.narration)
            self.assertFalse(any(x.rstrip().endswith(("…", "...")) for x in got.bullets))
            if base.bullets:
                self.assertTrue(got.bullets)
                self.assertEqual(got.bullets, base.bullets)
        # 场景数量不符 / 非 JSON 必须报错
        with self.assertRaises(ScriptGenerationError):
            parse_llm_response('{"scenes": []}', template)
        with self.assertRaises(ScriptGenerationError):
            parse_llm_response("不是 JSON", template)


class VideoTtsAndSrtTests(unittest.TestCase):
    def test_estimate_and_scene_duration(self):
        short = estimate_speech_seconds("短句")
        long = estimate_speech_seconds("这是一段明显更长的口播文本，用来验证时长估算会随着字数增加而变长。")
        self.assertLess(short, long)
        self.assertGreaterEqual(scene_duration_for(""), 2.8)
        self.assertGreater(scene_duration_for("测试文本", 5.0), scene_duration_for("测试文本", 2.0))

    def test_srt_generation(self):
        scenes = [
            VideoScene(kind="cover", narration="第一句话。第二句话！", duration=4.0, speech_duration=3.1),
            VideoScene(kind="point", narration="这是一段没有配音的分镜口播内容，用于测试字幕时间按字数比例分配。", duration=5.0),
        ]
        chunks = split_subtitle_chunks(scenes[1].narration, max_chars=16)
        self.assertEqual("".join(chunks), scenes[1].narration)
        self.assertTrue(all(len(c) <= 16 for c in chunks))
        srt = build_srt(scenes)
        self.assertIn("1\n00:00:00,350 -->", srt)
        self.assertIn("4\n", srt)
        with tempfile.TemporaryDirectory() as td:
            p = write_srt(scenes, Path(td) / "a.srt")
            self.assertTrue(Path(p).exists())
            self.assertIn("第二句话", Path(p).read_text(encoding="utf-8"))


class VideoFramesAndPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QGuiApplication

        cls._app = QGuiApplication.instance() or QGuiApplication([])

    def _single_script(self) -> tuple[VideoScript, list[dict], dict]:
        ev = sample_events()[0]
        fact = build_event_fact(ev)
        meta = single_meta(ev)
        return build_template_script("single", [fact], meta), [fact], meta

    def test_frame_renderer_all_kinds_vertical_and_horizontal(self):
        script, _, _ = self._single_script()
        with tempfile.TemporaryDirectory() as td:
            for orient, (w, h) in ORIENTATION_SIZES.items():
                renderer = FrameRenderer(orient)
                for i, scene in enumerate(script.scenes):
                    out = Path(td) / f"{orient}_{i}_{scene.kind}.png"
                    ret = renderer.render_scene(scene, i, len(script.scenes), out)
                    self.assertEqual(ret, str(out))
                    self.assertTrue(out.exists())
                    self.assertGreater(out.stat().st_size, 30_000)
                    self.assertEqual(scene.image_path, str(out))
                    from PySide6.QtGui import QImage

                    img = QImage(str(out))
                    self.assertEqual((img.width(), img.height()), (w, h))

    def test_pipeline_no_render_exports_partial_artifacts(self):
        script, _, _ = self._single_script()
        settings = Settings(copy.deepcopy(DEFAULT_SETTINGS))
        ctx = SimpleNamespace(settings=settings)
        with tempfile.TemporaryDirectory() as td:
            res = generate_video(ctx, script, options=VideoOptions(tts_engine="none"), output_root=td, render=False)
            self.assertFalse(res.ok)
            self.assertTrue(res.partial)
            self.assertEqual(res.scene_count, 4)
            self.assertEqual(res.mp4_path, "")
            for p in (res.srt_path, res.script_md_path, res.script_json_path, res.storyboard_path):
                self.assertTrue(Path(p).exists(), p)
            self.assertEqual(len(res.frame_paths), 4)
            self.assertTrue(all(Path(p).exists() for p in res.frame_paths))
            self.assertTrue(any("跳过视频渲染" in w for w in res.warnings))
            sb = json.loads(Path(res.storyboard_path).read_text(encoding="utf-8"))
            self.assertEqual(sb["scene_count"], 4)
            self.assertEqual([s["kind"] for s in sb["scenes"]], ["cover", "point", "data", "outro"])
            self.assertGreater(res.duration, 10.0)
            md = Path(res.script_md_path).read_text(encoding="utf-8")
            self.assertIn("AI 辅助生成", md)

    def test_pipeline_without_ffmpeg_degrades_gracefully(self):
        script, _, _ = self._single_script()
        settings = Settings(copy.deepcopy(DEFAULT_SETTINGS))
        ctx = SimpleNamespace(settings=settings)
        with tempfile.TemporaryDirectory() as td:
            with mock.patch("news_radar.video.pipeline.find_ffmpeg", return_value=None):
                res = generate_video(ctx, script, options=VideoOptions(tts_engine="auto"), output_root=td, render=True)
            self.assertFalse(res.ok)
            self.assertTrue(res.partial)
            self.assertFalse(res.mp4_path)
            self.assertTrue(any("未检测到 FFmpeg" in w for w in res.warnings))
            self.assertTrue(Path(res.srt_path).exists())
            self.assertTrue(Path(res.storyboard_path).exists())

    @unittest.skipUnless(find_ffmpeg(), "当前环境未安装 FFmpeg，跳过真实合成测试")
    def test_pipeline_real_ffmpeg_short_video(self):
        script, _, _ = self._single_script()
        # 取最短的两屏：封面 + 结尾，验证真实配音关闭时的完整合成链路
        script.scenes = [script.scenes[0], script.scenes[-1]]
        script.scenes[0].narration = "测试封面口播。"
        script.scenes[1].narration = "测试结尾口播。"
        settings = Settings(copy.deepcopy(DEFAULT_SETTINGS))
        ctx = SimpleNamespace(settings=settings)
        with tempfile.TemporaryDirectory() as td:
            res = generate_video(ctx, script, options=VideoOptions(tts_engine="none", fps=15), output_root=td, render=True)
            self.assertTrue(res.ok, res.warnings)
            self.assertFalse(res.partial)
            self.assertTrue(Path(res.mp4_path).exists())
            self.assertGreater(Path(res.mp4_path).stat().st_size, 10_000)
            self.assertEqual(res.engine_used, "none")
            self.assertEqual(res.scene_count, 2)
            self.assertGreaterEqual(res.duration, 5.6)
            sb = json.loads(Path(res.storyboard_path).read_text(encoding="utf-8"))
            self.assertEqual(sb["mp4_path"], res.mp4_path)
            self.assertFalse((Path(res.output_dir) / "_work").exists())


class VideoRepositoryTests(unittest.TestCase):
    def test_record_and_list_video_jobs(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Repository(Path(td) / "test.db")
            try:
                j1 = repo.record_video_job({"created_at": 100.0, "kind": "daily", "title": "今日速览",
                                            "output_dir": "/tmp/a", "mp4_path": "/tmp/a/video.mp4",
                                            "duration": 61.2, "engine": "edge", "warnings": ["w1"],
                                            "meta": {"scene_count": 5, "generator": "template"}})
                j2 = repo.record_video_job({"created_at": 200.0, "kind": "single", "title": "单条",
                                            "duration": 30.0, "engine": "sapi"})
                self.assertLess(j1, j2)
                jobs = repo.list_video_jobs(limit=10)
                self.assertEqual(len(jobs), 2)
                self.assertEqual(jobs[0]["title"], "单条")
                self.assertEqual(jobs[1]["warnings"], ["w1"])
                self.assertEqual(jobs[1]["meta"]["scene_count"], 5)
                self.assertEqual(len(repo.list_video_jobs(limit=1)), 1)
            finally:
                repo.close()


class VideoV05EnhancementTests(unittest.TestCase):
    """v0.5：原文正文抓取、配图/视频素材、本地语音模型配置、配图分镜渲染。"""

    def test_parse_html_and_article_fact(self):
        from news_radar.video.article import article_brief, article_to_fact, parse_html

        html_text = """<html><head><title>天津积分落户新规发布</title>
        <meta property="og:description" content="天津市发布居住证积分落户新办法，自2027年1月1日起施行。">
        </head><body><article>
        <p>天津市人民政府近日发布《天津市居住证积分落户管理办法》，办法自2027年1月1日起施行，有效期5年。</p>
        <p>根据办法，持有有效天津市居住证，男性未满55周岁、女性未满50周岁，且符合相关条件的，可以申请积分落户。</p>
        <p>其中，单位职工需在天津依法连续正常缴纳职工基本养老保险费满1年，或者自2022年起累计缴纳满3年。</p>
        <p>点击查看详情</p>
        </article></body></html>"""
        art = parse_html(html_text, "https://news.example.com/a.html")
        self.assertTrue(art.paragraphs)
        info = article_to_fact(art)
        self.assertTrue(info["ok"])
        self.assertIn("2027年1月1日", info["brief"])
        self.assertTrue(info["key_points"])
        self.assertTrue(info["paragraphs"])
        self.assertIn("2027年1月1日", article_brief(info["key_points"]))

    def test_enrich_facts_and_script_use_article_brief(self):
        from news_radar.video.article import ArticleContent, article_to_fact, enrich_facts_with_articles
        from news_radar.video.facts import build_event_fact, single_meta
        from news_radar.video.scriptwriter import build_template_script, script_to_markdown

        ev = sample_events()[0]
        fact = build_event_fact(ev)
        art = ArticleContent(
            url="https://news.example.com/cuba.html", final_url="https://news.example.com/cuba.html",
            source="腾讯新闻", title="古巴宣布与美国断交",
            paragraphs=[
                "古巴外长罗德里格斯28日在哈瓦那宣布与美国断绝外交关系。",
                "罗德里格斯在新闻发布会上说，鉴于美方发动的军事侵略，古巴决定关闭驻美大使馆。",
                "古巴政府同时呼吁国际社会关注地区局势。",
            ], fetched_at=time.time(),
        )
        with mock.patch("news_radar.video.article.fetch_article_cached", return_value=art):
            enrich_facts_with_articles([fact])
        self.assertTrue(fact["article"]["ok"])
        self.assertIn("罗德里格斯", fact["article"]["brief"])
        script = build_template_script("single", [fact], single_meta(ev))
        narr = " ".join(s.narration for s in script.scenes)
        self.assertIn("罗德里格斯", narr)
        bullets = " ".join(b for s in script.scenes for b in s.bullets)
        self.assertIn("罗德里格斯", bullets)
        self.assertTrue(any(s.source_name == "腾讯新闻" for s in script.scenes))
        md = script_to_markdown(script)
        self.assertIn("原文来源", md)
        # 分配一条来源配图后，文稿 Markdown 会记录画面素材
        from news_radar.video.media import assign_scene_media
        with tempfile.TemporaryDirectory() as td:
            img = Path(td) / "cuba.png"
            img.write_bytes(b"x")
            fact["media"] = [{"kind": "image", "path": str(img), "url": "https://news.example.com/cuba.png",
                              "credit": "腾讯新闻"}]
            assign_scene_media(script, [fact], download=False)
            md2 = script_to_markdown(script)
            self.assertIn("画面素材", md2)
            self.assertIn("cuba.png", md2)

    def test_assign_scene_media_dedupes_and_sets_video(self):
        from news_radar.video.media import assign_scene_media

        with tempfile.TemporaryDirectory() as td:
            img1 = Path(td) / "a.png"
            img2 = Path(td) / "b.png"
            img1.write_bytes(b"a")
            img2.write_bytes(b"b")
            facts = [
                {"key": "k1", "media": [{"kind": "image", "path": str(img1), "url": "u1", "credit": "来源A"}]},
                {"key": "k2", "media": [{"kind": "image", "path": str(img2), "url": "u2", "credit": "来源B"},
                                          {"kind": "video", "path": str(img2), "poster": str(img2), "url": "v2", "credit": "来源B"}]},
            ]
            script = VideoScript(kind="daily", title="t", scenes=[
                VideoScene(kind="cover", event_key="k1"),
                VideoScene(kind="point", event_key="k1"),
                VideoScene(kind="point", event_key="k2"),
                VideoScene(kind="data"),
            ])
            stats = assign_scene_media(script, facts, download=False)
            self.assertEqual(stats["assigned"], 2)
            self.assertEqual(script.scenes[0].media_path, str(img1))
            self.assertEqual(script.scenes[0].media_credit, "来源A")
            self.assertEqual(script.scenes[1].media_path, "")  # 同一事件不重复用同一张图
            self.assertEqual(script.scenes[2].media_path, str(img2))
            self.assertEqual(script.scenes[2].media_kind, "image")

    def test_article_media_download_offline_server(self):
        import http.server
        import struct
        import threading
        import zlib
        from news_radar.video.media import download_article_media

        def png_bytes(w: int, h: int) -> bytes:
            # 带随机像素的 PNG，确保压缩后体积 > 10KB 并超过最小图片体积阈值
            raw = b"".join(b"\x00" + os.urandom(w * 3) for _ in range(h))

            def chunk(tag: bytes, data: bytes) -> bytes:
                return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

            return (b"\x89PNG\r\n\x1a\n"
                    + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(raw, 1))
                    + chunk(b"IEND", b""))

        payload = {"/big.png": png_bytes(800, 600), "/tiny.png": png_bytes(80, 80)}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                data = payload.get(self.path)
                if data is None:
                    self.send_response(404); self.end_headers(); return
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            info = {"ok": True, "url": base + "/article", "source": "测试新闻",
                    "image_urls": [base + "/tiny.png", base + "/big.png"], "video_urls": []}
            with tempfile.TemporaryDirectory() as td:
                assets = download_article_media(info, cache_dir=td, max_images=2, max_videos=0,
                                                timeout=3.0, ffmpeg="", web_fallback=False)
                self.assertEqual(len(assets), 1)
                self.assertEqual(assets[0]["kind"], "image")
                self.assertTrue(Path(assets[0]["path"]).exists())
                self.assertEqual(assets[0]["credit"], "测试新闻")
                self.assertGreaterEqual(assets[0]["width"], 480)
        finally:
            server.shutdown()
            server.server_close()

    def test_local_tts_registry_config_and_options(self):
        from news_radar.video import local_tts
        from news_radar.video.tts import TTSResult  # noqa: F401

        self.assertIn("piper-xiaoya", local_tts.LOCAL_TTS_MODELS)
        self.assertIn("kokoro-v1.1", local_tts.LOCAL_TTS_MODELS)
        self.assertEqual(local_tts.resolve_voice("kokoro-v1.1", "zm_yunxi"), "zm_yunxi")
        self.assertEqual(local_tts.resolve_voice("kokoro-v1.1", ""), "zf_xiaoxiao")
        self.assertEqual(local_tts.resolve_voice("piper-xiaoya", ""), "0")
        st = local_tts.status("piper-xiaoya")
        for key in ("id", "name", "desc", "download_mb", "installed", "installed_mb", "voices", "runtime"):
            self.assertIn(key, st)
        data = copy.deepcopy(DEFAULT_SETTINGS)
        data["video"].update({"tts_engine": "local", "local_model": "kokoro-v1.1", "local_voice": "zm_yunxi"})
        opt = options_from_settings(Settings(data))
        self.assertEqual(opt.tts_engine, "local")
        self.assertEqual(opt.local_model, "kokoro-v1.1")
        self.assertEqual(opt.local_voice, "zm_yunxi")
        data["video"]["tts_engine"] = "bogus"
        self.assertEqual(options_from_settings(Settings(data)).tts_engine, "auto")

    def test_spoken_source_and_platform_text(self):
        from news_radar.video.scriptwriter import _plat_text, _speech_source

        self.assertEqual(_speech_source("finance.eastmoney.com"), "东方财富")
        self.assertEqual(_speech_source("https://view.inews.qq.com/a/x"), "腾讯新闻")
        self.assertEqual(_speech_source("东方财富·7×24快讯"), "东方财富·7×24快讯")
        self.assertEqual(_speech_source("unknown-site.example"), "公开报道")
        self.assertEqual(_speech_source(""), "公开报道")
        self.assertEqual(_plat_text(["A", "B", "C", "D"], ellipsis=False), "A、B、C")
        self.assertEqual(_plat_text(["A", "B", "C", "D"]), "A、B、C等")
        fact = {"title": "测试事件", "summary": "摘要", "category": "时事政策", "score": 80.0, "platforms": ["甲", "乙", "丙", "丁"],
                "platform_count": 4, "article": {"ok": True, "source": "finance.eastmoney.com", "brief": "据原文披露的具体条款内容。",
                                                  "key_points": ["原文披露的具体条款内容"], "url": "https://finance.eastmoney.com/a/1.html"}}
        from news_radar.video.scriptwriter import build_template_script

        script = build_template_script("single", [fact], {"date_label": "2026年12月29日"})
        joined = "\n".join(s.narration for s in script.scenes)
        self.assertEqual(len(script.scenes), 4)
        self.assertFalse(any("跟进" in s.heading for s in script.scenes))
        self.assertIn("据东方财富报道", script.scenes[0].narration)
        self.assertNotIn(".com报道", joined)
        self.assertNotIn("等等", joined)
        self.assertIn("4个平台报道", script.scenes[2].narration)
        self.assertEqual(script.scenes[2].kind, "data")
        # 原文完整句子直接进入口播与要点，不再 38 字截断加省略号
        self.assertIn("原文披露的具体条款内容。", script.scenes[1].narration)
        self.assertTrue(all(not b.rstrip().endswith(("…", "...")) for s in script.scenes for b in s.bullets))

    def test_article_complete_sentences_and_script_no_truncation(self):
        from news_radar.video.article import (ArticleContent, article_to_fact, complete_sentence,
                                              extract_key_points, split_sentences)
        from news_radar.video.facts import build_event_fact, single_meta
        from news_radar.video.scriptwriter import build_template_script

        # 引号内句号不断句，整句保留，结尾不出现省略号
        text = ("古巴外长罗德里格斯在新闻发布会上说：“鉴于美方发动的军事侵略，我谨代表古巴政府宣布与美国断绝外交关系。"
                "我宣布，美国外交人员必须立即撤离古巴领土。”古巴政府同时呼吁国际社会关注地区局势。")
        sents = split_sentences(text)
        self.assertEqual(len(sents), 2)
        self.assertIn("断绝外交关系。我宣布", sents[0])
        self.assertTrue(all(s.endswith(("。", "”")) for s in sents))
        self.assertFalse(complete_sentence("这是一段很长的要点内容，包含完整分句，不能出现省略号结尾", 20).endswith("…"))

        art = ArticleContent(
            url="https://news.example.com/cuba.html", final_url="https://news.example.com/cuba.html",
            source="腾讯新闻", title="古巴宣布与美国断交",
            paragraphs=[
                "当地时间28日，古巴外交部在古巴国家饭店举行记者会。",
                "古巴外长罗德里格斯宣布与美国断绝外交关系。",
                "罗德里格斯在新闻发布会上说：“鉴于美方发动的卑鄙军事侵略，我谨代表古巴政府宣布与美国断绝外交关系。我宣布，美国外交人员必须立即撤离古巴领土。”",
                "截至目前，美国方面尚未就此作出公开回应。",
            ], fetched_at=time.time(),
        )
        pts = extract_key_points(art)
        self.assertTrue(pts)
        self.assertTrue(all(not p.endswith(("…", "...")) for p in pts))
        info = article_to_fact(art)
        self.assertTrue(info["speech_sentences"])
        self.assertTrue(all(not s.endswith(("…", "...")) for s in info["speech_sentences"]))
        self.assertTrue(any("我宣布，美国外交人员必须立即撤离古巴领土" in s for s in info["speech_sentences"]))
        fact = build_event_fact(sample_events()[0])
        fact["article"] = info
        fact["title"] = "古巴宣布与美国断交"
        script = build_template_script("single", [fact], single_meta(sample_events()[0]))
        self.assertEqual([s.kind for s in script.scenes], ["cover", "point", "data", "outro"])
        for s in script.scenes:
            self.assertFalse(s.narration.rstrip().endswith(("…", "...")), s.narration)
            for b in s.bullets:
                self.assertFalse(b.rstrip().endswith(("…", "...")), b)
        self.assertIn("罗德里格斯", script.scenes[0].narration + script.scenes[1].narration)
        # 要点来自完整原句，不再压到 38 字以内
        self.assertTrue(any(len(b) > 38 for b in script.scenes[1].bullets))

    def test_web_news_image_fallback_and_query_variants(self):
        from news_radar.video import media
        from news_radar.video.article import ArticleContent

        self.assertTrue(media._title_relevant("古巴宣布与美国断绝外交关系", "古巴宣布与美国断交"))
        self.assertTrue(media._title_relevant("宁波地铁发生爆炸？官方辟谣：系谣言", "宁波地铁发生爆炸？假的！"))
        self.assertFalse(media._title_relevant("古巴旅游攻略：哈瓦那老城漫步", "古巴宣布与美国断交"))
        qs = media._media_query_variants("宁波地铁发生爆炸？假的！")
        self.assertEqual(qs[0], "宁波地铁发生爆炸")
        art = ArticleContent(
            url="https://news.example.com/a.html", final_url="https://news.example.com/a.html",
            source="新华网", title="古巴宣布与美国断交", paragraphs=["古巴外长宣布与美国断交。"],
            images=["https://news.example.com/cover.jpg"], fetched_at=time.time(),
        )
        asset = {"kind": "image", "path": "/tmp/a.jpg", "poster": "/tmp/a.jpg", "url": "https://news.example.com/cover.jpg",
                 "width": 875, "height": 492}
        with mock.patch("news_radar.video.media.search_news_articles",
                        return_value=[{"url": art.url, "title": art.title, "domain": "news.example.com"}]), \
             mock.patch("news_radar.video.article.fetch_article_cached", return_value=art), \
             mock.patch("news_radar.video.media.download_image", return_value=dict(asset)):
            got = media.download_web_news_image("古巴宣布与美国断交", cache_dir=tempfile.mkdtemp(), timeout=1)
        self.assertIsNotNone(got)
        self.assertTrue(got.get("web_search") and got.get("news_article"))
        self.assertIn("网络配图", got["credit"])
        self.assertEqual(got["page_url"], art.url)
        # download_article_media 在原文无图时优先调用网页新闻配图兜底
        info = {"ok": True, "url": art.url, "source": "新华网", "title": art.title, "image_urls": [], "video_urls": []}
        with tempfile.TemporaryDirectory() as td:
            with mock.patch("news_radar.video.media.download_web_news_image", return_value=dict(got)) as mocked:
                assets = media.download_article_media(info, cache_dir=td, max_images=1, max_videos=0,
                                                      timeout=2, web_fallback=True)
            self.assertEqual(len(assets), 1)
            self.assertEqual(assets[0]["credit"], got["credit"])
            mocked.assert_called_once()

    def test_preview_voice_uses_cache_and_reports_missing_model(self):
        import wave
        from news_radar.video import local_tts

        with tempfile.TemporaryDirectory() as td:
            def fake_synth(text, wav_path, model_id="piper-xiaoya", voice="", rate="+0%"):
                with wave.open(str(wav_path), "wb") as wf:
                    wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(8000)
                    wf.writeframes(b"\x00\x00" * 4000)
                return 0.5

            with mock.patch("news_radar.video.local_tts.is_installed", return_value=True), \
                 mock.patch("news_radar.video.local_tts.synthesize_local", side_effect=fake_synth) as mocked:
                r1 = local_tts.preview_voice("piper-xiaoya", cache_dir=td)
                r2 = local_tts.preview_voice("piper-xiaoya", cache_dir=td)
            self.assertEqual(mocked.call_count, 1)  # 第二次直接命中缓存
            self.assertEqual(r1["path"], r2["path"])
            self.assertAlmostEqual(r1["duration"], 0.5, places=2)
            self.assertTrue(Path(r1["path"]).exists())
            self.assertIn("小雅", r1["voice_label"])
            with mock.patch("news_radar.video.local_tts.is_installed", return_value=False):
                with self.assertRaises(local_tts.LocalTTSError):
                    local_tts.preview_voice("piper-xiaoya", cache_dir=td)

    def test_frame_renderer_with_media_credit(self):
        from PySide6.QtGui import QColor, QGuiApplication, QImage

        app = QGuiApplication.instance() or QGuiApplication([sys.argv[0]])
        self.assertIsNotNone(app)
        with tempfile.TemporaryDirectory() as td:
            img_path = Path(td) / "news.png"
            img = QImage(800, 600, QImage.Format.Format_RGB32)
            img.fill(QColor("#226699"))
            self.assertTrue(img.save(str(img_path), "PNG"))
            for orient, kinds in (("vertical", ["cover", "point", "data"]), ("horizontal", ["cover", "point", "data"])):
                r = FrameRenderer(orient)
                for i, kind in enumerate(kinds):
                    scene = VideoScene(
                        kind=kind, heading="热点 01 · 国际", title="古巴宣布与美国断交",
                        narration="古巴外长罗德里格斯宣布与美国断绝外交关系。",
                        bullets=["古巴外长罗德里格斯宣布与美国断交", "古巴决定关闭驻美大使馆"],
                        metrics=[{"label": "报道平台", "value": "3 个"}, {"label": "所属板块", "value": "国际"}],
                        platforms=["今日头条热榜", "抖音热榜", "东方财富"], platform_total=3,
                        category="国际", level="爆点", score=88.5, event_key="k1",
                        media_path=str(img_path), media_kind="image", media_credit="腾讯新闻 · news.example.com",
                        footnote="2026年12月29日 · 覆盖 3 个平台",
                    )
                    out = Path(td) / f"{orient}_{kind}.png"
                    r.render_scene(scene, i, len(kinds), out)
                    self.assertTrue(out.exists() and out.stat().st_size > 5000)
                    back = QImage(str(out))
                    self.assertEqual((back.width(), back.height()), ORIENTATION_SIZES[orient])


if __name__ == "__main__":
    unittest.main()