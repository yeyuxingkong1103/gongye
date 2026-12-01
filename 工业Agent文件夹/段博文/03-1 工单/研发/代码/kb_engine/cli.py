# -*- coding: utf-8 -*-
"""命令行入口：`python -m kb_engine.cli run` 执行全量知识工程流水线。"""
import argparse
import json

from .pipeline import KnowledgePipeline


def main() -> None:
    """解析命令并执行。"""
    parser = argparse.ArgumentParser(description="工业多模态知识工程平台（03-1）")
    parser.add_argument("command", nargs="?", default="run", choices=["run"])
    args = parser.parse_args()
    if args.command == "run":
        summary = KnowledgePipeline().run()
        print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
