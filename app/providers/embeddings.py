"""向量化提供者。

* ``openai``  —— 调用 OpenAI 兼容的 /embeddings 接口（云端或本地均可）；
* ``hash``    —— 内置字符 n-gram 哈希向量，完全离线、确定，用于无 Key 场景；
* ``auto``    —— 有 Key 用 openai，否则退化为 hash。

任何远程调用失败都会自动回退到 hash，保证系统始终可用。
"""
from __future__ import annotations

from functools import lru_cache
from typing import List

from ..config import EmbeddingSettings, get_settings
from ..text import hash_vector

try:  # requests 为可选依赖，缺失时仅能使用 hash 模式
    import requests
except Exception:  # pragma: no cover
    requests = None  # type: ignore


class EmbeddingProvider:
    def __init__(self, settings: EmbeddingSettings) -> None:
        self.settings = settings
        self.mode = settings.resolved_provider
        self._dim = settings.dim
        self._remote_failed = False

    # ---- 对外接口 -------------------------------------------------------
    def embed(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        if self.mode == "openai" and not self._remote_failed:
            try:
                vectors = self._embed_remote(texts)
                if vectors:
                    self._dim = len(vectors[0])
                    return vectors
            except Exception as exc:  # 远程失败 → 离线兜底
                self._remote_failed = True
                print(f"[embedding] 远程向量化失败，回退 hash 模式：{exc}")
        return [hash_vector(t, self.settings.dim) for t in texts]

    def embed_one(self, text: str) -> List[float]:
        return self.embed([text])[0]

    @property
    def dim(self) -> int:
        return self._dim

    @property
    def signature(self) -> str:
        """用于判断向量是否需要重建。"""
        if self.mode == "openai" and not self._remote_failed:
            return f"openai:{self.settings.model}"
        return f"hash:{self.settings.dim}"

    # ---- 内部实现 -------------------------------------------------------
    def _endpoint(self, suffix: str) -> str:
        base = (self.settings.base_url or "").rstrip("/")
        if base.endswith(suffix):
            return base
        return base + suffix

    def _embed_remote(self, texts: List[str]) -> List[List[float]]:
        if requests is None:
            raise RuntimeError("未安装 requests，无法使用远程向量化")
        headers = {"Content-Type": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"
        out: List[List[float]] = []
        batch = max(1, self.settings.batch_size)
        for i in range(0, len(texts), batch):
            chunk = texts[i : i + batch]
            resp = requests.post(
                self._endpoint("/embeddings"),
                headers=headers,
                json={"model": self.settings.model, "input": chunk},
                timeout=60,
            )
            resp.raise_for_status()
            data = resp.json()
            items = sorted(data["data"], key=lambda d: d.get("index", 0))
            out.extend(item["embedding"] for item in items)
        return out


@lru_cache(maxsize=1)
def get_embedding_provider() -> EmbeddingProvider:
    return EmbeddingProvider(get_settings().embedding)
