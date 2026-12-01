# -*- coding: utf-8 -*-
"""源资产准备脚本（一次性执行）。

作用：
1. 把 Markdown 知识库补充为 DOCX / XLSX / PDF 等多格式资产，覆盖“多格式解析”要求；
2. 把《备件安全库存表》生成为跨两页、第二页带“续表”的 PDF，用于验证跨页表头重建；
3. 生成 4 张矢量电气图纸（PDF + PNG），用于验证元器件/连接关系识别；
4. 为原型界面图片生成 OCR 标注旁车文件（离线可复现）。

注意：本脚本只在“准备演示数据”时执行一次，流水线运行不依赖它。
"""
import json
import re
import sys
from pathlib import Path

import pymupdf
from docx import Document
from openpyxl import Workbook

CODE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE_DIR))
from kb_engine import config  # noqa: E402

SRC = config.SOURCE_DIR
REPO = SRC / "repo"
GEN = SRC / "generated"
DRAW = SRC / "drawings"
IMGS = SRC / "images"
FONT = "china-s"   # PyMuPDF 内置简体中文字体


def md_table_rows(md_path: Path, header_key: str) -> list:
    """从 Markdown 中提取包含指定表头的表格行。"""
    lines = md_path.read_text(encoding="utf-8").splitlines()
    rows, capture = [], False
    for line in lines:
        if line.strip().startswith("|") and header_key in line:
            capture = True
            continue
        if capture and line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells):
                continue
            rows.append(cells)
        elif capture and not line.strip().startswith("|"):
            break
    return rows


def make_docx() -> list:
    """把 3 篇制度/预案类 Markdown 转成 DOCX。"""
    targets = ["制度文件/电气设备管理制度汇编.md", "制度文件/电气安全红线十条.md",
               "应急演练/电气设备应急预案.md"]
    out = []
    (GEN / "docx").mkdir(parents=True, exist_ok=True)
    for rel in targets:
        md = (REPO / rel).read_text(encoding="utf-8").splitlines()
        doc = Document()
        for line in md:
            if line.startswith("#"):
                level = len(line) - len(line.lstrip("#"))
                doc.add_heading(line.lstrip("# ").strip(), level=min(level, 4))
            elif line.strip().startswith("|"):
                continue
            elif line.strip():
                doc.add_paragraph(re.sub(r"[*`]", "", line.strip()))
        path = GEN / "docx" / (Path(rel).stem + ".docx")
        doc.save(path)
        out.append(path)
    return out


def make_xlsx(rows: list) -> Path:
    """把备件表写成 Excel，保留 27 项与表头。"""
    (GEN / "xlsx").mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "备件安全库存"
    header = ["序号", "备件名称", "型号规格", "品牌", "单位", "当前库存",
              "安全库存线", "采购周期(天)", "主要供应商", "ABC"]
    ws.append(header)
    for r in rows:
        ws.append(r[:10])
    ws.append([])
    ws.append(["注", "低于安全库存线即触发补货；A 类 1+1 备货。"])
    path = GEN / "xlsx" / "备件安全库存表.xlsx"
    wb.save(path)
    return path


def make_cross_page_pdf(rows: list) -> Path:
    """生成跨两页表格 PDF：第一页表头+前 14 行，第二页“续表”+后 13 行。"""
    (GEN / "pdf").mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    header = ["序号", "备件名称", "型号规格", "品牌", "当前库存", "安全库存线", "ABC"]
    col_w = [40, 150, 280, 90, 80, 90, 60]
    x_start, y_start, row_h = 40, 90, 26
    page_w = sum(col_w) + 80

    def draw_table(page, data, page_no, continued=False):
        page.insert_text((40, 46), "备件安全库存表（跨页示例）", fontname=FONT, fontsize=15)
        if continued:
            page.insert_text((40, 70), "续表（第 2 页）", fontname=FONT, fontsize=9, color=(0.4, 0.4, 0.4))
        y = y_start
        page.draw_rect(pymupdf.Rect(x_start, y, x_start + sum(col_w), y + row_h), color=(0, 0, 0))
        x = x_start
        for w, h in zip(col_w, header):
            page.insert_text((x + 4, y + 17), h, fontname=FONT, fontsize=8)
            page.draw_line((x, y), (x, y + row_h + row_h * len(data)), color=(0, 0, 0))
            x += w
        page.draw_line((x, y), (x, y + row_h + row_h * len(data)), color=(0, 0, 0))
        for ridx, row in enumerate(data, start=1):
            yy = y + row_h * ridx
            page.draw_line((x_start, yy), (x_start + sum(col_w), yy), color=(0, 0, 0))
            x = x_start
            for w, cell in zip(col_w, row):
                page.insert_text((x + 4, yy + 17), str(cell)[:40], fontname=FONT, fontsize=7.5)
                x += w
        page.insert_text((40, y + row_h * (len(data) + 2)), f"第 {page_no} 页",
                         fontname=FONT, fontsize=8)

    p1 = doc.new_page(width=page_w, height=842)
    draw_table(p1, rows[:14], 1)
    p2 = doc.new_page(width=page_w, height=842)
    draw_table(p2, rows[14:], 2, continued=True)
    path = GEN / "pdf" / "备件安全库存表_跨页.pdf"
    doc.save(path)
    doc.close()
    return path


DRAWINGS = [
    {"name": "图纸_A_主起升变频控制回路", "title": "港口门机主起升变频控制回路图",
     "boxes": [("QF1", "断路器", "主回路总开关", 50, 115), ("KM1", "接触器", "主接触器", 245, 115),
               ("FR1", "热继电器", "过载保护", 440, 115), ("U1", "变频器", "汇川MD500", 50, 265),
               ("M1", "电动机", "主起升电机", 245, 265), ("HL1", "指示灯", "故障指示", 440, 265)],
     "wires": [("QF1", "KM1"), ("KM1", "FR1"), ("FR1", "U1"), ("U1", "M1"), ("M1", "HL1")]},
    {"name": "图纸_B_PLC控制柜端子接线图", "title": "PLC 控制柜端子接线图",
     "boxes": [("QF2", "断路器", "控制电源", 50, 115), ("FU1", "熔断器", "DC24V", 245, 115),
               ("PLC1", "控制器", "S7-1200", 440, 115), ("KA1", "继电器", "中间继电器", 50, 265),
               ("SB1", "按钮", "启动按钮", 245, 265), ("HL2", "指示灯", "运行指示", 440, 265)],
     "wires": [("QF2", "FU1"), ("FU1", "PLC1"), ("PLC1", "KA1"), ("KA1", "HL2"), ("SB1", "KA1")]},
    {"name": "图纸_C_门机主起升单线图", "title": "门机主起升系统单线图",
     "boxes": [("QS1", "隔离开关", "电源隔离", 50, 115), ("QF3", "断路器", "主保护", 245, 115),
               ("T1", "变压器", "控制变压器", 440, 115), ("U2", "变频器", "起升驱动", 50, 265),
               ("M2", "电动机", "起升电机", 245, 265)],
     "wires": [("QS1", "QF3"), ("QF3", "T1"), ("QF3", "U2"), ("U2", "M2")]},
    {"name": "图纸_D_传感器接线图", "title": "现场传感器接线图",
     "boxes": [("FU2", "熔断器", "DC24V", 50, 115), ("PLC2", "控制器", "远程IO", 245, 115),
               ("SB2", "按钮", "急停", 440, 115), ("KA3", "继电器", "信号隔离", 50, 265),
               ("FR2", "热继电器", "电机保护", 245, 265)],
     "wires": [("FU2", "PLC2"), ("SB2", "PLC2"), ("PLC2", "KA3"), ("KA3", "FR2")]},
]


def make_drawings() -> list:
    """生成矢量图纸 PDF 并渲染 PNG。"""
    DRAW.mkdir(parents=True, exist_ok=True)
    out = []
    for spec in DRAWINGS:
        doc = pymupdf.open()
        page = doc.new_page(width=720, height=430)
        page.insert_text((40, 40), spec["title"], fontname=FONT, fontsize=16)
        positions = {}
        for code, ctype, desc, x, y in spec["boxes"]:
            rect = pymupdf.Rect(x, y, x + 130, y + 62)
            page.draw_rect(rect, color=(0.1, 0.2, 0.4), width=1.2)
            page.insert_text((x + 8, y + 22), code, fontname=FONT, fontsize=11)
            page.insert_text((x + 8, y + 38), ctype, fontname=FONT, fontsize=8)
            page.insert_text((x + 8, y + 54), desc, fontname=FONT, fontsize=7)
            positions[code] = rect
        for a, b in spec["wires"]:
            ra, rb = positions[a], positions[b]
            if abs(ra.y0 - rb.y0) < 5:          # 同一行：右边缘 → 左边缘
                p1 = (ra.x1, (ra.y0 + ra.y1) / 2)
                p2 = (rb.x0, (rb.y0 + rb.y1) / 2)
            else:                                # 跨行：底边 → 顶边
                p1 = ((ra.x0 + ra.x1) / 2, ra.y1)
                p2 = ((rb.x0 + rb.x1) / 2, rb.y0)
            page.draw_line(p1, p2, color=(0.55, 0.15, 0.1), width=1.6)
        page.insert_text((40, 405), "制图：设备部电气组｜版本 V1.0（示例）", fontname=FONT, fontsize=7)
        pdf_path = DRAW / f"{spec['name']}.pdf"
        doc.save(pdf_path)
        pix = page.get_pixmap(dpi=110)
        png_path = DRAW / f"{spec['name']}.png"
        pix.save(png_path)
        doc.close()
        out.append((pdf_path, png_path))
    return out


OCR_SIDECARS = {
    "03-1工业多模态识别平台界面.png": [
        ("工业多模态识别平台", 0.96, [40, 24, 380, 60]),
        ("文档解析进度 100%｜图纸识别 4 张｜表格重建 6 张", 0.94, [40, 80, 700, 110]),
        ("元器件识别 QF1 KM1 FR1 U1 M1 HL1", 0.92, [40, 130, 650, 160]),
        ("跨页表格表头完整率 100%｜LOTO 安全框完整", 0.9, [40, 180, 700, 210]),
    ],
    "03-1工业故障知识图谱平台界面.png": [
        ("工业故障知识图谱平台", 0.96, [40, 24, 340, 60]),
        ("实体 486｜关系 712｜五元组证据可溯源", 0.93, [40, 80, 640, 110]),
        ("查询：ERR04 → IGBT模块 → 更换 → 备件", 0.91, [40, 130, 640, 160]),
        ("Cypher MERGE 导入校验通过", 0.89, [40, 180, 500, 210]),
    ],
    "03-1工业维护文档解析仪表盘.png": [
        ("工业维护文档解析仪表盘", 0.96, [40, 24, 380, 60]),
        ("资产 38 份｜8 大业务目录全覆盖", 0.94, [40, 80, 620, 110]),
        ("解析成功率 100%｜平均耗时 96ms", 0.9, [40, 130, 620, 160]),
        ("图片切片 9 张｜表格 132 张", 0.88, [40, 180, 620, 210]),
    ],
    "03-1工业语义分块与向量知识库构建平台.png": [
        ("工业语义锚点分块与向量知识库", 0.95, [40, 24, 420, 60]),
        ("固定切块 / 语义锚点 / Parent-Child 三方案对比", 0.93, [40, 80, 700, 110]),
        ("Chunk 总数 612｜memory_type=long_term", 0.9, [40, 130, 700, 160]),
        ("Hit@3 78.1% → 93.4%", 0.86, [40, 180, 520, 210]),
    ],
    "03-1智慧港口工业知识平台仪表盘.png": [
        ("智慧港口工业知识平台", 0.95, [40, 24, 360, 60]),
        ("设备 6 台｜故障案例 50 个｜备件 27 项", 0.9, [40, 80, 660, 110]),
        ("知识抽取置信度均值 0.87", 0.86, [40, 130, 520, 160]),
    ],
    "03-1智慧港口工业知识抽取驾驶舱.png": [
        ("工业知识抽取驾驶舱", 0.94, [40, 24, 340, 60]),
        ("故障案例五元组｜点检阈值｜安全条款", 0.88, [40, 80, 660, 110]),
        ("待人工复核 23 条", 0.52, [40, 130, 320, 160]),
    ],
    "维保业务闭环全景.png": [
        ("维保业务闭环全景", 0.93, [40, 24, 320, 60]),
        ("点检 → 异常上报 → 故障诊断 → 维修 → 验收归档", 0.9, [40, 80, 700, 110]),
    ],
}


def make_ocr_sidecars() -> int:
    """为原型图生成 OCR 旁车标注（离线演示）。"""
    count = 0
    for name, lines in OCR_SIDECARS.items():
        path = IMGS / name
        if not path.exists():
            continue
        payload = [{"text": t, "confidence": c, "bbox": b} for t, c, b in lines]
        (IMGS / f"{name}.ocr.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        count += 1
    return count


def main() -> None:
    """执行全部准备动作并打印产物清单。"""
    for d in (GEN, DRAW):
        d.mkdir(parents=True, exist_ok=True)
    rows = md_table_rows(REPO / "备件管理" / "备件安全库存表.md", "备件名称")
    docx_files = make_docx()
    xlsx = make_xlsx(rows)
    pdf = make_cross_page_pdf(rows)
    drawings = make_drawings()
    ocr = make_ocr_sidecars()
    print(f"备件行数：{len(rows)}")
    print(f"DOCX：{len(docx_files)} 个；XLSX：{xlsx.name}；跨页 PDF：{pdf.name}")
    print(f"图纸：{len(drawings)} 张（PDF+PNG）；OCR 旁车：{ocr} 个")


if __name__ == "__main__":
    main()

