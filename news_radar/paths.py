"""项目路径约定。

源码运行时：配置放 ``config/``，运行数据放 ``data/``，导出报告放 ``reports/``。

打包（PyInstaller）后：
- 默认安装模式：可写数据放在 ``%LOCALAPPDATA%\\NewsRadar``，首次运行自动释放内置配置模板；
- 便携模式：程序目录存在 ``portable.flag``（或设置 ``NEWS_RADAR_PORTABLE=1``）时，
  配置与数据都放在程序所在目录，适合解压即用、随 U 盘携带；
- ``NEWS_RADAR_HOME`` 可整体指定打包后的可写根目录（便于测试与高级部署）。

各数据子目录仍支持 ``NEWS_RADAR_DATA_DIR`` 等环境变量单独覆盖。
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

# 首次运行时从安装包内置资源复制到用户目录的配置模板（settings.json 由程序生成默认值，
# 避免把开发机或打包者的个人设置带给新用户）。
_SEED_CONFIG_FILES = ("sources.json", "hot_words.json", "category_keywords.json")


def is_frozen() -> bool:
    """当前是否运行在 PyInstaller 打包后的可执行文件中。"""
    return bool(getattr(sys, "frozen", False))


def is_portable() -> bool:
    """打包模式下是否启用便携模式（数据写在 exe 同目录）。"""
    if not is_frozen():
        return False
    exe_dir = Path(sys.executable).resolve().parent
    flag = str(os.environ.get("NEWS_RADAR_PORTABLE", "")).strip().lower()
    return flag in ("1", "true", "yes") or (exe_dir / "portable.flag").exists()


def resource_root() -> Path:
    """只读资源根目录（内置配置模板所在位置）。"""
    if is_frozen():
        base = getattr(sys, "_MEIPASS", "")
        if base:
            return Path(base).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def project_root() -> Path:
    """可写根目录：源码模式为项目根；打包模式为用户数据目录或便携程序目录。"""
    if not is_frozen():
        return Path(__file__).resolve().parent.parent
    home = str(os.environ.get("NEWS_RADAR_HOME", "")).strip()
    if home:
        return Path(home).expanduser().resolve()
    if is_portable():
        # 保留 sys.executable 的原始路径形态（不展开 Windows 8.3 短名或符号链接），
        # 便携模式的数据应落在用户实际启动的 exe 同目录。
        return Path(sys.executable).absolute().parent
    local = os.environ.get("LOCALAPPDATA", "").strip()
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "NewsRadar"


def _seed_config(target: Path) -> None:
    """首次运行释放内置配置模板；已有文件绝不覆盖（保留用户修改）。"""
    src = resource_root() / "config"
    try:
        if src.resolve() == target.resolve() or not src.is_dir():
            return
    except OSError:
        return
    for name in _SEED_CONFIG_FILES:
        source = src / name
        dest = target / name
        if not source.is_file() or dest.exists():
            continue
        try:
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
        except OSError:
            # 目录不可写时不阻塞启动；配置加载会给出缺失提示
            pass


def config_dir() -> Path:
    d = project_root() / "config"
    d.mkdir(parents=True, exist_ok=True)
    if is_frozen():
        _seed_config(d)
    return d


def data_dir() -> Path:
    override = os.environ.get("NEWS_RADAR_DATA_DIR")
    d = Path(override) if override else project_root() / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def reports_dir() -> Path:
    """日报 / 三日报导出目录（默认根目录下 reports/，可用 NEWS_RADAR_REPORTS_DIR 覆盖）。"""
    override = os.environ.get("NEWS_RADAR_REPORTS_DIR")
    d = Path(override) if override else project_root() / "reports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return data_dir() / "news.db"


def log_path() -> Path:
    return data_dir() / "news_radar.log"


def videos_dir() -> Path:
    """视频工坊输出根目录（默认 data/videos/，可用 NEWS_RADAR_VIDEO_DIR 覆盖）。"""
    override = os.environ.get("NEWS_RADAR_VIDEO_DIR")
    d = Path(override) if override else data_dir() / "videos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def tts_models_dir() -> Path:
    """本地神经语音模型目录（默认 data/tts_models/，可用 NEWS_RADAR_TTS_MODELS_DIR 覆盖）。"""
    override = os.environ.get("NEWS_RADAR_TTS_MODELS_DIR")
    d = Path(override) if override else data_dir() / "tts_models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def articles_cache_dir() -> Path:
    """视频工坊原文抓取与配图缓存目录（默认 data/articles_cache/）。"""
    override = os.environ.get("NEWS_RADAR_ARTICLES_DIR")
    d = Path(override) if override else data_dir() / "articles_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d