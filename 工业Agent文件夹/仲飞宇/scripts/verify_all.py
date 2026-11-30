#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块：verify_all.py
用途：9 个工单五段式交付的整体验收脚本。逐工单检查：
     - 目录结构（五段子目录齐全）
     - 设计文档（组件/架构/接口/流程图/思维导图）
     - 研发代码（py<300行 / class封装 / 中文注释）
     - 测试（unittest / 截图 / JMeter / 性能报告）
     - 优化方案 / 部署脚本
作者：工业设备故障智能诊断与工单管理Agent 项目组
"""
from __future__ import annotations

import ast
import glob
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

WORKS = [
    "工单01_产业认知与架构规格书",
    "工单02_MVP白盒调试台与黄金测试集",
    "工单03-0_智能化总纲与综合验收",
    "工单03-1_工业多模态知识工程",
    "工单03-2_混合检索与知识图谱引擎",
    "工单03-3_故障诊断Agent研发",
    "工单03-4_智能工单与ERPEAM闭环",
    "工单04_私有化部署与多端交付",
    "工单05_全链路监控与质量评测",
]

SUBDIRS = ["01_设计", "02_研发", "03_测试", "04_优化", "05_部署"]


def count_lines(path: Path) -> int:
    """统计文件行数。"""
    with open(path, encoding="utf-8", errors="ignore") as f:
        return sum(1 for _ in f)


def has_class(path: Path) -> bool:
    """AST 检查 py 文件是否含 class 定义。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        return any(isinstance(n, ast.ClassDef) for n in ast.walk(tree))
    except Exception:
        return False


def has_chinese_comment(path: Path) -> bool:
    """检查 py 文件是否含中文注释（# 后含中文或 docstring 含中文）。"""
    text = path.read_text(encoding="utf-8", errors="ignore")
    if re.search(r"#.*[\u4e00-\u9fff]", text):
        return True
    if re.search(r'"""[\s\S]*?[\u4e00-\u9fff]', text):
        return True
    return False


def check_work(work: str) -> dict:
    """检查单个工单，返回检查结果 dict。"""
    base = ROOT / work
    result: dict = {"work": work, "exists": base.exists(), "issues": [], "stats": {}}
    if not base.exists():
        result["issues"].append("工单目录不存在")
        return result

    # 1) 五段子目录
    for sub in SUBDIRS:
        if not (base / sub).exists():
            result["issues"].append(f"缺少目录 {sub}")

    # 2) 00_工单说明
    if not (base / "00_工单说明.md").exists():
        result["issues"].append("缺少 00_工单说明.md")

    # 3) 设计文档
    design = base / "01_设计"
    for doc in ["技术组件清单.md", "技术架构设计.md", "接口文档.md"]:
        if not (design / doc).exists():
            result["issues"].append(f"设计缺 {doc}")
    flow_png = list((design / "流程图").glob("*.png")) if (design / "流程图").exists() else []
    mind_png = list((design / "思维导图").glob("*.png")) if (design / "思维导图").exists() else []
    flow_mmd = list((design / "流程图").glob("*.mmd")) if (design / "流程图").exists() else []
    mind_mmd = list((design / "思维导图").glob("*.mmd")) if (design / "思维导图").exists() else []
    if not flow_png:
        result["issues"].append("缺流程图PNG")
    if not mind_png:
        result["issues"].append("缺思维导图PNG")
    if not flow_mmd:
        result["issues"].append("缺流程图mmd源文件")
    if not mind_mmd:
        result["issues"].append("缺思维导图mmd源文件")
    result["stats"]["flow_png"] = len(flow_png)
    result["stats"]["mind_png"] = len(mind_png)

    # 4) 研发代码
    py_files = list((base / "02_研发").rglob("*.py")) if (base / "02_研发").exists() else []
    over_lines = [f.name for f in py_files if count_lines(f) >= 300]
    no_class = [f.name for f in py_files if not has_class(f)]
    no_comment = [f.name for f in py_files if not has_chinese_comment(f)]
    # 排除测试脚本对研发class的要求（测试用class，截图脚本可无class）
    core_py = [f for f in py_files if f.parent.name == "02_研发"]
    no_class_core = [f.name for f in core_py if not has_class(f)]
    if over_lines:
        result["issues"].append(f"py超300行: {over_lines}")
    if no_class_core:
        result["issues"].append(f"研发py缺class: {no_class_core}")
    if no_comment:
        result["issues"].append(f"py缺中文注释: {no_comment}")
    result["stats"]["py_count"] = len(py_files)
    result["stats"]["py_max_lines"] = max((count_lines(f) for f in py_files), default=0)

    # 5) 测试
    test = base / "03_测试"
    if not list(test.glob("test_*.py")):
        result["issues"].append("缺 unittest 测试文件")
    if not list(test.glob("jmeter/*.jmx")):
        result["issues"].append("缺 JMeter 脚本")
    if not (test / "人工测试方案.md").exists():
        result["issues"].append("缺人工测试方案")
    if not (test / "性能测试报告.md").exists():
        result["issues"].append("缺性能测试报告")
    shots = list((test / "截图").glob("*.png")) if (test / "截图").exists() else []
    if len(shots) < 5:
        result["issues"].append(f"截图不足5张(实际{len(shots)})")
    result["stats"]["screenshots"] = len(shots)

    # 6) 优化
    if not list((base / "04_优化").glob("*.md")):
        result["issues"].append("缺优化方案")

    # 7) 部署
    deploy = base / "05_部署"
    for script in ["install.sh", "start.sh", "stop.sh"]:
        if not (deploy / script).exists():
            result["issues"].append(f"缺部署脚本 {script}")
    if not (deploy / "部署说明.md").exists():
        result["issues"].append("缺部署说明")

    return result


def main() -> None:
    """主入口：检查全部工单并输出报告。"""
    results = [check_work(w) for w in WORKS]
    report = {
        "total_works": len(WORKS),
        "passed": sum(1 for r in results if not r["issues"]),
        "failed": sum(1 for r in results if r["issues"]),
        "details": results,
    }
    out = ROOT / "验收报告.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=" * 70)
    print(f"整体验收：{report['passed']}/{report['total_works']} 工单通过")
    print("=" * 70)
    for r in results:
        status = "PASS" if not r["issues"] else "FAIL"
        print(f"[{status}] {r['work']}")
        if r["issues"]:
            for issue in r["issues"]:
                print(f"        - {issue}")
        else:
            s = r["stats"]
            print(f"        py={s['py_count']}(max {s['py_max_lines']}行) "
                  f"图={s['flow_png']}+{s['mind_png']} 截图={s['screenshots']}")
    print(f"\n报告: {out}")


if __name__ == "__main__":
    main()
