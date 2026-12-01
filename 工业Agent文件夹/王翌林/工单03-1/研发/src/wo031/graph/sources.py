# -*- coding: utf-8 -*-
"""知识图谱外部数据源加载：设备台账、备件库存、日点检、安全红线、图纸。"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List

from ..common.config import CONFIG
from ..common.utils import json_read

DEVICE_ID = "EQ-PORT-CRANE-03"
SAFETY_ID = "SAFETY:LOTO"
CATEGORY_TO_TYPE = {"配电柜": "配电柜", "电机": "电机", "PLC": "PLC",
                    "伺服": "伺服", "传感器": "传感器", "通讯": "工业通讯"}


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def md_tables(text: str) -> List[tuple]:
    """解析 Markdown 表格，返回 [(header, rows)]。"""
    blocks, current = [], []
    for line in text.splitlines():
        if line.strip().startswith("|") and line.count("|") >= 2:
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    tables = []
    for block in blocks:
        clean = [b for b in block if not re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", b)]
        if len(clean) < 2:
            continue
        header = [c.strip() for c in clean[0].strip().strip("|").split("|")]
        rows = [[c.strip() for c in row.strip().strip("|").split("|")] for row in clean[1:]]
        tables.append((header, rows))
    return tables


def row_dict(header: List[str], row: List[str]) -> Dict[str, str]:
    return {header[i]: row[i] for i in range(min(len(header), len(row)))}


def device_type_of(name: str) -> str:
    for keyword, dtype in (("变频器", "变频器"), ("伺服", "伺服"), ("PLC", "PLC"),
                           ("电机", "电机"), ("交换机", "工业通讯"), ("传感器", "传感器")):
        if keyword in name:
            return dtype
    return ""


def load_safety(graph) -> None:
    text = (CONFIG.KNOWLEDGE_DIR / "制度文件" / "电气安全红线十条.md").read_text(encoding="utf-8")
    graph.add_node(SAFETY_ID, "SafetyRule", name="LOTO 停电验电放电挂牌上锁安全红线",
                   source="制度文件/电气安全红线十条.md",
                   evidence="电气安全红线十条.md 第3条")
    for line in text.splitlines():
        if "第3条" in line or "第 3 条" in line:
            graph.g.nodes[SAFETY_ID]["detail"] = line.strip()[:300]


def load_devices(graph) -> None:
    text = (CONFIG.KNOWLEDGE_DIR / "台账与票样" / "设备台账示例.md").read_text(encoding="utf-8")
    for header, rows in md_tables(text):
        if "设备编号" not in header:
            continue
        for row in rows:
            data = row_dict(header, row)
            device_id = data.get("设备编号", "")
            if not device_id:
                continue
            node_id = f"DEV:{device_id}"
            graph.add_node(node_id, "Device", name=data.get("设备名称", device_id),
                           model=data.get("型号规格", ""), location=data.get("安装地点", ""),
                           status=data.get("当前状态", ""),
                           source="台账与票样/设备台账示例.md",
                           evidence=f"设备台账 静态信息表 {device_id}")
            device_type = device_type_of(data.get("设备名称", ""))
            if device_type:
                graph.add_node(f"DEVTYPE:{device_type}", "DeviceType", name=device_type,
                               evidence="案例库分类体系")
                graph.add_edge(node_id, f"DEVTYPE:{device_type}", "HAS_DEVICE",
                               evidence="设备台账示例.md 静态信息表")


def load_spares(graph) -> None:
    text = (CONFIG.KNOWLEDGE_DIR / "备件管理" / "备件安全库存表.md").read_text(encoding="utf-8")
    for header, rows in md_tables(text):
        if "备件名称" not in header:
            continue
        for row in rows:
            data = row_dict(header, row)
            model = data.get("型号规格", "")
            if not model:
                continue
            graph.add_node(f"SPARE:{model}", "Spare", name=data.get("备件名称", model),
                           part_no=model, stock=data.get("当前库存", ""),
                           safety_stock=data.get("安全库存线", ""),
                           supplier=data.get("主要供应商", ""), abc=data.get("ABC", ""),
                           source="备件管理/备件安全库存表.md",
                           evidence=f"备件安全库存表 第{data.get('序号', '?')}项")


def load_inspections(graph) -> None:
    text = (CONFIG.KNOWLEDGE_DIR / "点检标准" / "日点检表.md").read_text(encoding="utf-8")
    node_no = 0
    for segment in re.split(r"\n(?=##\s)", text):
        first = segment.splitlines()[0] if segment else ""
        heading = re.match(r"^##\s*[一二三四五六七八九十]+、(.+)$", first)
        if not heading:
            continue
        category = heading.group(1).strip()
        device_type = CATEGORY_TO_TYPE.get(category.split("（")[0].strip(), "")
        for header, rows in md_tables(segment):
            if "检查项目" not in header:
                continue
            for row in rows:
                data = row_dict(header, row)
                name = data.get("检查项目", "")
                if not name:
                    continue
                node_no += 1
                node_id = f"INSPECT:{node_no:03d}"
                graph.add_node(node_id, "InspectionStandard", name=name,
                               standard=data.get("正常范围 / 判定标准", ""),
                               method=data.get("检查方法", ""), category=device_type or category,
                               source="点检标准/日点检表.md",
                               evidence=f"日点检表 {category} 第{node_no}项")
                if device_type:
                    graph.add_edge(f"DEVTYPE:{device_type}", node_id, "CHECKED_BY",
                                   evidence=f"日点检表 {category}")


def load_drawing(graph, multimodal: Dict) -> None:
    drawing = (multimodal or {}).get("drawing") or {}
    if not drawing.get("components"):
        return
    graph.add_node(f"DEV:{DEVICE_ID}", "Device", name="港口门机主起升机构",
                   location="华东基地", evidence="变频器ERR04故障专题.md")
    for comp in drawing["components"]:
        node_id = f"CMP:{comp['tag']}"
        graph.add_node(node_id, "Component", name=comp.get("name") or comp["tag"],
                       type=comp.get("type"), evidence=comp.get("evidence", "图纸"))
        graph.add_edge(f"DEV:{DEVICE_ID}", node_id, "CONTAINS",
                       comp.get("evidence", "图纸"), confidence=comp.get("confidence"))


def load_ledger_components(graph) -> None:
    """按设备台账名称中的部件关键词建立 设备-包含->部件 关系（证据=台账）。"""
    for node_id, data in list(graph.g.nodes(data=True)):
        if data.get("label") != "Device":
            continue
        for comp in ("电机", "PLC", "伺服", "变频器", "交换机", "传感器"):
            if comp in str(data.get("name", "")):
                graph.add_node(f"CMP:{comp}", "Component", name=comp, evidence=data.get("evidence"))
                graph.add_edge(node_id, f"CMP:{comp}", "CONTAINS", data.get("evidence", "设备台账"))


def load_multimodal() -> Dict:
    return json_read(CONFIG.INDEX_DIR / "multimodal_result.json", {})
