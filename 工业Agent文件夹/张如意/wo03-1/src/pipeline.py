"""工单03-1 总装：盘点 -> 切块对比 -> 知识抽取 -> 图谱，产物全部落 wo03-1/data。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from graph import build_graph
from inventory import asset_inventory
from chunking import compare_chunking
from extraction import extract_entities

DEGRADATION = [
    "MinerU 未真跑：PDF/Word 解析无真实样例，本批知识库均为 Markdown，按原格式解析，标降级",
    "Qwen-VL/OCR 未真跑：电气图纸与跨页表格用确定性规则 + 原始表格结构保留模拟，标 MOCK/降级",
    "MySQL -> SQLite 资产台账；MongoDB -> JSON 中间产物；Redis -> JSON 快照（本机无真实服务）",
    "Milvus/Qdrant -> common.retrieval 内存索引 + hash 向量降级（无本地 embedding 模型）",
    "Neo4j 未连接：仅生成 MERGE Cypher 与统计，未在真实图库执行导入",
    "ERR04/KM1/QF2/IGBT/汇川 教学库计数为 0，母胎设定显式 MOCK",
]


def build_all() -> dict:
    inv = asset_inventory()
    comp = compare_chunking()
    ents = extract_entities()
    graph = build_graph(ents)
    return {
        "work_order": "工单03-1：工业多模态知识工程与产业知识资产构建",
        "asset_inventory": inv,
        "chunk_compare": comp,
        "entities": ents,
        "graph": graph,
        "degradation": DEGRADATION,
    }


if __name__ == "__main__":
    r = build_all()
    print("docs", r["asset_inventory"]["total_docs"])
    print("hit3", [(x["strategy"], x["hit3"]) for x in r["chunk_compare"]["compare_table"]])
    print("graph", r["graph"]["nodes"], r["graph"]["edges"])
