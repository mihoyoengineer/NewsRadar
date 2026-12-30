"""抓取管线：并发采集 → 清洗入库 → 去重聚类 → 热度评分 → 过期清理。"""
from __future__ import annotations

import hashlib
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from ..collectors import create_collector
from ..models import AUTO_CATEGORY, NewsItem, SourceConfig
from ..processing.dedupe import cluster_items, normalize_title

log = logging.getLogger(__name__)

# 早于这个天数的普通 RSS 文章直接跳过（防止长期不更新的陈旧 feed 污染数据）
MAX_ARTICLE_AGE_DAYS = 14


@dataclass
class SourceResult:
    source_id: str
    name: str
    ok: bool
    count: int = 0
    new_count: int = 0
    duration_ms: int = 0
    error: str = ""


@dataclass
class CycleReport:
    started_at: float
    finished_at: float
    source_results: list[SourceResult] = field(default_factory=list)
    total_received: int = 0
    new_count: int = 0
    inserted: int = 0
    updated: int = 0
    scored_count: int = 0
    levels: dict = field(default_factory=dict)
    categories: dict = field(default_factory=dict)
    alerts: list = field(default_factory=list)

    @property
    def duration_s(self) -> float:
        return self.finished_at - self.started_at

    @property
    def ok_count(self) -> int:
        return sum(1 for r in self.source_results if r.ok)

    @property
    def failed_count(self) -> int:
        return sum(1 for r in self.source_results if not r.ok)

    @property
    def failed_sources(self) -> list[SourceResult]:
        return [r for r in self.source_results if not r.ok]


class NewsPipeline:
    def __init__(self, ctx):
        self.ctx = ctx

    # ------------------------------------------------------------------ 调度辅助
    def enabled_sources(self) -> list[SourceConfig]:
        return [s for s in self.ctx.sources.sources if s.enabled]

    def source_interval(self, source: SourceConfig) -> int:
        return int(source.interval or self.ctx.settings.refresh_interval)

    def due_sources(self, now: float | None = None) -> list[SourceConfig]:
        now = now or time.time()
        runs = self.ctx.repo.get_source_runs()
        due: list[SourceConfig] = []
        for s in self.enabled_sources():
            last = (runs.get(s.id) or {}).get("last_run_at") or 0.0
            if now - last >= self.source_interval(s):
                due.append(s)
        return due

    def seconds_to_next_due(self, now: float | None = None) -> int | None:
        now = now or time.time()
        enabled = self.enabled_sources()
        if not enabled:
            return None
        runs = self.ctx.repo.get_source_runs()
        waits = []
        for s in enabled:
            last = (runs.get(s.id) or {}).get("last_run_at") or 0.0
            waits.append(max(0.0, last + self.source_interval(s) - now))
        return int(min(waits))

    # ------------------------------------------------------------------ 抓取 + 评分
    def run_cycle(self, source_ids: list[str] | None = None) -> CycleReport:
        """抓取一轮（默认全部启用的源），完成后统一做去重聚类与评分。"""
        ctx = self.ctx
        settings = ctx.settings
        started = time.time()

        sources = [
            s for s in self.enabled_sources()
            if source_ids is None or s.id in source_ids
        ]
        max_items = int(settings.get("max_items_per_source", 60))
        concurrency = int(settings.get("concurrency", 6))

        def run_one(source: SourceConfig):
            t0 = time.perf_counter()
            try:
                source_max = max_items
                if isinstance(source.options, dict) and source.options.get("max_items"):
                    try:
                        source_max = int(source.options["max_items"])
                    except (TypeError, ValueError):
                        source_max = max_items
                collector = create_collector(source, ctx.http, max_items=source_max)
                raws = collector.fetch()
                return source, raws, None, int((time.perf_counter() - t0) * 1000), bool(collector.is_hot_board)
            except Exception as exc:  # noqa: BLE001 单个源失败不影响其它源
                return source, [], f"{type(exc).__name__}: {exc}", int((time.perf_counter() - t0) * 1000), False

        raw_results = []
        if sources:
            with ThreadPoolExecutor(max_workers=max(1, concurrency), thread_name_prefix="collector") as pool:
                futures = [pool.submit(run_one, s) for s in sources]
                for fut in as_completed(futures):
                    raw_results.append(fut.result())
        order = {s.id: i for i, s in enumerate(sources)}
        raw_results.sort(key=lambda r: order.get(r[0].id, 10_000))

        now = time.time()
        source_results: list[SourceResult] = []
        fresh: dict[str, NewsItem] = {}
        per_source_counts: dict[str, int] = {}

        for source, raws, error, duration_ms, is_board in raw_results:
            per_source_counts[source.id] = 0
            if error:
                log.warning("采集失败 [%s] %s", source.name, error)
                source_results.append(SourceResult(source.id, source.name, False, error=error, duration_ms=duration_ms))
                continue

            count = 0
            for raw in raws:
                title = (raw.title or "").strip()
                if not title:
                    continue
                published = raw.published_at if raw.published_at else now
                if published > now + 600:  # 个别源时区错误导致未来时间，钳制到当前
                    published = now
                if not is_board and published < now - MAX_ARTICLE_AGE_DAYS * 86400:
                    continue  # 陈旧文章，跳过
                hint = raw.category_hint or (source.category if source.category != AUTO_CATEGORY else None)
                category = ctx.classifier.classify(title, raw.summary, hint)
                item = NewsItem(
                    id=self._make_id(source.id, raw),
                    title=title[:200],
                    url=(raw.url or "").strip(),
                    source_id=source.id,
                    source_name=source.name,
                    category=category,
                    summary=(raw.summary or "").strip()[:240],
                    published_at=published,
                    first_seen_at=now,
                    last_seen_at=now,
                    views=raw.views,
                    comments=raw.comments,
                    rank=raw.rank,
                    is_board=is_board,
                    source_weight=float(source.weight),
                )
                fresh[item.id] = item
                count += 1
                per_source_counts[source.id] = count

        items = list(fresh.values())
        existing = ctx.repo.existing_ids([it.id for it in items]) if items else set()
        inserted, updated = ctx.repo.upsert_raw(items) if items else (0, 0)
        # 统计每个源的新增数量（在结果对象上回填）
        new_by_source: dict[str, int] = {}
        for item in items:
            if item.id not in existing:
                new_by_source[item.source_id] = new_by_source.get(item.source_id, 0) + 1

        for source, raws, error, duration_ms, is_board in raw_results:
            if error:
                ctx.repo.record_source_run(source.id, now, False, 0, duration_ms, error)
                continue
            cnt = per_source_counts.get(source.id, 0)
            source_results.append(SourceResult(
                source.id, source.name, True, count=cnt,
                new_count=new_by_source.get(source.id, 0), duration_ms=duration_ms,
            ))
            ctx.repo.record_source_run(source.id, now, True, cnt, duration_ms, "")
        # 保持与配置相同的顺序
        result_by_id = {r.source_id: r for r in source_results}
        ordered_results = [result_by_id[s.id] for s in sources if s.id in result_by_id]

        scored_count, levels, categories = self.recluster_and_score(now)
        ctx.repo.purge(now - int(settings.get("retention_days", 7)) * 86400)

        # 记录事件热度快照，并评估关注规则（进入 Top N / 跨平台扩散 / 快速升温等）
        alerts: list[dict] = []
        tracker = getattr(ctx, "tracking", None)
        if tracker is not None:
            try:
                alerts = tracker.snapshot_from_repo(now=now)
            except Exception:  # noqa: BLE001 追踪失败不影响抓取主流程
                log.exception("记录事件追踪快照失败")

        finished = time.time()
        report = CycleReport(
            started_at=started,
            finished_at=finished,
            source_results=ordered_results,
            total_received=sum(r.count for r in ordered_results if r.ok),
            new_count=sum(r.new_count for r in ordered_results if r.ok),
            inserted=inserted,
            updated=updated,
            scored_count=scored_count,
            levels=levels,
            categories=categories,
            alerts=alerts,
        )
        log.info(
            "抓取完成：%d/%d 个源成功，收到 %d 条，新增 %d 条，评分 %d 条，新提醒 %d 条，耗时 %.1fs",
            report.ok_count, len(report.source_results), report.total_received,
            report.new_count, report.scored_count, len(alerts), report.duration_s,
        )
        return report

    def recluster_and_score(self, now: float | None = None) -> tuple[int, dict, dict]:
        """对时间窗口内的所有条目做聚类并重新评分（不抓取）。"""
        ctx = self.ctx
        now = now or time.time()
        window_h = float(ctx.settings.get("display_window_hours", 72))
        items = ctx.repo.get_scoring_window(now - (window_h + 6) * 3600)
        if not items:
            return 0, {0: 0, 1: 0, 2: 0, 3: 0}, {}

        cluster_items(items)
        # 每次重算都用最新关键词表按“内容优先”重新分类（来源类别仅作兜底提示）
        hints = {
            s.id: (s.category if s.category != AUTO_CATEGORY else None)
            for s in ctx.sources.sources
        }
        classifier = ctx.classifier
        scorer = ctx.scorer
        for it in items:
            it.activity_at = it.last_seen_at if it.is_board else (it.published_at or it.first_seen_at)
            it.category = classifier.classify(it.title, it.summary, hints.get(it.source_id))
            res = scorer.score(it, it.cluster_size, now)
            it.score = res.score
            it.level = res.level
            it.breakdown = res.breakdown
            it.hot_terms = res.hot_terms
        ctx.repo.update_scored(items)

        levels: dict[int, int] = {0: 0, 1: 0, 2: 0, 3: 0}
        categories: dict[str, int] = {}
        for it in items:
            levels[int(it.level)] = levels.get(int(it.level), 0) + 1
            categories[it.category] = categories.get(it.category, 0) + 1
        return len(items), levels, categories

    @staticmethod
    def _make_id(source_id: str, raw) -> str:
        key = raw.item_id or raw.url or normalize_title(raw.title)
        return hashlib.sha1(f"{source_id}|{key}".encode("utf-8")).hexdigest()[:16]