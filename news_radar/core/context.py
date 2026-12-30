"""应用上下文：把配置、分类器、评分器、存储、HTTP、抓取管线组装在一起。"""
from __future__ import annotations

import logging

from .. import paths
from ..collectors.base import HttpClient
from ..config import (
    Settings,
    SourceStore,
    load_category_keywords,
    load_hot_words,
)
from ..processing.classifier import NewsClassifier
from ..processing.scorer import HotScorer
from ..storage.repository import Repository
from ..tracking import TrackingService
from .pipeline import NewsPipeline

log = logging.getLogger(__name__)


class AppContext:
    def __init__(self, db_path=None):
        self.settings: Settings = Settings.load()
        self.sources: SourceStore = SourceStore.load()
        self.hot_words: dict[str, float] = load_hot_words()
        self.classifier = NewsClassifier(load_category_keywords())
        self.repo = Repository(db_path or paths.db_path())
        self.http = HttpClient()
        self.scorer = HotScorer.from_settings(self.settings, self.hot_words)
        self.pipeline = NewsPipeline(self)
        self.tracking = TrackingService(self)
        log.info(
            "上下文初始化完成：%d 个新闻源，%d 个热词，数据库 %s",
            len(self.sources.sources), len(self.hot_words), self.repo.path,
        )

    # ------------------------------------------------------------------
    def apply_settings(self) -> None:
        """设置弹窗保存后调用：写盘并重建评分器。"""
        self.settings.save()
        self.scorer = HotScorer.from_settings(self.settings, self.hot_words)

    def apply_sources(self) -> None:
        """新闻源表格保存后调用。"""
        self.sources.save()

    def rescore(self) -> None:
        """不抓取、仅按当前设置重算所有窗口内条目的分数与等级。"""
        self.pipeline.recluster_and_score()

    def close(self) -> None:
        self.repo.close()