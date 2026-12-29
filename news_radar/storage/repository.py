"""SQLite 存储层：文章 upsert、窗口查询、评分回写、源运行状态、过期清理。

所有方法线程安全（内部 RLock），可在后台抓取线程与 UI 线程之间共享同一个实例。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from ..models import NewsItem

_SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    url TEXT DEFAULT '',
    source_id TEXT DEFAULT '',
    source_name TEXT DEFAULT '',
    category TEXT DEFAULT '其他',
    summary TEXT DEFAULT '',
    published_at REAL,
    first_seen_at REAL DEFAULT 0,
    last_seen_at REAL DEFAULT 0,
    views INTEGER,
    comments INTEGER,
    rank INTEGER,
    is_board INTEGER DEFAULT 0,
    source_weight REAL DEFAULT 0.7,
    score REAL DEFAULT 0,
    level INTEGER DEFAULT 0,
    breakdown TEXT DEFAULT '{}',
    cluster_key TEXT,
    cluster_size INTEGER DEFAULT 1,
    hot_terms TEXT DEFAULT '[]',
    activity_at REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_articles_activity ON articles(activity_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_score ON articles(score DESC);
CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_cluster ON articles(cluster_key);

CREATE TABLE IF NOT EXISTS source_runs (
    source_id TEXT PRIMARY KEY,
    last_run_at REAL DEFAULT 0,
    ok INTEGER DEFAULT 1,
    item_count INTEGER DEFAULT 0,
    duration_ms INTEGER DEFAULT 0,
    error TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS video_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at REAL DEFAULT 0,
    kind TEXT DEFAULT '',
    title TEXT DEFAULT '',
    output_dir TEXT DEFAULT '',
    mp4_path TEXT DEFAULT '',
    duration REAL DEFAULT 0,
    engine TEXT DEFAULT '',
    warnings TEXT DEFAULT '[]',
    meta TEXT DEFAULT '{}'
);
"""

_INSERT_SQL = """
INSERT INTO articles (
    id, title, url, source_id, source_name, category, summary,
    published_at, first_seen_at, last_seen_at, views, comments, rank,
    is_board, source_weight, score, level, breakdown, cluster_key, cluster_size,
    hot_terms, activity_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_UPDATE_SQL = """
UPDATE articles SET
    title = ?, url = ?, source_name = ?, category = ?, summary = ?,
    published_at = COALESCE(published_at, ?),
    last_seen_at = ?,
    views = COALESCE(?, views),
    comments = COALESCE(?, comments),
    rank = COALESCE(?, rank),
    is_board = ?, source_weight = ?,
    activity_at = ?
WHERE id = ?
"""


class Repository:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    # ------------------------------------------------------------------ 写入
    def upsert_raw(self, items: list[NewsItem]) -> tuple[int, int]:
        """写入/更新本轮抓到的条目（不覆盖已有评分，评分在下一阶段统一计算）。"""
        inserted = updated = 0
        now = time.time()
        with self._lock:
            cur = self._conn.cursor()
            for it in items:
                it.first_seen_at = it.first_seen_at or now
                it.last_seen_at = it.last_seen_at or now
                it.activity_at = it.last_seen_at if it.is_board else (it.published_at or it.first_seen_at)
                exists = cur.execute("SELECT 1 FROM articles WHERE id = ?", (it.id,)).fetchone()
                if exists is None:
                    cur.execute(
                        _INSERT_SQL,
                        (
                            it.id, it.title, it.url, it.source_id, it.source_name, it.category, it.summary,
                            it.published_at, it.first_seen_at, it.last_seen_at, it.views, it.comments, it.rank,
                            int(bool(it.is_board)), it.source_weight, it.score, it.level,
                            json.dumps(it.breakdown, ensure_ascii=False), it.cluster_key, it.cluster_size,
                            json.dumps(it.hot_terms, ensure_ascii=False), it.activity_at,
                        ),
                    )
                    inserted += 1
                else:
                    cur.execute(
                        _UPDATE_SQL,
                        (
                            it.title, it.url, it.source_name, it.category, it.summary,
                            it.published_at, it.last_seen_at, it.views, it.comments, it.rank,
                            int(bool(it.is_board)), it.source_weight, it.activity_at, it.id,
                        ),
                    )
                    updated += 1
            self._conn.commit()
        return inserted, updated

    def update_scored(self, items: list[NewsItem]) -> None:
        """回写评分、等级、分类、聚类、热词、活跃时间。"""
        with self._lock:
            self._conn.executemany(
                """UPDATE articles SET score = ?, level = ?, category = ?, breakdown = ?, cluster_key = ?,
                       cluster_size = ?, hot_terms = ?, activity_at = ? WHERE id = ?""",
                [
                    (
                        it.score, it.level, it.category, json.dumps(it.breakdown, ensure_ascii=False),
                        it.cluster_key, it.cluster_size, json.dumps(it.hot_terms, ensure_ascii=False),
                        it.activity_at, it.id,
                    )
                    for it in items
                ],
            )
            self._conn.commit()

    def delete_by_source(self, source_id: str) -> int:
        """删除某个新闻源的全部文章（用于移除自定义源时清理数据）。"""
        with self._lock:
            cur = self._conn.execute("DELETE FROM articles WHERE source_id = ?", (source_id,))
            self._conn.execute("DELETE FROM source_runs WHERE source_id = ?", (source_id,))
            self._conn.commit()
            return cur.rowcount

    def purge(self, cutoff_ts: float) -> int:
        """删除 last_seen_at 早于 cutoff 的过期条目。"""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM articles WHERE last_seen_at < ? AND COALESCE(activity_at, 0) < ?",
                (cutoff_ts, cutoff_ts),
            )
            self._conn.commit()
            return cur.rowcount

    # ------------------------------------------------------------------ 查询
    def existing_ids(self, ids: list[str]) -> set[str]:
        """返回给定 id 中已经存在的那些（分批查询，避开 SQLite 参数个数上限）。"""
        found: set[str] = set()
        with self._lock:
            for i in range(0, len(ids), 500):
                chunk = ids[i : i + 500]
                marks = ",".join("?" for _ in chunk)
                rows = self._conn.execute(f"SELECT id FROM articles WHERE id IN ({marks})", chunk).fetchall()
                found.update(r["id"] for r in rows)
        return found

    def get_scoring_window(self, since_ts: float) -> list[NewsItem]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT * FROM articles
                   WHERE last_seen_at >= ? OR COALESCE(published_at, 0) >= ? OR COALESCE(activity_at, 0) >= ?""",
                (since_ts, since_ts, since_ts),
            ).fetchall()
        return [NewsItem.from_row(r) for r in rows]

    def fetch_display(self, since_ts: float, limit: int = 4000) -> list[NewsItem]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT * FROM articles WHERE activity_at >= ?
                   ORDER BY score DESC, activity_at DESC LIMIT ?""",
                (since_ts, limit),
            ).fetchall()
        return [NewsItem.from_row(r) for r in rows]

    def get_article(self, item_id: str) -> NewsItem | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM articles WHERE id = ?", (item_id,)).fetchone()
        return NewsItem.from_row(row) if row else None

    def get_cluster_members(self, cluster_key: str) -> list[NewsItem]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM articles WHERE cluster_key = ? ORDER BY score DESC", (cluster_key,)
            ).fetchall()
        return [NewsItem.from_row(r) for r in rows]

    def stats(self, now: float | None = None) -> dict:
        now = now or time.time()
        with self._lock:
            total = self._conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
            active = self._conn.execute(
                "SELECT COUNT(*) FROM articles WHERE activity_at >= ?", (now - 24 * 3600,)
            ).fetchone()[0]
            fresh = self._conn.execute(
                "SELECT COUNT(*) FROM articles WHERE first_seen_at >= ?", (now - 24 * 3600,)
            ).fetchone()[0]
            last = self._conn.execute("SELECT MAX(last_run_at) FROM source_runs").fetchone()[0]
        return {"total": total, "active_24h": active, "new_24h": fresh, "last_run_at": last}

    # ------------------------------------------------------------------ 源运行状态
    def record_source_run(self, source_id: str, run_at: float, ok: bool, item_count: int,
                          duration_ms: int, error: str = "") -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO source_runs (source_id, last_run_at, ok, item_count, duration_ms, error)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(source_id) DO UPDATE SET
                       last_run_at = excluded.last_run_at, ok = excluded.ok,
                       item_count = excluded.item_count, duration_ms = excluded.duration_ms,
                       error = excluded.error""",
                (source_id, run_at, int(bool(ok)), item_count, duration_ms, error[:500]),
            )
            self._conn.commit()

    def get_source_runs(self) -> dict[str, dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM source_runs").fetchall()
        return {r["source_id"]: dict(r) for r in rows}

    # ------------------------------------------------------------------ 其它
    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._conn.commit()

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    # ------------------------------------------------------------------ 视频任务
    def record_video_job(self, job: dict) -> int:
        warnings = job.get("warnings", [])
        if not isinstance(warnings, str):
            warnings = json.dumps(warnings, ensure_ascii=False)
        meta = job.get("meta", {})
        if not isinstance(meta, str):
            meta = json.dumps(meta, ensure_ascii=False)
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO video_jobs(created_at, kind, title, output_dir, mp4_path, duration, engine, warnings, meta) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    float(job.get("created_at", time.time())),
                    str(job.get("kind", "")),
                    str(job.get("title", "")),
                    str(job.get("output_dir", "")),
                    str(job.get("mp4_path", "")),
                    float(job.get("duration", 0.0) or 0.0),
                    str(job.get("engine", "")),
                    warnings,
                    meta,
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_video_jobs(self, limit: int = 20) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM video_jobs ORDER BY created_at DESC, id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        out: list[dict] = []
        for r in rows:
            item = dict(r)
            for key in ("warnings", "meta"):
                try:
                    item[key] = json.loads(item.get(key) or "null") or ([] if key == "warnings" else {})
                except (TypeError, ValueError):
                    item[key] = [] if key == "warnings" else {}
            out.append(item)
        return out

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass