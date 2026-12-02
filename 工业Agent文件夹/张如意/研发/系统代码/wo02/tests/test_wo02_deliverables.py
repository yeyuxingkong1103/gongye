"""工单02 强制交付物真实断言（MVP 包 / Streamlit / 异步评测 / 缺陷解剖报告）。"""
import json
import sys
from collections import Counter
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
sys.path.insert(0, str(DELIVERY))
sys.path.insert(0, str(WO / "src"))

import fitz  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from mvp_rag import MVPRAG, PRESET_BADCASES  # noqa: E402

ART = DELIVERY / "data" / "artifacts"
DOCS = WO / "docs"


def test_golden_v1_has_100_and_corrected_safety_labels():
    p = DELIVERY / "data" / "golden_qa_v1.jsonl"
    assert p.exists()
    items = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(items) == 100
    cats = Counter(x["category"] for x in items)
    assert cats == {"短码/元器件": 40, "多表多参数": 30, "高危停机/应急": 30}
    safety = [x for x in items if x["category"] == "高危停机/应急"]
    docs = {x["ground_truth"]["expected_doc"] for x in safety}
    # 修正前 30 条全部指向同一文件；修正后应覆盖多个真实证据来源
    assert len(docs) >= 5, docs
    assert all(x["ground_truth"].get("label_correction") for x in safety)
    assert all("expected_spare_part_no" in x["ground_truth"] for x in items)
    assert sum(1 for x in items if x["ground_truth"].get("expected_spare_part_no")) >= 20


def test_mvp_rag_package_retrieves_top3_and_degrades_honestly():
    rag = MVPRAG()
    assert rag.stats()["chunks"] > 100
    top = rag.retrieve("主起升汇川变频器跳红灯报04怎么修？", 3)
    assert len(top) == 3
    assert all({"source", "score", "chars", "text"} <= set(c) for c in top)
    assert top[0]["score"] >= top[1]["score"] >= top[2]["score"]
    res = rag.answer("电机轴承温度过高怎么办？", use_llm=False)
    assert res["llm_used"] is False
    assert "离线降级" in res["answer"]
    assert len(res["top3"]) == 3 and res["usage"]["prompt_tokens"] > 0
    assert len(PRESET_BADCASES) == 5


def test_eval_pipeline_raw_log_and_band():
    p = ART / "eval_results_raw.json"
    assert p.exists(), "先运行 scripts/eval_pipeline.py"
    raw = json.loads(p.read_text(encoding="utf-8"))
    s, records = raw["summary"], raw["records"]
    assert len(records) == 100
    assert 0.76 <= s["hit3"] <= 0.80, s["hit3"]
    assert s["baseline_in_band"] is True
    assert s["hard_failure_count"] == 100 - s["hits"]
    assert s["strict_hit3"] < s["hit3"]  # 结构破碎导致内容级更差
    assert s["by_category"]["短码/元器件"]["n"] == 40
    assert all({"test_id", "top3", "latency_ms", "usage", "hit"} <= set(r) for r in records)
    assert (DELIVERY / "scripts" / "eval_pipeline.py").exists()


def test_streamlit_app_and_screenshot_exist():
    import streamlit  # noqa: F401 - 环境已安装
    app = DELIVERY / "app_mvp_debugger.py"
    assert app.exists()
    src = app.read_text(encoding="utf-8")
    for k in ["st.columns(2", "mark_badcase", "PRESET_BADCASES", "Cosine", "OfficialRAG", "bge-large"]:
        assert k in src
    assert (DOCS / "白盒工作台截图.png").exists()
    assert (DOCS / "白盒工作台截图.png").stat().st_size > 20000
    assert (DOCS / "白盒工作台-正式栈截图-标注.png").exists()
    assert (DOCS / "白盒工作台-正式栈截图-标注.png").stat().st_size > 20000


def test_report_has_20plus_badcases_and_three_defects():
    # 只校验已归档的正式栈报告，避免测试重写报告/加载大模型
    report = json.loads((ART / "wo02_badcase_report.json").read_text(encoding="utf-8"))
    counts = report["counts"]
    assert sum(counts.values()) >= 20
    assert all(counts[k] > 0 for k in ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"))
    assert len(report["items"]) == sum(counts.values())
    wb = load_workbook(DOCS / "WO-002-REPORT.xlsx")
    assert {"基线指标", "Badcase明细", "三类缺陷量化", "03改造映射与实测"} <= set(wb.sheetnames)
    assert wb["Badcase明细"].max_row - 1 >= 20
    pdf = fitz.open(DOCS / "WO-002-REPORT.pdf")
    txt = "".join(p.get_text() for p in pdf)
    for k in ["CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION", "78/100", "0.78",
              "bge-large", "Milvus"]:
        assert k in txt, k
    assert len(pdf) >= 3
    # 白盒打标池：≥20 条完整上下文（query / Top-3 全文 / 回答 / 缺陷类型）
    pool = ART / "badcases_pool.jsonl"
    assert pool.exists(), "缺少 badcases_pool.jsonl"
    rows = [json.loads(ln) for ln in pool.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(rows) >= 20
    for r in rows:
        assert {"query", "retrieved_chunks", "model_answer", "defect_type"} <= set(r)
        assert r["retrieved_chunks"] and r["retrieved_chunks"][0].get("text")
        assert r["model_answer"]
