"""从导入的正文段落中自动抽取知识点与前置依赖。

策略（两者结合）：
* 配置了大模型（provider=openai 且有 Key）→ 用 LLM 抽取，任一环节失败自动回退离线规则；
* 否则使用离线规则：标题层级 + 定义句式 + 引号术语，按「同段落共现 / 章节顺序」推断前置依赖。

抽取结果写回 knowledge_points / dependencies / kp_paragraph_map，
使「上传资料 → 自动生成知识点与依赖图」闭环成立。
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ..text import is_formula, normalize_ws, truncate
from .parser import ParsedParagraph

# 定义句式：「…叫做/称为/称作/定义为 X」
DEF_PATTERNS = [
    re.compile(r"叫做\s*[“\"']([^”\"']{2,16})[”\"']"),
    re.compile(r"称为\s*[“\"']([^”\"']{2,16})[”\"']"),
    re.compile(r"叫做\s*([\u4e00-\u9fffA-Za-z0-9]{2,8})"),
    re.compile(r"称为\s*([\u4e00-\u9fffA-Za-z0-9]{2,8})"),
    re.compile(r"称作\s*([\u4e00-\u9fffA-Za-z0-9]{2,8})"),
    re.compile(r"定义为\s*([\u4e00-\u9fffA-Za-z0-9]{2,8})"),
    re.compile(r"([\u4e00-\u9fffA-Za-z0-9]{2,8})\s*是指"),
    # 「速度 v = Δx/Δt」这类术语 + 变量记法
    re.compile(r"([\u4e00-\u9fff]{2,6})\s+[a-zA-Zα-ωΑ-Ω]\s*="),
]
_QUOTED = re.compile(r"[“\"『「]([^”\"』」]{2,16})[”\"』」]")
_NUM_PREFIX = re.compile(r"^(第[一二三四五六七八九十百零0-9]+[章节讲篇]|[0-9]+(\.[0-9]+){0,3})[\s、.．]*")
_SPLIT = re.compile(r"[\s、,，:：;；/\\|·\-—–~（）()\[\]【】{}<>“”\"']+")

STOP_TERMS = {
    "本章", "目录", "小结", "习题", "复习", "前言", "绪论", "引言", "概述", "总结",
    "目标", "重点", "难点", "思考", "练习", "作业", "课堂", "导学", "正文", "备注",
    "contents", "chapter", "section", "outline", "summary", "note",
}

MAX_TERM_LEN = 16
MAX_KP_PER_DOC = 300


def _kp_id(name: str) -> str:
    """按知识点名称生成稳定 ID，重复导入 / 多文件共现时自动去重。"""
    digest = hashlib.md5(normalize_ws(name).lower().encode("utf-8")).hexdigest()
    return "KP-" + digest[:8].upper()


def _valid_term(term: str) -> bool:
    term = (term or "").strip()
    if not (2 <= len(term) <= MAX_TERM_LEN):
        return False
    if term in STOP_TERMS or term.lower() in STOP_TERMS:
        return False
    if re.fullmatch(r"[0-9.]+", term):
        return False
    if not re.search(r"[\u4e00-\u9fffA-Za-z]", term):
        return False
    return not is_formula(term)


def _clean(term: str) -> str:
    return _SPLIT.split(term or "")[0].strip("的（(【[") if term else ""


def _heading_terms(heading: str) -> List[str]:
    """标题 → 术语：去掉编号后按分隔符切分（如「1.1 质点 参考系」→ 质点 / 参考系）。"""
    body = _NUM_PREFIX.sub("", (heading or "").strip())
    return [t for t in (_clean(p) for p in _SPLIT.split(body)) if _valid_term(t)]


def _definition_terms(text: str) -> List[str]:
    out: List[str] = []
    for pat in DEF_PATTERNS:
        for match in pat.finditer(text or ""):
            term = _clean(match.group(1))
            if _valid_term(term) and term not in out:
                out.append(term)
    return out


def _quoted_terms(text: str) -> List[str]:
    return [t for t in (_clean(m) for m in _QUOTED.findall(text or "")) if _valid_term(t)]


@dataclass
class ExtractionResult:
    knowledge_points: List[Dict] = field(default_factory=list)
    dependencies: List[Dict] = field(default_factory=list)
    mappings: List[Dict] = field(default_factory=list)   # {"kp_id","para_order_no","confidence"}
    source: str = "rule"
    error: Optional[str] = None


# --------------------------------------------------------------------------
# 离线规则抽取
# --------------------------------------------------------------------------
def _extract_rule(paragraphs: List[ParsedParagraph], doc_name: str) -> ExtractionResult:
    order: List[str] = []
    meta: Dict[str, Dict] = {}
    def_para: Dict[str, int] = {}
    section = ""

    def add(name: str, definition: str, para_no: int, prefer_def: bool = False) -> Optional[str]:
        name = normalize_ws(name)
        if not _valid_term(name):
            return None
        kid = _kp_id(name)
        if kid not in meta:
            if len(order) >= MAX_KP_PER_DOC:
                return None
            meta[kid] = {
                "id": kid, "name": name, "definition": definition, "chapter": section,
                "section": section, "difficulty": 3, "book": doc_name, "keywords": [name],
            }
            order.append(kid)
            def_para[kid] = para_no
        elif prefer_def and not meta[kid]["definition"]:
            meta[kid]["definition"] = definition
        return kid

    for para in paragraphs:
        if para.heading:
            section = para.heading
        text = para.text or ""
        para_no = para.order_no
        # 1) 标题型：标题中出现的术语
        for term in _heading_terms(para.heading or ""):
            add(term, "", para_no)
        # 2) 定义型：「…叫做 X」等
        definition = truncate(text, 160)
        for term in _definition_terms(text):
            add(term, definition, para_no, prefer_def=True)
        # 3) 引号术语
        for term in _quoted_terms(text):
            add(term, "", para_no)

    if not meta:
        return ExtractionResult(source="rule")

    rank = {kid: i for i, kid in enumerate(order)}
    name_to_id = {meta[kid]["name"]: kid for kid in order}
    edges: Dict[Tuple[str, str], Dict] = {}

    def add_edge(a: str, b: str, strength: int, note: str) -> None:
        if a == b or a not in meta or b not in meta:
            return
        key = (a, b)
        if key in edges:
            if strength > edges[key]["strength"]:
                edges[key].update(strength=strength, note=note)
            return
        edges[key] = {"from": a, "to": b, "strength": strength, "note": note}

    # 同段落共现：段落中多个知识点按出现先后连成链
    for para in paragraphs:
        text = para.text or ""
        present = sorted({kid for name, kid in name_to_id.items() if name in text}, key=lambda k: rank[k])
        for a, b in zip(present, present[1:]):
            add_edge(a, b, 2, "同段落共现")

    # 章节顺序：同一章节内按定义先后连边（补足无共现的相邻知识点）
    by_section: Dict[str, List[str]] = {}
    for kid in order:
        by_section.setdefault(meta[kid]["section"] or "", []).append(kid)
    for kids in by_section.values():
        for a, b in zip(kids, kids[1:]):
            add_edge(a, b, 1, "章节顺序")

    mappings = [
        {"kp_id": kid, "para_order_no": def_para[kid], "confidence": 0.9}
        for kid in order
        if def_para.get(kid)
    ]
    return ExtractionResult(
        knowledge_points=[meta[kid] for kid in order],
        dependencies=list(edges.values()),
        mappings=mappings,
        source="rule",
    )


# --------------------------------------------------------------------------
# 大模型抽取（有 Key 时优先）
# --------------------------------------------------------------------------
_LLM_SYSTEM = (
    "你是一名课程知识库构建助手。请从老师提供的教材/课件片段中抽取知识点，"
    "并给出知识点之间的前置依赖（A 是 B 的前置知识）。只输出 JSON，不要解释。"
    '格式：{"knowledge_points":[{"name":"","definition":"","keywords":[]}],'
    '"dependencies":[{"from":"","to":""}]}'
)


def _batches(paragraphs: List[ParsedParagraph], max_chars: int = 4000) -> List[List[ParsedParagraph]]:
    batches: List[List[ParsedParagraph]] = []
    current: List[ParsedParagraph] = []
    size = 0
    for para in paragraphs:
        text = para.text or ""
        if current and size + len(text) > max_chars:
            batches.append(current)
            current, size = [], 0
        current.append(para)
        size += len(text)
    if current:
        batches.append(current)
    return batches


def _parse_json(raw: str) -> Optional[Dict]:
    if not raw:
        return None
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _extract_llm(paragraphs: List[ParsedParagraph], doc_name: str) -> Optional[ExtractionResult]:
    try:
        from ..providers.llm import get_llm_provider
    except Exception:
        return None
    provider = get_llm_provider()
    if not provider.available:
        return None

    batches = _batches(paragraphs)
    if not batches:
        return None

    order: List[str] = []
    meta: Dict[str, Dict] = {}
    edges: Dict[Tuple[str, str], Dict] = {}
    try:
        for batch in batches:
            body = "\n".join(f"- {p.text}" for p in batch if (p.text or "").strip())
            if not body:
                continue
            raw = provider.chat(
                [{"role": "system", "content": _LLM_SYSTEM},
                 {"role": "user", "content": f"资料名：{doc_name}\n正文：\n{body}"}],
                temperature=0.0,
            )
            data = _parse_json(raw)
            if not data:
                continue
            for item in data.get("knowledge_points") or []:
                name = normalize_ws(str(item.get("name", "")))
                if not _valid_term(name):
                    continue
                kid = _kp_id(name)
                keywords = item.get("keywords") or [name]
                if not isinstance(keywords, list):
                    keywords = [str(keywords)]
                if kid not in meta:
                    meta[kid] = {
                        "id": kid, "name": name,
                        "definition": truncate(str(item.get("definition", "")), 200),
                        "chapter": str(item.get("chapter", "")), "section": str(item.get("section", "")),
                        "difficulty": 3, "book": doc_name, "keywords": keywords,
                    }
                    order.append(kid)
                elif not meta[kid]["definition"]:
                    meta[kid]["definition"] = truncate(str(item.get("definition", "")), 200)
            for edge in data.get("dependencies") or []:
                a = _kp_id(normalize_ws(str(edge.get("from", ""))))
                b = _kp_id(normalize_ws(str(edge.get("to", ""))))
                if a == b or a not in meta or b not in meta:
                    continue
                edges[(a, b)] = {"from": a, "to": b, "strength": 2, "note": "大模型抽取"}
    except Exception:  # 任一批次失败即整体回退离线规则
        return None

    if not meta:
        return None

    mappings: List[Dict] = []
    for kid in order:
        name = meta[kid]["name"]
        for para in paragraphs:
            if name in (para.text or ""):
                mappings.append({"kp_id": kid, "para_order_no": para.order_no, "confidence": 0.8})
                break
    return ExtractionResult(
        knowledge_points=[meta[kid] for kid in order],
        dependencies=list(edges.values()),
        mappings=mappings,
        source="llm",
    )


def extract_knowledge(
    paragraphs: List[ParsedParagraph],
    doc_name: str = "",
    use_llm: bool = True,
) -> ExtractionResult:
    """自动抽取入口：优先大模型，失败或未配置时回退离线规则。"""
    paragraphs = [p for p in paragraphs if (p.text or "").strip()]
    if not paragraphs:
        return ExtractionResult(source="empty")
    if use_llm:
        result = _extract_llm(paragraphs, doc_name)
        if result and result.knowledge_points:
            return result
    return _extract_rule(paragraphs, doc_name)
