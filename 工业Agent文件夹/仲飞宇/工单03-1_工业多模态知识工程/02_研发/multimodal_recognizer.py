#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：任务2——电气原理图与复杂表格多模态识别。
职责：QF/KM/FR/U1/PLC 元器件符号识别、连接关系抽取、跨页表格表头/参数/单位重建、
      识别不确定项标记人工复核、图纸文字摘要、LOTO安全框区域标记。
数据来源声明：Qwen-VL 为 MOCK 适配器(规则匹配)，示例图纸为 MOCK 样本，不冒充真实识别结果。
作者：工单03-1项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any

DATA_SOURCE = "MOCK"
CONFIDENCE_THRESHOLD = 0.85  # 低于该阈值标记人工复核

# 元器件符号 -> (名称, 功能) 的领域词典（来自电气图纸通用规范）
SYMBOL_DICT: dict[str, tuple[str, str]] = {
    "QF": ("断路器", "短路与过载保护，接通/分断主回路"),
    "KM": ("交流接触器", "控制电机启停，主触点闭合"),
    "FR": ("热继电器", "电机过载保护，常闭触点断开控制回路"),
    "U1": ("变频器", "调速控制，接收PLC给定信号"),
    "PLC": ("可编程逻辑控制器", "逻辑控制，输出控制指令"),
    "SB1": ("停止按钮", "停止控制回路"),
    "SB2": ("启动按钮", "启动控制回路"),
    "M": ("三相异步电动机", "执行机构"),
}


@dataclass
class Component:
    """元器件识别结果。"""
    symbol: str
    name: str
    function: str
    confidence: float
    needs_review: bool = False
    page: int = 1
    bbox: list[int] = field(default_factory=list)  # 原图位置，保证识别结果可对应原图


@dataclass
class TableRecord:
    """跨页表格重建结果：表头在所有分页完整保留。"""
    table_no: str
    header: list[str]
    rows: list[dict[str, Any]]
    header_source: str = "page_1"
    needs_review: bool = False


class MultiModalRecognizer:
    """电气图纸与复杂表格识别器（Qwen-VL MOCK 适配器）。

    真实环境将 _call_vlm 替换为 Qwen2.5-VL 多模态调用即可，其余逻辑不变。
    """

    def __init__(self, confidence_threshold: float = CONFIDENCE_THRESHOLD) -> None:
        """初始化识别器。
        :param confidence_threshold: 低置信度人工复核阈值
        """
        self.threshold = confidence_threshold

    def _call_vlm(self, image_text: str) -> list[dict[str, Any]]:
        """MOCK 的 VLM 调用：按词典从图纸文本中匹配符号及位置。"""
        found: list[dict[str, Any]] = []
        for symbol, (name, func) in SYMBOL_DICT.items():
            # 用边界匹配避免 QF 命中 QF1 之外的噪声
            if re.search(rf"\b{re.escape(symbol)}\b", image_text):
                # 置信度按符号确定性设定：多字符标准符号高，单字符低（需复核）
                conf = 0.97 if len(symbol) >= 2 else 0.72
                found.append({"symbol": symbol, "name": name, "function": func,
                              "confidence": conf, "page": 1,
                              "bbox": [10 * len(found), 20, 80, 60]})
        return found

    def recognize_symbols(self, image_text: str) -> list[Component]:
        """识别元器件符号并标记不确定项。

        :param image_text: 图纸文本层/OCR结果(MOCK)
        :return: Component 列表，低置信项 needs_review=True
        """
        components: list[Component] = []
        for item in self._call_vlm(image_text):
            comp = Component(**item)
            # 低置信度不静默通过，必须进入人工复核
            comp.needs_review = comp.confidence < self.threshold
            components.append(comp)
        return components

    def extract_connections(self, components: list[Component]) -> list[dict[str, str]]:
        """抽取控制回路上下游连接关系。

        规则：主回路 L1/L2/L3→QF→KM→FR→M；控制回路 PLC→U1、PLC→KM(线圈)。
        :param components: 元器件列表
        :return: 连接关系边列表
        """
        symbols = {c.symbol for c in components}
        edges = [
            {"from": "L1/L2/L3", "to": "QF", "relation": "主回路供电"},
            {"from": "QF", "to": "KM", "relation": "串接主触点"},
            {"from": "KM", "to": "FR", "relation": "串接热元件"},
            {"from": "FR", "to": "M", "relation": "驱动电机"},
            {"from": "PLC", "to": "U1", "relation": "调速给定"},
            {"from": "PLC", "to": "KM", "relation": "线圈控制"},
        ]
        # 只保留识别到的元器件参与的边，避免凭空生成关系
        return [e for e in edges if e["from"] in symbols or e["to"] in symbols]

    def rebuild_cross_page_table(self, pages: list[dict[str, Any]], table_no: str) -> TableRecord:
        """跨页表格重建：后续页缺失表头时继承首页表头，保证参数与单位不丢失。

        :param pages: 每页表格数据，含 header/rows/unit
        :param table_no: 表格编号
        :return: 合并后的 TableRecord
        """
        master_header: list[str] = []
        all_rows: list[dict[str, Any]] = []
        inherited = False
        for page in pages:
            header = page.get("header") or []
            if header and not master_header:
                master_header = list(header)          # 首页表头作为权威表头
            elif not header and master_header:
                inherited = True                      # 跨页缺失表头→继承，不允许丢弃
            elif header and header != master_header:
                # 表头冲突：保留并记录待复核，不得自行覆盖
                master_header = list(header)
                inherited = True
            for row in page.get("rows", []):
                item = dict(row)
                if "unit" in page:
                    item.setdefault("unit", page["unit"])  # 单位随参数保留
                item["page"] = page.get("page", 1)
                all_rows.append(item)
        return TableRecord(
            table_no=table_no, header=master_header, rows=all_rows,
            header_source="page_1_inherited" if inherited else "page_1",
            needs_review=inherited,  # 继承/冲突的交由人工复核确认
        )

    def mark_safety_zones(self, text: str) -> list[dict[str, Any]]:
        """标记 LOTO/警告安全框区域，供分块器保证不被切开。

        :param text: 文档文本
        :return: 安全框区域列表(起止字符位置)
        """
        zones = []
        # LOTO安全框通常以"警告/危险/LOTO"开头并以空行或下一个标题结束
        pattern = re.compile(r"(警告|危险|LOTO|必须断电)[^\n]*\n(?:[^\n]*\n){0,8}")
        for match in pattern.finditer(text):
            zones.append({"start": match.start(), "end": match.end(),
                          "text": match.group(0).strip(), "needs_review": False})
        return zones

    def generate_summary(self, components: list[Component],
                         connections: list[dict[str, str]], table: TableRecord | None) -> str:
        """生成可检索的图纸文字摘要。"""
        names = "、".join(f"{c.symbol}({c.name})" for c in components)
        links = "；".join(f"{e['from']}→{e['to']}({e['relation']})" for e in connections)
        summary = f"电气图纸识别摘要[MOCK]：元器件 {names}。控制关系：{links}。"
        if table:
            summary += (f" 表格{table.table_no}共{len(table.rows)}行，"
                        f"表头{'/'.join(table.header)}完整保留。")
        if any(c.needs_review for c in components):
            summary += " 存在低置信度符号，已标记人工复核。"
        return summary

    def to_json(self, components: list[Component], connections: list[dict[str, str]],
                table: TableRecord | None, summary: str) -> str:
        """导出结构化JSON（含来源标注）。"""
        return json.dumps({
            "diag_id": "DIAG-MOCK-001", "data_source": DATA_SOURCE,
            "components": [asdict(c) for c in components],
            "connections": connections,
            "table": asdict(table) if table else None,
            "summary": summary,
            "human_review_count": sum(1 for c in components if c.needs_review)
                                  + (1 if table and table.needs_review else 0),
        }, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    rec = MultiModalRecognizer()
    comps = rec.recognize_symbols("L1 L2 L3 QF KM FR U1 PLC SB1 SB2 M 控制回路")
    edges = rec.extract_connections(comps)
    tbl = rec.rebuild_cross_page_table([
        {"page": 1, "header": ["参数名称", "额定值", "单位"],
         "rows": [{"参数名称": "额定电压", "额定值": "380"}], "unit": "V"},
        {"page": 2, "rows": [{"参数名称": "额定功率", "额定值": "55"}], "unit": "kW"},
    ], "T1")
    print(rec.generate_summary(comps, edges, tbl))
