"""核心业务层（不依赖 Qt 的部分可直接用于命令行/测试）。"""
from .context import AppContext
from .pipeline import CycleReport, NewsPipeline, SourceResult

__all__ = ["AppContext", "NewsPipeline", "CycleReport", "SourceResult"]