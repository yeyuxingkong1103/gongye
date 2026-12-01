# -*- coding: utf-8 -*-
"""知识库构建：解析 → 分块 → 五元组 → 图谱 → 质量报告。"""
import json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from rag.kb import load_docs
from rag.chunker import fixed_chunks, anchor_chunks, parent_child_chunks
from src.extractor import extract_triples, stats as triple_stats
from src.graph_builder import to_cypher, build_index, expand
from src.async_parse import run_batch


def main():
    kb = ROOT / "data" / "knowledge_base"
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    t0 = time.perf_counter()
    files = [p for p in kb.rglob("*") if p.suffix.lower() in (".md", ".csv", ".txt", ".pdf", ".docx")]
    batch = run_batch(files, out / "parse_runs", workers=4, timeout_s=30)
    docs = load_docs(kb)
    fc, ac, pc = [], [], []
    for d in docs:
        fc += fixed_chunks(d); ac += anchor_chunks(d); pc += parent_child_chunks(d)
    triples = extract_triples(docs)
    idx = build_index(triples)
    paths = expand(idx, "ERR04", hops=2)
    stats = {"docs": len(docs), "chars": sum(d["chars"] for d in docs),
             "fixed_chunks": len(fc), "anchor_chunks": len(ac), "parent_chunks": len(pc),
             "child_chunks": len([c for c in pc if c["meta"].get("chunk_type") == "child"]),
             "cases": sum(1 for c in ac if c["meta"].get("section", "").startswith("案例")),
             "parse": {"total": batch["total"], "done": batch["done"], "failed": batch["failed"]},
             "triples": triple_stats(triples), "graph_paths_from_ERR04": len(paths),
             "build_seconds": round(time.perf_counter() - t0, 1)}
    (out / "kb_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "triples.json").write_text(json.dumps(triples, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "graph_query.json").write_text(json.dumps(
        {"entity": "ERR04", "hops": 2, "paths": paths[:8]}, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "chunk_stats.json").write_text(json.dumps(
        {"fixed": len(fc), "anchor": len(ac), "parent": len(pc),
         "children": stats["child_chunks"], "cases": stats["cases"]}, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "graph.cypher").write_text(to_cypher(triples), encoding="utf-8")
    print("docs", stats["docs"], "chunks", len(fc), len(ac), len(pc), "triples", stats["triples"]["triples"],
          "paths", len(paths), "failed", batch["failed"])


if __name__ == "__main__":
    main()
