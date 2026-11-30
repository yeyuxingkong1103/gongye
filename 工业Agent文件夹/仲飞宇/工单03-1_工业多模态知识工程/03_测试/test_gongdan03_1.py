#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
工单03-1 自动化测试：覆盖5项任务的15个断言点。
运行：python -m unittest discover -s 工单03-1_工业多模态知识工程/03_测试 -v
数据来源声明：所有样本为 MOCK，耗时/Hit@3为本机真实运行结果。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

# 关键：unittest discover 时工作目录不固定，用 __file__ 定位研发模块
DEV_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "02_研发"))
sys.path.insert(0, DEV_DIR)

from document_parser import CATEGORIES, DocumentParser  # noqa: E402
from knowledge_extractor import FIELDS, KnowledgeExtractor  # noqa: E402
from knowledge_graph_builder import KnowledgeGraphBuilder  # noqa: E402
from multimodal_recognizer import MultiModalRecognizer  # noqa: E402
from semantic_chunker import SemanticChunker  # noqa: E402

SAMPLE_TEXT = (
    "设备编号：DEV-ERR04-01 型号U1 所属系统主起升变频，该设备用于主起升机构，额定功率55kW，额定电压380V，安装在A区。\n\n"
    "故障现象：ERR04过流报警，表现为变频器输出电流异常升高，系统自动停机保护，需记录报警代码和发生时间。\n\n"
    "根本原因：IGBT模块击穿，由于散热不良导致模块过热损坏，备件SP-INV-IGBT-03需要更换，同时检查散热风扇。\n\n"
    "【LOTO安全警告】必须断电、挂牌上锁、验电后方可作业，未执行LOTO不得开始维修，违者按安全红线处理【/LOTO安全警告】\n\n"
    "维修步骤：断开QF1断路器，验电确认无电压后更换IGBT模块，恢复送电前检查接线端子。"
)
DOC_META = {"file_name": "50个故障案例库.md", "device_id": "DEV-ERR04-01",
            "fault_code": "ERR04", "page": 18}
QUERIES = [
    {"keywords": ["ERR04", "IGBT"]}, {"keywords": ["LOTO", "断电"]},
    {"keywords": ["QF1", "更换"]}, {"keywords": ["SP-INV-IGBT-03", "散热"]},
]
GRAPH_RECORD = {
    "device_id": "DEV-ERR04-01", "component_id": "U1", "fault_code": "ERR04",
    "root_cause": "IGBT模块击穿", "spare_part_no": "SP-INV-IGBT-03",
    "fault_symptom": "过流报警", "source_document": "50个故障案例库.md",
    "source_section": "案例4", "source_page": 18,
}


class TestTask1Parser(unittest.TestCase):
    """任务1：资产盘点、来源哈希、异常治理、异步加速比。"""

    def test_01_inventory_8_categories_18_docs(self) -> None:
        assets = DocumentParser().inventory()
        self.assertEqual(len(assets), 18)
        self.assertEqual(len({a["category"] for a in assets}), 8)
        self.assertEqual(len(CATEGORIES), 8)
        self.assertTrue(all(a["data_source"] == "MOCK" for a in assets))

    def test_02_asset_id_and_source_hash(self) -> None:
        assets = DocumentParser().inventory()
        ids = [a["asset_id"] for a in assets]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(i.startswith("ASSET-") for i in ids))
        self.assertEqual(len({a["source_hash"] for a in assets}), 18)
        self.assertTrue(all(a["commit_sha"] == "UNKNOWN" for a in assets))

    def test_03_timeout_retry_and_error_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "parse_errors.jsonl")
            parser = DocumentParser(error_log=log, backoff=0.001)
            results = [parser.parse_one(a) for a in parser.inventory()]
            self.assertEqual(sum(1 for r in results if not r.error), 17)
            self.assertEqual(len(parser.errors), 1)
            self.assertEqual(parser.errors[0]["retries"], 3)
            with open(log, encoding="utf-8") as fh:
                content = fh.read()
            self.assertIn("corrupt_broken_file.pdf", content)
            self.assertIn("ParseFailure", content)

    def test_04_async_speedup_measured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parser = DocumentParser(max_workers=6, error_log=os.path.join(tmp, "e.jsonl"),
                                    backoff=0.001)
            summary = parser.run()
            self.assertGreater(summary["speedup"], 1.0)  # 实测加速比必须>1
            self.assertEqual(summary["success"], 17)
            self.assertEqual(len(parser.mysql_ledger), 17)
            self.assertEqual(len(parser.mongo_products), 17)
            self.assertEqual(len(parser.redis_snapshot), 17)


class TestTask2Recognizer(unittest.TestCase):
    """任务2：电气符号、连接关系、跨页表格表头重建。"""

    def test_05_symbols_and_review(self) -> None:
        rec = MultiModalRecognizer()
        comps = rec.recognize_symbols("QF KM FR U1 PLC SB1 SB2 M 控制回路")
        symbols = {c.symbol for c in comps}
        self.assertTrue({"QF", "KM", "FR", "U1", "PLC"} <= symbols)
        self.assertTrue(any(c.needs_review for c in comps))  # 单字符符号低置信

    def test_06_connections(self) -> None:
        rec = MultiModalRecognizer()
        comps = rec.recognize_symbols("QF KM FR U1 PLC M")
        edges = rec.extract_connections(comps)
        self.assertTrue(any(e["from"] == "QF" and e["to"] == "KM" for e in edges))
        self.assertTrue(any(e["from"] == "PLC" and e["to"] == "U1" for e in edges))

    def test_07_cross_page_table_header(self) -> None:
        rec = MultiModalRecognizer()
        table = rec.rebuild_cross_page_table([
            {"page": 1, "header": ["参数名称", "额定值", "单位"],
             "rows": [{"参数名称": "额定电压", "额定值": "380"}], "unit": "V"},
            {"page": 2, "rows": [{"参数名称": "额定功率", "额定值": "55"}], "unit": "kW"},
        ], "T1")
        self.assertEqual(table.header, ["参数名称", "额定值", "单位"])
        self.assertEqual(len(table.rows), 2)
        self.assertEqual(table.rows[1]["unit"], "kW")
        self.assertTrue(table.needs_review)  # 跨页继承需人工确认


class TestTask3Extractor(unittest.TestCase):
    """任务3：14字段抽取、清洗对照、人工复核、复合索引。"""

    def test_08_14_fields(self) -> None:
        self.assertEqual(len(FIELDS), 14)
        record = KnowledgeExtractor().extract(SAMPLE_TEXT, DOC_META)
        self.assertEqual(record["fault_code"], "ERR04")
        self.assertEqual(record["component_id"], "U1")
        self.assertEqual(record["spare_part_no"], "SP-INV-IGBT-03")
        self.assertEqual(record["root_cause"], "IGBT模块击穿")

    def test_09_cleaning_comparison_p1_p10(self) -> None:
        out = KnowledgeExtractor().run([(SAMPLE_TEXT, DOC_META)])
        self.assertEqual(len(out["comparisons"]), 10)
        self.assertEqual(out["comparisons"][0]["id"], "P1")
        self.assertEqual(out["comparisons"][-1]["id"], "P10")

    def test_10_needs_review_queue(self) -> None:
        ext = KnowledgeExtractor()
        record = ext.extract("设备编号：UNKNOWN", {})
        marked = ext.mark_review([record])
        self.assertTrue(marked[0]["needs_review"])
        self.assertEqual(len(ext.review_queue), 1)
        self.assertTrue(ext.review_queue[0]["low_confidence_fields"])

    def test_11_mongo_composite_index(self) -> None:
        indexes = KnowledgeExtractor.mongo_index_spec()
        self.assertEqual(len(indexes), 3)
        self.assertEqual(indexes[0]["keys"], [("device_id", 1), ("fault_code", 1)])


class TestTask4Chunker(unittest.TestCase):
    """任务4：LOTO不切开、跨页表头、Parent-Child、Hit@3、幂等。"""

    def test_12_loto_intact_and_long_term_meta(self) -> None:
        chunks = SemanticChunker().split_by_anchor(SAMPLE_TEXT, DOC_META)
        loto = [c for c in chunks if c.metadata["loto_intact"]]
        self.assertEqual(len(loto), 1)
        self.assertIn("【LOTO安全警告】", loto[0].text)
        self.assertIn("【/LOTO安全警告】", loto[0].text)
        self.assertFalse(any("维修步骤" in c.text for c in loto))
        self.assertTrue(all(c.metadata["memory_type"] == "long_term" for c in chunks))
        self.assertTrue(all(c.metadata["entity_id"] == "DEV-ERR04-01" for c in chunks))

    def test_13_table_header_in_chunk(self) -> None:
        text = "设备编号：DEV-01。\n\n| 参数名称 | 额定值 | 单位 |\n| 额定电压 | 380 | V |"
        chunks = SemanticChunker().split_by_anchor(text, DOC_META,
                                                   [{"header": ["参数名称", "额定值", "单位"]}])
        self.assertTrue(any(c.metadata["header_inherited"] and "表头：" in c.text
                            for c in chunks))

    def test_14_hit3_and_idempotent(self) -> None:
        chunker = SemanticChunker()
        children = chunker.split_by_anchor(SAMPLE_TEXT, DOC_META)
        schemes = {"固定切块": chunker.split_by_fixed(SAMPLE_TEXT, DOC_META),
                   "语义锚点": children,
                   "Parent-Child": chunker.build_parent_child(children)}
        rows = {r["方案"]: r["Hit@3"] for r in chunker.hit_at_3(QUERIES, schemes)}
        self.assertGreaterEqual(rows["语义锚点"], rows["固定切块"])
        self.assertGreaterEqual(rows["Parent-Child"], rows["固定切块"])
        first = chunker.dedup_and_write(children)
        second = chunker.dedup_and_write(children)
        self.assertEqual(second["new_added"], 0)
        self.assertEqual(second["duplicate_skipped"], first["total_written"])


class TestTask5Graph(unittest.TestCase):
    """任务5：五元组、MERGE Cypher、去重校验、空实体拒绝。"""

    def test_15_quintuple_cypher_and_validation(self) -> None:
        builder = KnowledgeGraphBuilder()
        out = builder.run([GRAPH_RECORD, GRAPH_RECORD])
        self.assertEqual(len(out["quintuples"]), 1)  # 重复去重
        self.assertEqual(len(out["relations"]), 4)
        self.assertIn("MERGE (d:Device", out["cypher"])
        self.assertIn("REPLACED_BY", out["cypher"])
        self.assertEqual(len(out["queries"]), 3)
        self.assertTrue(any("去重" in w for w in out["warnings"]))

    def test_16_reject_unknown_entity(self) -> None:
        bad = dict(GRAPH_RECORD, device_id="UNKNOWN")
        out = KnowledgeGraphBuilder().run([bad])
        self.assertEqual(len(out["quintuples"]), 0)
        self.assertTrue(out["warnings"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
