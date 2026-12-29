"""HTTP API 路由。"""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path
from typing import List, Optional
from uuid import uuid4

from fastapi import APIRouter, Body, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import auth
from .. import cloud
from .. import database as db
from .. import storage
from ..config import get_settings
from ..evaluation import compare_experiment, evaluate
from ..ingest import (
    SUPPORTED_SUFFIX,
    delete_document,
    get_document,
    get_paragraph,
    import_document,
    list_documents,
    list_pending,
)
from ..knowledge import service as ks
from ..learning import clear_mastery, generate_path, get_mastery, set_mastery
from ..qa import ask, recent_logs
from ..retrieval import invalidate as invalidate_retrieval
from ..seed import load_test_questions, seed_all

router = APIRouter(prefix="/api")


# --------------------------------------------------------------------------
# 账号：注册 / 登录 / 游客 / 当前用户
# --------------------------------------------------------------------------
class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


@router.post('/auth/register', status_code=201)
def auth_register(payload: Credentials) -> dict:
    username, password = payload.username.strip(), payload.password
    try:
        auth.validate_credentials(username, password)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    try:
        current = db.current_user_id()
        # 已用游客身份浏览过时，注册会原地升级该账号，已有课程与资料全部保留。
        user = auth.upgrade_guest(current, username, password) if current else auth.create_user(username, password)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {'token': auth.make_token(user['id']), 'user': user}


@router.post('/auth/login')
def auth_login(payload: Credentials) -> dict:
    user = auth.authenticate(payload.username.strip(), payload.password)
    if not user:
        raise HTTPException(401, '用户名或密码不正确')
    return {'token': auth.make_token(user['id']), 'user': user}


@router.post('/auth/guest', status_code=201)
def auth_guest() -> dict:
    user = auth.create_user(None, None, is_guest=True)
    return {'token': auth.make_token(user['id'], is_guest=True), 'user': user}


@router.get('/auth/me')
def auth_me() -> dict:
    user = auth.get_user(db.current_user_id())
    if not user:
        raise HTTPException(401, '登录已失效，请重新登录')
    return {'user': user}


# --------------------------------------------------------------------------
# 课程
# --------------------------------------------------------------------------
class CourseIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    category: str = Field(default='', max_length=40)


class CoursePatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    category: Optional[str] = Field(default=None, max_length=40)


COURSE_FIELDS = 'id,name,category,deleted_at,created_at,owner_id'


def _require_owned(course_id: str) -> None:
    """只有课程的创建者才能改名 / 删除；公共课程与他人课程一律拒绝。"""
    if course_id == 'physics':
        raise HTTPException(403, '示例课程不可修改')
    with db.get_conn(get_settings().db_path) as conn:
        row = conn.execute('SELECT owner_id FROM courses WHERE id = ?', (course_id,)).fetchone()
    if not row:
        raise HTTPException(404, '课程不存在')
    if row['owner_id'] != db.current_user_id():
        raise HTTPException(403, '只能管理自己创建的课程')


@router.get('/courses')
def courses(
    deleted: bool = False,
    hidden: bool = False,
    q: Optional[str] = None,
    category: Optional[str] = None,
) -> List[dict]:
    if hidden:
        # 自己移除掉的公共课程，可在「回收站」里恢复显示。
        with db.get_conn(get_settings().db_path) as conn:
            rows = conn.execute(
                f'SELECT {COURSE_FIELDS} FROM courses'
                ' WHERE owner_id IS NULL AND id IN'
                ' (SELECT course_id FROM hidden_courses WHERE user_id = ?)'
                ' ORDER BY rowid DESC',
                (db.current_user_id(),),
            ).fetchall()
        return [dict(row) for row in rows]

    # 只返回自己的课程，外加公共示例课程（owner_id 为空）。
    sql = (
        f'SELECT {COURSE_FIELDS} FROM courses'
        f' WHERE deleted_at IS {"NOT " if deleted else ""}NULL'
        f' AND (owner_id = ? OR owner_id IS NULL)'
    )
    params: List[str] = [db.current_user_id()]
    if not deleted:
        sql += ' AND id NOT IN (SELECT course_id FROM hidden_courses WHERE user_id = ?)'
        params.append(db.current_user_id())
    if q:
        sql += ' AND name LIKE ?'
        params.append(f'%{q}%')
    if category:
        sql += ' AND category = ?'
        params.append(category)
    sql += ' ORDER BY rowid DESC'
    with db.get_conn(get_settings().db_path) as conn:
        return [dict(row) for row in conn.execute(sql, params)]


@router.post('/courses', status_code=201)
def create_course(payload: CourseIn):
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, '请输入课程名称')
    course_id = uuid4().hex
    with db.get_conn(get_settings().db_path) as conn:
        row = conn.execute(
            f'INSERT OR IGNORE INTO courses(id,name,category,created_at,owner_id)'
            f' VALUES (?,?,?,datetime(\'now\'),?) RETURNING {COURSE_FIELDS}',
            (course_id, name, payload.category.strip(), db.current_user_id()),
        ).fetchone()
        if not row:
            raise HTTPException(409, '你已有同名课程，请直接打开或换个名称')
        db.init_db(db.course_dir(course_id) / 'app.db')
    return dict(row)


@router.patch('/courses/{course_id}')
def update_course(course_id: str, payload: CoursePatch) -> dict:
    _require_owned(course_id)
    sets: List[str] = []
    params: List[str] = []
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(422, '请输入课程名称')
        sets.append('name = ?')
        params.append(name)
    if payload.category is not None:
        sets.append('category = ?')
        params.append(payload.category.strip())
    if not sets:
        raise HTTPException(422, '没有需要修改的内容')
    params.append(course_id)
    with db.get_conn(get_settings().db_path) as conn:
        try:
            row = conn.execute(
                f"UPDATE courses SET {', '.join(sets)} WHERE id = ? AND deleted_at IS NULL"
                f" RETURNING {COURSE_FIELDS}",
                params,
            ).fetchone()
        except sqlite3.IntegrityError:
            raise HTTPException(409, '已有同名课程，请换个名称')
        if not row:
            raise HTTPException(404, '课程不存在')
    return dict(row)


@router.delete('/courses/{course_id}')
def delete_course(course_id: str) -> dict:
    _require_owned(course_id)
    with db.get_conn(get_settings().db_path) as conn:
        row = conn.execute(
            "UPDATE courses SET deleted_at = datetime('now')"
            " WHERE id = ? AND owner_id = ? AND deleted_at IS NULL RETURNING id",
            (course_id, db.current_user_id()),
        ).fetchone()
        if not row:
            raise HTTPException(404, '课程不存在或已在回收站')
    return {'status': 'deleted', 'id': course_id}


@router.post('/courses/{course_id}/restore')
def restore_course(course_id: str) -> dict:
    _require_owned(course_id)
    with db.get_conn(get_settings().db_path) as conn:
        row = conn.execute(
            'UPDATE courses SET deleted_at = NULL'
            ' WHERE id = ? AND owner_id = ? AND deleted_at IS NOT NULL RETURNING id',
            (course_id, db.current_user_id()),
        ).fetchone()
        if not row:
            raise HTTPException(404, '该课程不在回收站')
    return {'status': 'restored', 'id': course_id}


@router.delete('/courses/{course_id}/purge')
def purge_course(course_id: str) -> dict:
    _require_owned(course_id)
    with db.get_conn(get_settings().db_path) as conn:
        row = conn.execute(
            'DELETE FROM courses WHERE id = ? AND owner_id = ? AND deleted_at IS NOT NULL RETURNING id',
            (course_id, db.current_user_id()),
        ).fetchone()
        if not row:
            raise HTTPException(404, '请先将课程移入回收站再彻底删除')
    shutil.rmtree(db.course_dir(course_id), ignore_errors=True)
    return {'status': 'purged', 'id': course_id}


@router.post('/courses/{course_id}/hide')
def hide_course(course_id: str) -> dict:
    """把公共课程从自己的列表里移除：课程本身还在，只是我不再看到它。"""
    with db.get_conn(get_settings().db_path) as conn:
        row = conn.execute('SELECT owner_id FROM courses WHERE id = ?', (course_id,)).fetchone()
        if row is None or row['owner_id'] is not None:
            raise HTTPException(422, '只能移除公共课程，自己创建的课程请用删除')
        conn.execute(
            "INSERT OR IGNORE INTO hidden_courses(user_id, course_id, created_at)"
            " VALUES (?,?,datetime('now'))",
            (db.current_user_id(), course_id),
        )
    return {'status': 'hidden', 'id': course_id}


@router.delete('/courses/{course_id}/hide')
def unhide_course(course_id: str) -> dict:
    """恢复显示被自己移除的公共课程。"""
    with db.get_conn(get_settings().db_path) as conn:
        row = conn.execute(
            'DELETE FROM hidden_courses WHERE user_id = ? AND course_id = ? RETURNING course_id',
            (db.current_user_id(), course_id),
        ).fetchone()
    if not row:
        raise HTTPException(404, '该课程不在你移除的列表里')
    return {'status': 'shown', 'id': course_id}


# --------------------------------------------------------------------------
# 基础信息
# --------------------------------------------------------------------------
@router.get("/health")
def health() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "llm_provider": settings.llm.resolved_provider,
        "embedding_provider": settings.embedding.resolved_provider,
    }


@router.get("/stats")
def stats() -> dict:
    settings = get_settings()
    counts = db.counts()
    return {
        "counts": counts,
        "llm_provider": settings.llm.resolved_provider,
        "embedding_provider": settings.embedding.resolved_provider,
        "checks": {
            "knowledge_points_ok": counts["knowledge_points"] >= 150,
            "dependencies_ok": counts["dependencies"] >= 200,
        },
    }


@router.post("/seed")
def run_seed(force: bool = Query(False)) -> dict:
    if db.current_course_id() != 'physics':
        raise HTTPException(403, '示例数据仅限示例课程使用')
    result = seed_all(force=force)
    invalidate_retrieval()
    return result


# --------------------------------------------------------------------------
# 资料
# --------------------------------------------------------------------------
@router.get("/documents")
def documents() -> List[dict]:
    return list_documents()


@router.get("/documents/{doc_id}")
def document_detail(doc_id: str) -> dict:
    doc = get_document(doc_id)
    if not doc:
        raise HTTPException(404, "资料不存在")
    return doc


@router.delete("/documents/{doc_id}")
def document_delete(doc_id: str) -> dict:
    delete_document(doc_id)
    invalidate_retrieval()
    return {"status": "deleted", "doc_id": doc_id}


@router.get("/documents/{doc_id}/pages/{page_no}")
def document_page(doc_id: str, page_no: int) -> dict:
    row = db.query_one("SELECT text FROM pages WHERE doc_id = ? AND page_no = ?", (doc_id, page_no))
    if not row:
        raise HTTPException(404, "页面不存在")
    doc = get_document(doc_id)
    paragraphs = db.query_all(
        "SELECT id, para_no, char_start, char_end, text, is_formula FROM paragraphs"
        " WHERE doc_id = ? AND page_no = ? ORDER BY para_no",
        (doc_id, page_no),
    )
    return {
        "doc_id": doc_id,
        "doc_name": doc["name"] if doc else doc_id,
        "page_no": page_no,
        "text": row["text"],
        "paragraphs": db.rows_to_dicts(paragraphs),
    }


@router.get("/paragraphs/{paragraph_id}")
def paragraph_detail(paragraph_id: str) -> dict:
    para = get_paragraph(paragraph_id)
    if not para:
        raise HTTPException(404, "段落不存在")
    return para


@router.get("/storage")
def storage_usage() -> dict:
    """当前账号的本地/云空间用量（仅展示，不限制上传）。

    游客可在服务器本地试用（建课/上传/问答），但不能使用云盘备份；
    注册用户两者皆可用。
    """
    user = auth.get_user(db.current_user_id())
    if not user:
        return {"used": 0, "local": 0, "quota": 0, "remaining": 0,
                "enforced": False, "can_upload": False, "can_cloud": False}
    return {
        **storage.summary(user["id"]),
        "can_upload": True,
        "can_cloud": not user["is_guest"],
    }


@router.post("/documents/upload")
async def upload_document(file: UploadFile = File(...)) -> dict:
    """上传资料：只解析入库，原件不入库（解析完立即删除，本地只留文本与向量）。

    不做云空间额度拦截：资料优先保存在服务端本地，额度数字仅用于展示，
    注册用户与游客都可以导入试用（游客数据随游客账号保存，注册后保留）。
    游客仅不能使用云盘备份。
    """
    name = Path(file.filename or "upload.bin").name
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED_SUFFIX:
        raise HTTPException(422, f"不支持的文件类型 {suffix or name}")

    payload = await file.read()

    # 先落到临时目录解析；入库完成后立即删除原件，只保留解析出的文本与知识点。
    tmp_dir = get_settings().data_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f"{uuid4().hex}{suffix}"
    tmp.write_bytes(payload)
    try:
        result = import_document(tmp, name=Path(name).stem, source_path=name)
    finally:
        tmp.unlink(missing_ok=True)
    invalidate_retrieval()
    return result


# --------------------------------------------------------------------------
# 用户云盘（部署服务器本地目录）：手动备份 / 列表 / 下载 / 删除
# --------------------------------------------------------------------------
def _require_registered() -> dict:
    user = auth.get_user(db.current_user_id())
    if not user or user["is_guest"]:
        raise HTTPException(403, "游客不能使用云盘，请先注册账号")
    return user


@router.post("/courses/{course_id}/cloud-sync", status_code=201)
def cloud_sync(course_id: str) -> dict:
    """手动把整门课程导出为 zip 备份到当前用户的服务器云盘。"""
    user = _require_registered()
    try:
        return cloud.sync_course(user["id"], course_id)
    except KeyError:
        raise HTTPException(404, "课程不存在")


@router.get("/cloud/files")
def cloud_files() -> dict:
    """当前用户云盘中的备份文件、总占用与参考额度（仅展示，不拦截同步）。"""
    user = _require_registered()
    files = cloud.list_files(user["id"])
    used = cloud.cloud_used(user["id"])
    quota = storage.quota_bytes()
    return {
        "files": files,
        "used": used,
        "quota": quota,
        "remaining": max(quota - used, 0),
        "enforced": False,
    }


@router.get("/cloud/files/{file_id}/download")
def cloud_download(file_id: str) -> FileResponse:
    user = _require_registered()
    path = cloud.file_path(user["id"], file_id)
    record = cloud.get_file(user["id"], file_id)
    if not path or not record:
        raise HTTPException(404, "备份文件不存在")
    return FileResponse(
        str(path),
        media_type="application/zip",
        filename=record["filename"],
    )


@router.delete("/cloud/files/{file_id}")
def cloud_delete(file_id: str) -> dict:
    user = _require_registered()
    if not cloud.delete_file(user["id"], file_id):
        raise HTTPException(404, "备份文件不存在")
    return {"deleted": file_id}


@router.get("/pending")
def pending() -> List[dict]:
    return list_pending()


# --------------------------------------------------------------------------
# 知识点
# --------------------------------------------------------------------------
@router.get("/knowledge-points")
def knowledge_points(
    query: Optional[str] = None,
    chapter: Optional[str] = None,
    book: Optional[str] = None,
    limit: int = 500,
) -> List[dict]:
    return ks.list_knowledge_points(query=query, chapter=chapter, book=book, limit=limit)


@router.get("/knowledge-points/{kp_id}")
def knowledge_point_detail(kp_id: str) -> dict:
    kp = ks.get_knowledge_point(kp_id)
    if not kp:
        raise HTTPException(404, "知识点不存在")
    return kp


class KnowledgePointIn(BaseModel):
    id: str
    name: str
    definition: str = ""
    chapter: str = ""
    section: str = ""
    difficulty: int = 3
    book: str = ""
    keywords: List[str] = Field(default_factory=list)


@router.post("/knowledge-points")
def knowledge_point_upsert(item: KnowledgePointIn) -> dict:
    ks.upsert_knowledge_point(item.model_dump())
    return {"status": "ok", "id": item.id}


@router.delete("/knowledge-points/{kp_id}")
def knowledge_point_delete(kp_id: str) -> dict:
    ks.delete_knowledge_point(kp_id)
    return {"status": "deleted", "id": kp_id}


@router.get("/knowledge-points/{kp_id}/suggest-mappings")
def suggest_mappings(kp_id: str, top_n: int = 8) -> List[dict]:
    return ks.suggest_mappings(kp_id, top_n=top_n)


class MappingIn(BaseModel):
    kp_id: str
    paragraph_id: str
    confidence: float = 1.0
    source: str = "manual"


@router.post("/mappings")
def mapping_create(item: MappingIn) -> dict:
    ks.upsert_mapping(item.kp_id, item.paragraph_id, item.confidence, item.source)
    return {"status": "ok"}


@router.delete("/mappings")
def mapping_delete(kp_id: str, paragraph_id: str) -> dict:
    ks.delete_mapping(kp_id, paragraph_id)
    return {"status": "deleted"}


# --------------------------------------------------------------------------
# 依赖图
# --------------------------------------------------------------------------
@router.get("/dependencies")
def dependencies() -> List[dict]:
    return ks.list_dependencies()


class DependencyIn(BaseModel):
    from_kp: str
    to_kp: str
    strength: int = 2
    note: str = ""


@router.post("/dependencies")
def dependency_upsert(item: DependencyIn) -> dict:
    ks.upsert_dependency(item.from_kp, item.to_kp, item.strength, item.note)
    return {"status": "ok"}


@router.delete("/dependencies")
def dependency_delete(from_kp: str, to_kp: str) -> dict:
    ks.delete_dependency(from_kp, to_kp)
    return {"status": "deleted"}


@router.post("/dependencies/bulk")
def dependency_bulk(edges: List[DependencyIn] = Body(...)) -> dict:
    n = ks.bulk_upsert_dependencies([e.model_dump() for e in edges])
    return {"status": "ok", "count": n}


@router.get("/graph")
def graph() -> dict:
    return ks.graph_payload()


@router.get("/graph/validate")
def graph_validate() -> dict:
    return ks.validate_graph()


# --------------------------------------------------------------------------
# 问答
# --------------------------------------------------------------------------
class AskIn(BaseModel):
    question: str
    user_id: str = "default"
    top_n: Optional[int] = None


@router.post("/qa/ask")
def qa_ask(payload: AskIn) -> dict:
    return ask(payload.question, user_id=payload.user_id, top_n=payload.top_n)


@router.get("/qa/logs")
def qa_logs(limit: int = 20) -> List[dict]:
    return recent_logs(limit=limit)


# --------------------------------------------------------------------------
# 学习路径与掌握度
# --------------------------------------------------------------------------
@router.get("/learning-path")
def learning_path(kp: str, user: str = "default") -> dict:
    return generate_path(kp, user_id=user)


class MasteryIn(BaseModel):
    user_id: str = "default"
    kp_id: str
    status: str = "mastered"
    score: float = 1.0


@router.post("/mastery")
def mastery_set(item: MasteryIn) -> dict:
    set_mastery(item.user_id, item.kp_id, item.status, item.score)
    return {"status": "ok"}


@router.delete("/mastery")
def mastery_clear(user_id: str = "default", kp_id: Optional[str] = None) -> dict:
    clear_mastery(user_id, kp_id)
    return {"status": "cleared"}


@router.get("/mastery")
def mastery_list(user_id: str = "default") -> dict:
    return get_mastery(user_id)


# --------------------------------------------------------------------------
# 评测
# --------------------------------------------------------------------------
class EvalIn(BaseModel):
    latency_sample: int = 30
    limit: Optional[int] = None


@router.post("/evaluate")
def run_evaluation(payload: EvalIn = EvalIn()) -> dict:
    if db.current_course_id() != 'physics':
        raise HTTPException(403, '内置试题仅适用于示例课程')
    questions = load_test_questions(get_settings().seed_dir)
    if payload.limit:
        questions = questions[: payload.limit]
    return evaluate(questions, latency_sample=payload.latency_sample)


class ExperimentIn(BaseModel):
    records: List[dict]


@router.post("/experiment/compare")
def experiment_compare(payload: ExperimentIn) -> dict:
    return compare_experiment(payload.records)
