"""种子数据装载：把 data/seed 下的教材与知识点/依赖导入系统。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

from . import database as db
from .config import get_settings
from .ingest import import_document, list_documents
from .knowledge import bulk_upsert_dependencies, bulk_upsert_knowledge_points
from .retrieval import invalidate as invalidate_retrieval


def _read_json(path: Path):
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_knowledge_points(seed_dir: Path) -> int:
    path = seed_dir / "knowledge_points.json"
    if not path.exists():
        return 0
    items = _read_json(path)
    return bulk_upsert_knowledge_points(items)


def load_dependencies(seed_dir: Path) -> int:
    path = seed_dir / "dependencies.json"
    if not path.exists():
        return 0
    edges = _read_json(path)
    return bulk_upsert_dependencies(edges)


def load_textbooks(seed_dir: Path, force: bool = False) -> List[Dict]:
    results: List[Dict] = []
    existing = {d["name"] for d in list_documents()}
    for path in sorted(seed_dir.glob("textbook_*.md")):
        # 教材名取文件名去掉 textbook_ 前缀，便于展示
        name = path.stem.replace("textbook_", "")
        if name in existing and not force:
            continue
        results.append(import_document(path, name=name, version="seed"))
    return results


def load_test_questions(seed_dir: Path) -> List[Dict]:
    path = seed_dir / "test_questions.json"
    if not path.exists():
        return []
    return _read_json(path)


def seed_all(force: bool = False) -> Dict:
    """一键装载全部种子数据。"""
    settings = get_settings()
    seed_dir = settings.seed_dir
    db.init_db()

    kp_count = load_knowledge_points(seed_dir)
    dep_count = load_dependencies(seed_dir)
    docs = load_textbooks(seed_dir, force=force)

    # 依据教材标记重建映射后，需要刷新检索缓存
    invalidate_retrieval()

    return {
        "knowledge_points": kp_count or db.counts()["knowledge_points"],
        "dependencies": dep_count or db.counts()["dependencies"],
        "documents_imported": len(docs),
        "counts": db.counts(),
    }


def ensure_seeded() -> None:
    """首次启动时若库为空，自动装载种子数据。"""
    db.init_db()
    if db.counts()["knowledge_points"] == 0:
        seed_all()
