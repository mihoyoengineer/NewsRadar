"""核心数据模型。"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, IntEnum

AUTO_CATEGORY = "auto"


class Category(str, Enum):
    FINANCE = "经济金融"
    SOCIETY = "社会民生"
    POLICY = "时事政策"
    TECH = "科技"
    SPORTS = "体育"
    ENTERTAINMENT = "娱乐"
    CULTURE_EDU = "文化教育"
    HEALTH = "健康医疗"
    AUTO = "汽车出行"
    REAL_ESTATE = "房产家居"
    WORLD = "国际"
    MILITARY = "军事"
    OTHER = "其他"

    @classmethod
    def values(cls) -> list[str]:
        return [c.value for c in cls]


class HighlightLevel(IntEnum):
    """突出程度：分值越高，界面强调越强。"""

    NORMAL = 0
    NOTABLE = 1
    HOT = 2
    BREAKING = 3

    @property
    def label(self) -> str:
        return {
            HighlightLevel.NORMAL: "普通",
            HighlightLevel.NOTABLE: "关注",
            HighlightLevel.HOT: "热点",
            HighlightLevel.BREAKING: "爆点",
        }[self]


def format_count(value: int | float | None) -> str:
    """把 40259779 这类热度值格式化为 4026万。"""
    if value is None:
        return ""
    n = int(value)
    if n >= 100_000_000:
        return f"{n / 100_000_000:.1f}亿"
    if n >= 10_000:
        return f"{n / 10_000:.1f}万" if n < 1_000_000 else f"{n / 10_000:.0f}万"
    return str(n)


@dataclass
class SourceConfig:
    """一个新闻源的配置（对应 config/sources.json 中的一项）。"""

    id: str
    name: str
    kind: str
    url: str = ""
    category: str = AUTO_CATEGORY  # AUTO_CATEGORY 表示由分类器自动判断
    weight: float = 0.7  # 来源权重 0~1，参与热度评分
    enabled: bool = True
    interval: int | None = None  # 单独指定抓取间隔（秒），留空用全局刷新间隔
    options: dict = field(default_factory=dict)
    custom: bool = False  # 是否为用户手动添加的自定义源

    @classmethod
    def from_dict(cls, d: dict) -> "SourceConfig":
        return cls(
            id=str(d["id"]),
            name=str(d.get("name") or d["id"]),
            kind=str(d.get("kind") or "rss"),
            url=str(d.get("url") or ""),
            category=str(d.get("category") or AUTO_CATEGORY),
            weight=float(d.get("weight", 0.7)),
            enabled=bool(d.get("enabled", True)),
            interval=int(d["interval"]) if d.get("interval") else None,
            options=dict(d.get("options") or {}),
            custom=bool(d.get("custom", False)),
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "url": self.url,
            "category": self.category,
            "weight": self.weight,
            "enabled": self.enabled,
            "interval": self.interval,
            "options": self.options,
            "custom": self.custom,
        }


@dataclass
class NewsItem:
    """一条新闻（或热榜话题）在库里的完整状态。"""

    id: str
    title: str
    url: str = ""
    source_id: str = ""
    source_name: str = ""
    category: str = Category.OTHER.value
    summary: str = ""
    published_at: float | None = None
    first_seen_at: float = 0.0
    last_seen_at: float = 0.0
    views: int | None = None
    comments: int | None = None
    rank: int | None = None
    is_board: bool = False  # 是否来自热榜（热榜条目没有发布时间，以最后上榜时间计“新鲜度”）
    source_weight: float = 0.7
    score: float = 0.0
    level: int = int(HighlightLevel.NORMAL)
    breakdown: dict = field(default_factory=dict)
    cluster_key: str | None = None
    cluster_size: int = 1
    hot_terms: list = field(default_factory=list)
    activity_at: float = 0.0  # 用于时间衰减的“活跃时间”

    @property
    def level_enum(self) -> HighlightLevel:
        try:
            return HighlightLevel(int(self.level))
        except ValueError:
            return HighlightLevel.NORMAL

    @classmethod
    def from_row(cls, row) -> "NewsItem":
        import json

        keys = row.keys()

        def g(name, default=None):
            return row[name] if name in keys else default

        return cls(
            id=g("id"),
            title=g("title") or "",
            url=g("url") or "",
            source_id=g("source_id") or "",
            source_name=g("source_name") or "",
            category=g("category") or Category.OTHER.value,
            summary=g("summary") or "",
            published_at=g("published_at"),
            first_seen_at=g("first_seen_at") or 0.0,
            last_seen_at=g("last_seen_at") or 0.0,
            views=g("views"),
            comments=g("comments"),
            rank=g("rank"),
            is_board=bool(g("is_board") or 0),
            source_weight=float(g("source_weight") or 0.7),
            score=float(g("score") or 0.0),
            level=int(g("level") or 0),
            breakdown=json.loads(g("breakdown") or "{}"),
            cluster_key=g("cluster_key"),
            cluster_size=int(g("cluster_size") or 1),
            hot_terms=json.loads(g("hot_terms") or "[]"),
            activity_at=float(g("activity_at") or 0.0),
        )


@dataclass
class NewsEvent:
    """一个“事件”：同一件事被一个或多个平台报道时合并为一条。

    lead 为得分最高的代表条目；platforms 是去重后的平台（来源）名称列表，
    按贡献条目的得分从高到低排列；platform_count 即“共有多少平台火爆”。
    """

    key: str
    lead: NewsItem
    members: list[NewsItem] = field(default_factory=list)
    title: str = ""
    summary: str = ""
    url: str = ""
    category: str = Category.OTHER.value
    score: float = 0.0
    level: int = int(HighlightLevel.NORMAL)
    breakdown: dict = field(default_factory=dict)
    hot_terms: list = field(default_factory=list)
    platforms: list[str] = field(default_factory=list)
    platform_ids: list[str] = field(default_factory=list)
    views_total: int | None = None
    views_max: int | None = None
    activity_at: float = 0.0
    first_seen_at: float = 0.0

    @property
    def id(self) -> str:
        return self.key

    @property
    def platform_count(self) -> int:
        return len(self.platforms)

    @property
    def source_name(self) -> str:
        return self.lead.source_name

    @property
    def level_enum(self) -> HighlightLevel:
        try:
            return HighlightLevel(int(self.level))
        except ValueError:
            return HighlightLevel.NORMAL
