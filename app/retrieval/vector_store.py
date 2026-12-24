"""内存向量索引（numpy 向量化余弦检索）。

从 ``paragraph_vectors`` 表加载全部段落向量，做 L2 归一化后以矩阵形式常驻内存；
规模在教材级别（数千段落）下检索为毫秒级。
"""
from __future__ import annotations

from threading import RLock
from typing import List, Sequence, Tuple

from .. import database as db
from ..vector_utils import from_bytes

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None


class VectorIndex:
    def __init__(self) -> None:
        self.ids: List[str] = []
        self.matrix = None  # np.ndarray | List[List[float]]
        self.dim: int = 0

    @property
    def size(self) -> int:
        return len(self.ids)

    def load(self) -> "VectorIndex":
        rows = db.query_all("SELECT paragraph_id, dim, vec FROM paragraph_vectors")
        if not rows:
            self.ids, self.matrix, self.dim = [], None, 0
            return self
        # 维度一致性：以出现最多的维度为准，剔除异常样本
        dim_counter: dict = {}
        for r in rows:
            dim_counter[r["dim"]] = dim_counter.get(r["dim"], 0) + 1
        main_dim = max(dim_counter, key=dim_counter.get)
        ids: List[str] = []
        vecs: List[List[float]] = []
        for r in rows:
            if r["dim"] != main_dim:
                continue
            ids.append(r["paragraph_id"])
            vecs.append(from_bytes(r["vec"]))
        self.ids = ids
        self.dim = main_dim
        if np is not None:
            mat = np.asarray(vecs, dtype="float32")
            norms = np.linalg.norm(mat, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            self.matrix = mat / norms
        else:  # 纯 Python 兜底
            normed = []
            for v in vecs:
                n = sum(x * x for x in v) ** 0.5 or 1.0
                normed.append([x / n for x in v])
            self.matrix = normed
        return self

    def search(self, vector: Sequence[float], top_k: int = 20) -> List[Tuple[str, float]]:
        if not self.ids or self.matrix is None:
            return []
        if np is not None:
            q = np.asarray(vector, dtype="float32")
            norm = np.linalg.norm(q) or 1.0
            q = q / norm
            if q.shape[0] != self.dim:
                return []
            scores = self.matrix @ q
            k = min(top_k, len(scores))
            idx = np.argpartition(-scores, k - 1)[:k] if k < len(scores) else np.arange(len(scores))
            idx = idx[np.argsort(-scores[idx])]
            return [(self.ids[i], float(scores[i])) for i in idx]
        # 纯 Python 兜底
        n = sum(x * x for x in vector) ** 0.5 or 1.0
        q = [x / n for x in vector]
        scored = []
        for pid, vec in zip(self.ids, self.matrix):
            if len(vec) != len(q):
                continue
            scored.append((pid, sum(a * b for a, b in zip(vec, q))))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]


_indexes: dict[str, VectorIndex] = {}
_lock = RLock()


def get_index(refresh: bool = False) -> VectorIndex:
    course = db.current_course_id()
    with _lock:
        if refresh or course not in _indexes:
            _indexes[course] = VectorIndex().load()
        return _indexes[course]


def invalidate() -> None:
    with _lock:
        _indexes.pop(db.current_course_id(), None)
