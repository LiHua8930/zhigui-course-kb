"""问答生成：把检索到的段落组织成「答案正文 + 引用编号」。

两条路线：
* 有可用大模型 → 受约束的检索增强生成（只依据资料作答，强制用 [编号] 标注来源）；
* 无大模型     → 抽取式兜底（直接摘取最相关段落关键句并附引用），保证离线可用。
"""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

from ..providers import get_llm_provider
from ..providers.llm import LLMError
from ..text import split_sentences, truncate

SYSTEM_PROMPT = (
    "你是一名课程学习助手，必须严格依据「参考资料」回答问题。"
    "要求：1) 每个关键结论后用 [编号] 标注出处，编号对应参考资料序号；"
    "2) 不得编造资料中不存在的页码、公式或结论；"
    "3) 若资料不足以回答，请直接说明「现有资料不足以回答该问题」，不要臆测；"
    "4) 语言简练，面向学生，可用一两句话点明所需前置知识。"
)

REF_PAT = re.compile(r"\[(\d{1,2})\]")


def build_context(candidates: List[Dict], max_n: int) -> Tuple[str, List[Dict]]:
    """把候选段落拼成带编号的上下文，返回 (上下文文本, 引用条目列表)。"""
    used = candidates[:max_n]
    lines: List[str] = []
    citations: List[Dict] = []
    for idx, cand in enumerate(used, start=1):
        source = f"《{cand.get('doc_name', cand['doc_id'])}》第{cand.get('page_no')}页"
        lines.append(f"[{idx}] ({source}) {cand['text']}")
        citations.append(
            {
                "index": idx,
                "paragraph_id": cand["paragraph_id"],
                "doc_id": cand["doc_id"],
                "doc_name": cand.get("doc_name", cand["doc_id"]),
                "page_no": cand.get("page_no"),
                "para_no": cand.get("para_no"),
                "char_start": cand.get("char_start"),
                "char_end": cand.get("char_end"),
                "text": cand["text"],
                "snippet": truncate(cand["text"], 90),
                "score": cand.get("score", 0.0),
            }
        )
    return "\n".join(lines), citations


def _parse_used_refs(answer: str, max_index: int) -> List[int]:
    refs: List[int] = []
    for match in REF_PAT.finditer(answer or ""):
        num = int(match.group(1))
        if 1 <= num <= max_index and num not in refs:
            refs.append(num)
    return refs


def generate(question: str, candidates: List[Dict], max_n: int) -> Dict:
    """生成答案。返回 dict：answer / used_refs / provider / warnings。"""
    context, citations = build_context(candidates, max_n)
    warnings: List[str] = []
    if not candidates:
        return {
            "answer": "现有资料不足以回答该问题（未检索到相关教材内容）。",
            "used_refs": [],
            "citations": citations,
            "provider": "none",
            "warnings": ["未检索到相关段落，建议先在「资料」页导入课程资料。"],
        }

    provider = get_llm_provider()
    if provider.available:
        try:
            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"参考资料：\n{context}\n\n问题：{question}\n\n请回答，并用 [编号] 标注来源。",
                },
            ]
            answer = provider.chat(messages).strip()
            used_refs = _parse_used_refs(answer, len(citations))
            if not used_refs:
                raise LLMError('回答缺少有效引用')
            return {
                "answer": answer,
                "used_refs": used_refs,
                "citations": citations,
                "provider": "openai",
                "warnings": warnings,
            }
        except LLMError as exc:
            warnings.append(f"大模型不可用，已降级为抽取式回答：{exc}")

    # 抽取式兜底
    answer, used_refs = _extractive_answer(question, citations)
    return {
        "answer": answer,
        "used_refs": used_refs,
        "citations": citations,
        "provider": "extractive",
        "warnings": warnings,
    }


def _extractive_answer(question: str, citations: List[Dict]) -> Tuple[str, List[int]]:
    """无大模型时的抽取式回答：取最相关段落中与问题最匹配的句子 + 引用。"""
    from ..text import keyword_overlap

    if not citations:
        return "现有资料不足以回答该问题。", []
    top = citations[0]['score']
    evidence = [c for c in citations[:3] if c['score'] >= top * 0.68]
    if evidence:
        return ('资料原文（离线摘录）：\n' + '\n'.join(f"{c['text']} [{c['index']}]" for c in evidence),
                [c['index'] for c in evidence])
    scored: List[Tuple[float, str, int]] = []
    for cit in citations:
        for sent in split_sentences(cit["text"]) or [cit["text"]]:
            if len(sent) < 6:
                continue
            scored.append((keyword_overlap(question, sent), sent, cit["index"]))
    scored.sort(key=lambda x: x[0], reverse=True)
    picked = []
    used: List[int] = []
    for overlap, sent, idx in scored:
        if idx in used and len(used) >= 2:
            continue
        picked.append(sent.rstrip("。") + f"[{idx}]")
        if idx not in used:
            used.append(idx)
        if len(picked) >= 3:
            break
    if not picked:
        return "现有资料不足以回答该问题。", []
    body = "；".join(picked) + "。"
    prefix = "根据教材相关内容（离线抽取式回答）："
    return prefix + body, sorted(used)
