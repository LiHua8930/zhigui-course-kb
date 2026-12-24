"""问答主流程：检索 → 知识点聚合 → 生成 → 引用校验 → 前置知识卡片 → 落库。"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Dict, List, Optional, Set

from .. import database as db
from ..config import get_settings
from ..knowledge import load_graph
from ..knowledge.service import get_mappings
from ..retrieval import retrieve
from ..text import truncate
from . import generator

_TOKEN = re.compile(r"[\u4e00-\u9fff]{2,}|[a-zA-Z]{2,}")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _involved_knowledge_points(candidates: List[Dict], question: str) -> List[Dict]:
    """确定问题涉及的知识点：段落映射命中 + 知识点名称直接命中。"""
    if not candidates:
        return []
    weights: Dict[str, float] = {}
    score_of = {c['paragraph_id']: c.get('score', 0.0) for c in candidates}
    placeholders = ','.join('?' * len(score_of))
    rows = db.query_all(
        f'SELECT kp_id, paragraph_id FROM kp_paragraph_map WHERE paragraph_id IN ({placeholders})',
        list(score_of),
    )
    for r in rows:
        weights[r['kp_id']] = weights.get(r['kp_id'], 0.0) + score_of[r['paragraph_id']]

    # 原库只使用候选资料关联的知识点，避免无关的预置词条生成前置卡片。
    from ..retrieval.topics import focus, match_score
    if db.current_course_id() != 'physics':
        for r in db.query_all('SELECT id, name, keywords FROM knowledge_points'):
            score = match_score(question, r)
            if score:
                weights[r['id']] = weights.get(r['id'], 0.0) + score

    if not weights:
        return []
    meta_rows = db.query_all(
        f"SELECT id, name, definition, chapter, difficulty FROM knowledge_points"
        f" WHERE id IN ({','.join('?' * len(weights))})",
        list(weights.keys()),
    )
    out = []
    for r in meta_rows:
        out.append({**dict(r), "score": round(weights[r["id"]], 4)})
    out.sort(key=lambda x: x["score"], reverse=True)
    if db.current_course_id() != 'physics':
        return out[:3]
    names = focus(question)
    focused = [kp for kp in out if kp['name'] in names]
    return focused[:3] or out[:1]


def _prerequisite_cards(involved: List[Dict], max_cards: int) -> List[Dict]:
    """依据依赖图，找出「题目涉及但可能缺失」的前置知识点，生成可展开卡片。"""
    if not involved:
        return []
    graph = load_graph()
    criticality = graph.criticality()
    involved_ids: Set[str] = {kp["id"] for kp in involved}
    name_of = {kp["id"]: kp["name"] for kp in involved}

    distance: Dict[str, int] = {}
    origin: Dict[str, str] = {}
    for kp in involved:
        for pre, dist in graph.prerequisites(kp["id"], max_depth=1).items():
            if pre in involved_ids:
                continue
            if pre not in distance or dist < distance[pre]:
                distance[pre] = dist
                origin[pre] = kp["id"]

    if not distance:
        return []

    candidates = sorted(
        distance.keys(),
        key=lambda pid: (distance[pid], -criticality.get(pid, 0.0)),
    )[:max_cards]

    cards: List[Dict] = []
    for pid in candidates:
        row = db.query_one("SELECT id, name, definition, chapter, difficulty FROM knowledge_points WHERE id = ?", (pid,))
        if not row:
            continue
        sources = get_mappings(pid)[:2]
        origin_name = name_of.get(origin.get(pid, ""), "")
        cards.append(
            {
                "id": row["id"],
                "name": row["name"],
                "definition": row["definition"],
                "chapter": row["chapter"],
                "difficulty": row["difficulty"],
                "distance": distance[pid],
                "criticality": round(criticality.get(pid, 0.0), 3),
                "reason": f"理解《{origin_name}》需要先掌握《{row['name']}》。" if origin_name else f"建议先掌握《{row['name']}》。",
                "sources": [
                    {
                        "paragraph_id": s["paragraph_id"],
                        "doc_name": s["doc_name"],
                        "page_no": s["page_no"],
                        "para_no": s["para_no"],
                        "text": s["text"],
                        "snippet": truncate(s["text"], 80),
                    }
                    for s in sources
                ],
            }
        )
    return cards


def ask(question: str, user_id: str = "default", top_n: Optional[int] = None) -> Dict:
    """完整问答流程，返回结构化结果。"""
    started = time.perf_counter()
    settings = get_settings()
    qa_cfg = settings.qa
    question = (question or "").strip()
    if not question:
        return {
            "question": question,
            "answer": "请输入问题。",
            "citations": [],
            "knowledge_points": [],
            "prerequisites": [],
            "provider": "none",
            "latency_ms": 0.0,
            "warnings": ["问题为空。"],
        }

    candidates = retrieve(question, final_top_n=top_n or qa_cfg.max_context_paragraphs)

    result = generator.generate(question, candidates, qa_cfg.max_context_paragraphs)
    answer: str = result["answer"]
    citations_all: List[Dict] = result["citations"]
    used_refs: List[int] = result["used_refs"]

    # ---- 引用校验：只保留确实被引用且真实存在的段落 ----
    valid_citations = [c for c in citations_all if c["index"] in used_refs]
    warnings: List[str] = list(result.get("warnings", []))
    if used_refs and not valid_citations:
        warnings.append("引用编号未匹配到真实段落，已剔除。")

    involved = _involved_knowledge_points(candidates[: qa_cfg.max_context_paragraphs], question)
    prereqs = _prerequisite_cards(involved, qa_cfg.max_prerequisite_cards)

    latency_ms = (time.perf_counter() - started) * 1000.0
    top_score = candidates[0]["score"] if candidates else 0.0
    confidence = min(1.0, 0.5 * top_score + 0.1 * len(valid_citations))
    if not candidates:
        confidence = 0.0

    payload = {
        "question": question,
        "answer": answer,
        "citations": valid_citations,
        "knowledge_points": involved,
        "prerequisites": prereqs,
        "provider": result["provider"],
        "latency_ms": round(latency_ms, 2),
        "confidence": round(confidence, 3),
        "warnings": warnings,
    }
    if user_id != 'eval':
        _log(question, payload)
    return payload


def _log(question: str, payload: Dict) -> None:
    try:
        db.execute(
            "INSERT INTO qa_log(question, answer, citations, kps, prereqs, latency_ms, provider, created_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (
                question,
                payload["answer"],
                json.dumps(payload["citations"], ensure_ascii=False),
                json.dumps(payload["knowledge_points"], ensure_ascii=False),
                json.dumps(payload["prerequisites"], ensure_ascii=False),
                payload["latency_ms"],
                payload["provider"],
                _now(),
            ),
        )
    except Exception as exc:  # 日志失败不影响主流程
        print(f"[qa] 写日志失败：{exc}")


def recent_logs(limit: int = 20) -> List[Dict]:
    rows = db.query_all("SELECT * FROM qa_log ORDER BY id DESC LIMIT ?", (limit,))
    return db.rows_to_dicts(rows)
