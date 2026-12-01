"""知识库构建总管线（工单03-1）。

流程：资产盘点 → 异步并发解析 → 三种分块(fixed/anchor/parent_child) → 向量化 → 向量库幂等写入 →
       五元组知识图谱抽取 → 产物落盘 + 快照。
所有写入带唯一资产 ID / Chunk ID + 版本号，支持增量更新与快照回滚。
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from industrial_diag.config import settings
from industrial_diag.kb.asset_inventory import run_inventory, upsert_ledger
from industrial_diag.kb.chunker import build_chunks
from industrial_diag.kb.embedder import get_embedder, reset_embedder
from industrial_diag.kb.graph import extract_triplets_from_cases, get_graph
from industrial_diag.kb.parser import parse_all_async, save_parsed
from industrial_diag.kb.vector_store import get_vector_store
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

STRATEGIES = ["fixed", "anchor", "parent_child"]


def _load_case_blocks(parsed: dict) -> list[dict]:
    """从解析产物中按案例分组抽取全文，供图谱抽取。

    关键：同一段文本必须同时包含「故障码 + 根因 + 措施 + 备件」，五元组才能完整抽取。
    50 案例库为内联列表（- **根本原因**：...），汇川案例库为标题段落（### 根本原因 \\n 内容），
    两种格式均按「案例」标题分组后拼接全文（含标题块），覆盖整个 故障库/ 目录。
    """
    out = []
    for rel, blocks in parsed.items():
        if "故障库" not in rel:
            continue
        groups: dict[str, list] = {}
        order: list[str] = []
        for b in blocks:
            case_key = ""
            for h in b.heading_path:
                if h.startswith("案例"):
                    case_key = h
            if not case_key:
                continue  # 跳过索引/目录/说明等非案例块
            if case_key not in groups:
                groups[case_key] = []
                order.append(case_key)
            groups[case_key].append(b)
        for key in order:
            bs = groups[key]
            text = "\n".join(b.content for b in bs)
            out.append({"section": key, "source_file": rel,
                        "text": text, "category": bs[0].category if bs else ""})
    return out


def build_for_strategy(strategy: str, parsed: dict) -> int:
    """对单个分块策略构建 chunk → 向量并写入向量库（按 strategy 打标，同一 collection 共存）。"""
    all_blocks = [b for blocks in parsed.values() for b in blocks]
    chunks = build_chunks(all_blocks, strategy=strategy)
    if not chunks:
        return 0
    texts = [c.text for c in chunks]
    embedder = get_embedder(corpus_texts=texts)
    vecs = embedder.embed(texts)
    chunk_dicts = [c.to_dict() for c in chunks]
    vs = get_vector_store()
    n = vs.upsert(chunk_dicts, vecs)
    # 写分块产物快照（供追溯/对比）
    out = settings.kb_dir / f"chunks_{strategy}.jsonl"
    with open(out, "w", encoding="utf-8") as f:
        for c in chunk_dicts:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    logger.info("策略 %s 构建完成：%d chunks → 向量库", strategy, n)
    return n


def build_graph_artifacts(parsed: dict) -> Path:
    cases = _load_case_blocks(parsed)
    triples = extract_triplets_from_cases(cases)
    g = get_graph()
    # 注入节点元数据
    for t in triples:
        g._add_node(t.head, _label_for(t.head), {"source": t.source})
        g._add_node(t.tail, _label_for(t.tail), {"source": t.source})
    g.add_triples(triples)
    cypher_path = g.export_cypher(settings.kb_dir / "graph_import.cypher")
    # 图谱统计
    stats = {"nodes": len(g.nodes), "rels": len(g.rels),
             "sample_query_ERR04": g.query_fault("ERR04")}
    (settings.kb_dir / "graph_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    return cypher_path


def _label_for(node_id: str) -> str:
    if node_id in ("变频器", "电机", "接触器", "PLC", "伺服", "编码器", "传感器", "断路器", "变压器", "交换机"):
        return "Device"
    if re.match(r"^(ERR\d{2}|SF|BF|F\d{5}|A\.\d{3}|OC|OV|UV|OL)$", node_id, re.I):
        return "FaultCode"
    return "Concept"


def build_all() -> dict:
    """一键构建全部知识库产物。"""
    t0 = time.perf_counter()
    reset_embedder()
    # 1. 资产盘点
    assets = run_inventory()
    # 2. 异步并发解析
    parsed, parse_stats = asyncio.run(parse_all_async(assets, concurrency=4))
    save_parsed(parsed, parse_stats)
    upsert_ledger(assets)
    # 3. 三种分块 + 向量化
    counts = {}
    for s in STRATEGIES:
        counts[s] = build_for_strategy(s, parsed)
    # 4. 知识图谱
    build_graph_artifacts(parsed)
    # 5. 向量库快照
    vs = get_vector_store()
    vs.snapshot(f"v1_{time.strftime('%Y%m%d')}")
    summary = {
        "assets": len(assets), "parsed_files": len(parsed),
        "parse_stats": parse_stats, "chunk_counts": counts,
        "vector_total": vs.count(), "elapsed_s": round(time.perf_counter() - t0, 2),
        "embedder": type(get_embedder()).__name__,
    }
    (settings.kb_dir / "build_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("知识库构建完成: %s", summary)
    return summary


if __name__ == "__main__":
    print(json.dumps(build_all(), ensure_ascii=False, indent=2))
