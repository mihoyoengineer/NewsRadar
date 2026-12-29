"""采集器注册入口：导入各采集器模块以完成注册，并提供工厂函数。"""
from __future__ import annotations

from ..models import SourceConfig
from . import baidu_hot, custom, finance, hot_boards, rss, toutiao_hot  # noqa: F401  (导入即注册)
from .base import (
    COLLECTOR_REGISTRY,
    BaseCollector,
    CollectorError,
    HttpClient,
    HttpError,
    RawArticle,
)

__all__ = [
    "COLLECTOR_REGISTRY",
    "BaseCollector",
    "CollectorError",
    "HttpClient",
    "HttpError",
    "RawArticle",
    "create_collector",
]


def create_collector(source: SourceConfig, http: HttpClient, max_items: int = 60) -> BaseCollector:
    """根据 source.kind 创建对应采集器实例。"""
    cls = COLLECTOR_REGISTRY.get(source.kind)
    if cls is None:
        raise CollectorError(f"未知的采集器类型 {source.kind!r}（可用: {', '.join(sorted(COLLECTOR_REGISTRY))}）")
    return cls(source, http, max_items=max_items)