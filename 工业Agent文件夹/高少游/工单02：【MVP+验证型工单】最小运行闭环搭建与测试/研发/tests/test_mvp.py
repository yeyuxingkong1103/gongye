# -*- coding: utf-8 -*-
from pathlib import Path
from src.mvp_pipeline import MvpPipeline
from src.prompts import build
from src.badcase_pool import classify

ROOT = Path(__file__).resolve().parents[1]
PIPE = MvpPipeline(ROOT / "data" / "knowledge_base")


def test_chunk_count():
    assert len(PIPE.chunks) == 147


def test_search_returns_three():
    recs = PIPE.search("变频器 ERR04 加速过流怎么排查", 3)
    assert len(recs) == 3
    assert any(r["meta"]["doc_name"] == "50个故障案例库.md" for r in recs)


def test_prompt_contains_guard():
    recs = PIPE.search("母线电压正常范围", 3)
    txt = build("母线电压正常范围", recs)
    assert "不得编造" in txt and "来源文档" in txt


def test_badcase_classify():
    assert classify([], {}, False) == "retrieval_miss"
