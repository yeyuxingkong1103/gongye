"""生成《工业数据源盘点与Scada-LTS接口契约.xlsx》。

职责：把 17 份知识资产、Scada-LTS 源码校正后的接口契约、
可执行验证用例与验收边界整理为可筛选的 Excel 台账。
约束：class 封装、关键逻辑注释、单文件 <300 行。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

try:
    import openpyxl
except ImportError:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "openpyxl>=3.1.0"])
    import openpyxl

from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side


def xl_color(css_hex: str) -> str:
    """CSS #RRGGBB 转 openpyxl ARGB，避免在调用点重复拼接 Alpha。"""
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
XL_YELLOW = xl_color("#FFEB9C")


class DataInventoryWorkbookBuilder:
    """数据盘点工作簿构建器。

    Args:
        inventory_json: 资产台账 JSON 路径。
        probe_json: 接口验证结果 JSON 路径。
        output_path: 目标 xlsx 路径。
    """

    CONTRACTS = [
        ("认证会话", "GET", "/api/auth/isLogged/{username}",
         "登录态与凭证生命周期", "工单假设 POST /api/login；源码实际为 /api/auth/*",
         "SOURCE_VERIFIED", "curl -u admin:admin 'http://localhost:8080/Scada-LTS/api/auth/isLogged/admin'"),
        ("实时测点", "GET", "/api/point_value/getValue/{xid}",
         "三相电流/母线电压/输出频率/IGBT温度", "无 getLatestValues 端点；无独立 quality 字段，需推导",
         "SOURCE_VERIFIED", "curl -u admin:admin 'http://localhost:8080/Scada-LTS/api/point_value/getValue/DP_INVERTER_01_DC_VOLT'"),
        ("活跃告警", "POST", "/api/events/search",
         "ERR04 Hardware Overcurrent 等告警检索", "工单假设 GET+query；源码实际 POST+JSON Body",
         "SOURCE_VERIFIED", "curl -u admin:admin -H 'Content-Type: application/json' -d '{\"alarmLevel\":3}' 'http://localhost:8080/Scada-LTS/api/events/search'"),
        ("ERP 备件", "POST", "/api/erp/v1/inventory/query",
         "本地库存/安全库存/跨仓调拨", "教学 Mock 契约；缺件时阻断派工并生成调拨草稿",
         "MOCK_VERIFIED", "curl -H 'Content-Type: application/json' -d '{\"part_no\":\"SP-INV-FUSE-01\",\"site_id\":\"East_China\"}' 'http://localhost:8080/api/erp/v1/inventory/query'"),
        ("EAM 派工", "POST", "/api/eam/v1/workorder/create_and_dispatch",
         "承接六要素诊断 JSON 建单派工", "写操作须主管审批；置信度<0.75 转人工审核",
         "MOCK_VERIFIED", "curl -H 'Content-Type: application/json' -d @diagnosis.json 'http://localhost:8080/api/eam/v1/workorder/create_and_dispatch'"),
    ]

    def __init__(self, inventory_json: str, probe_json: str, output_path: str,
                 live_json: str = "") -> None:
        self.inventory = json.loads(Path(inventory_json).read_text(encoding="utf-8"))
        self.probe = json.loads(Path(probe_json).read_text(encoding="utf-8"))
        self.live = (json.loads(Path(live_json).read_text(encoding="utf-8"))
                     if live_json and Path(live_json).exists() else None)
        self.output_path = Path(output_path)
        self.wb = openpyxl.Workbook()
        self.wb.properties.title = "工业数据源盘点与Scada-LTS接口契约"

    def _write_table(self, ws, headers, rows, widths, start_row=1) -> None:
        """写入标准明细表：表头+数据行，长文本自动换行并冻结表头。"""
        for col, name in enumerate(headers, start=1):
            cell = ws.cell(row=start_row, column=col, value=name)
            cell.fill = PatternFill("solid", fgColor=XL_PRIMARY)
            cell.font = Font(color=XL_WHITE, bold=True)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = Border(bottom=Side(style="thin", color=XL_BORDER))
        for ridx, row_data in enumerate(rows, start=start_row + 1):
            for cidx, value in enumerate(row_data, start=1):
                cell = ws.cell(row=ridx, column=cidx, value=value)
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        for idx, width in enumerate(widths, start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = width
        ws.freeze_panes = f"A{start_row + 1}"
        if rows:
            ws.auto_filter.ref = (
                f"A{start_row}:{openpyxl.utils.get_column_letter(len(headers))}"
                f"{start_row + len(rows)}"
            )

    def _build_assets(self) -> None:
        """资产清单：17 条核心文档，含真实 SHA-256 与工程处理策略。"""
        ws = self.wb.active
        ws.title = "资产清单"
        headers = ["资产ID", "相对路径", "目录", "文件名", "格式", "字节数",
                   "SHA-256", "业务角色", "工程处理要求", "数据性质"]
        rows = [[a["asset_id"], a["path"], a["directory"], a["filename"],
                 a["format"], a["bytes"], a["sha256"], a["business_role"],
                 a["engineering_handling"], a["data_status"]]
                for a in self.inventory["assets"]]
        self._write_table(ws, headers, rows,
                          [11, 34, 14, 30, 8, 11, 68, 24, 56, 18])

    def _build_contracts(self) -> None:
        """接口契约表：源码校正结论与可直接执行的 Curl 用例。"""
        ws = self.wb.create_sheet("接口契约")
        self._write_table(ws, ["接口", "方法", "路径", "用途", "源码校正结论", "验证状态", "Curl 用例"],
                          self.CONTRACTS, [14, 9, 46, 34, 56, 18, 92])
        ws.conditional_formatting.add(
            "F2:F6", CellIsRule(operator="equal", formula=['"SOURCE_VERIFIED"'],
                                fill=PatternFill("solid", fgColor=XL_LIGHT)))
        ws.conditional_formatting.add(
            "F2:F6", CellIsRule(operator="equal", formula=['"MOCK_VERIFIED"'],
                                fill=PatternFill("solid", fgColor=XL_YELLOW)))

    def _build_cases(self) -> None:
        """可执行验证用例：读取探针实际输出，状态列做绿/红条件格式。"""
        ws = self.wb.create_sheet("验证用例")
        rows = []
        for case in self.probe["cases"]:
            evidence = case.get("evidence", {})
            rows.append([
                case["case"], case["method"], case["path"], case["status"],
                ",".join(case.get("errors", [])) or "-",
                case.get("quality_derived", case.get("routing", "-")),
                json.dumps(evidence, ensure_ascii=False)[:300],
            ])
        self._write_table(ws, ["用例", "方法", "路径", "状态", "错误", "派生结论", "响应证据（节选）"],
                          rows, [18, 9, 48, 12, 18, 30, 70])
        ws.conditional_formatting.add(
            "D2:D6", CellIsRule(operator="equal", formula=['"PASS"'],
                                fill=PatternFill("solid", fgColor=XL_GREEN)))
        ws.conditional_formatting.add(
            "D2:D6", CellIsRule(operator="equal", formula=['"FAIL"'],
                                fill=PatternFill("solid", fgColor=XL_RED)))

    def _build_summary(self) -> None:
        """目录汇总与验收边界：计数来自真实台账，未实测项明确标注。"""
        ws = self.wb.create_sheet("目录汇总")
        by_dir = self.inventory["summary"]["by_directory"]
        rows = [[name, count, self._role_of(name)] for name, count in sorted(by_dir.items())]
        last_data_row = len(rows) + 1  # 表头第1行，数据从第2行开始
        rows.append(["合计", f"=SUM(B2:B{last_data_row})", "公式汇总，应与 17 一致"])
        self._write_table(ws, ["目录", "文档数", "工程角色"], rows, [18, 12, 62])
        total_row = len(rows) + 1
        ws.cell(row=total_row, column=2).fill = PatternFill("solid", fgColor=XL_CALC)
        ws.cell(row=total_row, column=1).font = Font(bold=True, color=XL_DARK)
        boundary = self.wb.create_sheet("验收边界")
        self._write_table(boundary, ["验收项", "证据位置", "状态"],
                          [("8 目录 17 文档建档", "test/asset_inventory.json / 资产清单 sheet", "已完成"),
                           ("Scada-LTS 接口契约与用例", "design/scada_api_contracts.json / 验证用例 sheet", "源码核对+Mock 通过"),
                           ("ERP/EAM Mock 数据", "design/工业数据源盘点与接口探查规范.md", "已完成（标注 MOCK）"),
                           ("Scada-LTS 本地运行截图", "test/screenshots/10-登录页.png、11-控制台.png", "已完成（真实实例）"),
                           ("Scada-LTS 在线接口验证", "test/scada_probe_live_result.json / 在线验证 sheet", "4 PASS / 2 可达不可验 / 0 FAIL")],
                          [34, 62, 40])

    def _build_live(self) -> None:
        """在线验证 sheet：展示真实 Docker 实例的测试结果与不可验证原因。"""
        if not self.live:
            return
        ws = self.wb.create_sheet("在线验证")
        rows = []
        for case in self.live["cases"]:
            rows.append([case["case"], case["method"], case["path"],
                         case["status"], ",".join(case.get("errors", [])) or "-",
                         json.dumps(case.get("evidence", {}), ensure_ascii=False)[:240]])
        self._write_table(ws, ["用例", "方法", "路径", "状态", "说明", "响应证据"],
                          rows, [18, 9, 46, 24, 38, 68])

    @staticmethod
    def _role_of(directory: str) -> str:
        """返回目录的工程角色（与 asset_inventory_builder.py 口径一致）。"""
        return {
            "制度文件": "安全规则强制注入", "故障库": "RAG 少样本与黄金集",
            "点检标准": "SCADA 阈值基准", "备件管理": "ERP 备件联动",
            "台账与票样": "工单契约与 ROI 基线", "应急演练": "高危长尾推理链",
            "保养计划": "工时预估基准", "培训材料": "分步引导增强",
        }.get(directory, "-")

    def save(self) -> str:
        """依次构建各 sheet 并保存。"""
        self._build_assets()
        self._build_contracts()
        self._build_cases()
        self._build_summary()
        self._build_live()
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.wb.save(self.output_path)
        return str(self.output_path)


if __name__ == "__main__":
    base = r"C:\Users\Administrator\Desktop\工业"
    builder = DataInventoryWorkbookBuilder(
        base + r"\test\asset_inventory.json",
        base + r"\test\scada_probe_result.json",
        base + r"\design\工业数据源盘点与Scada-LTS接口契约.xlsx",
        base + r"\test\scada_probe_live_result.json",
    )
    print(builder.save())
