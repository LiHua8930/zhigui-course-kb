"""段落向量的序列化工具（优先 numpy，缺失时退回 array）。"""
from __future__ import annotations

from typing import List, Sequence

try:
    import numpy as _np
except Exception:  # pragma: no cover
    _np = None


def to_bytes(vec: Sequence[float]) -> bytes:
    if _np is not None:
        return _np.asarray(vec, dtype=_np.float32).tobytes()
    import array

    return array.array("f", [float(v) for v in vec]).tobytes()


def from_bytes(blob: bytes) -> List[float]:
    if _np is not None:
        return _np.frombuffer(blob, dtype=_np.float32).tolist()
    import array

    arr = array.array("f")
    arr.frombytes(blob)
    return arr.tolist()
