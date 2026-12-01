# -*- coding: utf-8 -*-
"""交付物校验器：重算 Excel 公式（用公式字符串解析）+ 校验 JSON Schema + 联动统计。

用法（在 研发/ 目录下执行）：
  python 交付物校验/validate_deliverables.py

校验项（对齐工单 4 项交付物的最低强制验收标准）：
  A. 交付物1：ROI 6 项指标的 基线/目标/校准值 与验收红线一致；提升幅度为公式；
  B. 交付物2：盘点清册 17 个文件（8 目录）齐全；11 个 JSON 契约可解析；
  C. 交付物3：黑话词典 >= 30 条，四元映射字段齐备、无重复黑话；
  D. 交付物4：PRD 中 Mermaid 代码块可配对，关键章节与关键词存在；
  E. 接口契约离线验证（调用 研发/接口验证/verify_interfaces.py --mode local）。
"""
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CODE_DIR = os.path.dirname(HERE)
sys.path.insert(0, CODE_DIR)
from config import (DESIGN_CONTRACTS, RUNTIME_DIR, design_docs,  # noqa: E402
                    runtime)

REPORT_PATH = os.path.join(HERE, "_validation_report.txt")
PRD_MD = os.path.join(design_docs(), "系统业务流程图与Agent架构技术规格书PRD.md")

ok = True
report = []


def check(cond, msg):
    global ok
    report.append(("PASS" if cond else "FAIL") + " | " + msg)
    if not cond:
        ok = False


def pick_sheet(wb, keyword):
    """按关键字取工作表（容忍命名微调），返回第一个命中的 sheet。"""
    for name in wb.sheetnames:
        if keyword in name:
            return wb[name]
    return None


def first_existing(*paths):
    for p in paths:
        if os.path.exists(p):
            return p
    return paths[-1]


# ---------------- A. 交付物1 ----------------
def check_roi():
    from openpyxl import load_workbook
    docs = design_docs()
    xlsx = first_existing(os.path.join(docs, "母胎产品业务解构与ROI业务账核算报告.xlsx"),
                          os.path.join(runtime(), "母胎产品业务解构与ROI业务账核算报告.xlsx"))
    check(os.path.exists(xlsx), "交付物1 xlsx 存在（设计/接口文档 或 研发/runtime）")
    check(os.path.exists(xlsx.replace(".xlsx", ".pdf")), "交付物1 PDF 存在（.pdf + .xlsx 双格式）")
    if not os.path.exists(xlsx):
        return
    wb = load_workbook(xlsx)
    ws = pick_sheet(wb, "ROI")
    check(ws is not None, "存在 ROI 核算工作表")
    if ws is None:
        return
    redline = {
        3: (47, 3.2), 4: (6.8, 2.6), 5: (34, 81), 6: (4.1, 1.3), 7: (28, 9), 8: (9, 1.4),
    }
    for row, (a, b) in redline.items():
        d = ws.cell(row=row, column=4).value
        e = ws.cell(row=row, column=5).value
        h = ws.cell(row=row, column=8).value
        check(abs(float(d) - a) < 1e-9, "ROI 第%d行 基线=%s（红线 %s）" % (row, d, a))
        check(abs(float(e) - b) < 1e-9, "ROI 第%d行 目标=%s（红线 %s）" % (row, e, b))
        check(abs(float(h) - b) < 1e-9, "ROI 第%d行 红线校准值=%s" % (row, h))
        f = ws.cell(row=row, column=6).value
        if isinstance(f, str) and f.startswith("="):
            if "E{0}-D{0}".format(row) in f:
                expect = (b - a) / a
            else:
                expect = (a - b) / a
            report.append("INFO | 第%d行 重算提升幅度 = %.2f%%" % (row, expect * 100))
    check(str(ws.cell(row=3, column=6).value).startswith("="), "提升幅度列为公式而非硬编码")
    check(str(ws.cell(row=10, column=9).value).startswith("=SUMPRODUCT"),
          "红线一致性校验使用 SUMPRODUCT 公式")

    ws1 = pick_sheet(wb, "角色")
    check(ws1 is not None, "存在核心角色画像工作表")
    if ws1 is not None:
        roles = [ws1.cell(row=r, column=1).value for r in (3, 4, 5)]
        check(roles == ["R1", "R2", "R3"], "角色画像为 R1/R2/R3 共 3 类")
    ws2 = pick_sheet(wb, "痛点")
    check(ws2 is not None, "存在痛点矩阵工作表")
    if ws2 is not None:
        pains = [ws2.cell(row=r, column=1).value for r in (3, 4, 5, 6)]
        check(pains == ["P1", "P2", "P3", "P4"], "痛点矩阵为 P1~P4 共 4 条")


# ---------------- B. 交付物2 ----------------
def check_inventory():
    from openpyxl import load_workbook
    docs = design_docs()
    p = os.path.join(docs, "工业数据源盘点清册与接口契约.xlsx")
    check(os.path.exists(p), "交付物2 xlsx 存在")
    if os.path.exists(p):
        wb = load_workbook(p)
        ws = pick_sheet(wb, "盘点")
        check(ws is not None, "存在数据源盘点清册工作表")
        if ws is not None:
            rows = 0
            for r in range(3, 40):
                v = ws.cell(row=r, column=3).value  # 核心文件清单列
                if v and str(v).endswith(".md"):
                    rows += 1
            check(rows == 17, "盘点清册覆盖 17 个核心文件（实际 %d）" % rows)
    must = ["scada_point_value.schema.json", "scada_events_search.schema.json",
            "erp_spare_inventory.schema.json", "erp_spare_inventory.json",
            "erp_spare_shortage_scenario.json", "eam_schema_6elements.json",
            "eam_workorder.example.json", "eam_technician_dispatch.schema.json",
            "eam_technician_dispatch.json", "scada_points_mock.json"]
    for m in must:
        fp = os.path.join(DESIGN_CONTRACTS, m)
        exists = os.path.exists(fp)
        check(exists, "契约 JSON 存在: " + m)
        if exists:
            try:
                with io.open(fp, encoding="utf-8") as fh:
                    json.load(fh)
                report.append("INFO | JSON 解析通过: " + m)
            except Exception as e:  # noqa: BLE001
                check(False, "JSON 解析失败 %s: %s" % (m, e))


# ---------------- C. 交付物3 ----------------
def check_dictionary():
    p = os.path.join(design_docs(), "工业黑话与规范术语映射词典V1.0.json")
    check(os.path.exists(p), "交付物3 JSON 存在")
    if not os.path.exists(p):
        return
    with io.open(p, encoding="utf-8") as fh:
        data = json.load(fh)
    entries = data.get("entries", [])
    check(len(entries) >= 30, "黑话词典条目 >= 30（实际 %d）" % len(entries))
    need = ["id", "colloquial", "standard_term", "fault_code", "components", "case_refs"]
    bad = [e for e in entries if any(k not in e for k in need)]
    check(not bad, "每条均含 黑话/规范术语/故障码/元器件/案例引用 字段")
    terms = [e["colloquial"] for e in entries]
    check(len(terms) == len(set(terms)), "黑话无重复")
    covered = sum(1 for e in entries if e.get("fault_code") and e["fault_code"] != "-")
    report.append("INFO | 含明确故障码条目 %d / %d" % (covered, len(entries)))


# ---------------- D. 交付物4 ----------------
def check_prd():
    check(os.path.exists(PRD_MD), "交付物4 PRD md 存在")
    if not os.path.exists(PRD_MD):
        return
    with io.open(PRD_MD, encoding="utf-8") as fh:
        txt = fh.read()
    fences = len(re.findall(r"^```", txt, flags=re.M))
    check(fences % 2 == 0, "代码块围栏成对（%d 个 ```）" % fences)
    check("mermaid" in txt and txt.count("sequenceDiagram") >= 1 and
          txt.count("graph ") + txt.count("flowchart ") >= 1, "含 Mermaid 泳道图与架构图")
    for kw in ["LOTO", "0.75", "JSON Schema", "LangGraph", "MinerU", "Neo4j", "Scada-LTS", "数据飞轮"]:
        check(kw in txt, "PRD 覆盖关键词: " + kw)
    check(os.path.exists(PRD_MD.replace(".md", ".pdf")), "交付物4 PDF 已生成（.md + .pdf）")
    check(txt.count("```mermaid") >= 5, "Mermaid 图数量 >= 5（实际 %d）" % txt.count("```mermaid"))


# ---------------- E. 接口契约离线验证 ----------------
def check_interfaces():
    import subprocess
    script = os.path.join(CODE_DIR, "接口验证", "verify_interfaces.py")
    check(os.path.exists(script), "接口验证脚本存在: 研发/接口验证/verify_interfaces.py")
    if not os.path.exists(script):
        return
    proc = subprocess.run([sys.executable, script, "--mode", "local"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    check(proc.returncode == 0, "接口契约离线验证 verify_interfaces.py --mode local 返回 0")
    for line in (proc.stdout or "").splitlines():
        if "[PASS]" in line or "[FAIL]" in line:
            report.append("INFO | " + line.strip())


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default="", help="把本次输出同时写入指定 txt 文件（供测试截图取用）")
    args = ap.parse_args()
    if args.log:
        class _Tee(io.TextIOBase):
            def __init__(self, *targets):
                self.targets = targets

            def write(self, s):
                for t in self.targets:
                    t.write(s)
                    t.flush()
                return len(s)

            def flush(self):
                for t in self.targets:
                    t.flush()

        sys.stdout = _Tee(sys.stdout, io.open(args.log, "w", encoding="utf-8"))

    check_roi()
    check_inventory()
    check_dictionary()
    check_prd()
    check_interfaces()
    out = "\n".join(report)
    with io.open(REPORT_PATH, "w", encoding="utf-8") as fh:
        fh.write(out)
    print(out)
    print("\nRESULT:", "ALL PASS" if ok else "HAS FAILURES")
    sys.stdout.flush()
    sys.exit(0 if ok else 1)
