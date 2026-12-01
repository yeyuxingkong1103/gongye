# -*- coding: utf-8 -*-
from pathlib import Path
from rag.kb import load_docs
from rag.chunker import anchor_chunks, parent_child_chunks
from src.parser import parse_document
from src.extractor import extract_triples, stats
from src.graph_builder import build_index, expand
from src.async_parse import run_batch

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data" / "knowledge_base"


def test_parse_markdown():
    p = next(KB.rglob("50个故障案例库.md"))
    doc = parse_document(p)
    assert doc["format"] == "markdown" and len(doc["cases"]) == 50


def test_anchor_case_integrity():
    docs = load_docs(KB)
    chunks = []
    for d in docs:
        chunks += anchor_chunks(d)
    cases = [c for c in chunks if c["meta"].get("section", "").startswith("案例")]
    assert len(cases) == 50
    assert all("根本原因" in c["text"] for c in cases)


def test_parent_child():
    docs = load_docs(KB)
    chunks = []
    for d in docs:
        chunks += parent_child_chunks(d)
    assert len([c for c in chunks if c["meta"].get("chunk_type") == "child"]) > 300


def test_triples_and_expand():
    docs = load_docs(KB)
    triples = extract_triples(docs)
    assert stats(triples)["triples"] > 500
    paths = expand(build_index(triples), "ERR04", hops=2)
    assert paths and all(p[-1]["confidence"] >= 0.6 for p in paths)


def test_async_manifest(tmp_path):
    files = [next(KB.rglob("50个故障案例库.md"))]
    r1 = run_batch(files, tmp_path)
    r2 = run_batch(files, tmp_path)
    assert r1["done"] == 1 and r2["skipped"] == 1
