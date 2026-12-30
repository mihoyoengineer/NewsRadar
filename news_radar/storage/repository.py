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

CREATE TABLE IF NOT EXISTS event_tracks (
    track_id TEXT PRIMARY KEY,
    last_key TEXT DEFAULT '',
    title TEXT DEFAULT '',
    category TEXT DEFAULT '其他',
    first_seen_at REAL DEFAULT 0,
    created_at REAL DEFAULT 0,
    updated_at REAL DEFAULT 0,
    last_score REAL DEFAULT 0,
    peak_score REAL DEFAULT 0,
    level INTEGER DEFAULT 0,
    platform_count INTEGER DEFAULT 0,
    views_total INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_event_tracks_key ON event_tracks(last_key);

CREATE TABLE IF NOT EXISTS event_track_members (
    article_id TEXT PRIMARY KEY,
    track_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_track_members_track ON event_track_members(track_id);

CREATE TABLE IF NOT EXISTS event_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id TEXT NOT NULL,
    ts REAL NOT NULL,
    score REAL DEFAULT 0,
    level INTEGER DEFAULT 0,
    platform_count INTEGER DEFAULT 0,
    views_total INTEGER DEFAULT 0,
    rank INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_event_snapshots_track_ts ON event_snapshots(track_id, ts);

CREATE TABLE IF NOT EXISTS watch_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    label TEXT DEFAULT '',
    created_at REAL DEFAULT 0,
    enabled INTEGER DEFAULT 1,
    last_score REAL DEFAULT 0,
    last_platform_count INTEGER DEFAULT 0,
    last_level INTEGER DEFAULT 0,
    last_rank INTEGER DEFAULT 0,
    last_alert_at REAL DEFAULT 0,
    UNIQUE(kind, value)
);

CREATE TABLE IF NOT EXISTS watch_matches (
    watch_id INTEGER NOT NULL,
    track_id TEXT NOT NULL,
    first_matched_at REAL DEFAULT 0,
    last_score REAL DEFAULT 0,
    last_rank INTEGER DEFAULT 0,
    last_level INTEGER DEFAULT 0,
    PRIMARY KEY(watch_id, track_id)
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at REAL DEFAULT 0,
    watch_id INTEGER DEFAULT 0,
    track_id TEXT DEFAULT '',
    kind TEXT DEFAULT '',
    rule TEXT DEFAULT '',
    title TEXT DEFAULT '',
    detail TEXT DEFAULT '',
    dedup_key TEXT UNIQUE,
    read_at REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at DESC);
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

    # ------------------------------------------------------------------ 事件追踪
    def get_member_track_map(self) -> dict[str, str]:
        with self._lock:
            rows = self._conn.execute("SELECT article_id, track_id FROM event_track_members").fetchall()
        return {r["article_id"]: r["track_id"] for r in rows}

    def find_tracks_for_articles(self, article_ids: list[str]) -> dict[str, int]:
        """统计这些文章分别命中哪些既有事件轨道，返回 {track_id: 命中文章数}。"""
        counts: dict[str, int] = {}
        if not article_ids:
            return counts
        with self._lock:
            for i in range(0, len(article_ids), 500):
                chunk = article_ids[i : i + 500]
                marks = ",".join("?" for _ in chunk)
                rows = self._conn.execute(
                    f"SELECT track_id, COUNT(*) AS c FROM event_track_members "
                    f"WHERE article_id IN ({marks}) GROUP BY track_id",
                    chunk,
                ).fetchall()
                for r in rows:
                    counts[r["track_id"]] = counts.get(r["track_id"], 0) + int(r["c"])
        return counts

    def map_track_members(self, track_id: str, article_ids: list[str]) -> None:
        if not article_ids:
            return
        with self._lock:
            self._conn.executemany(
                """INSERT INTO event_track_members(article_id, track_id) VALUES(?, ?)
                   ON CONFLICT(article_id) DO UPDATE SET track_id = excluded.track_id""",
                [(aid, track_id) for aid in article_ids],
            )
            self._conn.commit()

    def merge_tracks(self, old_ids: list[str], new_id: str) -> None:
        """把多个旧轨道合并到 new_id，保留关注规则与快照历史。"""
        old_ids = [old for old in old_ids if old and old != new_id]
        if not old_ids:
            return
        with self._lock:
            for old in old_ids:
                self._conn.execute("UPDATE event_track_members SET track_id = ? WHERE track_id = ?", (new_id, old))
                self._conn.execute("UPDATE event_snapshots SET track_id = ? WHERE track_id = ?", (new_id, old))
                self._conn.execute("UPDATE alerts SET track_id = ? WHERE track_id = ?", (new_id, old))
                self._conn.execute(
                    "UPDATE OR IGNORE watch_matches SET track_id = ? WHERE track_id = ?", (new_id, old)
                )
                self._conn.execute("DELETE FROM watch_matches WHERE track_id = ?", (old,))
                # 事件关注规则：若新轨道已有关注规则，删除旧规则避免 UNIQUE(kind, value) 冲突
                exists = self._conn.execute(
                    "SELECT 1 FROM watch_rules WHERE kind = 'event' AND value = ?", (new_id,)
                ).fetchone()
                if exists:
                    self._conn.execute("DELETE FROM watch_rules WHERE kind = 'event' AND value = ?", (old,))
                else:
                    self._conn.execute(
                        "UPDATE watch_rules SET value = ? WHERE kind = 'event' AND value = ?", (new_id, old)
                    )
                self._conn.execute("DELETE FROM event_tracks WHERE track_id = ?", (old,))
            self._conn.commit()

    def upsert_track(self, track: dict) -> None:
        now = float(track.get("updated_at") or 0.0)
        with self._lock:
            self._conn.execute(
                """INSERT INTO event_tracks(
                       track_id, last_key, title, category, first_seen_at, created_at, updated_at,
                       last_score, peak_score, level, platform_count, views_total
                   ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(track_id) DO UPDATE SET
                       last_key = excluded.last_key,
                       title = excluded.title,
                       category = excluded.category,
                       first_seen_at = CASE
                           WHEN event_tracks.first_seen_at <= 0 THEN excluded.first_seen_at
                           ELSE MIN(event_tracks.first_seen_at, excluded.first_seen_at)
                       END,
                       updated_at = excluded.updated_at,
                       last_score = excluded.last_score,
                       peak_score = MAX(event_tracks.peak_score, excluded.peak_score),
                       level = excluded.level,
                       platform_count = excluded.platform_count,
                       views_total = excluded.views_total""",
                (
                    track["track_id"], track.get("last_key", ""), track.get("title", ""),
                    track.get("category", "其他"), float(track.get("first_seen_at") or 0.0),
                    float(track.get("created_at") or now), now,
                    float(track.get("last_score") or 0.0), float(track.get("peak_score") or 0.0),
                    int(track.get("level") or 0), int(track.get("platform_count") or 0),
                    int(track.get("views_total") or 0),
                ),
            )
            self._conn.commit()

    def get_track(self, track_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM event_tracks WHERE track_id = ?", (track_id,)).fetchone()
        return dict(row) if row else None

    def get_tracks(self, track_ids: list[str] | None = None) -> dict[str, dict]:
        with self._lock:
            if track_ids is None:
                rows = self._conn.execute("SELECT * FROM event_tracks ORDER BY last_score DESC").fetchall()
            else:
                if not track_ids:
                    return {}
                marks = ",".join("?" for _ in track_ids)
                rows = self._conn.execute(
                    f"SELECT * FROM event_tracks WHERE track_id IN ({marks})", list(track_ids)
                ).fetchall()
        return {r["track_id"]: dict(r) for r in rows}

    def record_snapshot(self, track_id: str, ts: float, score: float, level: int,
                        platform_count: int, views_total: int, rank: int) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO event_snapshots(track_id, ts, score, level, platform_count, views_total, rank)
                   VALUES(?, ?, ?, ?, ?, ?, ?)""",
                (track_id, float(ts), float(score), int(level), int(platform_count), int(views_total), int(rank)),
            )
            self._conn.commit()

    def get_snapshots(self, since_ts: float | None = None,
                      track_ids: list[str] | None = None) -> dict[str, list[dict]]:
        """返回 {track_id: [按时间升序的快照]}。"""
        sql = "SELECT * FROM event_snapshots"
        clauses: list[str] = []
        params: list = []
        if since_ts is not None:
            clauses.append("ts >= ?")
            params.append(float(since_ts))
        if track_ids is not None:
            if not track_ids:
                return {}
            marks = ",".join("?" for _ in track_ids)
            clauses.append(f"track_id IN ({marks})")
            params.extend(track_ids)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY track_id, ts ASC, id ASC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        out: dict[str, list[dict]] = {}
        for r in rows:
            out.setdefault(r["track_id"], []).append(dict(r))
        return out

    def purge_tracking(self, before_ts: float, keep_track_ids: list[str] | None = None) -> None:
        """清理过期快照与不再需要的历史轨道（保留仍被关注或近期活跃的轨道）。"""
        keep = set(keep_track_ids or [])
        with self._lock:
            self._conn.execute("DELETE FROM event_snapshots WHERE ts < ?", (float(before_ts),))
            watched = {
                r["value"] for r in self._conn.execute(
                    "SELECT value FROM watch_rules WHERE kind = 'event'"
                ).fetchall()
            }
            keep |= watched
            # 只清理既过期、又不在本轮快照/关注名单里的轨道的成员映射
            protected = list(keep)
            if protected:
                marks = ",".join("?" for _ in protected)
                self._conn.execute(
                    "DELETE FROM event_track_members WHERE article_id NOT IN (SELECT id FROM articles) "
                    f"AND track_id NOT IN ({marks})",
                    tuple(protected),
                )
            else:
                self._conn.execute(
                    "DELETE FROM event_track_members WHERE article_id NOT IN (SELECT id FROM articles)"
                )
            rows = self._conn.execute("SELECT track_id FROM event_tracks WHERE updated_at < ?", (float(before_ts),)).fetchall()
            for r in rows:
                if r["track_id"] not in keep:
                    self._conn.execute("DELETE FROM event_tracks WHERE track_id = ?", (r["track_id"],))
                    self._conn.execute("DELETE FROM event_track_members WHERE track_id = ?", (r["track_id"],))
            self._conn.commit()

    # ------------------------------------------------------------------ 关注规则
    def add_watch(self, kind: str, value: str, label: str, now: float,
                  baseline: dict | None = None) -> int:
        """新增或重新启用关注规则；existing 规则默认保留原基线，传入 baseline 时重置。"""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM watch_rules WHERE kind = ? AND value = ?", (kind, value)
            ).fetchone()
            if row is not None:
                if baseline is None:
                    self._conn.execute(
                        "UPDATE watch_rules SET label = ?, enabled = 1 WHERE id = ?",
                        (label, row["id"]),
                    )
                else:
                    self._conn.execute(
                        """UPDATE watch_rules SET label = ?, enabled = 1, last_score = ?, last_platform_count = ?,
                           last_level = ?, last_rank = ? WHERE id = ?""",
                        (
                            label, float(baseline.get("last_score") or 0.0),
                            int(baseline.get("last_platform_count") or 0),
                            int(baseline.get("last_level") or 0),
                            int(baseline.get("last_rank") or 0), row["id"],
                        ),
                    )
                self._conn.commit()
                return int(row["id"])
            cur = self._conn.execute(
                """INSERT INTO watch_rules(kind, value, label, created_at, enabled,
                       last_score, last_platform_count, last_level, last_rank)
                   VALUES(?, ?, ?, ?, 1, ?, ?, ?, ?)""",
                (
                    kind, value, label, float(now),
                    float((baseline or {}).get("last_score") or 0.0),
                    int((baseline or {}).get("last_platform_count") or 0),
                    int((baseline or {}).get("last_level") or 0),
                    int((baseline or {}).get("last_rank") or 0),
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_watch(self, watch_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM watch_rules WHERE id = ?", (int(watch_id),)).fetchone()
        return dict(row) if row else None

    def find_watch(self, kind: str, value: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM watch_rules WHERE kind = ? AND value = ?", (kind, value)
            ).fetchone()
        return dict(row) if row else None

    def list_watches(self, enabled_only: bool = True) -> list[dict]:
        sql = "SELECT * FROM watch_rules"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY created_at DESC, id DESC"
        with self._lock:
            rows = self._conn.execute(sql).fetchall()
        return [dict(r) for r in rows]

    def remove_watch(self, watch_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM watch_rules WHERE id = ?", (int(watch_id),))
            self._conn.execute("DELETE FROM watch_matches WHERE watch_id = ?", (int(watch_id),))
            self._conn.commit()
            return cur.rowcount > 0

    def update_watch_state(self, watch_id: int, **fields) -> None:
        allowed = ("label", "last_score", "last_platform_count", "last_level", "last_rank", "last_alert_at", "enabled")
        sets = [(k, fields[k]) for k in allowed if k in fields]
        if not sets:
            return
        sql = "UPDATE watch_rules SET " + ", ".join(f"{k} = ?" for k, _ in sets) + " WHERE id = ?"
        with self._lock:
            self._conn.execute(sql, [v for _, v in sets] + [int(watch_id)])
            self._conn.commit()

    def get_watch_match(self, watch_id: int, track_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM watch_matches WHERE watch_id = ? AND track_id = ?", (int(watch_id), track_id)
            ).fetchone()
        return dict(row) if row else None

    def upsert_watch_match(self, watch_id: int, track_id: str, ts: float, score: float,
                           rank: int, level: int) -> tuple[dict | None, bool]:
        """写入关键词/板块命中记录；返回 (更新前的记录或 None, 是否首次命中)。"""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM watch_matches WHERE watch_id = ? AND track_id = ?", (int(watch_id), track_id)
            ).fetchone()
            previous = dict(row) if row else None
            if row is None:
                self._conn.execute(
                    """INSERT INTO watch_matches(watch_id, track_id, first_matched_at, last_score, last_rank, last_level)
                       VALUES(?, ?, ?, ?, ?, ?)""",
                    (int(watch_id), track_id, float(ts), float(score), int(rank), int(level)),
                )
            else:
                self._conn.execute(
                    """UPDATE watch_matches SET last_score = ?, last_rank = ?, last_level = ?
                       WHERE watch_id = ? AND track_id = ?""",
                    (float(score), int(rank), int(level), int(watch_id), track_id),
                )
            self._conn.commit()
        return previous, previous is None

    def list_watch_matches(self, watch_id: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM watch_matches WHERE watch_id = ? ORDER BY last_score DESC", (int(watch_id),)
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ 提醒
    def add_alert(self, created_at: float, watch_id: int, track_id: str, kind: str,
                  rule: str, title: str, detail: str, dedup_key: str) -> dict | None:
        with self._lock:
            cur = self._conn.execute(
                """INSERT OR IGNORE INTO alerts(created_at, watch_id, track_id, kind, rule, title, detail, dedup_key)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
                (float(created_at), int(watch_id), track_id, kind, rule, title, detail, dedup_key),
            )
            self._conn.commit()
            if cur.rowcount <= 0:
                return None
            row = self._conn.execute("SELECT * FROM alerts WHERE id = ?", (int(cur.lastrowid),)).fetchone()
        return dict(row) if row else None

    def list_alerts(self, limit: int = 50, unread_only: bool = False) -> list[dict]:
        sql = "SELECT * FROM alerts"
        if unread_only:
            sql += " WHERE COALESCE(read_at, 0) = 0"
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        with self._lock:
            rows = self._conn.execute(sql, (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    def count_unread_alerts(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM alerts WHERE COALESCE(read_at, 0) = 0").fetchone()
        return int(row[0] or 0)

    def mark_alerts_read(self, now: float | None = None) -> int:
        now = time.time() if now is None else float(now)
        with self._lock:
            cur = self._conn.execute(
                "UPDATE alerts SET read_at = ? WHERE COALESCE(read_at, 0) = 0", (now,)
            )
            self._conn.commit()
            return int(cur.rowcount)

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