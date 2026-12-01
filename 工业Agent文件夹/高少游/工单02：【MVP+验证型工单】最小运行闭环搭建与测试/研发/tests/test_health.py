# -*- coding: utf-8 -*-
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_dirs_exist():
    for d in ["src", "scripts", "tests", "data", "output"]:
        assert (ROOT / d).exists()


def test_kb_loaded():
    docs = list((ROOT / "data" / "knowledge_base").rglob("*.md"))
    assert len(docs) >= 10
