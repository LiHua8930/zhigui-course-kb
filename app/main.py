"""FastAPI 应用入口。"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api import router
from .auth import parse_token
from .config import get_settings
from .database import init_db, init_courses, get_conn, course_context, user_context
from .seed import ensure_seeded

# 无需登录即可访问的接口（登录相关接口本身、健康检查）。
_OPEN_PATHS = ('/api/auth/',)

# 公共示例课程虽为只读，但用户自己的学习进度与只读型计算仍允许。
_PUBLIC_WRITE_OK = (
    '/api/qa/ask',
    '/api/evaluate',
    '/api/experiment/compare',
    '/api/mastery',
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with get_conn() as conn:
        init_courses(conn)
    try:
        ensure_seeded()
    except Exception as exc:  # 种子装载失败不阻断启动（可由 /api/seed 手动触发）
        print(f"[startup] 种子数据装载失败：{exc}")
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.title, version=__version__, lifespan=lifespan)
    app.include_router(router)

    @app.middleware('http')
    async def authenticate_and_select_course(request, call_next):
        """先认证身份，再校验「该课程是否属于当前用户」，最后注入上下文。"""
        path = request.url.path
        if not path.startswith('/api/') or path == '/api/health':
            return await call_next(request)

        header = request.headers.get('Authorization', '')
        token = header[7:].strip() if header[:7].lower() == 'bearer ' else ''
        payload = parse_token(token)
        user_id = str(payload['sub']) if payload else None

        if path.startswith(_OPEN_PATHS):
            # 登录/注册等接口本身不强制鉴权，但若已登录则注入身份（供游客升级使用）。
            if not user_id:
                return await call_next(request)
            handle = user_context.set(user_id)
            try:
                return await call_next(request)
            finally:
                user_context.reset(handle)

        if not user_id:
            return JSONResponse({'detail': '请先登录后使用'}, status_code=401)

        if path.startswith('/api/courses'):
            # 课程管理接口的归属校验在各路由内完成，这里只注入身份。
            handle = user_context.set(user_id)
            try:
                return await call_next(request)
            finally:
                user_context.reset(handle)

        course_id = request.headers.get('X-Course-Id', 'physics')
        with get_conn(settings.db_path) as conn:
            row = conn.execute(
                'SELECT owner_id FROM courses WHERE id=? AND deleted_at IS NULL', (course_id,)
            ).fetchone()
        # 课程不存在、或既不属于本人也不是公共课程，一律按「不存在」处理，避免探测他人课程。
        if not row or row['owner_id'] not in (None, user_id):
            return JSONResponse({'detail': '课程不存在，请重新选择'}, status_code=404)
        if row['owner_id'] is None and request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            if not path.startswith(_PUBLIC_WRITE_OK):
                return JSONResponse({'detail': '公共示例课程为只读，请新建自己的课程'}, status_code=403)

        user_handle = user_context.set(user_id)
        course_handle = course_context.set(course_id)
        try:
            return await call_next(request)
        finally:
            course_context.reset(course_handle)
            user_context.reset(user_handle)

    web_dir = settings.web_dir
    if web_dir.exists():
        app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(str(web_dir / "index.html"))

    @app.exception_handler(Exception)
    async def unhandled(request, exc):  # pragma: no cover
        return JSONResponse(status_code=500, content={"detail": f"服务器内部错误：{exc}"})

    return app


app = create_app()
