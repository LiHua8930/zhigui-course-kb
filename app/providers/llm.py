"""大模型提供者（OpenAI 兼容 Chat Completions）。

* ``openai``    —— 任意 OpenAI 兼容服务（DeepSeek / 通义 / 硅基流动 / 本地 vLLM、Ollama）；
* ``extractive``—— 不调用大模型，由问答层使用抽取式策略；
* ``auto``      —— 配置了 api_key 用 openai，否则 extractive。

本层只负责「把消息发给模型、拿回文本」，检索增强与引用校验在 qa 层完成。
"""
from __future__ import annotations

from functools import lru_cache
from typing import List, Optional

from ..config import LLMSettings, get_settings

try:
    import requests
except Exception:  # pragma: no cover
    requests = None  # type: ignore


class LLMError(RuntimeError):
    """大模型调用异常。"""


class LLMProvider:
    def __init__(self, settings: LLMSettings) -> None:
        self.settings = settings
        self.mode = settings.resolved_provider

    @property
    def available(self) -> bool:
        return self.mode == "openai" and requests is not None and bool(self.settings.base_url)

    def chat(self, messages: List[dict], temperature: Optional[float] = None) -> str:
        if not self.available:
            raise LLMError("当前未配置可用的大模型（provider=extractive）。")
        base = (self.settings.base_url or "").rstrip("/")
        url = base if base.endswith("/chat/completions") else base + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"
        payload = {
            "model": self.settings.model,
            "messages": messages,
            "temperature": self.settings.temperature if temperature is None else temperature,
            "max_tokens": self.settings.max_tokens,
            "stream": False,
        }
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=self.settings.timeout)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"] or ""
        except Exception as exc:  # 统一抛出，交由上层决定是否降级
            raise LLMError(f"大模型调用失败：{exc}") from exc


@lru_cache(maxsize=1)
def get_llm_provider() -> LLMProvider:
    return LLMProvider(get_settings().llm)
