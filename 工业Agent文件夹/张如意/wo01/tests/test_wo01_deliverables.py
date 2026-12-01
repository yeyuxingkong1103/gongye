"""工单01 四件套强制交付物真实断言（0 skip / 0 xfail / 0 空断言）。"""
import json
import sys
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
sys.path.insert(0, str(DELIVERY))
sys.path.insert(0, str(WO / "src"))

import fitz  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from deliverables import build_all  # noqa: E402

OUT = WO / "deliverables"


def _built():
    r = build_all()
    return r


def test_all_required_formats_exist_and_nonempty():
    _built()
    required = {
        "ROI报告.pdf": "工单01-母胎业务解构与ROI业务账核算报告.pdf",
        "ROI报告.xlsx": "工单01-母胎业务解构与ROI业务账核算报告.xlsx",
        "数据源清册.xlsx": "工单01-工业数据源盘点清册与Scada-LTS接口契约.xlsx",
        "数据源清册.json": "工单01-工业数据源盘点清册与Scada-LTS接口契约.json",
        "黑话词典.json": "工单01-工业黑话与规范术语映射词典V1.0.json",
        "PRD.md": "工单01-系统业务流程图与Agent架构技术规格书PRD.md",
        "PRD.pdf": "工单01-系统业务流程图与Agent架构技术规格书PRD.pdf",
    }
    for label, name in required.items():
        p = OUT / name
        assert p.exists(), f"{label} 缺失: {name}"
        assert p.stat().st_size > 5000, f"{label} 过小: {p.stat().st_size}"


def test_slang_dictionary_ge_30_and_bidirectional():
    _built()
    d = json.loads((OUT / "工单01-工业黑话与规范术语映射词典V1.0.json")
                   .read_text(encoding="utf-8"))
    assert d["version"] == "V1.0"
    assert d["count"] >= 30
    entries = d["entries"]
    assert len(entries) == d["count"]
    for e in entries:
        assert e["slang"] and e["canonical_term"] and e["fault_code_or_component"]
        assert e["source"] and e["data_status"] in ("REAL_KB", "MOCK")
    # 同一黑话不得映射到两个不同故障码
    code_by_slang = {}
    for e in entries:
        code_by_slang.setdefault(e["slang"], set()).add(e["fault_code_or_component"])
    assert all(len(v) == 1 for v in code_by_slang.values())
    assert d["bidirectional_check"]["all_terms_reversible"] is True
    # 母胎四条示例必须在词典中
    slangs = {e["slang"] for e in entries}
    assert {"汇川变频器跳红灯报04", "接触器打火吸不上",
            "电机哼哼不转且发烫", "PLC从站红灯闪烁掉线"} <= slangs


def test_roi_xlsx_has_six_metrics_with_locked_numbers():
    _built()
    wb = load_workbook(OUT / "工单01-母胎业务解构与ROI业务账核算报告.xlsx")
    assert {"用户角色与痛点", "四大模块闭环", "六大ROI业务账", "数据规模与口径"} <= set(wb.sheetnames)
    ws = wb["六大ROI业务账"]
    rows = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
    assert len(rows) == 6
    flat = json.dumps(rows, ensure_ascii=False)
    for expected in ["47 分钟", "3.2 分钟", "6.8 小时", "2.6 小时",
                     "34%", "81%", "2.6 天", "1.3 天", "28%", "9%", "8 周", "6 周"]:
        assert expected in flat, f"ROI 验收值缺失: {expected}"
    ws_role = wb["用户角色与痛点"]
    assert ws_role.max_row - 1 == 3  # 3 类角色
    ws_mod = wb["四大模块闭环"]
    assert ws_mod.max_row - 1 == 4   # 4 大模块


def test_data_inventory_covers_8_dirs_17_files_and_contracts():
    _built()
    wb = load_workbook(OUT / "工单01-工业数据源盘点清册与Scada-LTS接口契约.xlsx")
    ws_dir = wb["8大目录盘点"]
    cats = [r[0].value for r in ws_dir.iter_rows(min_row=2) if r[0].value != "合计"]
    assert len(cats) >= 8, cats
    ws_files = wb["文件明细"]
    assert ws_files.max_row - 1 >= 17
    hashes = [r[4].value for r in ws_files.iter_rows(min_row=2)]
    assert all(h and len(h) == 12 for h in hashes)  # sha256_12 可溯源

    d = json.loads((OUT / "工单01-工业数据源盘点清册与Scada-LTS接口契约.json")
                   .read_text(encoding="utf-8"))
    scada = d["scada"]
    assert len(scada["endpoints"]) == 3
    for ep in scada["endpoints"]:
        assert ep["example_curl"] and ep["example_python"]
        assert ep["response_schema"]
    assert scada["data_status"] == "MOCK"
    assert len(scada["points"]) >= 5
    # 四大核心测点覆盖
    xids = {p["xid"] for p in scada["points"]}
    assert {"DP_INVERTER_01_DC_VOLT", "DP_INVERTER_01_TEMP",
            "DP_INVERTER_01_FREQ", "DP_MAIN_CURRENT_A"} <= xids
    erp = d["erp_eam"]["erp"]
    assert erp["samples"] and all(s.get("data_status") == "MOCK" for s in erp["samples"])
    eam = d["erp_eam"]["eam"]
    assert "create_and_dispatch" in eam["endpoint"]
    assert len(eam["input_six_elements_schema"]["required"]) == 6


def test_pdf_reports_contain_key_evidence_and_prd_has_schema():
    _built()
    roi_pdf = fitz.open(OUT / "工单01-母胎业务解构与ROI业务账核算报告.pdf")
    roi_text = "".join(p.get_text() for p in roi_pdf)
    for k in ["47", "3.2", "6.8", "2.6", "MTTR", "LOTO", "ERR04", "MOCK"]:
        assert k in roi_text, f"ROI PDF 缺少 {k}"

    prd_pdf = fitz.open(OUT / "工单01-系统业务流程图与Agent架构技术规格书PRD.pdf")
    prd_text = "".join(p.get_text() for p in prd_pdf)
    for k in ["LangGraph", "六要素", "LOTO", "confidence_score", "evidence_sources"]:
        assert k in prd_text, f"PRD PDF 缺少 {k}"

    md = (OUT / "工单01-系统业务流程图与Agent架构技术规格书PRD.md").read_text(encoding="utf-8")
    assert md.count("```mermaid") >= 3
    assert '"fault_classification"' in md and '"repair_steps_with_safety"' in md
    assert "As-Is" in md and "To-Be" in md
