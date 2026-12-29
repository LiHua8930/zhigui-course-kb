"""SQLite 数据访问层：建表、连接与通用读写工具。

设计要点
--------
* 所有结构化数据（资料 / 段落 / 知识点 / 依赖 / 映射 / 掌握度 / 问答日志）落库；
* 段落向量以 float32 二进制单独存放，便于离线重建内存索引；
* 采用「每次调用新建连接」的方式保证多线程（FastAPI 线程池）安全。
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence

from .config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    doc_type    TEXT,
    version     TEXT,
    status      TEXT DEFAULT 'ready',
    page_count  INTEGER DEFAULT 0,
    char_count  INTEGER DEFAULT 0,
    size_bytes  INTEGER DEFAULT 0,
    source_path TEXT,
    error       TEXT,
    created_at  TEXT
);

CREATE TABLE IF NOT EXISTS pages (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id   TEXT NOT NULL,
    page_no  INTEGER NOT NULL,
    text     TEXT,
    UNIQUE(doc_id, page_no)
);

CREATE TABLE IF NOT EXISTS paragraphs (
    id         TEXT PRIMARY KEY,
    doc_id     TEXT NOT NULL,
    page_no    INTEGER NOT NULL,
    para_no    INTEGER NOT NULL,
    order_no   INTEGER NOT NULL,
    char_start INTEGER DEFAULT 0,
    char_end   INTEGER DEFAULT 0,
    text       TEXT NOT NULL,
    is_formula INTEGER DEFAULT 0,
    heading    TEXT,
    kp_ids     TEXT
);
CREATE INDEX IF NOT EXISTS idx_para_doc ON paragraphs(doc_id, order_no);
CREATE INDEX IF NOT EXISTS idx_para_page ON paragraphs(doc_id, page_no);

CREATE TABLE IF NOT EXISTS knowledge_points (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    definition TEXT,
    chapter    TEXT,
    section    TEXT,
    difficulty INTEGER DEFAULT 3,
    book       TEXT,
    keywords   TEXT,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_kp_name ON knowledge_points(name);
CREATE INDEX IF NOT EXISTS idx_kp_chapter ON knowledge_points(chapter);

CREATE TABLE IF NOT EXISTS kp_paragraph_map (
    kp_id        TEXT NOT NULL,
    paragraph_id TEXT NOT NULL,
    confidence   REAL DEFAULT 1.0,
    source       TEXT DEFAULT 'manual',
    PRIMARY KEY (kp_id, paragraph_id)
);
CREATE INDEX IF NOT EXISTS idx_map_para ON kp_paragraph_map(paragraph_id);

CREATE TABLE IF NOT EXISTS dependencies (
    from_kp  TEXT NOT NULL,
    to_kp    TEXT NOT NULL,
    strength INTEGER DEFAULT 2,
    note     TEXT,
    PRIMARY KEY (from_kp, to_kp)
);
CREATE INDEX IF NOT EXISTS idx_dep_to ON dependencies(to_kp);
CREATE INDEX IF NOT EXISTS idx_dep_from ON dependencies(from_kp);

CREATE TABLE IF NOT EXISTS paragraph_vectors (
    paragraph_id TEXT PRIMARY KEY,
    dim          INTEGER NOT NULL,
    vec          BLOB NOT NULL,
    updated_at   TEXT
);

CREATE TABLE IF NOT EXISTS mastery (
    user_id    TEXT NOT NULL,
    kp_id      TEXT NOT NULL,
    status     TEXT DEFAULT 'learning',
    score      REAL DEFAULT 0.0,
    updated_at TEXT,
    PRIMARY KEY (user_id, kp_id)
);

CREATE TABLE IF NOT EXISTS qa_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    question   TEXT NOT NULL,
    answer     TEXT,
    citations  TEXT,
    kps        TEXT,
    prereqs    TEXT,
    latency_ms REAL,
    provider   TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS pending_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT,
    path       TEXT,
    reason     TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    username      TEXT UNIQUE COLLATE NOCASE,
    password_hash TEXT,
    salt          TEXT,
    is_guest      INTEGER DEFAULT 0,
    created_at    TEXT,
    last_seen_at  TEXT
);
"""


COURSES_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS courses ("
    " id TEXT PRIMARY KEY,"
    " name TEXT NOT NULL COLLATE NOCASE,"
    " category TEXT DEFAULT '',"
    " deleted_at TEXT,"
    " created_at TEXT,"
    " owner_id TEXT)"
)


def init_courses(conn: sqlite3.Connection) -> None:
    """建课程表；兼容旧库补齐新增列，并把「课程名全局唯一」收敛为「同一用户内唯一」。"""
    conn.execute(COURSES_SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(courses)")}
    for column, ddl in (
        ("category", "TEXT DEFAULT ''"),
        ("deleted_at", "TEXT"),
        ("created_at", "TEXT"),
        ("owner_id", "TEXT"),
    ):
        if column not in columns:
            conn.execute(f"ALTER TABLE courses ADD COLUMN {column} {ddl}")
    definition = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='courses'"
    ).fetchone()
    if definition and 'UNIQUE' in definition[0].upper():
        # 旧库把课程名设成全局唯一，多用户会互相占用名称；重建为「同用户内唯一」。
        conn.execute("DROP TABLE IF EXISTS courses_legacy")
        conn.execute("ALTER TABLE courses RENAME TO courses_legacy")
        conn.execute(COURSES_SCHEMA)
        conn.execute(
            "INSERT INTO courses(id,name,category,deleted_at,created_at,owner_id)"
            " SELECT id,name,category,deleted_at,created_at,owner_id FROM courses_legacy"
        )
        conn.execute("DROP TABLE courses_legacy")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_courses_owner_name"
        " ON courses(owner_id, name COLLATE NOCASE)"
    )
    conn.execute(
        "INSERT OR IGNORE INTO courses(id,name,category,created_at)"
        " VALUES ('physics','高中物理','示例',datetime('now'))"
    )
    # 公共课程不能真删（会影响所有人），但每个用户可以把它从自己的列表里移除。
    conn.execute(
        "CREATE TABLE IF NOT EXISTS hidden_courses ("
        " user_id TEXT NOT NULL,"
        " course_id TEXT NOT NULL,"
        " created_at TEXT,"
        " PRIMARY KEY (user_id, course_id))"
    )
    # 用户在自己服务器云盘目录中手动保存的课程备份（zip）。
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cloud_files ("
        " id TEXT PRIMARY KEY,"
        " user_id TEXT NOT NULL,"
        " course_id TEXT NOT NULL,"
        " course_name TEXT,"
        " filename TEXT NOT NULL,"
        " size_bytes INTEGER DEFAULT 0,"
        " created_at TEXT)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cloud_user"
        " ON cloud_files(user_id, created_at)"
    )


course_context = ContextVar('course_id', default='physics')
user_context = ContextVar('user_id', default=None)


def current_course_id() -> str:
    return course_context.get()


def current_user_id() -> Optional[str]:
    """当前请求的登录用户 id；未登录为 None。"""
    return user_context.get()


def course_dir(course_id: str) -> Path:
    root = get_settings().data_dir
    return root if course_id == 'physics' else root / 'courses' / course_id


def db_path() -> Path:
    course_id = current_course_id()
    if course_id == 'physics':
        return get_settings().db_path
    return course_dir(course_id) / 'app.db'


@contextmanager
def get_conn(path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    """获取数据库连接（上下文管理器，自动提交/回滚）。"""
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(path: Optional[Path] = None) -> None:
    with get_conn(path) as conn:
        conn.executescript(SCHEMA)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(documents)")}
        if "size_bytes" not in columns:
            # 旧库补列：记录上传文件的原始大小，用于云空间配额统计。
            conn.execute("ALTER TABLE documents ADD COLUMN size_bytes INTEGER DEFAULT 0")


def query_all(sql: str, params: Sequence[Any] = ()) -> List[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(sql, params).fetchall()


def query_one(sql: str, params: Sequence[Any] = ()) -> Optional[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(sql, params).fetchone()


def execute(sql: str, params: Sequence[Any] = ()) -> int:
    with get_conn() as conn:
        cur = conn.execute(sql, params)
        return cur.rowcount


def executemany(sql: str, seq: Iterable[Sequence[Any]]) -> None:
    with get_conn() as conn:
        conn.executemany(sql, seq)


def set_meta(key: str, value: str) -> None:
    execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_meta(key: str, default: Optional[str] = None) -> Optional[str]:
    row = query_one("SELECT value FROM meta WHERE key = ?", (key,))
    return row["value"] if row else default


def counts() -> Dict[str, int]:
    """系统规模统计（用于概览与验收指标 4）。"""
    result: Dict[str, int] = {}
    for table in ("documents", "paragraphs", "knowledge_points", "dependencies", "kp_paragraph_map"):
        row = query_one(f"SELECT COUNT(*) AS c FROM {table}")
        result[table] = int(row["c"]) if row else 0
    row = query_one("SELECT COALESCE(SUM(page_count), 0) AS c FROM documents")
    result["pages"] = int(row["c"]) if row else 0
    return result


def rows_to_dicts(rows: Iterable[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [dict(r) for r in rows]


def load_json_field(value: Optional[str], default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return default
