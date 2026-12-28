"""资料导入服务：解析 → 落库 → 向量化 → 标记映射。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from .. import database as db
from ..config import get_settings
from ..providers import get_embedding_provider
from ..vector_utils import to_bytes
from .parser import ParsedDocument, parse_file

SUPPORTED_SUFFIX = {".pdf", ".pptx", ".txt", ".md", ".markdown"}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def make_doc_id(name: str) -> str:
    return "DOC-" + hashlib.md5(name.encode("utf-8")).hexdigest()[:8].upper()


def _record_pending(kind: str, path: str, reason: str) -> None:
    db.execute(
        "INSERT INTO pending_items(kind, path, reason, created_at) VALUES(?,?,?,?)",
        (kind, path, reason, _now()),
    )


def _delete_document(doc_id: str) -> None:
    with db.get_conn() as conn:
        rows = conn.execute("SELECT id FROM paragraphs WHERE doc_id = ?", (doc_id,)).fetchall()
        para_ids = [r["id"] for r in rows]
        if para_ids:
            conn.executemany("DELETE FROM paragraph_vectors WHERE paragraph_id = ?", [(p,) for p in para_ids])
            conn.executemany("DELETE FROM kp_paragraph_map WHERE paragraph_id = ?", [(p,) for p in para_ids])
        # paragraphs 主键是段落 id 而非 doc_id，必须按 doc_id 删除，否则同名资料重导入会撞唯一约束
        conn.execute("DELETE FROM paragraphs WHERE doc_id = ?", (doc_id,))
        conn.execute("DELETE FROM pages WHERE doc_id = ?", (doc_id,))
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))


def import_document(
    path: Path,
    name: Optional[str] = None,
    version: str = "v1",
    source_path: Optional[str] = None,
) -> Dict:
    """导入单个资料文件，返回导入结果摘要。

    ``source_path`` 用于记录来源：上传的资料解析完即丢弃原件，此时传入原始文件名即可，
    不传则记录实际文件路径。
    """
    path = Path(path)
    source = str(path) if source_path is None else source_path
    try:
        size_bytes = path.stat().st_size
    except OSError:
        size_bytes = 0
    if path.suffix.lower() not in SUPPORTED_SUFFIX:
        _record_pending("unsupported", source, f"不支持的类型 {path.suffix}")
        return {"status": "unsupported", "name": path.name, "error": f"不支持的类型 {path.suffix}"}

    parsed: ParsedDocument = parse_file(path)
    if parsed.status != "ready":
        _record_pending("parse_failed", source, parsed.error or "parse failed")
        return {"status": "failed", "name": parsed.name, "error": parsed.error}

    display_name = name or parsed.name
    doc_id = make_doc_id(display_name)
    _delete_document(doc_id)

    total_chars = sum(len(p.text) for p in parsed.pages)
    now = _now()

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO documents(id, name, doc_type, version, status, page_count, char_count,"
            " size_bytes, source_path, created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (doc_id, display_name, parsed.doc_type, version, "ready", len(parsed.pages),
             total_chars, size_bytes, source, now),
        )
        conn.executemany(
            "INSERT INTO pages(doc_id, page_no, text) VALUES(?,?,?)",
            [(doc_id, p.page_no, p.text) for p in parsed.pages],
        )
        para_rows = []
        for para in parsed.paragraphs:
            pid = f"{doc_id}-P{para.order_no:05d}"
            para_rows.append(
                (pid, doc_id, para.page_no, para.para_no, para.order_no, para.char_start,
                 para.char_end, para.text, 1 if para.is_formula else 0, para.heading,
                 json.dumps(para.kp_ids, ensure_ascii=False) if para.kp_ids else None)
            )
        conn.executemany(
            "INSERT INTO paragraphs(id, doc_id, page_no, para_no, order_no, char_start, char_end,"
            " text, is_formula, heading, kp_ids) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            para_rows,
        )

        # 标记式知识点映射（教材预标注）
        marker_maps = [
            (kp_id, f"{doc_id}-P{p.order_no:05d}", 1.0, "marker")
            for p in parsed.paragraphs
            for kp_id in p.kp_ids
        ]
        if marker_maps:
            conn.executemany(
                "INSERT OR REPLACE INTO kp_paragraph_map(kp_id, paragraph_id, confidence, source)"
                " VALUES(?,?,?,?)",
                marker_maps,
            )

    # 向量化（公式段落跳过，避免乱码污染召回）
    provider = get_embedding_provider()
    text_paras = [p for p in parsed.paragraphs if not p.is_formula and len(p.text.strip()) >= 4]
    if text_paras:
        vectors = provider.embed([p.text for p in text_paras])
        with db.get_conn() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO paragraph_vectors(paragraph_id, dim, vec, updated_at) VALUES(?,?,?,?)",
                [
                    (f"{doc_id}-P{p.order_no:05d}", len(vec), to_bytes(vec), now)
                    for p, vec in zip(text_paras, vectors)
                ],
            )
    db.set_meta("embed_signature", provider.signature)

    # 自动抽取知识点与前置依赖（有 Key 用大模型，否则回退离线规则）
    extracted = _auto_extract(parsed.paragraphs, display_name, doc_id)

    return {
        "status": "ready",
        "doc_id": doc_id,
        "name": display_name,
        "doc_type": parsed.doc_type,
        "pages": len(parsed.pages),
        "paragraphs": len(parsed.paragraphs),
        "formulas": sum(1 for p in parsed.paragraphs if p.is_formula),
        "vectors": len(text_paras),
        "mapped": len(marker_maps),
        "extracted": extracted,
    }


def _auto_extract(paragraphs, display_name: str, doc_id: str) -> Dict:
    """调用抽取器并把结果写入知识点 / 依赖 / 段落映射，返回统计摘要。"""
    summary = {"knowledge_points": 0, "dependencies": 0, "source": "off"}
    try:
        from ..knowledge import service as ks
        from ..providers.llm import get_llm_provider
        from .extractor import extract_knowledge

        use_llm = get_llm_provider().available
        result = extract_knowledge(paragraphs, display_name, use_llm=use_llm)
        if result.knowledge_points:
            ks.bulk_upsert_knowledge_points(result.knowledge_points)
        if result.dependencies:
            ks.bulk_upsert_dependencies(result.dependencies)
        if result.mappings:
            db.executemany(
                "INSERT OR REPLACE INTO kp_paragraph_map(kp_id, paragraph_id, confidence, source)"
                " VALUES(?,?,?,?)",
                [
                    (m["kp_id"], f"{doc_id}-P{int(m['para_order_no']):05d}",
                     float(m.get("confidence", 0.8)), "auto")
                    for m in result.mappings
                ],
            )
        summary = {
            "knowledge_points": len(result.knowledge_points),
            "dependencies": len(result.dependencies),
            "source": result.source,
        }
    except Exception as exc:  # 抽取失败不影响资料导入本身
        summary["error"] = str(exc)
    return summary


def import_paths(paths: List[Path]) -> List[Dict]:
    return [import_document(p) for p in paths]


def import_directory(directory: Path, pattern: str = "*") -> List[Dict]:
    directory = Path(directory)
    results: List[Dict] = []
    for path in sorted(directory.glob(pattern)):
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIX:
            results.append(import_document(path))
    return results


def list_documents() -> List[Dict]:
    rows = db.query_all("SELECT * FROM documents ORDER BY created_at DESC")
    return db.rows_to_dicts(rows)


def get_document(doc_id: str) -> Optional[Dict]:
    row = db.query_one("SELECT * FROM documents WHERE id = ?", (doc_id,))
    return dict(row) if row else None


def delete_document(doc_id: str) -> None:
    _delete_document(doc_id)


def list_pending() -> List[Dict]:
    rows = db.query_all("SELECT * FROM pending_items ORDER BY id DESC")
    return db.rows_to_dicts(rows)


def get_paragraph(paragraph_id: str) -> Optional[Dict]:
    row = db.query_one("SELECT * FROM paragraphs WHERE id = ?", (paragraph_id,))
    if not row:
        return None
    data = dict(row)
    data["kp_ids"] = db.load_json_field(data.get("kp_ids"), [])
    doc = get_document(data["doc_id"])
    data["doc_name"] = doc["name"] if doc else data["doc_id"]
    return data
