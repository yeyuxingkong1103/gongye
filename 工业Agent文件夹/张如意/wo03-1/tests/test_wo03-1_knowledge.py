"""工单03-1 真实断言测试：资产盘点/SQLite/切块对比/LOTO/实体抽取/图谱/API。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # delivery
WO = ROOT / "wo03-1"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(WO / "src"))
sys.path.insert(0, str(WO))

import pytest

from paths import ARTIFACTS
from pipeline import build_all
from inventory import ledger_rows
from chunking import parse_probe_questions, check_loto_integrity
from common.retrieval import load_docs, anchor_chunks


@pytest.fixture(scope="module")
def data():
    return build_all()


def test_inventory_real_docs(data):
    inv = data["asset_inventory"]
    assert inv["total_docs"] == 17
    assert inv["total_categories"] == 8
    for cat, obj in inv["categories"].items():
        assert obj["count"] == len(obj["files"])
        for f in obj["files"]:
            assert len(f["sha256_12"]) == 12
            assert f["size_bytes"] > 0
            assert f["source"].startswith(cat + "/")


def test_sqlite_ledger_persisted(data):
    rows = ledger_rows()
    assert len(rows) == data["asset_inventory"]["ledger_written"] == 17
    assert len({r["asset_id"] for r in rows}) == 17
    assert all(r["data_status"] == "REAL_KB" for r in rows)
    assert all(r["parse_status"] == "OK" for r in rows)
    assert all(r["source_type"] == "KNOWLEDGE" for r in rows)


def test_chunk_compare_real_numbers(data):
    c = data["chunk_compare"]
    t = {r["strategy"]: r for r in c["compare_table"]}
    assert set(t) == {"fixed", "anchor", "parent_child"}
    assert c["dataset_size"] == len(parse_probe_questions()) == 50
    assert all(0 <= r["hit3"] <= 1 for r in t.values())
    assert all(r["hits"] == round(r["hit3"] * c["dataset_size"]) for r in t.values())
    assert t["anchor"]["hit3"] > t["fixed"]["hit3"]
    assert t["parent_child"]["hit3"] > t["fixed"]["hit3"]
    assert all(r["chunk_count"] == r["unique_chunk_ids"] for r in t.values())
    assert "降级" in c["embedding_note"]


def test_chunk_ids_unique_and_loto_intact(data):
    loto = data["chunk_compare"]["loto_integrity"]
    assert loto["intact"] is True and loto["anchor_intact"] is True
    assert loto["loto_sequence"] == "停电→验电→放电→挂接地线→挂牌上锁"
    assert loto["source"].endswith("#第3条")
    assert check_loto_integrity()["intact"] is True
    chunks = [c for d in load_docs() for c in anchor_chunks(d["text"], d["doc"])]
    assert len(chunks) > 0
    assert len(chunks) == len({c.chunk_id for c in chunks})


def test_entities_and_review_queue(data):
    e = data["entities"]
    assert e["stats"]["cases"] == 50
    assert e["stats"]["spare_items"] == 27
    assert e["stats"]["entity_total"] > 100
    assert e["stats"]["needs_review_count"] > 0
    q = e["review_queue"]
    assert all(0 <= x["confidence"] < 0.75 for x in q)
    assert all(x["review_decision"] == "PENDING_HUMAN_REVIEW" for x in q)
    assert "元器件" in {x["type"] for x in q}
    assert all(c["metadata"]["field_count"] == 5 for c in e["cases"])


def test_graph_cypher_no_fabricated_entities(data):
    g = data["graph"]
    assert g["nodes"] > 100 and g["edges"] > 100
    assert set(g["by_label"]) == {"Device", "Fault", "Cause", "Fix", "SparePart"}
    assert set(g["by_relation"]) == {"HAS_FAULT", "CAUSED_BY", "FIXED_BY", "USES_SPARE"}
    cypher = (ARTIFACTS / "wo03-1_graph.cypher").read_text(encoding="utf-8")
    assert sum(1 for ln in cypher.splitlines() if ln.startswith("MERGE")) == g["cypher_statements"]
    ids = {f"FAULT-{c['case_no']}" for c in data["entities"]["cases"]}
    assert all(f"id:'{i}'" in cypher for i in ids)
    for token in ("ERR04", "KM1", "QF2", "IGBT", "汇川"):
        assert token not in cypher


def test_api_meta_routes_and_chat(data):
    import api
    assert api.META["id"] == "wo03-1"
    assert api.META["track"] == "intelligence"
    assert len(api.META["samples"]) == 3
    assert len(api.META["acceptance"]) == 4
    routes = {r.path for r in api.router.routes}
    assert {"/api/wo03-1/inventory", "/api/wo03-1/chunks", "/api/wo03-1/compare",
            "/api/wo03-1/graph", "/api/wo03-1/analysis"} <= routes
    out = api.chat_turn("三种切块的Hit@3是多少？")
    assert set(out) == {"answer", "trace", "data"}
    assert "fixed" in out["answer"] and "anchor" in out["answer"]
    assert out["trace"]["module"] == "wo03-1"
    assert out["data"]["compare_table"]
