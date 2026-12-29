"""用户自建云盘（部署服务器本地目录）与课程手动备份。

不依赖任何第三方云盘：备份 zip 保存在 ``<data_dir>/cloud/<user_id>/``，
元数据记在中心库 ``cloud_files`` 表。用户在资料页手动触发同步，把整门课程
（教材原文、知识点、依赖关系、段落映射与完整课程库）打包归档，可下载、删除。

云盘容量同样只做展示、不拦截；游客没有账号，不能使用。
"""
from __future__ import annotations

import json
import re
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from . import database as db
from .config import get_settings

_INVALID = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def cloud_root() -> Path:
    root = get_settings().data_dir / 'cloud'
    root.mkdir(parents=True, exist_ok=True)
    return root


def user_dir(user_id: str) -> Path:
    path = cloud_root() / user_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_name(name: str, fallback: str = '课程') -> str:
    cleaned = _INVALID.sub('_', (name or '').strip()).strip(' .')
    return cleaned[:80] or fallback


def _course_row(course_id: str) -> Optional[sqlite3.Row]:
    with db.get_conn(get_settings().db_path) as conn:
        return conn.execute(
            "SELECT id,name,category,deleted_at,created_at,owner_id FROM courses WHERE id=?",
            (course_id,),
        ).fetchone()


def require_accessible(user_id: str, course_id: str) -> sqlite3.Row:
    """本人课程或公共课程（只读导出）；已删除/不存在一律 404 语义。"""
    row = _course_row(course_id)
    if not row or row['deleted_at'] is not None:
        raise KeyError('课程不存在')
    if row['owner_id'] not in (None, user_id):
        raise KeyError('课程不存在')
    return row


def _read_course_tables(course_id: str) -> Dict[str, List[Dict[str, Any]]]:
    course_db = db.course_dir(course_id) / 'app.db'
    db.init_db(course_db)  # 空课程也要有完整表结构
    with db.get_conn(course_db) as conn:
        def rows(table: str) -> List[Dict[str, Any]]:
            return [dict(r) for r in conn.execute(f"SELECT * FROM {table}").fetchall()]

        documents = rows('documents')
        paragraphs = rows('paragraphs')
        kps = rows('knowledge_points')
        deps = rows('dependencies')
        mappings = rows('kp_paragraph_map')
    return {
        'documents': documents,
        'paragraphs': paragraphs,
        'knowledge_points': kps,
        'dependencies': deps,
        'kp_paragraph_map': mappings,
    }


def _write_textbooks(zf: zipfile.ZipFile, course_id: str, data: Dict[str, Any]) -> None:
    """按文档把段落还原成带页码标记的教材文本。"""
    docs = {d['id']: d for d in data['documents']}
    for doc_id, doc in docs.items():
        lines = [
            f"# {doc.get('name') or doc_id}",
            f"类型：{doc.get('doc_type') or 'text'}　页数：{doc.get('page_count') or 0}",
            f"导出时间（UTC）：{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}",
            '',
        ]
        paras = sorted(
            (p for p in data['paragraphs'] if p['doc_id'] == doc_id),
            key=lambda p: (p['page_no'], p['order_no']),
        )
        current_page = None
        for p in paras:
            if p['page_no'] != current_page:
                current_page = p['page_no']
                lines.append('')
                lines.append(f'—— 第 {current_page} 页 ——')
            text = (p.get('text') or '').strip()
            if not text:
                continue
            if p.get('is_formula'):
                lines.append(f'[公式] {text}')
            elif p.get('heading'):
                lines.append(f"## {p['heading']}")
                lines.append(text)
            else:
                lines.append(text)
        entry = f"教材/{_safe_name(doc.get('name') or doc_id, '资料')}.txt"
        # 同名文档（历史版本）加序号，避免 zip 内覆盖。
        base, dot, ext = entry.rpartition('.')
        n = 1
        while entry in zf.namelist():
            n += 1
            entry = f"{base}-{n}.{ext}" if dot else f"{entry}-{n}"
        zf.writestr(entry, '\n'.join(lines), compress_type=zipfile.ZIP_DEFLATED)


def sync_course(user_id: str, course_id: str) -> Dict[str, Any]:
    """把课程完整内容打包成 zip 存入用户云盘，返回云盘文件记录。"""
    course = require_accessible(user_id, course_id)
    data = _read_course_tables(course_id)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    course_name = course['name']
    file_id = uuid4().hex
    display_name = f"{_safe_name(course_name)}-云备份-{stamp}.zip"
    dest = user_dir(user_id) / f'{file_id}.zip'

    # 先把课程库一致性快照到临时文件，再写入 zip（避免直接复制到 WAL 状态）。
    tmp_db = user_dir(user_id) / f'{file_id}.db'
    src_db = db.course_dir(course_id) / 'app.db'
    try:
        src_conn = sqlite3.connect(str(src_db))
        dst_conn = sqlite3.connect(str(tmp_db))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as zf:
            _write_textbooks(zf, course_id, data)
            for key, filename in (
                ('documents', 'documents.json'),
                ('knowledge_points', 'knowledge_points.json'),
                ('dependencies', 'dependencies.json'),
                ('kp_paragraph_map', 'kp_paragraph_map.json'),
            ):
                zf.writestr(
                    f'结构化数据/{filename}',
                    json.dumps(data[key], ensure_ascii=False, indent=2),
                )
            zf.write(tmp_db, '课程数据库.db')
            zf.writestr(
                '备份说明.txt',
                '\n'.join([
                    f'课程：{course_name}',
                    f'课程 ID：{course_id}',
                    f'导出时间（UTC）：{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}',
                    '',
                    '本压缩包由「知轨」从服务器本地课程库导出：',
                    '· 教材/ 目录：按文档还原的教材原文（含页码与公式标记）；',
                    '· 结构化数据/：资料、知识点、依赖、段落映射的 JSON；',
                    '· 课程数据库.db：完整 SQLite 课程库，可用于恢复或迁移。',
                ]),
            )
    finally:
        tmp_db.unlink(missing_ok=True)

    size = dest.stat().st_size
    created = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    with db.get_conn(get_settings().db_path) as conn:
        conn.execute(
            "INSERT INTO cloud_files(id,user_id,course_id,course_name,filename,size_bytes,created_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (file_id, user_id, course_id, course_name, display_name, size, created),
        )
    return get_file(user_id, file_id)


def get_file(user_id: str, file_id: str) -> Optional[Dict[str, Any]]:
    with db.get_conn(get_settings().db_path) as conn:
        row = conn.execute(
            "SELECT * FROM cloud_files WHERE id=? AND user_id=?", (file_id, user_id)
        ).fetchone()
    return dict(row) if row else None


def list_files(user_id: str) -> List[Dict[str, Any]]:
    with db.get_conn(get_settings().db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM cloud_files WHERE user_id=? ORDER BY created_at DESC, rowid DESC",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def cloud_used(user_id: str) -> int:
    with db.get_conn(get_settings().db_path) as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(size_bytes),0) AS c FROM cloud_files WHERE user_id=?",
            (user_id,),
        ).fetchone()
    return int(row['c'] or 0)


def file_path(user_id: str, file_id: str) -> Optional[Path]:
    record = get_file(user_id, file_id)
    if not record:
        return None
    path = user_dir(user_id) / f"{file_id}.zip"
    return path if path.exists() else None


def delete_file(user_id: str, file_id: str) -> bool:
    record = get_file(user_id, file_id)
    if not record:
        return False
    path = user_dir(user_id) / f"{file_id}.zip"
    path.unlink(missing_ok=True)
    with db.get_conn(get_settings().db_path) as conn:
        conn.execute("DELETE FROM cloud_files WHERE id=? AND user_id=?", (file_id, user_id))
    return True
