# -*- coding: utf-8 -*-
"""离线评测入口：python run_eval.py

执行顺序：基线复现 → 增强链路 → 改写回归 → 注入拦截 → 缓存命中 → Badcase。
产物写入 data/output/，控制台只打印汇总指标。
"""
import asyncio
import json

from retrieval_engine.eval.runner import EvalRunner


def main() -> None:
    """运行全部离线评测。"""
    metrics = asyncio.run(EvalRunner().run_all())
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
