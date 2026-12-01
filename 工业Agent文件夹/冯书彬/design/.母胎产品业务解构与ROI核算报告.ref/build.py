"""生成《母胎产品业务解构与ROI核算报告.xlsx》。

职责：把母胎案例的 6 大 ROI、三类角色痛点、四大模块与停机成本测算
组织为可公式联动的 Excel 工作簿。
约束：class 封装、关键逻辑注释、单文件 <300 行。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

try:
    import openpyxl
except ImportError:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "openpyxl>=3.1.0"])
    import openpyxl

from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


def xl_color(css_hex: str) -> str:
    """将 CSS #RRGGBB 颜色转换为 openpyxl ARGB 值。"""
    value = css_hex.removeprefix("#").upper()
    if len(value) != 6:
        raise ValueError(f"Expected #RRGGBB, got: {css_hex}")
    return "FF" + value


XL_PRIMARY = xl_color("#4472C4")
XL_DARK = xl_color("#2F5597")
XL_LIGHT = xl_color("#D9E2F3")
XL_CALC = xl_color("#F2F2F2")
XL_BORDER = xl_color("#BFBFBF")
XL_WHITE = xl_color("#FFFFFF")
XL_GREEN = xl_color("#C6EFCE")
XL_RED = xl_color("#FFC7CE")


class RoiWorkbookBuilder:
    """ROI 报告工作簿构建器。

    Args:
        output_path: 最终 xlsx 绝对路径。
    """

    ROI_ROWS = [
        (1, "故障原因定位时长", 47, 3.2, "分钟", "降低", "母胎案例页；定位阶段耗时"),
        (2, "设备平均修复时长 MTTR", 6.8, 2.6, "小时", "降低", "母胎案例页；含等待与维修窗口"),
        (3, "一线独立处置率", 0.34, 0.81, "比例", "提升", "母胎案例页；无需专家介入占比"),
        (4, "工单平均流转周期", 4.1, 1.3, "天", "降低", "母胎案例页；提报到完工归档"),
        (5, "重复性故障复发率", 0.28, 0.09, "比例", "降低", "母胎案例页；同类故障 30 日内复发"),
        (6, "新员工独立上手周期", 9, 1.5, "月", "降低", "基线 6~12 个月取中值 9；目标 6 周≈1.5 月"),
    ]
    ROLES = [
        ("一线运维技术员", "1,400+ 人；现场巡检、故障报修与抢修",
         "12,000+ 文档查找 >40 分钟；专家等待 >4 小时；新人上手 6~12 个月",
         "自然语言/拍照提报→秒级带溯源诊断；独立处置率 34%→81%"),
        ("资深维修专家", "平均 52 岁；疑难故障兜底与技术把关",
         "经验随退休流失；复发率 28%；被电话频繁打断无法沉淀",
         "经验结构化入库；仅低置信度/高风险流转；复发率 28%→9%"),
        ("运维调度主管", "工单审核、技能派工、ERP 调拨、质量追踪",
         "手工填报与线性审批；无技能/备件/工时智能支撑；流转 4.1 天",
         "六要素预填工单；缺件预警；资质硬过滤派工；流转 4.1→1.3 天"),
    ]
    MODULES = [
        ("模块一", "工业级多模态知识库底座", "多格式解析 → 工业锚点分块 → 元数据打标入库"),
        ("模块二", "混合检索与知识图谱增强引擎", "黑话转写 → SCADA 交叉校验 → Dense+BM25+RRF+Reranker+Neo4j"),
        ("模块三", "结构化故障诊断 Agent", "证据融合 → LOTO 前置 → 置信度判断 → 低置信转人工 → 六要素 JSON"),
        ("模块四", "工单生成、派工与数据飞轮", "一键建单 → ERP 备件核验 → 智能派工 → 完工回填 → 专家复核 → 脱敏回流"),
    ]

    def __init__(self, output_path: str) -> None:
        self.output_path = Path(output_path)
        self.wb = openpyxl.Workbook()
        self.wb.properties.title = "母胎产品业务解构与ROI核算报告"

    def _style_header(self, ws, row: int, cols: int) -> None:
        """统一表头样式：深蓝底白字加粗居中。"""
        for col in range(1, cols + 1):
            cell = ws.cell(row=row, column=col)
            cell.fill = PatternFill("solid", fgColor=XL_PRIMARY)
            cell.font = Font(color=XL_WHITE, bold=True)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = Border(bottom=Side(style="thin", color=XL_BORDER))

    def _build_roi(self) -> None:
        """ROI 主表：标题行1、表头行2、数据行3~8，G列为公式计算列。"""
        ws = self.wb.active
        ws.title = "ROI核算"
        ws.merge_cells("A1:H1")
        ws["A1"] = "母胎产品 6 大核心 ROI 指标账务核算（As-Is → To-Be）"
        ws["A1"].font = Font(bold=True, size=14, color=XL_DARK)
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
        headers = ["序号", "核心指标", "基线值", "目标值", "单位", "改善方向",
                   "改善幅度", "计算口径与来源"]
        for col, name in enumerate(headers, start=1):
            ws.cell(row=2, column=col, value=name)
        self._style_header(ws, 2, len(headers))
        for idx, (seq, name, base, target, unit, direction, note) in enumerate(self.ROI_ROWS):
            row = 3 + idx
            ws.cell(row=row, column=1, value=seq)
            ws.cell(row=row, column=2, value=name)
            ws.cell(row=row, column=3, value=base)
            ws.cell(row=row, column=4, value=target)
            ws.cell(row=row, column=5, value=unit)
            ws.cell(row=row, column=6, value=direction)
            # 改善幅度为计算列：提升类 (目标-基线)/基线，降低类 (基线-目标)/基线
            ws.cell(row=row, column=7,
                    value=f'=IF(OR(C{row}="",C{row}=0),"",IF(F{row}="提升",(D{row}-C{row})/C{row},(C{row}-D{row})/C{row}))')
            ws.cell(row=row, column=8, value=note)
            ws.cell(row=row, column=7).fill = PatternFill("solid", fgColor=XL_CALC)
            ws.cell(row=row, column=7).number_format = "0.0%"
            if unit == "比例":
                ws.cell(row=row, column=3).number_format = "0%"
                ws.cell(row=row, column=4).number_format = "0%"
        ws.conditional_formatting.add(
            "G3:G8", CellIsRule(operator="greaterThanOrEqual", formula=["0"],
                                fill=PatternFill("solid", fgColor=XL_GREEN)))
        ws.conditional_formatting.add(
            "G3:G8", CellIsRule(operator="lessThan", formula=["0"],
                                fill=PatternFill("solid", fgColor=XL_RED)))
        for col, width in zip("ABCDEFGH", [7, 24, 11, 11, 9, 11, 12, 48]):
            ws.column_dimensions[col].width = width
        for row in range(3, 9):
            ws.cell(row=row, column=8).alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A3"
        chart = BarChart()
        chart.title = "六大 ROI 改善幅度"
        chart.y_axis.title = "改善幅度"
        chart.x_axis.title = "指标"
        chart.add_data(Reference(ws, min_col=7, min_row=2, max_row=8), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=2, min_row=3, max_row=8))
        chart.height, chart.width = 8, 20
        ws.add_chart(chart, "A11")

    def _build_simple(self, title: str, headers, rows, widths) -> None:
        """通用明细 sheet：表头第1行，数据第2行起。"""
        ws = self.wb.create_sheet(title)
        for col, name in enumerate(headers, start=1):
            ws.cell(row=1, column=col, value=name)
        self._style_header(ws, 1, len(headers))
        for ridx, row_data in enumerate(rows, start=2):
            for cidx, value in enumerate(row_data, start=1):
                cell = ws.cell(row=ridx, column=cidx, value=value)
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        for col, width in zip([get_column_letter(i) for i in range(1, len(headers) + 1)], widths):
            ws.column_dimensions[col].width = width
        ws.freeze_panes = "A2"
        if len(rows) >= 10:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"

    def _build_cost(self) -> None:
        """停机成本测算：输入区（浅蓝）与计算区（浅灰）分区，公式引用输入单元格。"""
        ws = self.wb.create_sheet("停机成本测算")
        ws.merge_cells("A1:C1")
        ws["A1"] = "单次起升设备停机损失测算（教学示例，非母胎承诺值）"
        ws["A1"].font = Font(bold=True, size=13, color=XL_DARK)
        inputs = [
            ("停机成本下限（元/小时）", 15000),
            ("停机成本上限（元/小时）", 30000),
            ("定位时长基线（分钟）", 47),
            ("定位时长目标（分钟）", 3.2),
            ("MTTR 基线（小时）", 6.8),
            ("MTTR 目标（小时）", 2.6),
        ]
        for idx, (label, value) in enumerate(inputs):
            row = 3 + idx
            ws.cell(row=row, column=1, value=label)
            ws.cell(row=row, column=2, value=value)
            ws.cell(row=row, column=2).fill = PatternFill("solid", fgColor=XL_LIGHT)
        formulas = [
            ("定位时长节省（小时）", '=IF(OR(B5="",B6=""),"",(B5-B6)/60)'),
            ("单次定位节省（元，下限）", '=IF(OR(B10="",B3=""),"",B10*B3)'),
            ("单次定位节省（元，上限）", '=IF(OR(B10="",B4=""),"",B10*B4)'),
            ("MTTR 节省（小时）", '=IF(OR(B7="",B8=""),"",B7-B8)'),
            ("单次 MTTR 节省（元，下限）", '=IF(OR(B13="",B3=""),"",B13*B3)'),
            ("单次 MTTR 节省（元，上限）", '=IF(OR(B13="",B4=""),"",B13*B4)'),
        ]
        # 锚点：输入 3~8 行；计算区 10~15 行（公式坐标按实际行号填写）
        formula_rows = [10, 11, 12, 13, 14, 15]
        for (label, formula), row in zip(formulas, formula_rows):
            ws.cell(row=row, column=1, value=label)
            ws.cell(row=row, column=2, value=formula)
            ws.cell(row=row, column=2).fill = PatternFill("solid", fgColor=XL_CALC)
            if "元" in label:
                ws.cell(row=row, column=2).number_format = "¥#,##0.00"
        ws.column_dimensions["A"].width = 30
        ws.column_dimensions["B"].width = 20
        ws.column_dimensions["C"].width = 46
        ws["C3"] = "输入区为可改假设；计算区由公式联动，定位节省与 MTTR 节省不要重复叠加。"
        ws["C3"].alignment = Alignment(wrap_text=True)

    def save(self) -> str:
        """保存工作簿并返回路径。"""
        self._build_roi()
        self._build_simple("角色痛点", ["核心用户角色", "角色特征与职责", "现场核心痛点", "智能化赋能目标"],
                           self.ROLES, [20, 32, 58, 58])
        self._build_simple("四大模块", ["模块", "名称", "端到端处理链"],
                           self.MODULES, [12, 30, 74])
        self._build_cost()
        self._build_simple("口径与来源", ["结论", "来源"],
                           [("客户背景/角色/痛点/6大ROI/技术栈", "母胎案例页 chenqy.net（2025-12-05）"),
                            ("停机成本 15,000~30,000 元/小时", "工单01 PDF 第10页"),
                            ("LOTO 强制与黑话映射", "工单01 PDF 第10页 / 教学包红线十条"),
                            ("教学包 8 目录 17 文档", "知识库 zip（asset_inventory.json）"),
                            ("指标口径", "母胎公示值为基线；教学包实测另行标注")],
                           [42, 62])
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.wb.save(self.output_path)
        return str(self.output_path)


if __name__ == "__main__":
    target = r"C:\Users\Administrator\Desktop\工业\design\母胎产品业务解构与ROI核算报告.xlsx"
    print(RoiWorkbookBuilder(target).save())
