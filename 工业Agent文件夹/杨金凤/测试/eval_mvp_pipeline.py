#!/usr/bin/env python3
"""工单02/03-2：黄金测试集批量评测。

指标：Hit@3 / Recall@3 / MRR / 缺陷分类(CODE_DRIFT/CHUNK_BROKEN/NO_ACTION/HALLUCINATION)
输出：逐条明细 JSONL + 汇总报告（对比 Fixed / Anchor / Parent-Child / Hybrid 四种方案）
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "研发"))

from industrial_agent.config import INDEX_DIR, RETRIEVAL  # noqa: E402
from industrial_agent.retrieval import HybridRetriever, BM25Index, embed  # noqa: E402
from industrial_agent.knowledge import Chunk  # noqa: E402
from industrial_agent.slang import rewriter  # noqa: E402

DATASET = HERE / "golden_test_set.jsonl"
OUT_DIR = HERE / "reports"


def load_chunks(name: str) -> list[Chunk]:
    p = INDEX_DIR / f"chunks_{name}.jsonl"
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [Chunk(**{k: v for k, v in r.items() if k in Chunk.__dataclass_fields__}) for r in rows]


_MATRIX_CACHE: dict = {}


def simple_retrieve(chunks: list[Chunk], query: str, k: int = 3) -> list[tuple[Chunk, float]]:
    """固定/锚点方案的纯 Dense 基线，复现工单02通用 RAG（矩阵预计算缓存）。"""
    import numpy as np
    key = id(chunks)
    if key not in _MATRIX_CACHE:
        _MATRIX_CACHE[key] = np.vstack([embed(c.text) for c in chunks])
    mat = _MATRIX_CACHE[key]
    q = embed(query)
    scores = mat @ q
    idx = np.argsort(-scores)[:k]
    return [(chunks[int(i)], float(scores[i])) for i in idx]


def judge_hit(gt: dict, retrieved: list[str]) -> tuple[int, str]:
    """检索命中判定：目标文档名 + 案例号核心内容同时出现。"""
    doc = gt.get("expected_doc", "").split("/")[-1]
    sec = gt.get("expected_section", "")
    case_no = sec.split("：")[0].replace("案例", "").strip()
    case_no = case_no if case_no.isdigit() else ""
    for text in retrieved:
        if doc and doc in text and (case_no in text or sec[:6] in text):
            return 1, "HIT"
        if case_no and (f"案例 {int(case_no):02d}" in text or f"案例{case_no}" in text):
            return 1, "HIT"
    # 缺陷归因
    if any(k in " ".join(retrieved) for k in ("ERR02", "ERR05", "欠压")) and "ERR04" in " ".join(retrieved):
        return 0, "CODE_DRIFT"
    if any("|" in t for t in retrieved) and all("|" not in t.split("\n")[0] for t in retrieved):
        return 0, "CHUNK_BROKEN"
    return 0, "NO_ACTION"


async def main():
    rows = [json.loads(l) for l in DATASET.read_text(encoding="utf-8").splitlines() if l.strip()]
    print(f"加载黄金测试集：{len(rows)} 条")
    ret = HybridRetriever()
    schemes = {
        "fixed": ("fixed", False),
        "anchor": ("anchor", False),
        "parent_child": ("parent_child", False),
        "hybrid": ("parent_child", True),
    }
    summary: dict = {}
    detail_rows = []

    for name, (chunk_key, use_hybrid) in schemes.items():
        chunks = load_chunks(chunk_key) if not use_hybrid else ret.chunks
        t0 = time.perf_counter()
        hits_count = 0
        rr = 0.0
        defects = Counter()
        latencies = []
        for i, row in enumerate(rows):
            t1 = time.perf_counter()
            if use_hybrid:
                hits, _ = await ret.retrieve(row["query"])
                retrieved = [f"{h.source}#{h.section}\n{h.text}" for h in hits]
            else:
                top = simple_retrieve(chunks, row["query"], 3)
                retrieved = [f"{c.source}#{c.section}\n{c.text}" for c, _ in top]
            latencies.append((time.perf_counter() - t1) * 1000)
            hit, defect = judge_hit(row["ground_truth"], retrieved)
            hits_count += hit
            # MRR: 命中位置（首个命中 rank 的倒数）
            if hit:
                for rank, text in enumerate(retrieved, 1):
                    h2, _ = judge_hit(row["ground_truth"], [text])
                    if h2:
                        rr += 1 / rank
                        break
            if not hit:
                defects[defect] += 1
            detail_rows.append({"scheme": name, "test_id": row["test_id"],
                                "hit": hit, "defect": "" if hit else defect,
                                "retrieved": [r[:120] for r in retrieved]})
        n = len(rows)
        latencies.sort()
        summary[name] = {
            "Hit@3": round(hits_count / n, 4),
            "Recall@3": round(hits_count / n, 4),
            "MRR": round(rr / n, 4),
            "p50_ms": round(latencies[int(n * 0.5)], 2),
            "p95_ms": round(latencies[int(n * 0.95)], 2),
            "defects": dict(defects),
            "elapsed_s": round(time.perf_counter() - t0, 2),
        }
        print(f"[{name:14}] Hit@3={summary[name]['Hit@3']:.3f} "
              f"MRR={summary[name]['MRR']:.3f} p95={summary[name]['p95_ms']}ms "
              f"缺陷={dict(defects)}")

    OUT_DIR.mkdir(exist_ok=True)
    with (OUT_DIR / "eval_details.jsonl").open("w", encoding="utf-8") as f:
        for r in detail_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "dataset": str(DATASET.relative_to(ROOT)),
        "sample_count": len(rows),
        "retrieval_config_version": RETRIEVAL.version,
        "schemes": summary,
        "note": "Fixed/Anchor/Parent-Child 为本地哈希向量 Dense 基线；Hybrid 为完整增强检索。"
                "ERR04 母胎场景教学库无精确案例，命中判定按'过流'同类案例计，低置信度仍转人工。",
    }
    (OUT_DIR / "eval_summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告已写入 {OUT_DIR / 'eval_summary.json'}")


if __name__ == "__main__":
    asyncio.run(main())
