"""离线 SQLite FTS5 + 中文二元组分词检索引擎（纯缓存索引，可随时从 Markdown 重建）。"""

from __future__ import annotations

import gc
import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .models import MemoryDoc

_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_ASCII_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_.-]*")


def tokenize_for_fts(text: str) -> str:
    """将中英文混合文本转为适合 SQLite FTS5 的离线分词串（中文 bigram + 英文词）。"""
    if not text:
        return ""
    lowered = text.lower()
    tokens: list[str] = []

    for match in _ASCII_TOKEN_RE.finditer(lowered):
        tok = match.group(0).strip("._-")
        if tok:
            tokens.append(tok)

    for match in _CJK_RUN_RE.finditer(lowered):
        run = match.group(0)
        n = len(run)
        if n == 1:
            tokens.append(run)
        else:
            for i in range(n - 1):
                tokens.append(run[i : i + 2])
            if n <= 4:
                for ch in run:
                    tokens.append(ch)
    return " ".join(tokens)


def build_fts_query(raw_query: str) -> list[str]:
    """为查询生成多级 FTS5 表达式（先精确 AND，再宽容 OR）。"""
    lowered = (raw_query or "").strip().lower()
    if not lowered:
        return []

    terms: list[str] = []
    for match in _ASCII_TOKEN_RE.finditer(lowered):
        tok = match.group(0).strip("._-")
        if tok:
            terms.append(tok)
    for match in _CJK_RUN_RE.finditer(lowered):
        run = match.group(0)
        if len(run) == 1:
            terms.append(run)
        else:
            for i in range(len(run) - 1):
                terms.append(run[i : i + 2])

    # 去重保序
    dedup: list[str] = []
    seen: set[str] = set()
    for t in terms:
        if t not in seen:
            seen.add(t)
            dedup.append(t)

    if not dedup:
        return []

    escaped = [f'"{t.replace(chr(34), "")}"' for t in dedup[:16]]
    queries = [" AND ".join(escaped)]
    if len(escaped) > 1:
        queries.append(" OR ".join(escaped))
    return queries


def extract_snippet(content: str, query: str, max_len: int = 180) -> str:
    """围绕命中的关键词截取易读摘要片段。"""
    clean = re.sub(r"\s+", " ", (content or "")).strip()
    if len(clean) <= max_len:
        return clean
    q = (query or "").strip().lower()
    idx = -1
    if q:
        idx = clean.lower().find(q)
        if idx == -1:
            for part in re.split(r"\s+", q):
                if len(part) >= 2:
                    pos = clean.lower().find(part)
                    if pos != -1:
                        idx = pos
                        break
    if idx == -1:
        return clean[:max_len] + "…"
    start = max(0, idx - 40)
    end = min(len(clean), start + max_len)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(clean) else ""
    return f"{prefix}{clean[start:end]}{suffix}"


class MemoryIndexDB:
    """管理 runtime/index.sqlite3 缓存索引。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            yield conn
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def close(self) -> None:
        """热切换记忆目录前主动整理 WAL 并释放 SQLite 文件句柄，防止 Windows 文件锁冲突。"""
        if self.db_path.exists():
            conn: sqlite3.Connection | None = None
            try:
                conn = sqlite3.connect(str(self.db_path), timeout=2.0)
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
        gc.collect()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    layer TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    importance INTEGER NOT NULL,
                    pinned INTEGER NOT NULL,
                    review_status TEXT NOT NULL,
                    source_agent TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_accessed_at TEXT NOT NULL,
                    access_count INTEGER NOT NULL,
                    archived INTEGER NOT NULL,
                    archived_at TEXT,
                    file_path TEXT NOT NULL,
                    content TEXT NOT NULL
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    id UNINDEXED,
                    title_tok,
                    tags_tok,
                    content_tok,
                    tokenize='unicode61'
                );
                """
            )

    def upsert(self, doc: MemoryDoc) -> None:
        with self._connect() as conn:
            self._upsert_in_conn(conn, doc)

    def _upsert_in_conn(self, conn: sqlite3.Connection, doc: MemoryDoc) -> None:
        conn.execute(
            """
            INSERT INTO memories (
                id, title, layer, tags_json, importance, pinned, review_status,
                source_agent, created_at, updated_at, last_accessed_at, access_count,
                archived, archived_at, file_path, content
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,
                layer=excluded.layer,
                tags_json=excluded.tags_json,
                importance=excluded.importance,
                pinned=excluded.pinned,
                review_status=excluded.review_status,
                source_agent=excluded.source_agent,
                created_at=excluded.created_at,
                updated_at=excluded.updated_at,
                last_accessed_at=excluded.last_accessed_at,
                access_count=excluded.access_count,
                archived=excluded.archived,
                archived_at=excluded.archived_at,
                file_path=excluded.file_path,
                content=excluded.content
            """,
            (
                doc.id,
                doc.title,
                doc.layer,
                json.dumps(doc.tags, ensure_ascii=False),
                doc.importance,
                1 if doc.pinned else 0,
                doc.review_status,
                doc.source_agent,
                doc.created_at,
                doc.updated_at,
                doc.last_accessed_at,
                doc.access_count,
                1 if doc.archived else 0,
                doc.archived_at,
                doc.file_path or "",
                doc.content,
            ),
        )
        conn.execute("DELETE FROM memories_fts WHERE id = ?", (doc.id,))
        conn.execute(
            "INSERT INTO memories_fts (id, title_tok, tags_tok, content_tok) VALUES (?, ?, ?, ?)",
            (
                doc.id,
                tokenize_for_fts(doc.title),
                tokenize_for_fts(" ".join(doc.tags)),
                tokenize_for_fts(doc.content),
            ),
        )

    def delete(self, doc_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM memories WHERE id = ?", (doc_id,))
            conn.execute("DELETE FROM memories_fts WHERE id = ?", (doc_id,))

    def rebuild(self, docs: list[MemoryDoc]) -> int:
        with self._connect() as conn:
            conn.execute("DELETE FROM memories")
            conn.execute("DELETE FROM memories_fts")
            for doc in docs:
                self._upsert_in_conn(conn, doc)
        return len(docs)

    def search(
        self,
        query: str,
        *,
        layer: str | None = None,
        include_archive: bool = False,
        tag: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(100, int(limit)))
        fts_queries = build_fts_query(query)
        rows: list[sqlite3.Row] = []

        with self._connect() as conn:
            if not fts_queries:
                sql = "SELECT m.*, 0.0 AS rank_score FROM memories m WHERE 1=1"
                params: list[Any] = []
                if layer and layer != "all":
                    if layer == "archive":
                        sql += " AND m.archived = 1"
                    else:
                        sql += " AND m.layer = ? AND m.archived = 0"
                        params.append(layer)
                elif not include_archive:
                    sql += " AND m.archived = 0"
                sql += " ORDER BY m.pinned DESC, m.importance DESC, m.updated_at DESC LIMIT ?"
                params.append(limit)
                rows = conn.execute(sql, params).fetchall()
            else:
                seen_ids: set[str] = set()
                for fts_q in fts_queries:
                    sql = """
                        SELECT m.*, bm25(memories_fts, 10.0, 5.0, 1.0) AS rank_score
                        FROM memories_fts
                        JOIN memories m ON m.id = memories_fts.id
                        WHERE memories_fts MATCH ?
                    """
                    params = [fts_q]
                    if layer and layer != "all":
                        if layer == "archive":
                            sql += " AND m.archived = 1"
                        else:
                            sql += " AND m.layer = ? AND m.archived = 0"
                            params.append(layer)
                    elif not include_archive:
                        sql += " AND m.archived = 0"
                    sql += " ORDER BY rank_score ASC, m.importance DESC, m.updated_at DESC LIMIT ?"
                    params.append(limit)
                    try:
                        matched = conn.execute(sql, params).fetchall()
                    except sqlite3.OperationalError:
                        matched = []
                    for r in matched:
                        if r["id"] not in seen_ids:
                            seen_ids.add(r["id"])
                            rows.append(r)
                    if len(rows) >= limit:
                        break

                # 若 FTS 未命中，回退到 LIKE 兜底，保证任意子串（含符号/特殊词）可搜到
                if not rows and query.strip():
                    like_pat = f"%{query.strip()}%"
                    sql = """
                        SELECT m.*, 0.0 AS rank_score
                        FROM memories m
                        WHERE (m.title LIKE ? OR m.tags_json LIKE ? OR m.content LIKE ?)
                    """
                    params = [like_pat, like_pat, like_pat]
                    if layer and layer != "all":
                        if layer == "archive":
                            sql += " AND m.archived = 1"
                        else:
                            sql += " AND m.layer = ? AND m.archived = 0"
                            params.append(layer)
                    elif not include_archive:
                        sql += " AND m.archived = 0"
                    sql += " ORDER BY m.importance DESC, m.updated_at DESC LIMIT ?"
                    params.append(limit)
                    rows = conn.execute(sql, params).fetchall()

        results: list[dict[str, Any]] = []
        tag_filter = (tag or "").strip().lower()
        for row in rows:
            tags = json.loads(row["tags_json"])
            if tag_filter and not any(t.lower() == tag_filter for t in tags):
                continue
            results.append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "layer": row["layer"],
                    "tags": tags,
                    "importance": row["importance"],
                    "pinned": bool(row["pinned"]),
                    "review_status": row["review_status"],
                    "source_agent": row["source_agent"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "last_accessed_at": row["last_accessed_at"],
                    "access_count": row["access_count"],
                    "archived": bool(row["archived"]),
                    "archived_at": row["archived_at"],
                    "file_path": row["file_path"],
                    "snippet": extract_snippet(row["content"], query),
                }
            )
            if len(results) >= limit:
                break
        return results
