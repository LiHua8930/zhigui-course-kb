"""空间用量统计（仅展示，不再作为上传限制）。

资料默认保存在服务端本地：上传后只保留解析出的文本与知识点，原始文件在导入
完成后立即删除，因此 :func:`used_bytes` 统计的「原始文件累计大小」只是历史
口径，并不代表真实磁盘占用；:func:`local_bytes` 才是课程目录在本地磁盘上的
实际占用。

注册用户可以无限次导入资料，配额（``CKB_QUOTA_MB``，默认 100 MB）只保留为
云空间规划的参考数字，不再拦截上传；游客仍不能上传（需要注册账号，资料才能
随账号持久化）。用户的资料分散在各门课程自己的 ``app.db`` 里，统计时遍历该
用户的全部课程（含回收站）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from . import database as db
from .config import get_settings


def quota_bytes() -> int:
    """展示用的云空间参考额度（字节）；当前不参与上传限制。"""
    return get_settings().quota_bytes


def _own_courses(user_id: str) -> List[str]:
    """该用户创建的全部课程 id（含回收站，资料还在就仍计占用）。"""
    with db.get_conn(get_settings().db_path) as conn:
        rows = conn.execute("SELECT id FROM courses WHERE owner_id = ?", (user_id,)).fetchall()
    return [row["id"] for row in rows]


def used_bytes(user_id: str) -> int:
    """该用户累计导入的原始文件大小之和（历史口径，原件已删除）。"""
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


def local_bytes(user_id: str) -> int:
    """该用户全部课程目录在本地磁盘上的实际占用（字节，含 app.db 等文件）。"""
    total = 0
    for course_id in _own_courses(user_id):
        course_dir = db.course_dir(course_id)
        if not course_dir.exists():
            continue
        for path in course_dir.rglob("*"):
            if path.is_file():
                try:
                    total += path.stat().st_size
                except OSError:
                    # 文件可能在遍历期间被删除，跳过即可。
                    pass
    return total


def summary(user_id: str) -> Dict[str, int | bool]:
    quota = quota_bytes()
    used = used_bytes(user_id)
    return {
        "used": used,
        "local": local_bytes(user_id),
        "quota": quota,
        "remaining": max(quota - used, 0),
        # 配额不再强制：始终允许注册用户继续导入。
        "enforced": False,
    }


def human_size(size: int) -> str:
    """把字节数格式化成便于阅读的字符串，用于额度提示。"""
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"
