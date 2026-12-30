"""配置加载与保存：settings.json（评分/刷新参数）、sources.json（新闻源）、
hot_words.json（热词表）、category_keywords.json（分类关键词表）。"""
from __future__ import annotations

import copy
import json
import logging
from pathlib import Path

from . import paths
from .models import AUTO_CATEGORY, SourceConfig

log = logging.getLogger(__name__)

DEFAULT_SETTINGS: dict = {
    "refresh_interval": 300,          # 全局抓取间隔（秒）
    "concurrency": 6,                 # 同时抓取的源数量
    "retention_days": 7,              # 数据保留天数
    "display_window_hours": 72,       # 界面展示时间窗口（小时）
    "recency_half_life_hours": 10.0,  # 时效性衰减半衰期（小时）
    "views_ref": 30_000_000,          # 点击/热度值达到该数即视为满分
    "hot_terms_full_score": 3.0,      # 热词权重累计到该值即视为满分
    "weights": {
        "recency": 0.22,
        "views": 0.30,
        "source": 0.13,
        "hot_terms": 0.15,
        "cross_source": 0.20,
    },
    "thresholds": {"notable": 54, "hot": 66, "breaking": 80},
    "window": {"width": 1200, "height": 840},
    "tracking": {
        "notifications": True,          # 关注与提醒总开关
        "desktop_notifications": True,  # 系统托盘桌面通知
        "top_n": 10,                    # “进入全站 TOP N”提醒
        "score_jump": 6.0,              # 综合热度单轮上涨多少分算“快速上涨”
        "platform_spread": 3,           # 报道平台达到多少个算“跨平台扩散”
        "rank_jump": 4,                 # 排名一次提升多少位算“快速上升”
    },
    "video": {
        "orientation": "vertical",       # vertical 9:16 | horizontal 16:9
        "fps": 30,
        "tts_engine": "auto",            # auto | local | edge | sapi | none
        "voice": "zh-CN-XiaoxiaoNeural",
        "local_model": "piper-xiaoya",   # 本地神经语音模型：piper-xiaoya | kokoro-v1.1
        "local_voice": "",               # 本地模型音色（Kokoro 用音色名；Piper 留空）
        "rate": "+0%",
        "max_events": 3,                 # 日报视频精选事件数
        "bgm_path": "",                  # 可选：本地无版权背景音乐
        "bgm_volume": 0.12,
        "ffmpeg_path": "",               # 留空自动从 PATH / NEWS_RADAR_FFMPEG 查找
        "keep_temp": False,
        "llm": {
            "enabled": False,
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "",
            "model": "deepseek-chat",
            "timeout": 60,
        },
    },
}

WEIGHT_KEYS = ("recency", "views", "source", "hot_terms", "cross_source")


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


class Settings:
    """应用设置（JSON 持久化）。"""

    def __init__(self, data: dict, path: Path | None = None):
        self.data = data
        self.path = path
        self._sanitize()

    # ------------------------------------------------------------------ load/save
    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = Path(path) if path else paths.config_dir() / "settings.json"
        data = copy.deepcopy(DEFAULT_SETTINGS)
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = _deep_merge(data, loaded)
            except Exception as exc:  # noqa: BLE001
                log.warning("读取 settings.json 失败，使用默认设置: %s", exc)
        s = cls(data, path)
        if not path.exists():
            s.save()
        return s

    def save(self) -> None:
        self._sanitize()
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # ------------------------------------------------------------------ helpers
    def _sanitize(self) -> None:
        d = self.data
        d["refresh_interval"] = max(30, int(d.get("refresh_interval", 300)))
        d["concurrency"] = min(16, max(1, int(d.get("concurrency", 6))))
        d["retention_days"] = min(60, max(1, int(d.get("retention_days", 7))))
        d["display_window_hours"] = min(24 * 14, max(6, int(d.get("display_window_hours", 72))))
        d["recency_half_life_hours"] = max(1.0, float(d.get("recency_half_life_hours", 10.0)))
        d["views_ref"] = max(10_000, float(d.get("views_ref", 30_000_000)))
        d["hot_terms_full_score"] = max(0.5, float(d.get("hot_terms_full_score", 3.0)))

        weights = d.get("weights") or {}
        clean = {k: max(0.0, float(weights.get(k, DEFAULT_SETTINGS["weights"][k]))) for k in WEIGHT_KEYS}
        total = sum(clean.values())
        if total <= 0:
            clean = dict(DEFAULT_SETTINGS["weights"])
            total = sum(clean.values())
        d["weights"] = {k: round(v / total, 4) for k, v in clean.items()}

        th = d.get("thresholds") or {}
        notable = int(min(99, max(1, th.get("notable", 54))))
        hot = int(min(100, max(notable + 1, th.get("hot", 66))))
        breaking = int(min(100, max(hot + 1, th.get("breaking", 80))))
        d["thresholds"] = {"notable": notable, "hot": hot, "breaking": breaking}

        # 视频工坊参数
        video = d.get("video") if isinstance(d.get("video"), dict) else {}
        video = _deep_merge(DEFAULT_SETTINGS["video"], video)
        if video.get("orientation") not in ("vertical", "horizontal"):
            video["orientation"] = "vertical"
        try:
            video["fps"] = max(15, min(60, int(video.get("fps") or 30)))
        except (TypeError, ValueError):
            video["fps"] = 30
        if str(video.get("tts_engine") or "").lower() not in ("auto", "local", "edge", "sapi", "none"):
            video["tts_engine"] = "auto"
        else:
            video["tts_engine"] = str(video.get("tts_engine")).lower()
        try:
            video["max_events"] = max(2, min(8, int(video.get("max_events") or 3)))
        except (TypeError, ValueError):
            video["max_events"] = 3
        try:
            video["bgm_volume"] = max(0.0, min(0.5, float(video.get("bgm_volume", 0.12))))
        except (TypeError, ValueError):
            video["bgm_volume"] = 0.12
        for key in ("voice", "rate", "bgm_path", "ffmpeg_path", "tts_engine", "orientation", "local_model"):
            video[key] = str(video.get(key) or DEFAULT_SETTINGS["video"][key])
        video["local_voice"] = str(video.get("local_voice") or "")
        video["keep_temp"] = bool(video.get("keep_temp", False))
        llm = video.get("llm") if isinstance(video.get("llm"), dict) else {}
        llm = _deep_merge(DEFAULT_SETTINGS["video"]["llm"], llm)
        llm["enabled"] = bool(llm.get("enabled", False))
        for key in ("base_url", "api_key", "model"):
            llm[key] = str(llm.get(key) or "")
        try:
            llm["timeout"] = max(10.0, min(180.0, float(llm.get("timeout") or 60)))
        except (TypeError, ValueError):
            llm["timeout"] = 60.0
        video["llm"] = llm
        d["video"] = video

        # 事件追踪与提醒参数
        tracking = d.get("tracking") if isinstance(d.get("tracking"), dict) else {}
        tracking = _deep_merge(DEFAULT_SETTINGS["tracking"], tracking)
        tracking["notifications"] = bool(tracking.get("notifications", True))
        tracking["desktop_notifications"] = bool(tracking.get("desktop_notifications", True))
        try:
            tracking["top_n"] = max(3, min(30, int(tracking.get("top_n") or 10)))
        except (TypeError, ValueError):
            tracking["top_n"] = 10
        try:
            tracking["score_jump"] = max(1.0, min(30.0, float(tracking.get("score_jump") or 6.0)))
        except (TypeError, ValueError):
            tracking["score_jump"] = 6.0
        try:
            tracking["platform_spread"] = max(2, min(10, int(tracking.get("platform_spread") or 3)))
        except (TypeError, ValueError):
            tracking["platform_spread"] = 3
        try:
            tracking["rank_jump"] = max(1, min(30, int(tracking.get("rank_jump") or 4)))
        except (TypeError, ValueError):
            tracking["rank_jump"] = 4
        d["tracking"] = tracking

    # ------------------------------------------------------------------ shortcuts
    @property
    def refresh_interval(self) -> int:
        return int(self.data["refresh_interval"])

    @property
    def weights(self) -> dict:
        return self.data["weights"]

    @property
    def thresholds(self) -> dict:
        return self.data["thresholds"]

    def get(self, key: str, default=None):
        return self.data.get(key, default)


class SourceStore:
    """新闻源列表（config/sources.json）。"""

    def __init__(self, sources: list[SourceConfig], path: Path | None = None):
        self.sources = sources
        self.path = path

    @classmethod
    def load(cls, path: Path | None = None) -> "SourceStore":
        path = Path(path) if path else paths.config_dir() / "sources.json"
        sources: list[SourceConfig] = []
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            for item in raw.get("sources", []) if isinstance(raw, dict) else raw:
                try:
                    sources.append(SourceConfig.from_dict(item))
                except Exception as exc:  # noqa: BLE001
                    log.warning("忽略无效新闻源配置 %r: %s", item, exc)
        else:
            log.warning("未找到 %s，新闻源列表为空", path)
        return cls(sources, path)

    def save(self) -> None:
        if self.path is None:
            return
        payload = {"version": 1, "sources": [s.to_dict() for s in self.sources]}
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def get(self, source_id: str) -> SourceConfig | None:
        for s in self.sources:
            if s.id == source_id:
                return s
        return None


def load_hot_words(path: Path | None = None) -> dict[str, float]:
    """热词表：{"突发": 1.6, ...}。"""
    path = Path(path) if path else paths.config_dir() / "hot_words.json"
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        data = raw.get("words", raw) if isinstance(raw, dict) else {}
        return {str(k): float(v) for k, v in data.items() if str(k).strip()}
    except Exception as exc:  # noqa: BLE001
        log.warning("读取 hot_words.json 失败: %s", exc)
        return {}


def load_category_keywords(path: Path | None = None) -> dict[str, dict[str, float]]:
    """分类关键词表：{"经济金融": {"央行": 1.3, ...}, ...}。"""
    path = Path(path) if path else paths.config_dir() / "category_keywords.json"
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        data = raw.get("keywords", raw) if isinstance(raw, dict) else {}
        out: dict[str, dict[str, float]] = {}
        for cat, kws in data.items():
            if isinstance(kws, dict):
                out[str(cat)] = {str(k): float(v) for k, v in kws.items()}
            elif isinstance(kws, list):
                out[str(cat)] = {str(k): 1.0 for k in kws}
        return out
    except Exception as exc:  # noqa: BLE001
        log.warning("读取 category_keywords.json 失败: %s", exc)
        return {}


__all__ = [
    "Settings",
    "SourceStore",
    "DEFAULT_SETTINGS",
    "WEIGHT_KEYS",
    "AUTO_CATEGORY",
    "load_hot_words",
    "load_category_keywords",
]