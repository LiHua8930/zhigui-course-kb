"""命令行入口：启动服务 / 装载种子数据 / 导入资料 / 运行评测。

用法：
    python run.py serve                 # 启动 Web 服务（默认 http://127.0.0.1:8000）
    python run.py seed [--force]        # 装载种子数据
    python run.py import <文件或目录>    # 导入资料（支持 pdf/pptx/txt/md）
    python run.py eval [--limit N]      # 运行效果评测并输出报告
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    from app.config import get_settings

    settings = get_settings()
    host = args.host or settings.host
    port = args.port or settings.port
    print(f"服务启动： http://{host}:{port}")
    uvicorn.run("app.main:app", host=host, port=port, reload=args.reload)


def cmd_seed(args: argparse.Namespace) -> None:
    from app.seed import seed_all

    result = seed_all(force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_import(args: argparse.Namespace) -> None:
    from app.ingest import import_directory, import_document
    from app.retrieval import invalidate

    results = []
    for raw in args.paths:
        path = Path(raw)
        if path.is_dir():
            results.extend(import_directory(path))
        else:
            results.append(import_document(path))
    invalidate()
    print(json.dumps(results, ensure_ascii=False, indent=2))


def cmd_eval(args: argparse.Namespace) -> None:
    from app.config import get_settings
    from app.evaluation import evaluate
    from app.seed import ensure_seeded, load_test_questions

    ensure_seeded()
    settings = get_settings()
    questions = load_test_questions(settings.seed_dir)
    if args.limit:
        questions = questions[: args.limit]
    if not questions:
        print("未找到测试题（data/seed/test_questions.json）")
        return
    report = evaluate(questions, latency_sample=args.latency_sample)
    out = settings.data_dir / "eval_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {k: v for k, v in report.items() if k != "per_question"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n完整报告已写入：{out}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="课程知识库溯源问答与前置知识导航系统")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="启动 Web 服务")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.add_argument("--reload", action="store_true")
    p_serve.set_defaults(func=cmd_serve)

    p_seed = sub.add_parser("seed", help="装载种子数据")
    p_seed.add_argument("--force", action="store_true", help="强制重新导入教材")
    p_seed.set_defaults(func=cmd_seed)

    p_import = sub.add_parser("import", help="导入资料")
    p_import.add_argument("paths", nargs="+")
    p_import.set_defaults(func=cmd_import)

    p_eval = sub.add_parser("eval", help="运行效果评测")
    p_eval.add_argument("--limit", type=int, default=None)
    p_eval.add_argument("--latency-sample", type=int, default=30)
    p_eval.set_defaults(func=cmd_eval)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
