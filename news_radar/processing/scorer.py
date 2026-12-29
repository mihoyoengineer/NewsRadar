"""热度评分器：把“热点程度”量化为 0~100 分，并映射到突出等级。

五个信号（0~1）：
- recency      时效性：按活跃时间指数衰减，半衰期可配置（默认 10 小时）
- views        点击/热度值：热榜给出的热度值取对数归一化；没有该指标的源此项不参与（权重按比例分摊）
- source       来源权重：新闻源的影响力/权威度（sources.json 中可调）
- hot_terms    热词命中：标题/摘要命中 hot_words.json 中的热词
- cross_source 跨源共振：同一事件被几个不同来源同时报道

加权平均后 ×100 得到综合热度分，再按阈值分级：
普通 / 关注 / 热点 / 爆点。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from ..models import HighlightLevel, NewsItem

SIGNAL_KEYS = ("recency", "views", "source", "hot_terms", "cross_source")
SIGNAL_LABELS = {
    "recency": "时效性",
    "views": "点击/热度值",
    "source": "来源权重",
    "hot_terms": "热词命中",
    "cross_source": "跨源共振",
}


@dataclass
class ScoreResult:
    score: float
    level: int
    breakdown: dict
    hot_terms: list[str]


class HotScorer:
    def __init__(
        self,
        weights: dict[str, float],
        thresholds: dict[str, int],
        hot_words: dict[str, float] | None = None,
        half_life_hours: float = 10.0,
        views_ref: float = 30_000_000,
        hot_terms_full_score: float = 3.0,
        cross_source_full: int = 3,
    ):
        self.weights = {k: max(0.0, float(weights.get(k, 0.0))) for k in SIGNAL_KEYS}
        self.thresholds = {
            "notable": int(thresholds.get("notable", 54)),
            "hot": int(thresholds.get("hot", 66)),
            "breaking": int(thresholds.get("breaking", 80)),
        }
        self.hot_words = sorted(
            ((str(w), float(v)) for w, v in (hot_words or {}).items() if str(w).strip()),
            key=lambda kv: -kv[1],
        )
        self.half_life_hours = max(0.5, float(half_life_hours))
        self.views_ref = max(1.0, float(views_ref))
        self.hot_terms_full_score = max(0.1, float(hot_terms_full_score))
        self.cross_source_full = max(1, int(cross_source_full))

    @classmethod
    def from_settings(cls, settings, hot_words: dict[str, float]) -> "HotScorer":
        return cls(
            weights=settings.weights,
            thresholds=settings.thresholds,
            hot_words=hot_words,
            half_life_hours=settings.get("recency_half_life_hours", 10.0),
            views_ref=settings.get("views_ref", 30_000_000),
            hot_terms_full_score=settings.get("hot_terms_full_score", 3.0),
        )

    # ------------------------------------------------------------------
    def level_for(self, score: float) -> int:
        th = self.thresholds
        if score >= th["breaking"]:
            return int(HighlightLevel.BREAKING)
        if score >= th["hot"]:
            return int(HighlightLevel.HOT)
        if score >= th["notable"]:
            return int(HighlightLevel.NOTABLE)
        return int(HighlightLevel.NORMAL)

    def match_hot_terms(self, title: str, summary: str) -> tuple[float, list[str]]:
        """返回 (0~1 的热词得分, 命中的热词列表)。标题命中权重 1.0，摘要命中权重 0.3。"""
        tl = (title or "").lower()
        sl = (summary or "").lower()
        title_hits: list[tuple[str, float]] = []
        summary_hits: list[tuple[str, float]] = []
        total = 0.0
        for word, weight in self.hot_words:
            wl = word.lower()
            if wl in tl:
                total += weight
                title_hits.append((word, weight))
            elif wl in sl:
                total += weight * 0.3
                summary_hits.append((word, weight))
        title_hits.sort(key=lambda kv: -kv[1])
        summary_hits.sort(key=lambda kv: -kv[1])
        terms = [w for w, _ in title_hits][:4]
        if len(terms) < 4:
            terms += [w for w, _ in summary_hits][: 4 - len(terms)]
        value = min(1.0, total / self.hot_terms_full_score)
        return value, terms

    def score(self, item: NewsItem, cluster_size: int, now: float) -> ScoreResult:
        activity = item.activity_at or item.last_seen_at or item.published_at or item.first_seen_at or now
        age_hours = max(0.0, (now - activity) / 3600.0)

        s_recency = 0.5 ** (age_hours / self.half_life_hours)
        s_source = min(1.0, max(0.0, float(item.source_weight)))
        s_hot, terms = self.match_hot_terms(item.title, item.summary)
        s_cross = min(1.0, max(0, int(cluster_size) - 1) / float(self.cross_source_full))
        if item.views is not None and item.views > 0:
            s_views: float | None = min(1.0, math.log10(1 + item.views) / math.log10(1 + self.views_ref))
        else:
            s_views = None

        values: dict[str, float | None] = {
            "recency": s_recency,
            "views": s_views,
            "source": s_source,
            "hot_terms": s_hot,
            "cross_source": s_cross,
        }
        available_weight = sum(self.weights[k] for k, v in values.items() if v is not None)
        breakdown: dict = {}
        score = 0.0
        for key in SIGNAL_KEYS:
            value = values[key]
            weight = self.weights[key]
            if value is None or available_weight <= 0:
                breakdown[key] = {"value": None, "weight": 0.0, "points": 0.0}
                continue
            effective_weight = weight / available_weight
            points = 100.0 * effective_weight * value
            score += points
            breakdown[key] = {
                "value": round(value, 4),
                "weight": round(effective_weight, 4),
                "points": round(points, 2),
            }
        score = round(min(100.0, max(0.0, score)), 1)
        breakdown["total"] = score
        return ScoreResult(score=score, level=self.level_for(score), breakdown=breakdown, hot_terms=terms)