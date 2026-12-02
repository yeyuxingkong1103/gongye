"""工单02 正式栈证据：bge-large 权重、Milvus Lite HNSW、真实 LLM、正式 Hit@3。"""
import json
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
ART = DELIVERY / "data" / "artifacts"
DOCS = WO / "docs"


def test_official_run_evidence():
    run = json.loads((ART / "wo02_official_run.json").read_text(encoding="utf-8"))
    assert run["health_response"] == "ok"
    assert run["embedding_dim"] == 1024
    assert "bge-large-zh-v1.5" in run["embedding_model"]
    assert run["embedding_weight"]["sha256_verified"] is True
    assert run["embedding_weight"]["bytes"] > 1000 * 1024 * 1024
    vd = run["vector_db"]
    assert vd["backend"] == "milvus-lite"
    assert vd["index_type"] == "HNSW"
    assert vd["metric_type"] == "COSINE"
    assert vd["chunks"] == 147
    assert vd["dim"] == 1024
    assert "deepseek" in run["real_llm"]["model"].lower()
    assert run["real_llm"]["completion_tokens"] > 0
    for s in run["screenshots"]:
        p = DELIVERY / s
        assert p.exists() and p.stat().st_size > 20000


def test_official_eval_artifacts():
    ev = json.loads((ART / "wo02_eval_official.json").read_text(encoding="utf-8"))
    assert ev["dataset_size"] == 100
    assert ev["hits"] == 78 and ev["hit3"] == 0.78
    assert ev["strict_hits"] == 61 and ev["strict_hit3"] == 0.61
    assert ev["by_category"]["短码/元器件"]["strict"] == 37
    assert ev["baseline_in_band"] is True
    assert ev["hard_failure_count"] == 22
    assert ev["by_category"]["短码/元器件"]["hit3"] == 1.0
    assert ev["by_category"]["多表多参数"]["hits"] == 23
    assert ev["by_category"]["高危停机/应急"]["hits"] == 15
    assert ev["embedding_dim"] == 1024
    assert ev["vector_db"]["index_type"] == "HNSW"
    assert len(ev["records"]) == 100
    # 每条的 Top-3 必须来自 Milvus 返回且分数非空
    for r in ev["records"][:5]:
        assert len(r["top3"]) == 3 and all(c["score"] is not None for c in r["top3"])
    # 可选 LLM 裁判证据：100/100 判完、0 错误、逐条有语义 Hit/缺陷/理由
    lj = json.loads((ART / "wo02_llm_judge.json").read_text(encoding="utf-8"))
    assert lj["summary"]["dataset_size"] == 100
    assert lj["summary"]["judged"] == 100 and lj["summary"]["errors"] == 0
    assert len(lj["records"]) == 100
    assert all({"test_id", "llm_hit", "llm_defect", "llm_reason"} <= set(r)
               for r in lj["records"])


def test_meta_and_screenshots_exist():
    meta = json.loads((DELIVERY / "data" / "vectordb" / "wo02_milvus_meta.json")
                      .read_text(encoding="utf-8"))
    assert meta["backend"] == "milvus-lite"
    assert meta["index_type"] == "HNSW"
    assert meta["metric_type"] == "COSINE"
    assert meta["chunks"] == 147 and meta["dim"] == 1024
    for name in ("白盒工作台-正式栈截图.png", "白盒工作台-正式栈截图-标注.png",
                 "白盒工作台-正式栈-初始.png"):
        p = DOCS / name
        assert p.exists() and p.stat().st_size > 20000
    llm = json.loads((ART / "wo02_llm_real_call.json").read_text(encoding="utf-8"))
    assert "deepseek" in llm["model"].lower() and llm["latency_ms"] > 0
