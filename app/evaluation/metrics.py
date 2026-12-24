"""效果评测：把任务书的验收指标做成可重复运行的统计脚本。

指标与统计口径
--------------
1. 引用定位准确率   ≥85%   以标注答案(gold)为基准，判断生成引用是否命中正确出处
2. 引用可解析率     ≥95%   程序统计引用能否定位到真实存在的段落与字符区间
3. 前置知识识别准确率 ≥75% 以标注前置集合为基准计算 P/R/F1
4. 知识点与依赖覆盖 ——     统计条目数（≥150 知识点 / ≥200 依赖）
5. 单次问答耗时      ≤5s(P95)
6. 学习路径有效性     ——   由对照实验记录计算（另见 compare_experiment）
"""
from __future__ import annotations

import statistics
from typing import Dict, List, Optional

from .. import database as db
from ..qa import ask


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def citation_resolvable(citation: Dict) -> bool:
    """判断单条引用是否可解析：段落存在、页码一致、字符区间合法。"""
    pid = citation.get("paragraph_id")
    if not pid:
        return False
    row = db.query_one("SELECT page_no, char_start, char_end FROM paragraphs WHERE id = ?", (pid,))
    if not row:
        return False
    if citation.get("page_no") is not None and int(citation["page_no"]) != int(row["page_no"]):
        return False
    cs, ce = citation.get("char_start"), citation.get("char_end")
    return (citation.get('page_no') == row['page_no'] and cs == row['char_start']
            and ce == row['char_end'] and 0 <= cs < ce)


def _citation_hit(citation: Dict, gold: List[Dict]) -> bool:
    """引用是否命中标注出处（按 文档名 + 页码 匹配）。"""
    if not gold:
        return False
    for g in gold:
        if g.get('paragraph_id'):
            if g['paragraph_id'] == citation.get('paragraph_id'):
                return True
            continue
        if g.get("doc_name") and citation.get("doc_name") and g["doc_name"] != citation["doc_name"]:
            continue
        if g.get("page_no") is not None and citation.get("page_no") is not None:
            if int(g["page_no"]) == int(citation["page_no"]):
                return True
        if g.get("paragraph_key") and g["paragraph_key"] in (citation.get("text") or ""):
            return True
    return False


def _prf(pred: set, gold: set) -> Dict[str, float]:
    if not gold and not pred:
        return {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    tp = len(pred & gold)
    precision = tp / len(pred) if pred else 0.0
    recall = tp / len(gold) if gold else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3)}


def evaluate(questions: List[Dict], latency_sample: int = 30, user_id: str = "eval") -> Dict:
    """对测试题集合执行问答并统计指标。"""
    per_question: List[Dict] = []
    latencies: List[float] = []
    resolve_ok = resolve_total = 0
    cite_hit = cite_total = 0
    kp_scores: List[Dict] = []
    prereq_scores: List[Dict] = []

    for item in questions:
        q = item.get("question") or item.get("q")
        if not q:
            continue
        result = ask(q, user_id=user_id)
        latencies.append(result["latency_ms"])

        citations = result.get("citations", [])
        resolvable = [c for c in citations if citation_resolvable(c)]
        resolve_ok += len(resolvable)
        resolve_total += len(citations)

        gold_cites = item.get("citations") or []
        if gold_cites:
            cite_total += 1
            if any(_citation_hit(c, gold_cites) for c in citations):
                cite_hit += 1

        gold_kp = set(item.get("knowledge_points") or [])
        if gold_kp:
            pred_kp = {k["id"] for k in result.get("knowledge_points", [])}
            kp_scores.append(_prf(pred_kp, gold_kp))

        gold_pre = set(item.get("prerequisites") or [])
        if gold_pre:
            pred_pre = {p["id"] for p in result.get("prerequisites", [])}
            prereq_scores.append(_prf(pred_pre, gold_pre))

        per_question.append(
            {
                "id": item.get("id"),
                "question": q,
                "latency_ms": result["latency_ms"],
                "citation_count": len(citations),
                "resolvable": len(resolvable),
                "provider": result["provider"],
                "prerequisites": [p["id"] for p in result.get("prerequisites", [])],
                "knowledge_points": [k["id"] for k in result.get("knowledge_points", [])],
            }
        )

    counts = db.counts()
    report = {
        "sample_size": len(per_question),
        "citation_resolvability": round(resolve_ok / resolve_total, 4) if resolve_total else None,
        "citation_location_accuracy": round(cite_hit / cite_total, 4) if cite_total else None,
        "knowledge_point_prf": _average_prf(kp_scores) if kp_scores else None,
        "prerequisite_prf": _average_prf(prereq_scores) if prereq_scores else None,
        "coverage": {
            "knowledge_points": counts["knowledge_points"],
            "dependencies": counts["dependencies"],
            "paragraphs": counts["paragraphs"],
            "pages": counts["pages"],
        },
        "latency_ms": {
            "mean": round(statistics.mean(latencies), 2) if latencies else 0.0,
            "p50": round(_percentile(latencies, 0.5), 2),
            "p95": round(_percentile(latencies, 0.95), 2),
            "max": round(max(latencies), 2) if latencies else 0.0,
            "count": len(latencies),
        },
        "per_question": per_question,
    }
    return report


def _average_prf(scores: List[Dict]) -> Dict[str, float]:
    if not scores:
        return {}
    return {
        "precision": round(statistics.mean(s["precision"] for s in scores), 3),
        "recall": round(statistics.mean(s["recall"] for s in scores), 3),
        "f1": round(statistics.mean(s["f1"] for s in scores), 3),
        "n": len(scores),
    }


def compare_experiment(records: List[Dict]) -> Dict:
    """对照实验统计：navigation(有导航) vs control(无导航)。

    每条记录： {"group": "navigation"|"control", "correct": int, "total": int, "lookups": int}
    """
    def agg(group: str) -> Dict:
        items = [r for r in records if r.get("group") == group]
        total = sum(r.get("total", 0) for r in items)
        correct = sum(r.get("correct", 0) for r in items)
        lookups = sum(r.get("lookups", 0) for r in items)
        n = len(items)
        return {
            "subjects": n,
            "accuracy": round(correct / total, 4) if total else None,
            "avg_lookups": round(lookups / n, 2) if n else None,
        }

    nav, ctrl = agg("navigation"), agg("control")
    delta = None
    if nav["accuracy"] is not None and ctrl["accuracy"] is not None:
        delta = round(nav["accuracy"] - ctrl["accuracy"], 4)
    return {
        "navigation": nav,
        "control": ctrl,
        "accuracy_delta": delta,
        "note": "样本量有限，结论仅供参考；不作硬性达标要求。",
    }
