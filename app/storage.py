"""云空间配额：注册用户 100 MB，游客不可上传。

配额按「该用户上传的原始文件累计大小」计量。服务端只保留解析出的文本与知识点，
原件在导入后立即删除，实际磁盘占用通常只有原始体积的一小部分，所以给用户
100 MB 的额度对服务器是安全的。

用户的资料分散在各门课程自己的 ``app.db`` 里，因此统计时需要遍历该用户的全部
课程；回收站中的课程也计入——课程被彻底删除前，它的资料依然占着空间。
"""
from __future__ import annotations

from typing import Dict, List

from . import database as db
from .config import get_settings


def quota_bytes() -> int:
    """单个注册用户的额度（字节）。"""
    return get_settings().quota_bytes


def _own_courses(user_id: str) -> List[str]:
    """该用户创建的全部课程 id（含回收站，资料还在就仍占空间）。"""
    with db.get_conn(get_settings().db_path) as conn:
        rows = conn.execute("SELECT id FROM courses WHERE owner_id = ?", (user_id,)).fetchall()
    return [row["id"] for row in rows]


def used_bytes(user_id: str) -> int:
    """该用户已用额度：其全部课程内资料的原始文件大小之和。"""
    total = 0
    for course_id in _own_courses(user_id):
        path = db.course_dir(course_id) / "app.db"
        if not path.exists():
            continue
        db.init_db(path)  # 旧课程库可能还没有 size_bytes 列，先补上再统计
        with db.get_conn(path) as conn:
            row = conn.execute("SELECT COALESCE(SUM(size_bytes), 0) AS c FROM documents").fetchone()
        total += int(row["c"] or 0)
    return total


def summary(user_id: str) -> Dict[str, int]:
    quota = quota_bytes()
    used = used_bytes(user_id)
    return {"used": used, "quota": quota, "remaining": max(quota - used, 0)}


def human_size(size: int) -> str:
    """把字节数格式化成便于阅读的字符串，用于额度提示。"""
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"
