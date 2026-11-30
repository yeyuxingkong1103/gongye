#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单02 自动化测试（unittest）。覆盖知识库、向量检索、语义漂移、
         金测集 Schema、白盒问答、Badcase 打标、Hit@3 基线与缺陷归类。
运行：python -m unittest discover -s 工单02.../03_测试 -v
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DEV_DIR = os.path.abspath(os.path.join(HERE, "..", "02_研发"))
sys.path.insert(0, DEV_DIR)

from eval_pipeline import EvalPipeline  # noqa: E402
from golden_dataset import GoldenDataset  # noqa: E402
from kb_chunks import build_default_chunks  # noqa: E402
from mock_vector_db import DIM, MockVectorDB  # noqa: E402
from mvp_debugger import MVPDebugger, VALID_DEFECTS  # noqa: E402

DATASET = os.path.join(DEV_DIR, "golden_test_set.jsonl")
BADCASES = os.path.join(DEV_DIR, "badcases_pool.jsonl")


class TestKnowledgeBase(unittest.TestCase):
    """知识库切片与向量化测试。"""

    def test_01_chunk_count(self) -> None:
        """默认知识库至少含 10 个模拟切片。"""
        self.assertGreaterEqual(len(build_default_chunks()), 10)

    def test_02_vector_dimension(self) -> None:
        """文本向量维度必须为 1024（bge-large-zh-v1.5 规格）。"""
        vec = MockVectorDB.text_to_vector("ERR04 过流故障")
        self.assertEqual(len(vec), DIM)
        self.assertEqual(DIM, 1024)

    def test_03_chunk_broken_evidence(self) -> None:
        """缺陷二证据：周点检表下半块 #1043 丢失表头。"""
        chunks = {c.chunk_id: c for c in build_default_chunks()}
        self.assertIn("#1043", chunks)
        self.assertNotIn("设备名称", chunks["#1043"].content)
        self.assertIn("不得超过原厚度1/3", chunks["#1043"].content)


class TestVectorSearch(unittest.TestCase):
    """纯向量检索与语义漂移测试。"""

    def test_04_top3_count(self) -> None:
        """检索必须返回恰好 3 个块（Dense-only Top-3）。"""
        rows = MockVectorDB().search("电机轴承温度过高怎么办？", top_k=3)
        self.assertEqual(len(rows), 3)

    def test_05_err04_code_drift(self) -> None:
        """缺陷一证据：ERR04 提问的 Top-1 被召成 ERR02 欠压块。"""
        rows = MockVectorDB().search("主起升汇川变频器报 ERR04 怎么修？")
        self.assertEqual(rows[0]["code"], "ERR02")
        self.assertEqual(rows[0]["chunk_id"], "#1002")

    def test_06_cosine_descending(self) -> None:
        """召回结果按余弦相似度降序排列。"""
        rows = MockVectorDB().search("接触器触头磨损限度")
        self.assertGreaterEqual(rows[0]["cosine"], rows[1]["cosine"])
        self.assertGreaterEqual(rows[1]["cosine"], rows[2]["cosine"])


class TestGoldenDataset(unittest.TestCase):
    """黄金测试集数据与 Schema 测试。"""

    def test_07_dataset_count(self) -> None:
        """金测集必须含至少 100 条样本。"""
        with open(DATASET, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        self.assertGreaterEqual(len(rows), 100)

    def test_08_schema_fields(self) -> None:
        """每条样本必须完整包含约定 Schema 字段。"""
        rec = GoldenDataset().generate(1)[0]
        self.assertIn("test_id", rec)
        self.assertIn("query_metadata", rec)
        self.assertIn("ground_truth", rec)
        gt = rec["ground_truth"]
        for key in ("expected_doc", "expected_section", "key_entities",
                    "required_safety_step", "expected_spare_part_no"):
            self.assertIn(key, gt)
        meta = rec["query_metadata"]
        for key in ("device_type", "fault_code", "component_id"):
            self.assertIn(key, meta)

    def test_09_category_ratio(self) -> None:
        """样本构成满足 40% 短码 / 30% 多表 / 30% 应急。"""
        rows = GoldenDataset().generate(100)
        short = sum(1 for r in rows if r["test_id"] <= "GOLDEN-TEST-040")
        multi = sum(1 for r in rows if "GOLDEN-TEST-041" <= r["test_id"] <= "GOLDEN-TEST-070")
        self.assertEqual((short, multi), (40, 30))


class TestDebuggerAndEval(unittest.TestCase):
    """白盒问答、打标留痕与评测基线测试。"""

    def test_10_answer_trace(self) -> None:
        """问答结果含回复、溯源、耗时与 Token 统计。"""
        result = MVPDebugger().answer("变频器ERR04怎么修？")
        self.assertIn("answer", result)
        self.assertIn("sources", result)
        self.assertIn("latency_ms", result["trace"])
        self.assertIn("token_count", result["trace"])
        self.assertEqual(len(result["top_chunks"]), 3)

    def test_11_mark_badcase(self) -> None:
        """打标后写入 jsonl 并回执累计条数（临时文件隔离）。"""
        d = MVPDebugger()
        result = d.answer("主起升电机过热报警停机怎么办？")
        with tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False, mode="w", encoding="utf-8") as fh:
            path = fh.name
        try:
            receipt = d.mark_badcase(result, "NO_ACTION", note="单测", path=path)
            self.assertEqual(receipt["total_badcases"], 1)
            self.assertEqual(receipt["badge_id"], "BADGE-0001")
            self.assertEqual(len(d.load_badcases(path)), 1)
        finally:
            os.unlink(path)

    def test_12_invalid_defect_type(self) -> None:
        """非法缺陷类型必须抛出 ValueError。"""
        d = MVPDebugger()
        result = d.answer("测试")
        with self.assertRaises(ValueError):
            d.mark_badcase(result, "UNKNOWN_TYPE", path=os.path.join(tempfile.gettempdir(), "tmp_bc.jsonl"))
        self.assertEqual(len(VALID_DEFECTS), 3)

    def test_13_hit_at_3_baseline(self) -> None:
        """Hit@3 实测值必须落在 78.0%±2.0% 区间 [0.76, 0.80]。"""
        report = asyncio.run(EvalPipeline().evaluate(limit=100, concurrency=10))
        self.assertTrue(0.76 <= report["hit_at_3"] <= 0.80,
                        f"Hit@3={report['hit_at_3']} 超出基线区间")

    def test_14_badcase_pool(self) -> None:
        """Badcase 池至少 20 条，且三大缺陷类型齐全。"""
        with open(BADCASES, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        self.assertGreaterEqual(len(rows), 20)
        types = {r["defect_type"] for r in rows}
        self.assertEqual(types, set(VALID_DEFECTS))


if __name__ == "__main__":
    unittest.main(verbosity=2)
