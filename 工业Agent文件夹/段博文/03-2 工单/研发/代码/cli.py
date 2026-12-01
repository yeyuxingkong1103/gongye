# -*- coding: utf-8 -*-
"""命令行工具：不启服务也能检索、改写与跑评测。

用法：
    python cli.py query "行车一送就跳怎么处理"
    python cli.py rewrite "摇绝缘只有 0.3 兆欧"
    python cli.py eval
"""
import argparse
import asyncio
import json
import sys

from retrieval_engine.engine import DiagnosisEngine


def cmd_query(args) -> None:
    """执行一次完整诊断并打印结果。"""
    engine = DiagnosisEngine(use_cache=False)
    result = asyncio.run(engine.answer(args.text, topk=args.topk))
    print(result.answer)
    print("\n引用：")
    for cite in result.citations:
        print(f"  [{cite['rank']}] {cite['title']} · {cite['section']} "
              f"({cite['item_id'] or '-'}) score={cite['score']}")
    print(f"\n延迟 {result.latency_ms}ms · 上下文 {result.context_tokens} token · "
          f"合计 {result.total_tokens} token")


def cmd_rewrite(args) -> None:
    """只执行改写，观察黑话扩展结果。"""
    engine = DiagnosisEngine(use_cache=False)
    result = asyncio.run(engine.rewriter.rewrite(args.text))
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))


def cmd_eval(_args) -> None:
    """跑离线评测（等价于 python run_eval.py）。"""
    from retrieval_engine.eval.runner import EvalRunner
    print(json.dumps(asyncio.run(EvalRunner().run_all()), ensure_ascii=False, indent=2))


def main() -> int:
    """入口。"""
    parser = argparse.ArgumentParser(description="工业混合检索与诊断引擎 CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    query = sub.add_parser("query", help="诊断问答")
    query.add_argument("text")
    query.add_argument("--topk", type=int, default=3)
    query.set_defaults(func=cmd_query)
    rewrite = sub.add_parser("rewrite", help="黑话改写")
    rewrite.add_argument("text")
    rewrite.set_defaults(func=cmd_rewrite)
    evaluate = sub.add_parser("eval", help="离线评测")
    evaluate.set_defaults(func=cmd_eval)
    args = parser.parse_args()
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
