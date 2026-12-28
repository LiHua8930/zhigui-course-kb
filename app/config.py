"""全局配置加载。

优先级：环境变量(.env / 系统环境变量) > config.yaml > 内置默认值。
环境变量统一加前缀 ``CKB_``，例如 ``CKB_LLM_API_KEY``。
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

# 打包(PyInstaller)运行时的只读资源目录；源码运行时即项目根目录。
_RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def _writable_base() -> Path:
    """返回可写基准目录：打包后指向用户目录，源码运行指向项目根目录。"""
    override = os.environ.get("CKB_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return Path(root) / "ZhiGui"
    return Path(__file__).resolve().parent.parent


def _resolve_dir(preferred: Path, relative: str) -> Path:
    """优先使用可写目录；不存在时回退到打包内置资源。"""
    if preferred.exists():
        return preferred
    candidate = _RESOURCE_DIR / relative
    return candidate if candidate.exists() else preferred


BASE_DIR = _writable_base()


def _load_dotenv(path: Path) -> None:
    """极简 .env 读取，避免额外依赖。已存在的环境变量不覆盖。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        import yaml

        with path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:  # 配置损坏时退化为默认值，不影响启动
        return {}


def _dig(data: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    cur: Any = data
    for key in keys:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(key)
        if cur is None:
            return default
    return cur


def _env(key: str, default: Any = None) -> Any:
    return os.environ.get(f"CKB_{key}", default)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


@dataclass
class LLMSettings:
    provider: str = "auto"
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    temperature: float = 0.2
    max_tokens: int = 1024
    timeout: int = 60

    @property
    def resolved_provider(self) -> str:
        """把 auto 解析为实际使用的 provider。"""
        if self.provider == "auto":
            return "openai" if self.api_key else "extractive"
        return self.provider


@dataclass
class EmbeddingSettings:
    provider: str = "auto"
    base_url: str = "https://api.siliconflow.cn/v1"
    api_key: str = ""
    model: str = "BAAI/bge-m3"
    dim: int = 512
    batch_size: int = 32

    @property
    def resolved_provider(self) -> str:
        if self.provider == "auto":
            return "openai" if self.api_key else "hash"
        return self.provider


@dataclass
class RetrievalSettings:
    vector_top_k: int = 20
    keyword_top_k: int = 20
    final_top_n: int = 6
    rrf_k: int = 60
    rerank: bool = False
    rerank_base_url: str = ""
    rerank_model: str = ""


@dataclass
class QASettings:
    max_context_paragraphs: int = 6
    max_citations: int = 5
    max_prerequisite_cards: int = 4
    min_citation_score: float = 0.15


@dataclass
class EvalSettings:
    latency_sample: int = 30


@dataclass
class Settings:
    title: str = "课程知识库溯源问答与前置知识导航系统"
    host: str = "127.0.0.1"
    port: int = 8000
    base_dir: Path = BASE_DIR
    data_dir: Path = BASE_DIR / "data"
    seed_dir: Path = BASE_DIR / "data" / "seed"
    web_dir: Path = BASE_DIR / "web"
    db_path: Path = BASE_DIR / "data" / "app.db"
    # 每个注册用户的云空间额度（字节）：按上传的原始文件累计大小计，游客为 0。
    quota_bytes: int = 100 * 1024 * 1024
    llm: LLMSettings = field(default_factory=LLMSettings)
    embedding: EmbeddingSettings = field(default_factory=EmbeddingSettings)
    retrieval: RetrievalSettings = field(default_factory=RetrievalSettings)
    qa: QASettings = field(default_factory=QASettings)
    evaluation: EvalSettings = field(default_factory=EvalSettings)


_settings: Optional[Settings] = None


def load_settings(config_path: Optional[Path] = None, reload: bool = False) -> Settings:
    """加载配置（带进程内缓存）。"""
    global _settings
    if _settings is not None and not reload:
        return _settings

    _load_dotenv(BASE_DIR / ".env")
    cfg_path = config_path or (BASE_DIR / "config.yaml")
    if not cfg_path.exists() and (_RESOURCE_DIR / "config.yaml").exists():
        cfg_path = _RESOURCE_DIR / "config.yaml"
    raw = _load_yaml(cfg_path)

    data_dir = BASE_DIR / str(_dig(raw, "paths", "data_dir", default="data"))
    seed_dir = _resolve_dir(
        BASE_DIR / str(_dig(raw, "paths", "seed_dir", default="data/seed")),
        str(_dig(raw, "paths", "seed_dir", default="data/seed")),
    )
    db_file = BASE_DIR / str(_dig(raw, "paths", "db_file", default="data/app.db"))
    web_dir = _resolve_dir(BASE_DIR / "web", "web")
    quota_mb = _as_int(_env("QUOTA_MB", _dig(raw, "storage", "quota_mb", default=100)), 100)

    llm = LLMSettings(
        provider=str(_env("LLM_PROVIDER", _dig(raw, "llm", "provider", default="auto"))),
        base_url=str(_env("LLM_BASE_URL", _dig(raw, "llm", "base_url", default=LLMSettings.base_url))),
        api_key=str(_env("LLM_API_KEY", _dig(raw, "llm", "api_key", default="")) or ""),
        model=str(_env("LLM_MODEL", _dig(raw, "llm", "model", default=LLMSettings.model))),
        temperature=_as_float(_env("LLM_TEMPERATURE", _dig(raw, "llm", "temperature", default=0.2)), 0.2),
        max_tokens=_as_int(_env("LLM_MAX_TOKENS", _dig(raw, "llm", "max_tokens", default=1024)), 1024),
        timeout=_as_int(_env("LLM_TIMEOUT", _dig(raw, "llm", "timeout", default=60)), 60),
    )

    embedding = EmbeddingSettings(
        provider=str(_env("EMBED_PROVIDER", _dig(raw, "embedding", "provider", default="auto"))),
        base_url=str(_env("EMBED_BASE_URL", _dig(raw, "embedding", "base_url", default=EmbeddingSettings.base_url))),
        api_key=str(_env("EMBED_API_KEY", _dig(raw, "embedding", "api_key", default="")) or ""),
        model=str(_env("EMBED_MODEL", _dig(raw, "embedding", "model", default=EmbeddingSettings.model))),
        dim=_as_int(_env("EMBED_DIM", _dig(raw, "embedding", "dim", default=512)), 512),
        batch_size=_as_int(_dig(raw, "embedding", "batch_size", default=32), 32),
    )

    retrieval = RetrievalSettings(
        vector_top_k=_as_int(_dig(raw, "retrieval", "vector_top_k", default=20), 20),
        keyword_top_k=_as_int(_dig(raw, "retrieval", "keyword_top_k", default=20), 20),
        final_top_n=_as_int(_dig(raw, "retrieval", "final_top_n", default=6), 6),
        rrf_k=_as_int(_dig(raw, "retrieval", "rrf_k", default=60), 60),
        rerank=_as_bool(_dig(raw, "retrieval", "rerank", default=False)),
        rerank_base_url=str(_dig(raw, "retrieval", "rerank_base_url", default="")),
        rerank_model=str(_dig(raw, "retrieval", "rerank_model", default="")),
    )

    qa = QASettings(
        max_context_paragraphs=_as_int(_dig(raw, "qa", "max_context_paragraphs", default=6), 6),
        max_citations=_as_int(_dig(raw, "qa", "max_citations", default=5), 5),
        max_prerequisite_cards=_as_int(_dig(raw, "qa", "max_prerequisite_cards", default=4), 4),
        min_citation_score=_as_float(_dig(raw, "qa", "min_citation_score", default=0.15), 0.15),
    )

    evaluation = EvalSettings(
        latency_sample=_as_int(_dig(raw, "eval", "latency_sample", default=30), 30),
    )

    _settings = Settings(
        title=str(_dig(raw, "app", "title", default=Settings.title)),
        host=str(_env("HOST", _dig(raw, "app", "host", default="127.0.0.1"))),
        port=_as_int(_env("PORT", _dig(raw, "app", "port", default=8000)), 8000),
        data_dir=data_dir,
        seed_dir=seed_dir,
        web_dir=web_dir,
        db_path=db_file,
        quota_bytes=quota_mb * 1024 * 1024,
        llm=llm,
        embedding=embedding,
        retrieval=retrieval,
        qa=qa,
        evaluation=evaluation,
    )
    return _settings


def get_settings() -> Settings:
    return load_settings()
