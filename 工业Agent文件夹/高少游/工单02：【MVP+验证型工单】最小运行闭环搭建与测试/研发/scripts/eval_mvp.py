# -*- coding: utf-8 -*-
"""MVP 基线评测：122 条 Golden Set，Hit@3 与坏例池。"""
import json, sys
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from src.mvp_pipeline import MvpPipeline
from src.badcase_pool import classify, summarize
from rag.retrieval import evidence_hit


def main():
    pipe = MvpPipeline(ROOT / "data" / "knowledge_base")
    golden = [json.loads(l) for l in open(ROOT / "data" / "golden" / "golden_test_set_v1.jsonl", encoding="utf-8")]
    ok, by_cat, bad = 0, defaultdict(lambda: [0, 0]), []
    for g in golden:
        recs = pipe.search(g["query"], 3)
        hit = evidence_hit(recs, g["ground_truth"])
        ok += hit
        by_cat[g["category"]][0] += hit
        by_cat[g["category"]][1] += 1
        if not hit:
            bad.append({"test_id": g["test_id"], "query": g["query"], "category": g["category"],
                        "reason": classify(recs, g["ground_truth"], hit),
                        "top1": recs[0]["meta"]["doc_name"] if recs else None})
    res = {"scheme": "fixed-500-50 + dense", "samples": len(golden),
           "hit_at_3": round(ok / len(golden) * 100, 1),
           "by_category": {k: {"hit": v[0], "n": v[1], "rate": round(v[0] / v[1] * 100, 1)} for k, v in by_cat.items()},
           "badcase": summarize(bad), "badcases": bad}
    out = ROOT / "output" / "mvp_eval.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Hit@3", res["hit_at_3"], "badcases", res["badcase"]["total"], res["badcase"]["by_reason"])


if __name__ == "__main__":
    main()
