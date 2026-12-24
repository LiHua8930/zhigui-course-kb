"""学习路径：依据依赖图生成拓扑有序的学习序列，并支持掌握度动态调整。"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from .. import database as db
from ..knowledge import load_graph


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def get_mastery(user_id: str) -> Dict[str, Dict]:
    rows = db.query_all("SELECT kp_id, status, score, updated_at FROM mastery WHERE user_id = ?", (user_id,))
    return {r["kp_id"]: dict(r) for r in rows}


def set_mastery(user_id: str, kp_id: str, status: str = "mastered", score: float = 1.0) -> None:
    db.execute(
        "INSERT INTO mastery(user_id, kp_id, status, score, updated_at) VALUES(?,?,?,?,?)"
        " ON CONFLICT(user_id, kp_id) DO UPDATE SET status=excluded.status, score=excluded.score,"
        " updated_at=excluded.updated_at",
        (user_id, kp_id, status, float(score), _now()),
    )


def clear_mastery(user_id: str, kp_id: Optional[str] = None) -> None:
    if kp_id:
        db.execute("DELETE FROM mastery WHERE user_id = ? AND kp_id = ?", (user_id, kp_id))
    else:
        db.execute("DELETE FROM mastery WHERE user_id = ?", (user_id,))


def generate_path(target_kp_id: str, user_id: str = "default", include_target: bool = True) -> Dict:
    """生成到达目标知识点的学习路径（前置知识的拓扑序列）。"""
    graph = load_graph()
    if target_kp_id not in graph.nodes and not db.query_one(
        "SELECT id FROM knowledge_points WHERE id = ?", (target_kp_id,)
    ):
        return {"target": target_kp_id, "path": [], "error": "知识点不存在"}

    ancestors = graph.prerequisites(target_kp_id, max_depth=99)
    node_set = set(ancestors.keys())
    if include_target:
        node_set.add(target_kp_id)

    ordered = graph.topo_sort(node_set) if node_set else []
    mastery = get_mastery(user_id)
    criticality = graph.criticality()

    meta_rows = db.query_all(
        f"SELECT id, name, definition, chapter, difficulty FROM knowledge_points"
        f" WHERE id IN ({','.join('?' * len(ordered))})",
        ordered,
    ) if ordered else []
    meta = {r["id"]: dict(r) for r in meta_rows}

    path: List[Dict] = []
    for step, kp_id in enumerate(ordered, start=1):
        info = meta.get(kp_id, {})
        status = mastery.get(kp_id, {}).get("status", "not_started")
        path.append(
            {
                "step": step,
                "id": kp_id,
                "name": info.get("name", kp_id),
                "chapter": info.get("chapter", ""),
                "difficulty": info.get("difficulty", 3),
                "criticality": round(criticality.get(kp_id, 0.0), 3),
                "mastered": status == "mastered",
                "status": status,
                "is_target": kp_id == target_kp_id,
            }
        )

    todo = [p for p in path if not p["mastered"]]
    return {
        "target": target_kp_id,
        "total": len(path),
        "mastered": len(path) - len(todo),
        "next": todo[0] if todo else None,
        "path": path,
    }


def learning_path_for_document(doc_ids: Optional[List[str]] = None) -> Dict:
    """全局建议路径：按依赖图入度（基础→进阶）给出学习顺序概览。"""
    graph = load_graph()
    ordered = graph.topo_sort()
    mastered = get_mastery("default")
    steps = [{"step": i, "id": kp, "mastered": mastered.get(kp, {}).get("status") == "mastered"}
             for i, kp in enumerate(ordered, start=1)]
    return {"total": len(steps), "steps": steps}
