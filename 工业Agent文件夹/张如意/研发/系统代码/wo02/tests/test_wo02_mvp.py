"""工单02 测试：黄金集100条、三类缺陷Badcase、基线评测、白盒召回。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from golden import build_golden, badcases
from eval_mvp import evaluate, build_index


def test_golden_100():
    g = build_golden()
    assert len(g) == 100
    cats = {}
    for x in g:
        cats[x["category"]] = cats.get(x["category"], 0) + 1
    assert cats["短码/元器件"] == 40
    assert cats["多表多参数"] == 30
    assert cats["高危停机/应急"] == 30
    assert sum(1 for x in g if x["ground_truth"].get("expected_spare_part_no")) >= 20


def test_golden_schema():
    for x in build_golden():
        assert x["test_id"].startswith("GOLDEN-")
        assert x["ground_truth"]["expected_doc"]
        assert x["ground_truth"]["required_safety_step"]
        assert "expected_spare_part_no" in x["ground_truth"]


def test_badcases_20_plus():
    b = badcases()
    assert len(b) >= 20
    types = {x["defect_type"] for x in b}
    assert types == {"CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"}


def test_eval_real():
    r = evaluate()
    assert 0 < r["hit3"] < 1
    assert r["dataset_size"] == 100
    assert r["hits"] == round(r["hit3"] * 100)
    assert "降级" in r["embedding_note"]


def test_index_built():
    chunks = build_index()
    assert len(chunks) > 100
    valid = ("故障库", "点检标准", "制度文件", "备件管理", "保养计划", "台账与票样",
             "培训材料", "应急演练")
    assert all(c.chunk_id.startswith(valid) for c in chunks[:5])
