"""资料解析：把 PDF / PPTX / TXT / Markdown 解析为「页 → 段落」。

解析产物保留三项关键定位信息，供引用溯源使用：
1. 页码 ``page_no``；
2. 段落在该页内的字符偏移 ``char_start / char_end``；
3. 公式标记 ``is_formula``（公式区域不参与文本检索，避免乱码污染召回）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from ..text import is_formula, normalize_ws

PAGE_MARKER = re.compile(r"<!--\s*page\s*:\s*(\d+)\s*-->", re.IGNORECASE)
KP_MARKER = re.compile(r"<!--\s*kp\s*:\s*([^>]+?)\s*-->", re.IGNORECASE)
INLINE_KP = re.compile(r"\[kp:\s*([^\]]+?)\s*\]")
HEADING_MD = re.compile(r"^(#{1,6})\s+(.*)$")
HEADING_CN = re.compile(r"^(第[一二三四五六七八九十百]+[章节讲]|[0-9]+(\.[0-9]+){0,3}\s)")
SENT_END = "。！？!?；;：:”\"')）】."


@dataclass
class ParsedPage:
    page_no: int
    text: str
    unit_per_line: bool = False   # True 表示每行即一个段落（PPT 幻灯片，避免项目符号被误合并）


@dataclass
class ParsedParagraph:
    page_no: int
    para_no: int          # 页内段落序号（从 1 开始）
    order_no: int         # 全文顺序（从 1 开始）
    char_start: int       # 在该页文本中的起始偏移
    char_end: int
    text: str
    is_formula: bool = False
    heading: Optional[str] = None
    kp_ids: List[str] = field(default_factory=list)


@dataclass
class ParsedDocument:
    name: str
    doc_type: str
    pages: List[ParsedPage] = field(default_factory=list)
    paragraphs: List[ParsedParagraph] = field(default_factory=list)
    status: str = "ready"
    error: Optional[str] = None


# --------------------------------------------------------------------------
# 各格式 → 页文本
# --------------------------------------------------------------------------
def _pages_from_pdf(path: Path) -> List[ParsedPage]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages: List[ParsedPage] = []
    for idx, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        pages.append(ParsedPage(page_no=idx, text=normalize_ws(text)))
    return pages


_A_TAG = "{http://schemas.openxmlformats.org/drawingml/2006/main}t"


def _pptx_chart_lines(chart) -> List[str]:
    """图表 → 类别/数值文本（形如「速度 v1 v2」）。"""
    lines: List[str] = []
    try:
        cats = [str(c) for c in chart.plots[0].categories]
    except Exception:
        cats = []
    for series in chart.series:
        try:
            values = list(series.values)
        except Exception:
            values = []
        name = str(getattr(series, "name", "") or "").strip()
        if cats and values:
            body = "，".join(f"{c} {v}" for c, v in zip(cats, values))
        else:
            body = "，".join(str(v) for v in values)
        if name or body:
            lines.append(f"{name} {body}".strip())
    return lines


def _pptx_xml_texts(shape) -> List[str]:
    """从形状底层 XML 兜底提取文本，覆盖 SmartArt / 图示等非文本框架对象。"""
    try:
        element = shape._element
    except Exception:
        return []
    return [node.text.strip() for node in element.iter(_A_TAG) if node.text and node.text.strip()]


def _pptx_diagram_texts(slide) -> List[str]:
    """SmartArt 正文存放于独立的 diagramData 部件，按关系反查并提取文本。"""
    out: List[str] = []
    try:
        rels = list(slide.part.rels.values())
    except Exception:
        return out
    for rel in rels:
        if "diagramData" not in (getattr(rel, "reltype", "") or ""):
            continue
        try:
            blob = rel.target_part.blob.decode("utf-8", "ignore")
        except Exception:
            continue
        out.extend(re.findall(r"<a:t>(.*?)</a:t>", blob))
    return [t.strip() for t in out if t.strip()]


def _pptx_shape_lines(shape) -> List[str]:
    """递归提取单个形状中的文本行：文本框架 / 表格 / 图表 / 组合 / SmartArt。"""
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    if getattr(shape, "shape_type", None) == MSO_SHAPE_TYPE.GROUP:
        lines: List[str] = []
        for child in shape.shapes:
            lines.extend(_pptx_shape_lines(child))
        return lines

    lines = []
    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        for para in shape.text_frame.paragraphs:
            line = "".join(run.text for run in para.runs).strip() or (para.text or "").strip()
            if line:
                lines.append(line)
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append(" | ".join(cells))
    if getattr(shape, "has_chart", False) and shape.has_chart:
        lines.extend(_pptx_chart_lines(shape.chart))
    if not lines:
        lines.extend(_pptx_xml_texts(shape))
    return lines


def _pptx_notes_lines(slide) -> List[str]:
    """演讲者备注：PPT 的讲解正文常写在这里，此前被完全忽略。"""
    try:
        if not slide.has_notes_slide:
            return []
        frame = slide.notes_slide.notes_text_frame
    except Exception:
        return []
    lines: List[str] = []
    for para in (frame.paragraphs if frame is not None else []):
        line = (para.text or "").strip()
        if line:
            lines.append(f"备注：{line}")
    return lines


def _pages_from_pptx(path: Path) -> List[ParsedPage]:
    from pptx import Presentation

    prs = Presentation(str(path))
    pages: List[ParsedPage] = []
    for idx, slide in enumerate(prs.slides, start=1):
        chunks: List[str] = []
        for shape in slide.shapes:
            chunks.extend(_pptx_shape_lines(shape))
        chunks.extend(_pptx_diagram_texts(slide))
        chunks.extend(_pptx_notes_lines(slide))
        # unit_per_line=True：PPT 每个项目符号各自成段，避免多行合并导致公式误判
        pages.append(ParsedPage(page_no=idx, text=normalize_ws("\n".join(chunks)), unit_per_line=True))
    return pages


def _pages_from_text(path: Path) -> List[ParsedPage]:
    raw = path.read_text(encoding="utf-8", errors="ignore").replace("\r\n", "\n").replace("\r", "\n")
    if PAGE_MARKER.search(raw) or "\f" in raw:
        # 显式分页标记优先
        if PAGE_MARKER.search(raw):
            parts = PAGE_MARKER.split(raw)
            pages: List[ParsedPage] = []
            # parts = [前言, 页码1, 内容1, 页码2, 内容2, ...]
            for i in range(1, len(parts), 2):
                page_no = int(parts[i])
                content = parts[i + 1] if i + 1 < len(parts) else ""
                pages.append(ParsedPage(page_no=page_no, text=normalize_ws(content)))
            if pages:
                return pages
        segments = raw.split("\f")
        return [ParsedPage(page_no=i, text=normalize_ws(s)) for i, s in enumerate(segments, start=1)]
    # 无分页标记：按约 1200 字符模拟分页，保证仍有页码可用于引用
    body = normalize_ws(raw)
    size = 1200
    pages = []
    for i in range(0, max(1, len(body)), size):
        pages.append(ParsedPage(page_no=len(pages) + 1, text=body[i : i + size]))
    return pages or [ParsedPage(page_no=1, text=body)]


# --------------------------------------------------------------------------
# 页文本 → 段落
# --------------------------------------------------------------------------
def _extract_kp_ids(line: str) -> List[str]:
    ids: List[str] = []
    for match in INLINE_KP.finditer(line):
        ids.extend(part.strip() for part in match.group(1).split(",") if part.strip())
    return ids


def _split_paragraphs(pages: List[ParsedPage]) -> List[ParsedParagraph]:
    paragraphs: List[ParsedParagraph] = []
    order = 0
    for page in pages:
        text = page.text or ""
        pending_kp: List[str] = []
        buffer = ""
        buffer_start = 0
        heading: Optional[str] = None
        para_no = 0

        def flush(end_pos: int) -> None:
            nonlocal buffer, buffer_start, para_no, pending_kp
            body = normalize_ws(buffer)
            if not body:
                buffer = ""
                return
            kp_ids = list(dict.fromkeys(pending_kp))
            pending_kp = []
            para_no += 1
            paragraphs.append(
                ParsedParagraph(
                    page_no=page.page_no,
                    para_no=para_no,
                    order_no=order,
                    char_start=buffer_start,
                    char_end=end_pos,
                    text=body,
                    is_formula=is_formula(body),
                    heading=heading,
                    kp_ids=kp_ids,
                )
            )
            buffer = ""

        cursor = 0
        for raw_line in text.split("\n"):
            line_start = cursor
            cursor += len(raw_line) + 1  # +1 为换行符
            line = raw_line.strip()
            if not line:
                if buffer:
                    flush(line_start)
                continue

            # 知识点标记行（作用于其后的段落）
            kp_line = KP_MARKER.fullmatch(line)
            if kp_line:
                pending_kp.extend(part.strip() for part in kp_line.group(1).split(",") if part.strip())
                continue

            inline_ids = _extract_kp_ids(line)
            line_wo_kp = INLINE_KP.sub("", line).strip()

            # 标题行：单独成段
            md = HEADING_MD.match(line_wo_kp)
            if md:
                if buffer:
                    flush(line_start)
                heading = md.group(2).strip()
                pending_kp.extend(inline_ids)
                buffer_start = line_start
                order += 1
                para_no += 1
                paragraphs.append(
                    ParsedParagraph(
                        page_no=page.page_no,
                        para_no=para_no,
                        order_no=order,
                        char_start=line_start,
                        char_end=line_start + len(raw_line),
                        text=heading,
                        is_formula=False,
                        heading=heading,
                        kp_ids=list(dict.fromkeys(pending_kp)),
                    )
                )
                pending_kp = []
                continue

            if HEADING_CN.match(line_wo_kp) and len(line_wo_kp) <= 40:
                if buffer:
                    flush(line_start)
                heading = line_wo_kp
                pending_kp.extend(inline_ids)
                order += 1
                para_no += 1
                paragraphs.append(
                    ParsedParagraph(
                        page_no=page.page_no,
                        para_no=para_no,
                        order_no=order,
                        char_start=line_start,
                        char_end=line_start + len(raw_line),
                        text=heading,
                        is_formula=False,
                        heading=heading,
                        kp_ids=list(dict.fromkeys(pending_kp)),
                    )
                )
                pending_kp = []
                continue

            if inline_ids:
                pending_kp.extend(inline_ids)

            if not buffer:
                buffer_start = line_start
            buffer += line_wo_kp
            # PPT 每行独立成段；文本/PDF 则以句末标点收尾（处理 PDF 折行）
            if page.unit_per_line or line_wo_kp.endswith(tuple(SENT_END)) or is_formula(line_wo_kp):
                flush(line_start + len(raw_line))

        if buffer:
            flush(len(text))
    for number, paragraph in enumerate(paragraphs, 1):
        paragraph.order_no = number
    return paragraphs


# --------------------------------------------------------------------------
# 对外接口
# --------------------------------------------------------------------------
def detect_doc_type(path: Path) -> str:
    suffix = path.suffix.lower().lstrip(".")
    if suffix == "markdown":
        return "md"
    return suffix or "txt"


def parse_file(path: Path) -> ParsedDocument:
    path = Path(path)
    doc_type = detect_doc_type(path)
    name = path.stem
    try:
        if doc_type == "pdf":
            pages = _pages_from_pdf(path)
        elif doc_type == "pptx":
            pages = _pages_from_pptx(path)
        elif doc_type in {"txt", "md", "markdown", "text"}:
            pages = _pages_from_text(path)
        else:
            raise ValueError(f"不支持的文件类型：{path.suffix}")
        doc = ParsedDocument(name=name, doc_type=doc_type, pages=pages)
        doc.paragraphs = _split_paragraphs(pages)
        if not doc.paragraphs:
            doc.status = "empty"
            doc.error = "未解析出任何正文段落"
        return doc
    except Exception as exc:  # 解析失败进入待处理列表，不静默丢弃
        return ParsedDocument(name=name, doc_type=doc_type, status="failed", error=str(exc))
