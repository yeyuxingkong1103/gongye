# -*- coding: utf-8 -*-
"""备件知识抽取：把《备件安全库存表》27 项转为可查询的备件实体。"""
from typing import List

from ..models import KnowledgeItem, ParsedDocument
from ..utils import normalize_text
from .rule_extractor import _table_items


class SpareExtractor:
    """抽取备件名称、型号、品牌、库存与安全线，并计算补货建议。"""

    def extract(self, doc: ParsedDocument) -> List[KnowledgeItem]:
        items = []
        for table in _table_items(doc, "备件名称"):
            header = table["header"]
            idx = {name: i for i, name in enumerate(header)}
            for row in table["rows"]:
                if len(row) < 7 or not row[idx.get("备件名称", 1)]:
                    continue
                name = row[idx.get("备件名称", 1)]
                stock = self._to_int(row[idx.get("当前库存", 5)])
                safety = self._to_int(row[idx.get("安全库存线", 6)])
                items.append(KnowledgeItem(
                    item_id=f"SP-{row[idx.get('序号', 0)]}",
                    item_type="spare_part",
                    title=name,
                    fields={
                        "seq": row[idx.get("序号", 0)], "model": row[idx.get("型号规格", 2)],
                        "brand": row[idx.get("品牌", 3)] if "品牌" in idx else None,
                        "unit": row[idx.get("单位", 4)] if "单位" in idx else None,
                        "stock": stock, "safety_stock": safety,
                        "lead_days": self._to_int(row[idx.get("采购周期(天)", 7)]) if "采购周期(天)" in idx else None,
                        "supplier": row[idx.get("主要供应商", 8)] if "主要供应商" in idx else None,
                        "abc": row[idx.get("ABC", 9)] if "ABC" in idx else None,
                        "replenish": (safety is not None and stock is not None and stock < safety),
                    },
                    source_doc_id=doc.doc_id,
                    source_anchor="备件安全库存表",
                    evidence=normalize_text("；".join(row)),
                    confidence=0.95,
                    entities=[name],
                ))
        return items

    @staticmethod
    def _to_int(value):
        """把“2 台”“1+1”等库存写法转为整数，失败返回 None（不编造）。"""
        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            return None
