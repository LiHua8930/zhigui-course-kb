"""纯 Python BM25（Okapi）实现，用于关键词一路召回。"""
from __future__ import annotations

import math
from collections import Counter
from typing import Dict, List, Sequence

from ..text import tokenize


class BM25:
    def __init__(self, corpus: Sequence[str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.doc_tokens: List[List[str]] = [tokenize(text) for text in corpus]
        self.doc_len: List[int] = [len(t) for t in self.doc_tokens]
        self.avgdl: float = (sum(self.doc_len) / len(self.doc_len)) if self.doc_len else 0.0
        self.doc_freqs: List[Counter] = [Counter(tokens) for tokens in self.doc_tokens]
        self.idf: Dict[str, float] = {}
        self._build_idf()

    def _build_idf(self) -> None:
        n = len(self.doc_tokens)
        df: Counter = Counter()
        for tokens in self.doc_tokens:
            for term in set(tokens):
                df[term] += 1
        for term, freq in df.items():
            self.idf[term] = math.log(1 + (n - freq + 0.5) / (freq + 0.5))

    def get_scores(self, query: str) -> List[float]:
        q_tokens = tokenize(query)
        scores = [0.0] * len(self.doc_tokens)
        if not q_tokens or not self.doc_tokens:
            return scores
        avgdl = self.avgdl or 1.0
        for term in q_tokens:
            idf = self.idf.get(term)
            if idf is None:
                continue
            for idx, freqs in enumerate(self.doc_freqs):
                f = freqs.get(term, 0)
                if not f:
                    continue
                dl = self.doc_len[idx] or 1
                denom = f + self.k1 * (1 - self.b + self.b * dl / avgdl)
                scores[idx] += idf * f * (self.k1 + 1) / denom
        return scores

    def top_n(self, query: str, n: int = 20) -> List[tuple]:
        """返回 [(doc_index, score), ...] 按分数降序。"""
        scores = self.get_scores(query)
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
        return [(i, s) for i, s in ranked[:n] if s > 0]
