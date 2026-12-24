"""知识点服务：知识点管理、段落映射、依赖维护、半自动映射推荐。"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Dict, List, Optional

from .. import database as db
from ..providers import get_embedding_provider
from ..retrieval import vector_store
from .graph import DependencyGraph


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# 知识点
# --------------------------------------------------------------------------
def list_knowledge_points(query: Optional[str] = None, chapter: Optional[str] = None,
                          book: Optional[str] = None, limit: int = 500) -> List[Dict]:
    sql = "SELECT * FROM knowledge_points WHERE 1=1"
    params: List = []
    if query:
        sql += " AND (name LIKE ? OR definition LIKE ? OR keywords LIKE ?)"
        like = f"%{query}%"
        params += [like, like, like]
    if chapter:
        sql += " AND chapter = ?"
        params.append(chapter)
    if book:
        sql += " AND book = ?"
        params.append(book)
    sql += " ORDER BY book, chapter, id LIMIT ?"
    params.append(limit)
    rows = db.query_all(sql, params)
    result = db.rows_to_dicts(rows)
    for item in result:
        item["keywords"] = db.load_json_field(item.get("keywords"), [])
    return result


def get_knowledge_point(kp_id: str) -> Optional[Dict]:
    row = db.query_one("SELECT * FROM knowledge_points WHERE id = ?", (kp_id,))
    if not row:
        return None
    data = dict(row)
    data["keywords"] = db.load_json_field(data.get("keywords"), [])
    data["paragraphs"] = get_mappings(kp_id)
    graph = load_graph()
    prereqs = graph.prerequisites(kp_id, max_depth=3)
    dependents = graph.dependents(kp_id, max_depth=3)
    data["prerequisites"] = _expand_with_meta(prereqs)
    data["dependents"] = _expand_with_meta(dependents)
    return data


def upsert_knowledge_point(item: Dict) -> str:
    kp_id = item["id"]
    keywords = item.get("keywords") or []
    if isinstance(keywords, list):
        keywords = json.dumps(keywords, ensure_ascii=False)
    db.execute(
        "INSERT INTO knowledge_points(id, name, definition, chapter, section, difficulty, book, keywords, created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(id) DO UPDATE SET name=excluded.name, definition=excluded.definition,"
        " chapter=excluded.chapter, section=excluded.section, difficulty=excluded.difficulty,"
        " book=excluded.book, keywords=excluded.keywords",
        (
            kp_id,
            item.get("name", kp_id),
            item.get("definition", ""),
            item.get("chapter", ""),
            item.get("section", ""),
            int(item.get("difficulty", 3) or 3),
            item.get("book", ""),
            keywords,
            _now(),
        ),
    )
    return kp_id


def bulk_upsert_knowledge_points(items: List[Dict]) -> int:
    for item in items:
        upsert_knowledge_point(item)
    return len(items)


def delete_knowledge_point(kp_id: str) -> None:
    with db.get_conn() as conn:
        conn.execute("DELETE FROM knowledge_points WHERE id = ?", (kp_id,))
        conn.execute("DELETE FROM kp_paragraph_map WHERE kp_id = ?", (kp_id,))
        conn.execute("DELETE FROM dependencies WHERE from_kp = ? OR to_kp = ?", (kp_id, kp_id))
        conn.execute("DELETE FROM mastery WHERE kp_id = ?", (kp_id,))


def _expand_with_meta(dist_map: Dict[str, int]) -> List[Dict]:
    if not dist_map:
        return []
    rows = db.query_all(
        f"SELECT id, name, definition, chapter, difficulty FROM knowledge_points"
        f" WHERE id IN ({','.join('?' * len(dist_map))})",
        list(dist_map.keys()),
    )
    out = []
    for r in rows:
        out.append({**dict(r), "distance": dist_map[r["id"]]})
    out.sort(key=lambda x: (x["distance"], x["id"]))
    return out


# --------------------------------------------------------------------------
# 段落映射（知识点 ↔ 教材段落 多对多）
# --------------------------------------------------------------------------
def get_mappings(kp_id: str) -> List[Dict]:
    rows = db.query_all(
        "SELECT m.paragraph_id, m.confidence, m.source, p.doc_id, p.page_no, p.para_no, p.text,"
        " p.char_start, p.char_end, p.is_formula, d.name AS doc_name"
        " FROM kp_paragraph_map m"
        " JOIN paragraphs p ON p.id = m.paragraph_id"
        " JOIN documents d ON d.id = p.doc_id"
        " WHERE m.kp_id = ? ORDER BY d.name, p.page_no, p.para_no",
        (kp_id,),
    )
    return db.rows_to_dicts(rows)


def upsert_mapping(kp_id: str, paragraph_id: str, confidence: float = 1.0, source: str = "manual") -> None:
    db.execute(
        "INSERT INTO kp_paragraph_map(kp_id, paragraph_id, confidence, source) VALUES(?,?,?,?)"
        " ON CONFLICT(kp_id, paragraph_id) DO UPDATE SET confidence=excluded.confidence, source=excluded.source",
        (kp_id, paragraph_id, confidence, source),
    )


def delete_mapping(kp_id: str, paragraph_id: str) -> None:
    db.execute("DELETE FROM kp_paragraph_map WHERE kp_id = ? AND paragraph_id = ?", (kp_id, paragraph_id))


def suggest_mappings(kp_id: str, top_n: int = 8) -> List[Dict]:
    """半自动映射：按语义相似度为知识点推荐候选段落，供人工确认。"""
    row = db.query_one("SELECT * FROM knowledge_points WHERE id = ?", (kp_id,))
    if not row:
        return []
    kp = dict(row)
    keywords = db.load_json_field(kp.get("keywords"), [])
    query_text = " ".join([kp.get("name", ""), kp.get("definition", ""), " ".join(keywords)]).strip()
    provider = get_embedding_provider()
    vector = provider.embed_one(query_text)
    hits = vector_store.get_index().search(vector, top_k=top_n * 3)

    existing = {m["paragraph_id"] for m in get_mappings(kp_id)}
    out: List[Dict] = []
    for pid, score in hits:
        if pid in existing:
            continue
        para = db.query_one(
            "SELECT p.id, p.doc_id, p.page_no, p.para_no, p.text, p.is_formula, d.name AS doc_name"
            " FROM paragraphs p JOIN documents d ON d.id = p.doc_id WHERE p.id = ?",
            (pid,),
        )
        if not para or para["is_formula"]:
            continue
        out.append({**dict(para), "paragraph_id": pid, "score": round(float(score), 4)})
        if len(out) >= top_n:
            break
    return out


# --------------------------------------------------------------------------
# 依赖关系
# --------------------------------------------------------------------------
def list_dependencies() -> List[Dict]:
    rows = db.query_all(
        "SELECT d.from_kp, d.to_kp, d.strength, d.note,"
        " a.name AS from_name, b.name AS to_name"
        " FROM dependencies d"
        " LEFT JOIN knowledge_points a ON a.id = d.from_kp"
        " LEFT JOIN knowledge_points b ON b.id = d.to_kp"
        " ORDER BY d.from_kp, d.to_kp"
    )
    return db.rows_to_dicts(rows)


def upsert_dependency(from_kp: str, to_kp: str, strength: int = 2, note: str = "") -> None:
    db.execute(
        "INSERT INTO dependencies(from_kp, to_kp, strength, note) VALUES(?,?,?,?)"
        " ON CONFLICT(from_kp, to_kp) DO UPDATE SET strength=excluded.strength, note=excluded.note",
        (from_kp, to_kp, int(strength or 2), note),
    )


def bulk_upsert_dependencies(edges: List[Dict]) -> int:
    rows = [
        (e["from"], e["to"], int(e.get("strength", 2) or 2), e.get("note", ""))
        for e in edges
        if e.get("from") and e.get("to")
    ]
    if rows:
        db.executemany(
            "INSERT INTO dependencies(from_kp, to_kp, strength, note) VALUES(?,?,?,?)"
            " ON CONFLICT(from_kp, to_kp) DO UPDATE SET strength=excluded.strength, note=excluded.note",
            rows,
        )
    return len(rows)


def delete_dependency(from_kp: str, to_kp: str) -> None:
    db.execute("DELETE FROM dependencies WHERE from_kp = ? AND to_kp = ?", (from_kp, to_kp))


# --------------------------------------------------------------------------
# 图
# --------------------------------------------------------------------------
def load_graph() -> DependencyGraph:
    rows = db.query_all("SELECT from_kp, to_kp, strength FROM dependencies")
    edges = [(r["from_kp"], r["to_kp"], r["strength"]) for r in rows]
    return DependencyGraph(edges)


def validate_graph() -> Dict:
    return load_graph().validate()


def graph_payload() -> Dict:
    """用于前端可视化的图数据（含节点名称、章节与中心度）。"""
    graph = load_graph()
    kp_rows = db.query_all("SELECT id, name, chapter, difficulty FROM knowledge_points")
    meta = {r["id"]: dict(r) for r in kp_rows}
    criticality = graph.criticality()
    nodes = []
    for node in sorted(graph.nodes):
        info = meta.get(node, {})
        nodes.append(
            {
                "id": node,
                "name": info.get("name", node),
                "chapter": info.get("chapter", ""),
                "difficulty": info.get("difficulty", 3),
                "criticality": round(criticality.get(node, 0.0), 3),
            }
        )
    return {
        "nodes": nodes,
        "edges": [{"from": s, "to": d, "strength": st} for s, d, st in graph.edges],
        "validation": graph.validate(),
    }
