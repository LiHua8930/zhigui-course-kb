"""混合检索：向量召回 + 关键词(BM25)召回 + RRF 融合 + 可选重排。

融合策略采用 Reciprocal Rank Fusion（RRF），对两路召回的名次进行无参数融合，
避免直接比较不同量纲的相似度分数。融合后再做一次启发式重排（向量分 + 关键词重叠 + 标题命中）。
"""
from __future__ import annotations

from threading import RLock
from typing import Dict, List, Optional, Tuple

from .. import database as db
from ..config import get_settings
from ..providers import get_embedding_provider
from ..text import keyword_overlap
from .bm25 import BM25
from . import vector_store


class _Corpus:
    """段落语料缓存（用于 BM25 与元信息补齐）。"""

    def __init__(self) -> None:
        self.pids: List[str] = []
        self.texts: List[str] = []
        self.meta: Dict[str, Dict] = {}
        self.bm25: Optional[BM25] = None

    def load(self) -> "_Corpus":
        rows = db.query_all(
            "SELECT p.id, p.doc_id, p.page_no, p.para_no, p.text, p.heading, p.is_formula, p.char_start,"
            " p.char_end, d.name AS doc_name"
            " FROM paragraphs p JOIN documents d ON d.id = p.doc_id"
            " ORDER BY p.doc_id, p.order_no"
        )
        self.pids, self.texts, self.meta = [], [], {}
        for r in rows:
            if r["is_formula"]:
                continue  # 公式段落不参与文本检索
            self.pids.append(r["id"])
            self.texts.append(r["text"])
            self.meta[r["id"]] = dict(r)
        self.bm25 = BM25(self.texts) if self.texts else None
        return self


_corpora: Dict[str, _Corpus] = {}
_lock = RLock()


def get_corpus(refresh: bool = False) -> _Corpus:
    course = db.current_course_id()
    with _lock:
        if refresh or course not in _corpora:
            _corpora[course] = _Corpus().load()
        return _corpora[course]


def invalidate() -> None:
    with _lock:
        _corpora.pop(db.current_course_id(), None)
        vector_store.invalidate()


def retrieve(
    query: str,
    vector_top_k: Optional[int] = None,
    keyword_top_k: Optional[int] = None,
    final_top_n: Optional[int] = None,
) -> List[Dict]:
    """混合检索，返回按相关度排序的段落候选列表。"""
    settings = get_settings().retrieval
    vk = vector_top_k or settings.vector_top_k
    kk = keyword_top_k or settings.keyword_top_k
    fn = final_top_n or settings.final_top_n
    rrf_k = settings.rrf_k
    query = (query or "").strip()
    if not query:
        return []

    corpus = get_corpus()
    if not corpus.pids:
        return []

    vector_ranked: List[Tuple[str, float]] = []
    provider = get_embedding_provider()
    try:
        qvec = provider.embed_one(query)
        vector_ranked = vector_store.get_index().search(qvec, top_k=vk)
    except Exception as exc:  # 向量一路失败不影响关键词一路
        print(f"[retrieval] 向量召回失败：{exc}")

    keyword_ranked: List[Tuple[str, float]] = []
    if corpus.bm25 is not None:
        for idx, score in corpus.bm25.top_n(query, n=kk):
            keyword_ranked.append((corpus.pids[idx], score))

    # ---- RRF 融合 ----
    fused: Dict[str, float] = {}
    vec_score: Dict[str, float] = {}
    kw_score: Dict[str, float] = {}
    for rank, (pid, score) in enumerate(vector_ranked):
        fused[pid] = fused.get(pid, 0.0) + 1.0 / (rrf_k + rank + 1)
        vec_score[pid] = score
    for rank, (pid, score) in enumerate(keyword_ranked):
        fused[pid] = fused.get(pid, 0.0) + 1.0 / (rrf_k + rank + 1)
        kw_score[pid] = score

    from .topics import focus
    topics = focus(query)[:4]
    boosts = {}
    if topics:
        rows = db.query_all(
            'SELECT m.paragraph_id, k.name FROM kp_paragraph_map m JOIN knowledge_points k ON k.id=m.kp_id '
            f"WHERE k.name IN ({','.join('?' * len(topics))})", topics)
        for row in rows:
            pid = row['paragraph_id']
            if pid in corpus.meta:
                boosts[pid] = max(boosts.get(pid, 0), 1 - topics.index(row['name']) * 0.12)
                fused[pid] = fused.get(pid, 0) + 3 / (rrf_k + 1)
    if not fused:
        return []

    candidates = sorted(fused.items(), key=lambda x: x[1], reverse=True)[: max(fn * 3, fn)]

    normalized = query.casefold().strip('？?。！! ')
    query_terms = {normalized[i:i + 2] for i in range(len(normalized) - 1)}
    if len(normalized) == 1:
        query_terms.add(normalized)
    results: List[Dict] = []
    for pid, rrf in candidates:
        meta = corpus.meta.get(pid)
        if not meta:
            continue
        overlap = keyword_overlap(query, meta["text"])
        if pid not in boosts:
            text = meta['text'].casefold()
            if not any(term in text for term in query_terms):
                continue
        lexical = kw_score.get(pid, 0) / max(max(kw_score.values(), default=0), 1)
        rerank_score = (0.3 * vec_score.get(pid, 0.0) + 0.2 * overlap + 0.5 * lexical)
        if pid in boosts:
            rerank_score = 0.75 * boosts[pid] + 0.25 * rerank_score
        elif boosts:
            rerank_score *= 0.5
        if meta['text'] == meta.get('heading'):
            rerank_score *= 0.1
        results.append(
            {
                **meta,
                "paragraph_id": pid,
                "vector_score": round(vec_score.get(pid, 0.0), 4),
                "keyword_score": round(kw_score.get(pid, 0.0), 4),
                "rrf_score": rrf,
                "score": round(rerank_score, 4),
                "is_formula": bool(meta.get("is_formula")),
            }
        )

    if get_settings().retrieval.rerank:
        results = _remote_rerank(query, results)

    results.sort(key=lambda r: (r["score"], r["rrf_score"]), reverse=True)
    return results[:fn]


def _remote_rerank(query: str, results: List[Dict]) -> List[Dict]:
    """调用外部重排服务（OpenAI 兼容 /rerank）。失败时保持原顺序。"""
    settings = get_settings().retrieval
    if not settings.rerank_base_url:
        return results
    try:
        import requests

        resp = requests.post(
            settings.rerank_base_url.rstrip("/") + "/rerank",
            json={
                "model": settings.rerank_model or "rerank",
                "query": query,
                "documents": [r["text"] for r in results],
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json().get("results", [])
        for item in data:
            idx = item.get("index")
            if isinstance(idx, int) and 0 <= idx < len(results):
                results[idx]["score"] = float(item.get("relevance_score", results[idx]["score"]))
    except Exception as exc:
        print(f"[retrieval] 重排服务调用失败，使用默认排序：{exc}")
    return results
