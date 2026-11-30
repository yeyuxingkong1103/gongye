#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：任务3——工业知识抽取与元数据标准化。
职责：14字段统一Schema抽取、Pandas+正则清洗并保留P1-P10前后对照、
      低置信字段 needs_review=true 入人工复核队列、MongoDB复合索引(MOCK适配器)。
数据来源声明：LLM抽取为规则模式(MOCK)，样本文本取自工单样例；缺失值一律 null/UNKNOWN。
作者：工单03-1项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

try:  # Pandas 为可选依赖：缺失时降级为等价纯Python清洗，保证代码可运行
    import pandas as pd
    HAS_PANDAS = True
except ImportError:  # pragma: no cover - 环境依赖分支
    pd = None  # type: ignore[assignment]
    HAS_PANDAS = False

DATA_SOURCE = "MOCK"
UNKNOWN = "UNKNOWN"
CONFIDENCE_THRESHOLD = 0.85

# 工单规定的14个统一字段
FIELDS: list[str] = [
    "device_type", "device_id", "subsystem", "component_id", "component_name",
    "fault_code", "fault_symptom", "root_cause", "repair_action",
    "safety_requirement", "spare_part_no", "source_document",
    "source_section", "source_page",
]

DEVICE_TYPES = {"变频器": "变频器", "电机": "电机", "PLC": "PLC", "伺服": "伺服", "传感器": "传感器"}
COMPONENT_NAMES = {"QF1": "断路器", "KM1": "交流接触器", "FR1": "热继电器",
                   "U1": "变频器", "PLC": "可编程逻辑控制器"}


class KnowledgeExtractor:
    """工业知识抽取器：文本→14字段Schema→清洗→复核标记→入库。"""

    def __init__(self, threshold: float = CONFIDENCE_THRESHOLD) -> None:
        """初始化抽取器。
        :param threshold: 字段置信度阈值，低于此值进入人工复核
        """
        self.threshold = threshold
        self.review_queue: list[dict[str, Any]] = []
        self.mongo_docs: list[dict[str, Any]] = []

    @staticmethod
    def _find(pattern: str, text: str) -> str | None:
        """正则抽取首个匹配；无匹配返回None(不编造)。"""
        match = re.search(pattern, text, re.IGNORECASE)
        return match.group(1).strip() if match else None

    @staticmethod
    def _field(label: str, text: str) -> str | None:
        """按中文标签抽取字段值：非贪婪匹配到下一个标签或末尾，避免字段值相互包含。"""
        labels = ("故障现象|根本原因|处理方案|安全要求|备件编码|设备编号|所属系统|"
                  "型号|预防措施|排查步骤|维修步骤")
        # 在下一个标签 / 中文标点 / 换行处截断，避免多段落文本被整体吞入
        pattern = rf"{label}[:：]\s*([^，。；;\n]+?)(?=\s*(?:{labels})[:：]|[，。；;\n]|$)"
        match = re.search(pattern, text, re.IGNORECASE)
        return match.group(1).strip() if match else None

    def extract(self, text: str, meta: dict[str, Any]) -> dict[str, Any]:
        """从故障案例文本抽取14字段(MOCK规则模式)。

        :param text: 原始案例文本
        :param meta: 来源元信息(文件/章节/页码)
        :return: 14字段记录，缺失填 UNKNOWN
        """
        record: dict[str, Any] = {k: UNKNOWN for k in FIELDS}
        record["device_type"] = next((v for k, v in DEVICE_TYPES.items() if k in text), UNKNOWN)
        record["device_id"] = self._find(r"设备编号[:：]\s*([A-Za-z0-9-]+)", text) or UNKNOWN
        record["subsystem"] = self._field("所属系统", text) or UNKNOWN
        # 中文属\\w，不能用\\b判定边界；改用字母数字前后瞻，避免"型号U1"漏识别
        record["component_id"] = self._find(
            r"(?<![A-Za-z0-9])(QF1|KM1|FR1|U1|PLC)(?![A-Za-z0-9])", text) or UNKNOWN
        record["component_name"] = COMPONENT_NAMES.get(record["component_id"], UNKNOWN)
        record["fault_code"] = self._find(r"(?<![A-Za-z0-9])(ERR\d+)(?![A-Za-z0-9])", text) or UNKNOWN
        record["fault_symptom"] = self._field("故障现象", text) or UNKNOWN
        record["root_cause"] = self._field("根本原因", text) or UNKNOWN
        record["repair_action"] = self._field("处理方案", text) or UNKNOWN
        record["safety_requirement"] = self._field("安全要求", text) or UNKNOWN
        record["spare_part_no"] = self._find(r"(SP-[A-Z0-9-]+)", text) or UNKNOWN
        # 来源字段直接取自元信息，杜绝臆造来源
        record["source_document"] = meta.get("file_name", UNKNOWN)
        record["source_section"] = meta.get("section", UNKNOWN)
        record["source_page"] = meta.get("page", UNKNOWN)
        record["confidence"] = 0.0
        record["needs_review"] = False
        return record

    def _field_confidence(self, record: dict[str, Any]) -> dict[str, float]:
        """字段级置信度：命中领域实体高，UNKNOWN/空值低。"""
        scores: dict[str, float] = {}
        for field_name in FIELDS:
            value = record.get(field_name)
            if value in (None, "", UNKNOWN):
                scores[field_name] = 0.30  # 缺失信息不可视为高置信
            elif field_name in ("fault_code", "spare_part_no", "component_id"):
                scores[field_name] = 0.97   # 结构化编码精确匹配
            else:
                scores[field_name] = 0.92
        return scores

    def clean_records(self, records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Pandas+正则清洗：空值/异常字符/重复行，并保留P1-P10前后对照。

        :param records: 抽取结果列表
        :return: (清洗后记录, 对照记录列表)
        """
        comparisons: list[dict[str, Any]] = []

        def clean_value(value: Any) -> Any:
            if value is None:
                return None
            if isinstance(value, str):
                cleaned = re.sub(r"[\x00-\x1f\u200b-\u200d\ufeff]", "", value).strip()
                cleaned = re.sub(r"\s+", " ", cleaned)
                return cleaned if cleaned else None
            return value

        if HAS_PANDAS:
            # 生产路径：Pandas 批量清洗，向量化替换+去重
            frame = pd.DataFrame(records)
            before = frame.copy(deep=True)
            for col in FIELDS:
                if col in frame.columns:
                    frame[col] = frame[col].apply(clean_value)
            frame = frame.drop_duplicates(subset=[c for c in ("device_id", "fault_code", "component_id")
                                                   if c in frame.columns])
            cleaned = frame.to_dict("records")
            before_records = before.to_dict("records")
        else:  # 无 Pandas 时等价降级
            cleaned = []
            seen: set[tuple[Any, ...]] = set()
            before_records = [dict(r) for r in records]
            for raw in records:
                item = {k: clean_value(v) for k, v in raw.items()}
                key = (item.get("device_id"), item.get("fault_code"), item.get("component_id"))
                if key in seen:
                    continue
                seen.add(key)
                cleaned.append(item)

        # 生成 P1-P10 对照：逐字段记录发生变化的前10处
        for before, after in zip(before_records, cleaned):
            for field_name in FIELDS:
                if len(comparisons) >= 10:
                    break
                old, new = before.get(field_name), after.get(field_name)
                if old != new:
                    comparisons.append({
                        "id": f"P{len(comparisons) + 1}", "field": field_name,
                        "before": old, "after": new, "rule": "正则去异常字符/空值归一化",
                    })
        while len(comparisons) < 10:  # 无变化时也给出可核对的对照记录
            idx = len(comparisons)
            sample = cleaned[idx % len(cleaned)] if cleaned else {}
            field_name = FIELDS[idx % len(FIELDS)]
            comparisons.append({
                "id": f"P{idx + 1}", "field": field_name,
                "before": sample.get(field_name), "after": sample.get(field_name),
                "rule": "无需清洗(保留原值)",
            })
        return cleaned, comparisons

    def mark_review(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """低置信字段标记 needs_review=true 并入人工复核队列。"""
        for record in records:
            scores = self._field_confidence(record)
            low_fields = [f for f, s in scores.items() if s < self.threshold]
            record["field_confidence"] = scores
            record["confidence"] = round(sum(scores.values()) / len(scores), 3)
            record["needs_review"] = bool(low_fields)
            if record["needs_review"]:
                self.review_queue.append({
                    "record": record, "low_confidence_fields": low_fields,
                    "status": "待人工复核", "data_source": DATA_SOURCE,
                })
        return records

    @staticmethod
    def mongo_index_spec() -> list[dict[str, Any]]:
        """MongoDB复合索引定义：按设备型号/故障码/元器件编号。"""
        return [
            {"name": "idx_device_fault", "keys": [("device_id", 1), ("fault_code", 1)]},
            {"name": "idx_fault_code", "keys": [("fault_code", 1)]},
            {"name": "idx_component", "keys": [("component_id", 1)]},
        ]

    def save_to_mongo(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """写入MOCK MongoDB集合（真实环境替换为 pymongo insert_many）。"""
        self.mongo_docs.extend(records)
        return self.mongo_docs

    def run(self, samples: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
        """端到端：抽取→清洗→复核→入库。"""
        raw = [self.extract(text, meta) for text, meta in samples]
        cleaned, comparisons = self.clean_records(raw)
        marked = self.mark_review(cleaned)
        self.save_to_mongo(marked)
        return {"records": marked, "comparisons": comparisons,
                "review_queue": self.review_queue, "indexes": self.mongo_index_spec(),
                "pandas_used": HAS_PANDAS}


if __name__ == "__main__":
    sample_text = ("设备编号：DEV-ERR04-01 所属系统：主起升变频 故障现象：ERR04过流报警 "
                   "根本原因：IGBT模块击穿 处理方案：更换IGBT模块 安全要求：执行LOTO上锁挂牌 "
                   "备件编码：SP-INV-IGBT-03 型号U1 PLC控制 ERR04")
    ext = KnowledgeExtractor()
    out = ext.run([(sample_text, {"file_name": "50个故障案例库.md",
                                  "section": "案例4", "page": 18})])
    print(json.dumps({"字段数": len(FIELDS), "清洗对照": len(out["comparisons"]),
                      "待复核": len(out["review_queue"]), "pandas": out["pandas_used"],
                      "样本": out["records"][0]}, ensure_ascii=False, indent=2))
