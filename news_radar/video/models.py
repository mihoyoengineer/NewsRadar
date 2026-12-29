"""视频工坊数据模型：结构化文稿、分镜场景、生成参数与结果。"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field

SCENE_KINDS = ("cover", "point", "data", "outro")
SCENE_KIND_LABELS = {
    "cover": "封面",
    "point": "要点",
    "data": "数据",
    "outro": "结尾",
}
ORIENTATION_SIZES = {
    "vertical": (1080, 1920),
    "horizontal": (1920, 1080),
}
ORIENTATION_LABELS = {
    "vertical": "竖屏 9:16",
    "horizontal": "横屏 16:9",
}


@dataclass
class VideoScene:
    """一个分镜场景：画面文案 + 口播解说 + 展示要点/数据/平台。"""

    kind: str = "point"  # cover | point | data | outro
    heading: str = ""     # 小标题 / 段落编号
    title: str = ""       # 画面主标题
    narration: str = ""   # 口播解说（同时作为底部字幕）
    bullets: list[str] = field(default_factory=list)
    metrics: list[dict] = field(default_factory=list)  # [{"label": "...", "value": "..."}]
    platforms: list[str] = field(default_factory=list)
    platform_total: int = 0  # 事件/全站实际平台总数（platforms 只放画面展示用的前几个）
    category: str = ""
    level: str = ""
    score: float = 0.0
    footnote: str = ""
    event_key: str = ""
    source_name: str = ""      # 原文来源平台/站点
    source_url: str = ""       # 原文链接（用于追溯）
    # 原文配图 / 视频素材（由素材分配阶段回填；media_path 同时是视频的封面图）
    media_path: str = ""
    media_kind: str = ""       # image | video
    media_credit: str = ""     # 图源/视频来源，画面会标注
    media_url: str = ""
    media_video: str = ""      # 可选：本地 mp4 源（用于动态封面）
    # 以下由配音/渲染阶段回填
    duration: float = 0.0
    speech_duration: float = 0.0
    audio_engine: str = ""
    audio_path: str = ""
    image_path: str = ""

    @property
    def kind_label(self) -> str:
        return SCENE_KIND_LABELS.get(self.kind, self.kind)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "VideoScene":
        allowed = {f for f in cls.__dataclass_fields__}
        data = {k: v for k, v in (d or {}).items() if k in allowed}
        return cls(**data)


@dataclass
class VideoScript:
    kind: str = "single"  # single | daily
    title: str = ""
    subtitle: str = ""
    date_label: str = ""
    source_note: str = ""
    generator: str = "template"
    created_at: float = field(default_factory=time.time)
    scenes: list[VideoScene] = field(default_factory=list)
    event_keys: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "title": self.title,
            "subtitle": self.subtitle,
            "date_label": self.date_label,
            "source_note": self.source_note,
            "generator": self.generator,
            "created_at": self.created_at,
            "event_keys": list(self.event_keys),
            "scenes": [s.to_dict() for s in self.scenes],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "VideoScript":
        return cls(
            kind=d.get("kind", "single"),
            title=d.get("title", ""),
            subtitle=d.get("subtitle", ""),
            date_label=d.get("date_label", ""),
            source_note=d.get("source_note", ""),
            generator=d.get("generator", "template"),
            created_at=float(d.get("created_at") or time.time()),
            event_keys=list(d.get("event_keys") or []),
            scenes=[VideoScene.from_dict(x) for x in (d.get("scenes") or [])],
        )

    @property
    def total_duration(self) -> float:
        return round(sum(max(0.0, float(s.duration)) for s in self.scenes), 2)


@dataclass
class VideoOptions:
    orientation: str = "vertical"
    fps: int = 30
    tts_engine: str = "auto"  # auto | local | edge | sapi | none
    voice: str = "zh-CN-XiaoxiaoNeural"
    local_model: str = "piper-xiaoya"
    local_voice: str = ""
    rate: str = "+0%"
    bgm_path: str = ""
    bgm_volume: float = 0.12
    max_events: int = 3
    ffmpeg_path: str = ""
    keep_temp: bool = False
    llm: dict = field(default_factory=dict)

    @property
    def width(self) -> int:
        return ORIENTATION_SIZES.get(self.orientation, ORIENTATION_SIZES["vertical"])[0]

    @property
    def height(self) -> int:
        return ORIENTATION_SIZES.get(self.orientation, ORIENTATION_SIZES["vertical"])[1]

    def to_dict(self) -> dict:
        d = asdict(self)
        llm = dict(d.get("llm") or {})
        if llm.get("api_key"):
            llm["api_key"] = "***"
        d["llm"] = llm
        return d


@dataclass
class VideoResult:
    ok: bool = False
    partial: bool = True
    output_dir: str = ""
    mp4_path: str = ""
    srt_path: str = ""
    script_json_path: str = ""
    script_md_path: str = ""
    storyboard_path: str = ""
    duration: float = 0.0
    scene_count: int = 0
    engine_used: str = ""
    warnings: list[str] = field(default_factory=list)
    error: str = ""
    frame_paths: list[str] = field(default_factory=list)
    audio_path: str = ""

    def to_dict(self) -> dict:
        return asdict(self)
