# -*- coding: utf-8 -*-
"""
建库脚本：把 8 大目录 17 份 Markdown 建成 HNSW 向量索引
====================================================
用法：
    python scripts/build_index.py            # 有缓存则复用
    python scripts/build_index.py --rebuild  # 强制重建

输出：
    data/index/hnsw.index    faiss HNSW 索引
    data/index/chunks.jsonl  切片元数据
    data/index/meta.json     索引元信息
"""
import argparse
import json
import sys
from pathlib import Path

# 允许以 `python scripts/build_index.py` 直接运行时找到 src 包
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.mvp_rag.pipeline import MvpPipeline  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="构建 MVP 知识库向量索引")
    parser.add_argument("--rebuild", action="store_true", help="强制重建索引")
    args = parser.parse_args()

    pipeline = MvpPipeline()
    stats = pipeline.build_index(rebuild=args.rebuild)
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    # 抽样演示一次检索，确认索引可用
    demo = pipeline.query("电机轴承温度过高怎么办")
    print("\n[示例检索] 电机轴承温度过高怎么办")
    for hit in demo.hits:
        print("  - %.3f  %s#%d  %d 字" % (hit.score, hit.chunk.source, hit.chunk.chunk_index, hit.chunk.char_len))


if __name__ == "__main__":
    main()
