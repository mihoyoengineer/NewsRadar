"""新闻处理管线中的纯逻辑模块：分类、去重聚类、热度评分。"""
from .classifier import NewsClassifier
from .dedupe import cluster_items, normalize_title, similarity
from .scorer import SIGNAL_LABELS, HotScorer, ScoreResult

__all__ = [
    "NewsClassifier",
    "cluster_items",
    "normalize_title",
    "similarity",
    "HotScorer",
    "ScoreResult",
    "SIGNAL_LABELS",
]