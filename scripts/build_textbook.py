"""由知识点数据生成「可导入的教材 Markdown」。

生成规则
--------
* 按 书 → 章 → 节 组织标题，便于解析与引用；
* 每个知识点前插入 ``<!--kp:ID-->`` 标记，导入时自动建立「知识点 ↔ 段落」映射；
* 含公式的知识点单独成段（导入时标记为公式区，不参与文本检索）；
* 每 N 个段落插入 ``<!--page:K-->`` 分页标记，形成可引用的页码。

用法：python scripts/build_textbook.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SEED = ROOT / "data" / "seed"
PARAS_PER_PAGE = 3


def _load_kps() -> List[Dict]:
    with (SEED / "knowledge_points.json").open("r", encoding="utf-8") as fh:
        return json.load(fh)


def build_book(book: str, kps: List[Dict], start_page: int = 1) -> str:
    lines: List[str] = [f"# {book}", ""]
    page = start_page
    para_count = 0

    def new_page() -> None:
        nonlocal page, para_count
        if para_count:
            page += 1
            para_count = 0
        lines.append(f"<!--page:{page}-->")

    new_page()
    current_chapter = None
    current_section = None

    for kp in kps:
        chapter = kp.get("chapter", "")
        section = kp.get("section", "")
        if chapter and chapter != current_chapter:
            current_chapter = chapter
            lines.append(f"# {chapter}")
            lines.append("")
            para_count += 1
            if para_count >= PARAS_PER_PAGE:
                new_page()
        if section and section != current_section:
            current_section = section
            lines.append(f"## {section}")
            lines.append("")
            para_count += 1
            if para_count >= PARAS_PER_PAGE:
                new_page()

        # 知识点标记 + 定义段
        lines.append(f"<!--kp:{kp['id']}-->")
        body = f"{kp.get('name', '')}：{kp.get('definition', '')}"
        explanation = kp.get("explanation", "")
        if explanation:
            body += explanation
        if not body.endswith(("。", "！", "？", ".", "!", "?")):
            body += "。"
        lines.append(body)
        lines.append("")
        para_count += 1
        if para_count >= PARAS_PER_PAGE:
            new_page()

        formula = kp.get("formula", "")
        if formula:
            lines.append(formula)
            lines.append("")
            para_count += 1
            if para_count >= PARAS_PER_PAGE:
                new_page()

    return "\n".join(lines) + "\n"


def main() -> None:
    kps = _load_kps()
    books: Dict[str, List[Dict]] = {}
    order: List[str] = []
    for kp in kps:
        book = kp.get("book", "未分册")
        if book not in books:
            books[book] = []
            order.append(book)
        books[book].append(kp)

    page_cursor = 1
    for idx, book in enumerate(order, start=1):
        content = build_book(book, books[book], start_page=page_cursor)
        page_cursor += content.count("<!--page:")
        filename = f"textbook_physics_b{idx}.md" if "第一册" in book or "必修一" in book else f"textbook_physics_b{idx}.md"
        out = SEED / filename
        out.write_text(content, encoding="utf-8")
        print(f"生成 {out.name}：{len(books[book])} 个知识点，{content.count('<!--page:')} 页")


if __name__ == "__main__":
    main()
