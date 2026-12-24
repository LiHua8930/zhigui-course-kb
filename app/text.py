"""文本处理工具：中文分词（字符 n-gram）、公式识别、文本切分。"""
from __future__ import annotations

import hashlib
import re
from typing import Iterable, List

# 常见公式/符号特征：用于标记公式区域，避免污染召回
_FORMULA_CHARS = set("∫∑∏√≈≠≤≥±×÷·∂∇∞ΔθαβγμωΩ∑′″∠⊥∥⊙⊕→←↑↓⇒⇔∈∉⊂⊃∪∩∀∃°")
_FORMULA_PAT = re.compile(
    r"[=+\-*/^_]|\\frac|\\sqrt|\d+\s*[a-zA-Z]\s*[=+\-*/]|[A-Za-z]\s*[=+\-*/]\s*[A-Za-z0-9]"
)

_CJK = r"\u4e00-\u9fff"
_TOKEN_PAT = re.compile(rf"[a-zA-Z]+|\d+(?:\.\d+)?|[{_CJK}]")


def is_formula(text: str) -> bool:
    """粗略判断一段文本是否为公式区域。"""
    stripped = (text or "").strip()
    if not stripped:
        return False
    if any(ch in _FORMULA_CHARS for ch in stripped):
        return True
    # 含较多运算符且长度较短 → 视为公式
    symbols = sum(1 for ch in stripped if ch in "=+-*/^_()[]{}")
    if symbols >= 3 and len(stripped) <= 60:
        return True
    if _FORMULA_PAT.search(stripped) and len(stripped) <= 40:
        # 需要同时含等号或明显数学记号才判定，降低误伤
        if "=" in stripped or any(ch in stripped for ch in "∑√±≈≤≥"):
            return True
    return False


def tokenize(text: str) -> List[str]:
    """中英混合分词：英文按单词、数字按整体、中文按单字 + 双字组合。

    用于 BM25 关键词检索，对中文无需外部分词器也能取得可用的召回效果。
    """
    if not text:
        return []
    lowered = text.lower()
    units = _TOKEN_PAT.findall(lowered)
    tokens: List[str] = list(units)
    # 中文相邻两字组成双字词元（bigram），提升语义匹配
    cjk_seq: List[str] = []
    for unit in units:
        if len(unit) == 1 and "\u4e00" <= unit <= "\u9fff":
            cjk_seq.append(unit)
        else:
            cjk_seq = []
        if len(cjk_seq) >= 2:
            tokens.append(cjk_seq[-2] + cjk_seq[-1])
    return tokens


def hash_vector(text: str, dim: int = 512) -> List[float]:
    """确定性离线向量：字符/词元 n-gram 哈希到固定维度并做 L2 归一化。

    不依赖任何外部模型，用于无网络 / 无 API Key 时系统仍可运行。
    """
    vec = [0.0] * dim
    tokens = tokenize(text)
    if not tokens:
        return vec
    grams: List[str] = list(tokens)
    for i in range(len(tokens) - 1):
        grams.append(tokens[i] + tokens[i + 1])
    for gram in grams:
        h = hashlib.md5(gram.encode("utf-8")).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if h[4] % 2 == 0 else -1.0
        vec[idx] += sign
    # L2 归一化
    norm = sum(v * v for v in vec) ** 0.5
    if norm > 1e-9:
        vec = [v / norm for v in vec]
    return vec


def split_sentences(text: str) -> List[str]:
    """按中英文标点切句。"""
    if not text:
        return []
    parts = re.split(r"(?<=[。！？!?；;\n])", text)
    return [p.strip() for p in parts if p.strip()]


def truncate(text: str, limit: int = 120) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def normalize_ws(text: str) -> str:
    return re.sub(r"[ \t\u3000]+", " ", (text or "").replace("\r\n", "\n").replace("\r", "\n")).strip()


def keyword_overlap(query: str, text: str) -> float:
    """查询与文本的词元重叠率，用于候选替代重排。"""
    q = set(tokenize(query))
    if not q:
        return 0.0
    t = set(tokenize(text))
    return len(q & t) / len(q)


def iter_chunks(text: str, size: int = 400, overlap: int = 80) -> Iterable[str]:
    """长段落切块（按字符），保证 overlap 重叠。"""
    text = text or ""
    if len(text) <= size:
        yield text
        return
    start = 0
    step = max(1, size - overlap)
    while start < len(text):
        yield text[start : start + size]
        start += step
