# -*- coding: utf-8 -*-
"""规则类知识抽取：点检阈值、安全红线、设备台账、制度与应急流程。"""
import re
from typing import Dict, List

from ..models import KnowledgeItem, ParsedDocument
from ..utils import normalize_text, short_hash


def _table_items(doc: ParsedDocument, header_key: str) -> List[Dict]:
    """抽取表头包含关键词的表格，返回 [{header, rows, section, page}]。"""
    result = []
    current_section = ""
    for block in doc.blocks:
        if block.block_type == "heading":
            current_section = block.section or block.text
        if block.block_type == "table" and block.table and header_key in " ".join(block.table[0]):
            result.append({"header": block.table[0], "rows": block.table[1:],
                           "section": current_section, "page": block.page})
    return result


class CheckRuleExtractor:
    """点检标准 → 可执行的阈值规则（设备类别 / 检查项 / 正常范围 / 方法）。"""

    def extract(self, doc: ParsedDocument) -> List[KnowledgeItem]:
        items = []
        for table in _table_items(doc, "检查项目"):
            header = table["header"]
            idx = {name: i for i, name in enumerate(header)}
            device_class = self._device_class(table["section"])
            for row in table["rows"]:
                if len(row) < 4:
                    continue
                item_name = row[idx.get("检查项目", 1)]
                normal = row[idx.get("正常范围 / 判定标准", 3)] if "正常范围 / 判定标准" in idx else \
                    row[idx.get("正常范围", 3)]
                method = row[idx.get("检查方法", 4)] if "检查方法" in idx else ""
                items.append(KnowledgeItem(
                    item_id=f"CR-{short_hash(device_class + item_name, 8)}",
                    item_type="check_rule",
                    title=f"{device_class}｜{item_name}",
                    fields={"device_class": device_class, "item": item_name,
                            "normal_range": normal, "method": method,
                            "content": row[idx.get("检查内容", 2)]},
                    source_doc_id=doc.doc_id,
                    source_anchor=table["section"],
                    evidence=normalize_text("；".join(row)),
                    confidence=0.93,
                    entities=[device_class],
                ))
        return items

    @staticmethod
    def _device_class(section: str) -> str:
        """从完整章节标题推断设备大类，避免被括号内的“/”截断。"""
        for key in ["配电柜", "电机", "PLC", "伺服", "传感器"]:
            if key in section:
                return key
        last = section.split(" / ")[-1] if section else ""
        return last.strip("()（） ") or "通用"


class RedLineExtractor:
    """《电气安全红线十条》→ 制度条款条目。"""

    def extract(self, doc: ParsedDocument) -> List[KnowledgeItem]:
        items = []
        for table in _table_items(doc, "红线"):
            for row in table["rows"]:
                if len(row) < 2:
                    continue
                items.append(KnowledgeItem(
                    item_id=f"RL-{row[0]}",
                    item_type="policy",
                    title=f"电气安全红线第 {row[0]} 条",
                    fields={"rule_no": row[0], "rule": row[1],
                            "basis": row[2] if len(row) > 2 else None, "policy_type": "安全红线"},
                    source_doc_id=doc.doc_id,
                    source_anchor="电气安全红线十条",
                    evidence=normalize_text("；".join(row)),
                    confidence=0.96,
                    entities=["电气安全", "LOTO"],
                ))
        return items


class DeviceExtractor:
    """设备台账 → 设备实体（含编号、型号、安装地点）。"""

    def extract(self, doc: ParsedDocument) -> List[KnowledgeItem]:
        items = []
        for table in _table_items(doc, "设备编号"):
            header = table["header"]
            idx = {name: i for i, name in enumerate(header)}
            for row in table["rows"]:
                if len(row) < 3:
                    continue
                code = row[idx.get("设备编号", 0)]
                items.append(KnowledgeItem(
                    item_id=f"DV-{code}",
                    item_type="device",
                    title=row[idx.get("设备名称", 1)],
                    fields={"device_code": code, "model": row[idx.get("型号规格", 2)],
                            "manufacturer": row[idx.get("制造商", 4)] if "制造商" in idx else None,
                            "location": row[idx.get("安装地点", 6)] if "安装地点" in idx else None,
                            "rated": row[idx.get("额定参数", 7)] if "额定参数" in idx else None,
                            "status": row[idx.get("当前状态", 10)] if "当前状态" in idx else None},
                    source_doc_id=doc.doc_id,
                    source_anchor="设备台账示例",
                    evidence=normalize_text("；".join(row)),
                    confidence=0.94,
                    entities=[code, row[idx.get("设备名称", 1)]],
                ))
        return items


class PolicyExtractor:
    """制度条款与应急流程：按标题层级抽取，保留章节作为锚点。"""

    def extract(self, doc: ParsedDocument) -> List[KnowledgeItem]:
        items = []
        blocks = doc.blocks
        for i, block in enumerate(blocks):
            if block.block_type != "heading":
                continue
            title = block.text
            if not re.match(r"^(第[一二三四五六七八九十百]+[章节条]|[一二三四五六七八九十]+、|[0-9]+(\.[0-9]+)?\s)", title):
                continue
            paragraph = next((b.text for b in blocks[i + 1:i + 4] if b.block_type == "paragraph"), "")
            if len(paragraph) < 20:
                continue
            ptype = "应急流程" if re.match(r"^[0-9]\.[0-9]", title) else "管理制度"
            # 原文含 XXX / 示例占位，说明信息尚未确认，必须降低置信度并转人工
            unconfirmed = ("XXX" in paragraph) or ("示例" in paragraph and "电话" in paragraph)
            items.append(KnowledgeItem(
                item_id=f"PL-{short_hash(doc.doc_id + title, 8)}",
                item_type="emergency" if ptype == "应急流程" else "policy",
                title=title,
                fields={"policy_type": ptype, "content": normalize_text(paragraph)[:400],
                        "confirm_status": "待确认" if unconfirmed else "已确认"},
                source_doc_id=doc.doc_id,
                source_anchor=block.section or title,
                evidence=normalize_text(paragraph)[:400],
                confidence=0.58 if unconfirmed else 0.9,
                needs_review=unconfirmed,
                entities=["安全规程"],
            ))
        return items
