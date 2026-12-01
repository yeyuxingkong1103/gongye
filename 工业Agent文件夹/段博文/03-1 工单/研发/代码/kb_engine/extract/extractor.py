# -*- coding: utf-8 -*-
"""知识抽取调度：按文档类型选择抽取器，做跨格式去重、备件关联与复核标记。"""
from typing import Dict, List, Tuple

from ..models import KnowledgeItem, ParsedDocument, ReviewItem
from ..utils import short_hash
from .cleaning import DataCleaner
from .fault_extractor import FaultCaseExtractor
from .rule_extractor import (CheckRuleExtractor, DeviceExtractor, PolicyExtractor,
                             RedLineExtractor)
from .spare_extractor import SpareExtractor

# 故障文本关键词 → 备件名称（用于建立“措施—备件”关系，不凭空生成备件）
SPARE_KEYWORDS = {
    "轴承": "深沟球轴承", "接触器": "交流接触器", "热继电器": "热继电器",
    "断路器": "塑壳断路器", "变频器": "变频器", "伺服驱动器": "伺服驱动器",
    "编码器": "增量编码器", "开关电源": "开关电源", "交换机": "工业交换机",
    "熔断器": "熔断器+熔芯", "熔芯": "熔断器+熔芯", "接近开关": "接近开关",
    "光电开关": "光电开关", "PT100": "PT100 温度传感器", "压力变送器": "压力变送器",
    "光幕": "安全光幕", "风扇": "柜顶轴流风扇", "DP 头": "PROFIBUS 总线接头",
    "总线接头": "PROFIBUS 总线接头", "电机": "三相异步电机",
}
SAFETY_KEYWORDS = {
    "停电": 3, "验电": 4, "挂牌": 5, "接地线": 6, "两票": 1, "作业票": 1,
    "严禁约时": 2, "强送": 7, "灭火": 8,
}


class KnowledgeExtractor:
    """六类知识条目的统一抽取入口。"""

    def __init__(self) -> None:
        self.fault = FaultCaseExtractor()
        self.check = CheckRuleExtractor()
        self.redline = RedLineExtractor()
        self.device = DeviceExtractor()
        self.policy = PolicyExtractor()
        self.spare = SpareExtractor()
        self.cleaner = DataCleaner()

    def run(self, docs: List[ParsedDocument]) -> Tuple[List[KnowledgeItem], List[ReviewItem]]:
        """抽取全部条目并去重，返回（条目, 复核队列）。"""
        ordered = sorted(docs, key=lambda d: (0 if "/repo/" in "/" + d.meta.get("rel_path", "") else 1))
        items: List[KnowledgeItem] = []
        for doc in ordered:
            items.extend(self._extract_doc(doc))
        items = self._dedupe(items)
        items = self._link_spare_and_safety(items)
        cleaned = self.cleaner.clean_items([i.to_dict() for i in items], "all_items")
        items = [KnowledgeItem(**row) for row in cleaned]
        review = self._build_review(items)
        return items, review

    def _extract_doc(self, doc: ParsedDocument) -> List[KnowledgeItem]:
        """按业务目录/文件名分派抽取器。

        `generated/` 下的 DOCX/PDF/XLSX 是 Markdown 权威源的格式副本，
        只参与“解析保真度”校验，不重复抽取知识，避免同一案例多份入库。
        """
        rel = doc.meta.get("rel_path", "")
        if rel.startswith("generated/"):
            return []
        if "50个故障案例库" in rel:
            return self.fault.extract(doc)
        if "日点检表" in rel or "周点检表" in rel:
            return self.check.extract(doc)
        if "备件安全库存表" in rel:
            return self.spare.extract(doc)
        if "设备台账示例" in rel:
            return self.device.extract(doc)
        if "电气安全红线十条" in rel:
            return self.redline.extract(doc)
        if "应急预案" in rel or "管理制度汇编" in rel:
            return self.policy.extract(doc)
        return []

    @staticmethod
    def _dedupe(items: List[KnowledgeItem]) -> List[KnowledgeItem]:
        """跨格式（md/docx/pdf/xlsx）去重：同类型+同标题+同锚点只保留一条。"""
        seen, output = set(), []
        for item in items:
            key = (item.item_type, item.title, item.source_anchor)
            if key in seen:
                continue
            seen.add(key)
            output.append(item)
        return output

    @staticmethod
    def _link_spare_and_safety(items: List[KnowledgeItem]) -> List[KnowledgeItem]:
        """为故障案例补充“所需备件”和“适用安全条款”，全部来自已有知识。"""
        spare_titles = {i.title for i in items if i.item_type == "spare_part"}
        for item in items:
            if item.item_type != "fault_case":
                continue
            text = " ".join(str(v) for v in item.fields.values() if v)
            spares = []
            for keyword, spare in SPARE_KEYWORDS.items():
                if keyword in text and spare in spare_titles and spare not in spares:
                    spares.append(spare)
            item.fields["spare_parts"] = spares
            rules = []
            for keyword, rule_no in SAFETY_KEYWORDS.items():
                if keyword in text:
                    rules.append(f"电气安全红线第 {rule_no} 条")
            item.fields["safety_rules"] = sorted(set(rules), key=lambda s: int(s.split("第 ")[1].split(" ")[0]))
        return items

    @staticmethod
    def _build_review(items: List[KnowledgeItem]) -> List[ReviewItem]:
        """低置信度条目 + 字段缺失条目进入人工复核队列。"""
        queue = []
        for item in items:
            missing = [k for k in ("根本原因", "处理方案") if item.item_type == "fault_case" and not item.fields.get(k)]
            if item.needs_review or missing:
                reason = "置信度低于阈值" if item.needs_review else f"字段缺失：{'、'.join(missing)}"
                queue.append(ReviewItem(
                    item_id=item.item_id, item_type=item.item_type, reason=reason,
                    confidence=item.confidence,
                    payload={"title": item.title, "fields": item.fields,
                             "source_doc_id": item.source_doc_id},
                ))
        return queue


def item_fingerprint(item: KnowledgeItem) -> str:
    """条目指纹，供增量更新比对。"""
    return short_hash(item.item_id + str(item.fields), 12)
