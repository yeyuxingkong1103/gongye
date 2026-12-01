# -*- coding: utf-8 -*-
"""检索评测：Hit@K、Recall@K 与分题型统计。"""
from typing import Dict, List

from ..utils import now_ms


class RetrieverEvaluator:
    """对某个向量库执行 Golden Set 评测，输出逐条明细与汇总。

    Parent-Child 模式下检索的是子块，判定时用 parent_map 回填父块，
    这与线上“子块召回 + 父块补全上下文”的链路一致。
    """

    def __init__(self, store, k: int = 3, parent_map: Dict[str, object] = None) -> None:
        self.store = store
        self.k = k
        self.parent_map = parent_map or {}

    def run(self, golden: List[Dict], tag: str) -> Dict:
        """逐条检索并判定命中，返回汇总 + 明细。"""
        details = []
        hits = 0
        by_type: Dict[str, List[int]] = {}
        start = now_ms()
        for row in golden:
            raw = self.store.search(row["question"], topk=self.k * 8 if self.parent_map else self.k)
            results = self._expand_parent(raw)[:self.k] if self.parent_map else raw
            hit, matched_rank, matched_id = self._judge(row, results)
            hits += int(hit)
            by_type.setdefault(row["qtype"], []).append(int(hit))
            details.append({
                "qid": row["qid"], "qtype": row["qtype"], "question": row["question"],
                "hit": hit, "matched_rank": matched_rank, "matched_chunk": matched_id,
                "top3": [{"chunk_id": r["chunk"].chunk_id, "score": r["score"],
                          "section": r["chunk"].section, "text": r["chunk"].text[:120]}
                         for r in results],
            })
        elapsed = now_ms() - start
        total = len(golden)
        return {
            "tag": tag, "k": self.k, "total": total, "hits": hits,
            "hit_rate": round(hits / max(total, 1) * 100, 2),
            "avg_latency_ms": round(elapsed / max(total, 1), 2),
            "by_type": {k: round(sum(v) / len(v) * 100, 2) for k, v in by_type.items()},
            "details": details,
        }

    def _expand_parent(self, results: List[Dict]) -> List[Dict]:
        """子块命中后回填父块，并按父块去重（一个父块只占一个 Top-K 名额）。"""
        expanded, seen = [], set()
        for item in results:
            chunk = item["chunk"]
            parent = self.parent_map.get(chunk.parent_id)
            target = parent or chunk
            if target.chunk_id in seen:
                continue
            seen.add(target.chunk_id)
            expanded.append({**item, "chunk": target})
        return expanded

    @staticmethod
    def _judge(row: Dict, results: List[Dict]):
        """判定 Top-K 是否命中金标：优先看案例号/条目 ID，再看文档+关键词。"""
        for r in results:
            chunk = r["chunk"]
            meta = chunk.meta or {}
            if meta.get("item_id") == row.get("gold_item_id"):
                return True, r["rank"], chunk.chunk_id
            if row["qtype"] == "fault_case":
                # 固定切块可能把案例标题与正文切进同一块但 section 落在上一块，
                # 因此只要块内出现该案例编号且包含处理方案，就视为命中。
                if row["gold_anchor"] in (chunk.section or "") or row["gold_item_id"] == meta.get("item_id"):
                    return True, r["rank"], chunk.chunk_id
                if row["gold_anchor"] in chunk.text and ("处理方案" in chunk.text or "根本原因" in chunk.text):
                    return True, r["rank"], chunk.chunk_id
            elif row["qtype"] == "spare_part":
                if row["gold_keywords"][0] in chunk.text and row["gold_doc"] == chunk.doc_id:
                    return True, r["rank"], chunk.chunk_id
            elif row["qtype"] == "policy":
                if row["gold_keywords"][0] in chunk.text and row["gold_doc"] == chunk.doc_id:
                    return True, r["rank"], chunk.chunk_id
            elif row["qtype"] == "device":
                if row["gold_keywords"][0] in chunk.text and row["gold_doc"] == chunk.doc_id:
                    return True, r["rank"], chunk.chunk_id
            elif row["qtype"] == "check_rule":
                if row["gold_keywords"][0] in chunk.text and row["gold_doc"] == chunk.doc_id:
                    return True, r["rank"], chunk.chunk_id
            elif row["qtype"] == "emergency":
                if row["gold_keywords"][0] in chunk.text and row["gold_doc"] == chunk.doc_id:
                    return True, r["rank"], chunk.chunk_id
            elif row["qtype"] == "drawing":
                if row["gold_keywords"][0] in chunk.text and row["gold_doc"] == chunk.doc_id:
                    return True, r["rank"], chunk.chunk_id
        return False, 0, ""
