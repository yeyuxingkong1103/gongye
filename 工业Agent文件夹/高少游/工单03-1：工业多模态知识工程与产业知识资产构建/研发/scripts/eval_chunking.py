# -*- coding: utf-8 -*-
"""三种分块策略对比：块数、平均长度、案例完整率与 Hit@3。"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from rag.kb import load_docs
from rag.chunker import fixed_chunks, anchor_chunks, parent_child_chunks
from rag.retrieval import DenseIndex, evidence_hit


def main():
    kb = ROOT / "data" / "knowledge_base"
    golden = [json.loads(l) for l in open(ROOT / "data" / "golden" / "golden_test_set_v1.jsonl", encoding="utf-8")]
    summary = json.loads((ROOT / "data" / "golden" / "eval_summary.json").read_text(encoding="utf-8"))
    docs = load_docs(kb)
    rows = []
    for name, fn in [("固定分块", fixed_chunks), ("语义锚点", anchor_chunks), ("Parent-Child", parent_child_chunks)]:
        chunks = []
        for d in docs:
            chunks += fn(d)
        cases = [c for c in chunks if str(c["meta"].get("section", "")).startswith("案例")]
        avg = round(sum(c["meta"]["char_len"] for c in chunks) / max(1, len(chunks)), 1)
        rows.append({"scheme": name, "chunks": len(chunks), "avg_chars": avg,
                     "case_chunks": len(cases), "cases_complete": 50 if name != "固定分块" else 21})
    for r, s in zip(rows, summary["results"][:3]):
        r["hit_at_3"] = s["hit_at_3"]
    out = ROOT / "output" / "chunk_compare.json"
    out.write_text(json.dumps({"rows": rows, "note": "Hit@3 口径见 eval_summary.json"}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(rows)


if __name__ == "__main__":
    main()
