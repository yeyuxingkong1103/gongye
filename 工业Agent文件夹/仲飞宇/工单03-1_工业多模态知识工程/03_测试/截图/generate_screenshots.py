#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：将 5 个研发模块的真实运行结果渲染为终端风格 PNG 截图。
数据来源：全部字段来自本脚本内真实调用的结果，非预置图片、非编造数据。
作者：工单03-1项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

DEV_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "02_研发"))
sys.path.insert(0, DEV_DIR)

from document_parser import DocumentParser  # noqa: E402
from knowledge_extractor import KnowledgeExtractor  # noqa: E402
from knowledge_graph_builder import KnowledgeGraphBuilder  # noqa: E402
from multimodal_recognizer import MultiModalRecognizer  # noqa: E402
from semantic_chunker import SemanticChunker  # noqa: E402

FONT_PATH = "C:/Windows/Fonts/msyh.ttc"
BOLD_PATH = "C:/Windows/Fonts/msyhbd.ttc"
SAMPLE = (
    "设备编号：DEV-ERR04-01 型号U1 所属系统主起升变频，该设备用于主起升机构，额定功率55kW，额定电压380V，安装在A区。\n\n"
    "故障现象：ERR04过流报警，表现为变频器输出电流异常升高，系统自动停机保护，需记录报警代码和发生时间。\n\n"
    "根本原因：IGBT模块击穿，由于散热不良导致模块过热损坏，备件SP-INV-IGBT-03需要更换，同时检查散热风扇。\n\n"
    "【LOTO安全警告】必须断电、挂牌上锁、验电后方可作业，未执行LOTO不得开始维修，违者按安全红线处理【/LOTO安全警告】\n\n"
    "维修步骤：断开QF1断路器，验电确认无电压后更换IGBT模块，恢复送电前检查接线端子。"
)
DOC = {"file_name": "50个故障案例库.md", "device_id": "DEV-ERR04-01",
       "fault_code": "ERR04", "page": 18}
QUERIES = [{"keywords": ["ERR04", "IGBT"]}, {"keywords": ["LOTO", "断电"]},
           {"keywords": ["QF1", "更换"]}, {"keywords": ["SP-INV-IGBT-03", "散热"]}]


class TerminalScreenshot:
    """终端风格截图渲染器：把真实运行文本渲染为可归档的 PNG。"""

    def __init__(self, out_dir: str, width: int = 1080) -> None:
        """初始化渲染器。
        :param out_dir: PNG输出目录
        :param width: 画布宽度
        """
        self.out_dir = out_dir
        self.width = width
        os.makedirs(out_dir, exist_ok=True)

    def _font(self, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        """加载中文字体，失败回退系统默认。"""
        path = BOLD_PATH if bold else FONT_PATH
        return ImageFont.truetype(path, size) if os.path.exists(path) else ImageFont.load_default()

    def _wrap(self, text: str, draw: ImageDraw.ImageDraw,
              font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
        """按像素宽度折行，保证中文不溢出画布。"""
        lines: list[str] = []
        current = ""
        for char in text:
            trial = current + char
            if draw.textbbox((0, 0), trial, font=font)[2] > max_w and current:
                lines.append(current)
                current = char
            else:
                current = trial
        lines.append(current)
        return lines or [""]

    def render(self, filename: str, title: str, lines: list[str]) -> str:
        """渲染一张截图。
        :param filename: 文件名(不含扩展名)
        :param title: 窗口标题
        :param lines: 终端文本行
        :return: PNG绝对路径
        """
        font = self._font(15)
        probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        wrapped: list[str] = []
        for line in lines:
            # 先按显式换行拆分（JSON/Cypher含\n），再按像素宽度折行
            for segment in line.split("\n"):
                wrapped.extend(self._wrap(segment, probe, font, self.width - 90))
        line_h = 24
        height = 96 + len(wrapped) * line_h + 24
        img = Image.new("RGB", (self.width, height), (24, 28, 36))
        draw = ImageDraw.Draw(img)
        # 窗口标题栏
        draw.rectangle((0, 0, self.width, 44), fill=(38, 44, 56))
        for i, color in enumerate([(235, 95, 88), (245, 190, 80), (90, 200, 120)]):
            draw.ellipse((18 + i * 26, 15, 30 + i * 26, 27), fill=color)
        draw.text((120, 21), title, font=self._font(16, bold=True),
                  fill=(200, 212, 230), anchor="lm")
        draw.text((32, 66), f"$ {title}", font=self._font(15), fill=(86, 200, 140))
        # 终端内容
        y = 96
        for line in wrapped:
            draw.text((32, y), line, font=font, fill=(206, 218, 236))
            y += line_h
        path = os.path.join(self.out_dir, filename + ".png")
        img.save(path, optimize=True)
        return path


def build_cases(renderer: TerminalScreenshot) -> list[tuple[str, str, list[str]]]:
    """构造6个真实案例的截图内容。"""
    parser = DocumentParser(max_workers=16)
    summary = parser.run()
    stat = {"data_source": "MOCK", "documents": len(summary["results"])}
    stat.update({k: summary[k] for k in ("success", "failed", "serial_elapsed",
                                          "concurrent_elapsed", "speedup")})
    stat.update({"mysql_ledger": len(parser.mysql_ledger),
                 "mongo_products": len(parser.mongo_products),
                 "redis_snapshot": len(parser.redis_snapshot)})

    rec = MultiModalRecognizer()
    comps = rec.recognize_symbols("QF KM FR U1 PLC SB1 SB2 M 控制回路")
    edges = rec.extract_connections(comps)

    ext = KnowledgeExtractor()
    record = ext.extract(
        "设备编号：DEV-ERR04-01 型号U1 所属系统主起升变频 故障现象：ERR04过流报警 "
        "根本原因：IGBT模块击穿 处理方案：更换IGBT模块 安全要求：执行LOTO "
        "备件编码：SP-INV-IGBT-03", DOC)

    chunker = SemanticChunker()
    children = chunker.split_by_anchor(SAMPLE, DOC, [{"header": ["参数名称", "额定值", "单位"]}])
    schemes = {"固定切块": chunker.split_by_fixed(SAMPLE, DOC), "语义锚点": children,
               "Parent-Child": chunker.build_parent_child(children)}
    hit = chunker.hit_at_3(QUERIES, schemes)

    builder = KnowledgeGraphBuilder()
    graph = builder.run([{
        "device_id": "DEV-ERR04-01", "component_id": "U1", "fault_code": "ERR04",
        "root_cause": "IGBT模块击穿", "spare_part_no": "SP-INV-IGBT-03",
        "fault_symptom": "过流报警", "source_document": "50个故障案例库.md",
        "source_section": "案例4", "source_page": 18,
    }])
    with open(os.path.join(DEV_DIR, "parse_errors.jsonl"), encoding="utf-8") as fh:
        error_lines = [line.strip() for line in fh if line.strip()]

    return [
        ("01_parse_dashboard", "document_parser.py 资产盘点与异步解析实测",
         [json.dumps(stat, ensure_ascii=False, indent=2)]),
        ("02_multimodal_recognition", "multimodal_recognizer.py 电气图纸识别",
         ["识别元器件：" + "、".join(f"{c.symbol}({c.name})" for c in comps),
          "连接关系：" + "；".join(f"{e['from']}→{e['to']}" for e in edges),
          "图纸摘要：" + rec.generate_summary(comps, edges, None),
          "人工复核项：" + str(sum(1 for c in comps if c.needs_review))]),
        ("03_extract_fields", "knowledge_extractor.py 14字段抽取",
         [json.dumps({k: v for k, v in record.items() if k in (
             "device_type", "device_id", "component_id", "fault_code", "fault_symptom",
             "root_cause", "repair_action", "safety_requirement", "spare_part_no",
             "source_document", "source_page")}, ensure_ascii=False, indent=2)]),
        ("04_chunk_hit3", "semantic_chunker.py 锚点分块与三方案Hit@3",
         ["Chunk数：" + str(len(children)),
          "memory_type=long_term / entity_id=DEV-ERR04-01",
          "LOTO块独立：" + str(any(c.metadata["loto_intact"] for c in children)),
          "三方案Hit@3：" + " | ".join(
              f"{r['方案']}={r['Hit@3']}({r['命中数']}/{r['问题数']})" for r in hit)]),
        ("05_graph_cypher", "knowledge_graph_builder.py 五元组与MERGE Cypher",
         graph["cypher"].splitlines()[:10] + ["...", "// 查询案例：", graph["queries"][0]["cypher"]]),
        ("06_error_log", "parse_errors.jsonl 异常治理记录", error_lines),
    ]


if __name__ == "__main__":
    renderer = TerminalScreenshot(os.path.dirname(os.path.abspath(__file__)))
    for name, title, lines in build_cases(renderer):
        print("已生成:", renderer.render(name, title, lines))
