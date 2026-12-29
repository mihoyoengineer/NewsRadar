"""跨来源标题去重 / 聚类。

思路：把标题归一化（去标点空格、转小写）后切成二元组（bigram），
用 Jaccard 相似度 + 包含关系判断两条标题是否在说同一件事。
同一簇的条目共享 cluster_key，cluster_size 记录“有几个不同来源在报道”，
它会被评分器当作“跨源共振”信号：越多来源报道，热度加成越高。
"""
from __future__ import annotations

import re
from typing import Iterable, Sequence

from ..models import NewsItem

_NORM_RE = re.compile(r"[\W_]+", re.UNICODE)
SIM_THRESHOLD = 0.52
# 重叠系数规则：较短标题 >=10 字、共有二元组 >=7 且重叠系数 >=0.65（覆盖换词/简称改写）
OVERLAP_THRESHOLD = 0.65
OVERLAP_MIN_LEN = 10
OVERLAP_MIN_INTER = 7


def normalize_title(title: str) -> str:
    return _NORM_RE.sub("", (title or "").lower())


def _bigrams(norm: str) -> frozenset[str]:
    if len(norm) < 2:
        return frozenset({norm}) if norm else frozenset()
    return frozenset(norm[i : i + 2] for i in range(len(norm) - 1))


def similarity(a_norm: str, b_norm: str) -> float:
    """计算两个已归一化标题的相似度（0~1），用于测试和调试。"""
    if not a_norm or not b_norm:
        return 0.0
    if a_norm == b_norm:
        return 1.0
    a_bg, b_bg = _bigrams(a_norm), _bigrams(b_norm)
    inter = len(a_bg & b_bg)
    if inter == 0:
        return 0.0
    jaccard = inter / len(a_bg | b_bg)
    shorter, longer = sorted((len(a_norm), len(b_norm)))
    if shorter >= 8 and (a_norm in b_norm or b_norm in a_norm):
        return max(jaccard, shorter / longer)
    if shorter >= OVERLAP_MIN_LEN and inter >= OVERLAP_MIN_INTER:
        return max(jaccard, inter / min(len(a_bg), len(b_bg)))
    return jaccard


def _match(a_norm: str, a_bg: frozenset, b_norm: str, b_bg: frozenset, url_a: str, urls_b: set[str]) -> bool:
    if url_a and url_a in urls_b:
        return True
    if a_norm and a_norm == b_norm:
        return True
    if not a_bg or not b_bg:
        return False
    inter = len(a_bg & b_bg)
    if inter == 0:
        return False
    union = len(a_bg) + len(b_bg) - inter
    if inter / union >= SIM_THRESHOLD:
        return True
    shorter, longer = sorted((len(a_norm), len(b_norm)))
    if shorter >= 8 and shorter / longer >= 0.6 and (a_norm in b_norm or b_norm in a_norm):
        return True
    # 换词/简称改写：如“中方强烈谴责美国对古巴发动打击”与“中方强烈谴责美对古巴动武”
    if shorter >= OVERLAP_MIN_LEN and inter >= OVERLAP_MIN_INTER:
        overlap = inter / min(len(a_bg), len(b_bg))
        if overlap >= OVERLAP_THRESHOLD:
            return True
    return False


def cluster_items(items: Sequence[NewsItem], threshold: float = SIM_THRESHOLD) -> None:
    """就地写入每个条目的 cluster_key / cluster_size（不同来源数）。"""
    ordered = sorted(
        items,
        key=lambda it: (it.activity_at or it.last_seen_at or 0.0, it.score),
        reverse=True,
    )
    clusters: list[dict] = []
    index: dict[str, list[int]] = {}

    for it in ordered:
        norm = normalize_title(it.title)
        bg = _bigrams(norm)
        url = (it.url or "").strip()

        candidates: set[int] = set()
        for gram in bg:
            for cid in index.get(gram, ()):
                candidates.add(cid)

        matched_id: int | None = None
        for cid in candidates:
            c = clusters[cid]
            if _match(norm, bg, c["norm"], c["bg"], url, c["urls"]):
                matched_id = cid
                break

        if matched_id is None:
            matched_id = len(clusters)
            clusters.append({"key": it.id, "norm": norm, "bg": bg, "urls": set(), "sources": set(), "members": []})
            for gram in bg:
                index.setdefault(gram, []).append(matched_id)

        c = clusters[matched_id]
        c["members"].append(it)
        c["sources"].add(it.source_id or it.id)
        if url:
            c["urls"].add(url)

    for c in clusters:
        size = max(1, len(c["sources"]))
        for it in c["members"]:
            it.cluster_key = c["key"]
            it.cluster_size = size