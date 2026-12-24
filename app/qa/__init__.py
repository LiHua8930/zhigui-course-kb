"""问答层：检索增强生成、引用溯源与前置知识提示。"""
from .generator import build_context, generate
from .service import ask, recent_logs

__all__ = ["build_context", "generate", "ask", "recent_logs"]
