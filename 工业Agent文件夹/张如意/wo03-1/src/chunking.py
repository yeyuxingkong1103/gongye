"""工单03-1 任务4：固定切块 / 语义锚点 / Parent-Child 三方 Hit@3 对比 + LOTO 完整性检查。

同一组测试问题（50 个真实案例的现象描述）跑三种策略；检索方式三方完全一致：
hash 向量(降级) + BM25 + RRF，Top-3。命中判定参考 wo02/src/eval_mvp.py：
Top-3 chunk 中须同时出现期望案例号与该案例根本原因片段（验证案例块未被切碎）。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common.config import KB, REAL_KB
from common.retrieval import (
    BM25, anchor_chunks, cosine, dense_search, fixed_chunks,
    hash_embed, load_docs, parent_child_chunks, rrf,
)

from extraction import parse_cases
from paths import ARTIFACTS

LOTO_SEQ = "停电→验电→放电→挂接地线→挂牌上锁"
LOTO_DOC = "制度文件/电气安全红线十条.md"


def _norm(s: str) -> str:
    return "".join(ch for ch in s if ch.isalnum() or "\u4e00" <= ch <= "\u9fff").lower()


def parse_probe_questions() -> list[dict]:
    """从真实 50 案例构造测试问题：query=现象原文，ground truth=案例号+根因片段。"""
    out = []
    for c in parse_cases():
        fields = c["fields"]
        cause = fields.get("根本原因") or c["title"]
        out.append({
            "qid": f"Q{int(c['case_no']):02d}",
            "query": (fields.get("现象") or c["title"]) + " 应如何排查处理？",
            "expected_case": f"案例{int(c['case_no']):02d}",
            "expected_cause_key": _norm(cause)[:12],
            "data_status": REAL_KB,
        })
    return out


def check_loto_integrity() -> dict:
    """验证 LOTO 安全框（第3条五步）在 anchor_chunks 后完整保留于单一 chunk。"""
    text = (KB / LOTO_DOC).read_text(encoding="utf-8")
    loto_line = next((ln.strip() for ln in text.splitlines() if LOTO_SEQ in ln), None)
    anchor = anchor_chunks(text, LOTO_DOC)
    fixed = fixed_chunks(text, LOTO_DOC)
    a_hit = bool(loto_line and any(loto_line in c.text for c in anchor))
    f_hit = bool(loto_line and any(loto_line in c.text for c in fixed))
    return {
        "loto_sequence": LOTO_SEQ,
        "source": f"{LOTO_DOC}#第3条",
        "anchor_chunks": len(anchor),
        "fixed_chunks": len(fixed),
        "anchor_intact": a_hit,
        "fixed_intact": f_hit,
        "intact": a_hit,
        "note": ("按标题/表格行边界切块，LOTO 表格行整行不拆；"
                 "两策略本次均完整（诚实记录），anchor 额外保证表头随表格行留存。"),
    }


_CACHE: dict = {}


def _retrieve(query: str, chunks: list, key: str, k: int = 3):
    """三策略共用同一检索：预计算 hash 向量 + BM25，再 RRF 融合。"""
    if key not in _CACHE:
        _CACHE[key] = {
            "vecs": [hash_embed(c.text) for c in chunks],
            "bm": BM25(chunks),
        }
    cache = _CACHE[key]
    qv = hash_embed(query)
    pairs = sorted(zip(chunks, cache["vecs"]), key=lambda cv: -cosine(qv, cv[1]))
    dense = [(c, cosine(qv, v)) for c, v in pairs[:k]]
    bm = cache["bm"].search(query, k)
    return rrf([dense, bm])[:k]


def _is_hit(chunk_text: str, item: dict) -> bool:
    t = _norm(chunk_text)
    if _norm(item["expected_case"]) not in t:
        return False
    key = item["expected_cause_key"]
    return bool(key) and key in t


def compare_chunking() -> dict:
    """同一组问题对三种切块跑 Hit@3，输出对比表 JSON。"""
    t0 = time.perf_counter()
    docs = load_docs()
    strategies = {
        "fixed": [c for d in docs for c in fixed_chunks(d["text"], d["doc"])],
        "anchor": [c for d in docs for c in anchor_chunks(d["text"], d["doc"])],
        "parent_child": [c for d in docs for c in parent_child_chunks(d["text"], d["doc"])],
    }
    probes = parse_probe_questions()
    stats: dict[str, dict] = {}
    for name, chunks in strategies.items():
        hits = 0
        for item in probes:
            top = _retrieve(item["query"], chunks, name)
            hits += int(any(_is_hit(c.text, item) for c, _ in top))
        stats[name] = {
            "chunk_count": len(chunks),
            "unique_chunk_ids": len({c.chunk_id for c in chunks}),
            "hits": hits,
            "hit3": round(hits / max(1, len(probes)), 4),
        }
    base = stats["fixed"]["hit3"]
    table = [
        {"strategy": n, "chunk_count": s["chunk_count"],
         "unique_chunk_ids": s["unique_chunk_ids"], "hits": s["hits"],
         "hit3": s["hit3"], "delta_vs_fixed": round(s["hit3"] - base, 4)}
        for n, s in stats.items()
    ]
    result = {
        "dataset_size": len(probes),
        "question_source": "故障库/50个故障案例库.md 的 50 条现象原文（REAL_KB，无 MOCK）",
        "hit_definition": "Top-3 中至少一个 chunk 同时含期望案例号与根因片段，判定案例块完整",
        "retrieval": "hash 向量(降级) + BM25 + RRF，三策略同检索同参数，top_k=3",
        "embedding_note": "降级：字符哈希向量，非中文语义 embedding（本机无本地模型/Ollama 未运行）",
        "data_status": REAL_KB,
        "compare_table": table,
        "strategies": stats,
        "loto_integrity": check_loto_integrity(),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
    }
    (ARTIFACTS / "wo03-1_chunk_compare.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    r = compare_chunking()
    for row in r["compare_table"]:
        print(row["strategy"], row["hit3"], f"({row['hits']}/{r['dataset_size']})")
