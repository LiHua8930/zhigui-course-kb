"""FastAPI 应用入口。"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api import router
from .config import get_settings
from .database import init_db, get_conn, course_context
from .seed import ensure_seeded


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with get_conn() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS courses (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE)')
        conn.execute("INSERT OR IGNORE INTO courses VALUES ('physics', '高中物理')")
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
    async def select_course(request, call_next):
        course_id = request.headers.get('X-Course-Id', 'physics')
        if course_id != 'physics':
            with get_conn(settings.db_path) as conn:
                found = conn.execute('SELECT 1 FROM courses WHERE id=?', (course_id,)).fetchone()
            if not found:
                return JSONResponse({'detail': '课程不存在，请重新选择'}, status_code=404)
        token = course_context.set(course_id)
        try:
            return await call_next(request)
        finally:
            course_context.reset(token)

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
