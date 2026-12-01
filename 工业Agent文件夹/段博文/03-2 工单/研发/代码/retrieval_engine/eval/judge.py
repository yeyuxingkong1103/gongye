# -*- coding: utf-8 -*-
"""命中判定：与 03-1 验收口径保持一致，保证前后两批指标可直接对比。

判定优先级：
1. 块的 item_id 与金标 item_id 相同 → 命中（最强证据）；
2. 故障案例题：章节或正文出现“案例 XX”且包含“处理方案/根本原因”→ 命中；
3. 其他题型：正文出现金标关键词且 doc_id 一致 → 命中。
"""
from typing import Dict, List, Tuple


def judge(row: Dict, results: List[Dict]) -> Tuple[bool, int, str]:
    """results: [{"chunk": 原始块字典, "rank": 名次}] → (是否命中, 名次, 块 ID)。"""
    for item in results:
        chunk = item["chunk"]
        meta = chunk.get("meta") or {}
        rank = item["rank"]
        if meta.get("item_id") and meta.get("item_id") == row.get("gold_item_id"):
            return True, rank, chunk.get("chunk_id", "")
        if row["qtype"] == "fault_case":
            anchor = row.get("gold_anchor", "")
            if anchor and anchor in (chunk.get("section") or ""):
                return True, rank, chunk.get("chunk_id", "")
            if anchor and anchor in chunk.get("text", "") and (
                    "处理方案" in chunk["text"] or "根本原因" in chunk["text"]):
                return True, rank, chunk.get("chunk_id", "")
        else:
            keywords = row.get("gold_keywords") or []
            if keywords and keywords[0] in chunk.get("text", "") and row.get("gold_doc") == chunk.get("doc_id"):
                return True, rank, chunk.get("chunk_id", "")
    return False, 0, ""
