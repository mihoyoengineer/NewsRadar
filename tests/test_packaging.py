"""打包运行相关的路径、默认配置释放与 FFmpeg 查找测试。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from news_radar import paths
from news_radar.video import ffmpeg as ffmpeg_mod


class PackagedPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.bundle = self.root / "bundle"
        (self.bundle / "config").mkdir(parents=True)
        for name in ("sources.json", "hot_words.json", "category_keywords.json"):
            (self.bundle / "config" / name).write_text("{}", encoding="utf-8")
        # 打包时不应该把开发者的个人设置释放给新用户
        (self.bundle / "config" / "settings.json").write_text(
            json.dumps({"video": {"llm": {"api_key": "dev-secret"}}}), encoding="utf-8"
        )
        (self.bundle / "ffmpeg").mkdir()
        self.bundled_ffmpeg = self.bundle / "ffmpeg" / "ffmpeg.exe"
        self.bundled_ffmpeg.write_bytes(b"fake")
        self.exe_dir = self.root / "installed" / "NewsRadar"
        self.exe_dir.mkdir(parents=True)
        self.exe = self.exe_dir / "NewsRadar.exe"
        self.exe.write_bytes(b"fake")
        self.local = self.root / "localappdata"
        self.local.mkdir()

        self.env = mock.patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(self.local)},
            clear=False,
        )
        self.env.start()
        for key in (
            "NEWS_RADAR_HOME",
            "NEWS_RADAR_PORTABLE",
            "NEWS_RADAR_DATA_DIR",
            "NEWS_RADAR_VIDEO_DIR",
            "NEWS_RADAR_TTS_MODELS_DIR",
            "NEWS_RADAR_ARTICLES_DIR",
            "NEWS_RADAR_REPORTS_DIR",
            "NEWS_RADAR_FFMPEG",
        ):
            os.environ.pop(key, None)
        self.patches = [
            mock.patch.object(paths, "is_frozen", return_value=True),
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "executable", str(self.exe)),
            mock.patch.object(sys, "_MEIPASS", str(self.bundle), create=True),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_installed_mode_uses_localappdata_and_seeds_defaults(self):
        expected = self.local / "NewsRadar"
        self.assertEqual(paths.project_root(), expected)
        self.assertFalse(paths.is_portable())

        cfg = paths.config_dir()
        self.assertEqual(cfg, expected / "config")
        for name in ("sources.json", "hot_words.json", "category_keywords.json"):
            self.assertTrue((cfg / name).exists(), name)
        self.assertFalse((cfg / "settings.json").exists())

        # 用户已有配置不会被覆盖
        (cfg / "sources.json").write_text('{"sources": []}', encoding="utf-8")
        paths._seed_config(cfg)
        self.assertEqual((cfg / "sources.json").read_text(encoding="utf-8"), '{"sources": []}')

        self.assertEqual(paths.data_dir(), expected / "data")
        self.assertEqual(paths.db_path(), expected / "data" / "news.db")
        self.assertEqual(paths.log_path(), expected / "data" / "news_radar.log")
        self.assertEqual(paths.videos_dir(), expected / "data" / "videos")
        self.assertEqual(paths.tts_models_dir(), expected / "data" / "tts_models")
        self.assertEqual(paths.articles_cache_dir(), expected / "data" / "articles_cache")
        self.assertEqual(paths.reports_dir(), expected / "reports")

    def test_portable_mode_keeps_data_next_to_exe(self):
        (self.exe_dir / "portable.flag").write_text("portable", encoding="utf-8")
        self.assertTrue(paths.is_portable())
        self.assertEqual(paths.project_root(), self.exe_dir)
        self.assertEqual(paths.config_dir(), self.exe_dir / "config")
        self.assertTrue((self.exe_dir / "config" / "sources.json").exists())
        self.assertEqual(paths.data_dir(), self.exe_dir / "data")
        self.assertEqual(paths.reports_dir(), self.exe_dir / "reports")

    def test_home_and_data_env_overrides(self):
        home = self.root / "custom-home"
        os.environ["NEWS_RADAR_HOME"] = str(home)
        os.environ["NEWS_RADAR_DATA_DIR"] = str(self.root / "custom-data")
        os.environ["NEWS_RADAR_REPORTS_DIR"] = str(self.root / "custom-reports")
        self.assertEqual(paths.project_root(), home.resolve())
        self.assertEqual(paths.config_dir(), home.resolve() / "config")
        self.assertEqual(paths.data_dir(), self.root / "custom-data")
        self.assertEqual(paths.reports_dir(), self.root / "custom-reports")

    def test_find_ffmpeg_prefers_bundled_binary(self):
        with mock.patch.object(ffmpeg_mod.shutil, "which", return_value=None):
            found = ffmpeg_mod.find_ffmpeg("")
        self.assertEqual(Path(found), self.bundled_ffmpeg)

    def test_find_ffmpeg_keeps_configured_path_first(self):
        custom = self.root / "my-ffmpeg.exe"
        custom.write_bytes(b"fake")
        with mock.patch.object(ffmpeg_mod.shutil, "which", return_value=None):
            found = ffmpeg_mod.find_ffmpeg(str(custom))
        self.assertEqual(Path(found), custom)


if __name__ == "__main__":
    unittest.main()