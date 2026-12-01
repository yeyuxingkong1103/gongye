# -*- coding: utf-8 -*-
"""工单01 全仓唯一路径配置。

目录约定（只允许这五个顶层文件夹）：
    设计   —— 技术架构 / 流程图 / 思维导图 / 接口文档
    研发   —— 代码（本文件所在目录）
    测试   —— 截图（多张）
    优化   —— 优化措施 md 文档
    部署   —— 安装脚本 / 启动脚本 / 结束脚本

代码运行产物规则：
    1) 契约 JSON、词典 JSON、盘点 xlsx 属于「设计交付物」，直接写入 设计/接口文档/contracts 与 设计/接口文档；
    2) 报告 xlsx/docx/pdf、PRD docx/pdf 属于「生成物」，先写入 研发/runtime，
       再由部署/启动脚本同步到 设计/接口文档 —— 保证 研发 目录只存代码。
"""
import os
import sys

# 研发/ 目录（本文件所在目录）
CODE_DIR = os.path.dirname(os.path.abspath(__file__))
# 工单根目录（研发 的上一级）
ROOT = os.path.dirname(CODE_DIR)

DESIGN_DIR = os.path.join(ROOT, "设计")
DESIGN_CONTRACTS = os.path.join(DESIGN_DIR, "接口文档", "contracts")
TEST_SCREENSHOT_DIR = os.path.join(ROOT, "测试", "截图")
RUNTIME_DIR = os.path.join(CODE_DIR, "runtime")


def design_contracts():
    """契约 JSON 目录（设计/接口文档/contracts）。"""
    os.makedirs(DESIGN_CONTRACTS, exist_ok=True)
    return DESIGN_CONTRACTS


def design_docs():
    """设计交付物目录（xlsx / 词典 JSON）。"""
    path = os.path.join(DESIGN_DIR, "接口文档")
    os.makedirs(path, exist_ok=True)
    return path


def runtime():
    """生成物暂存目录（研发/runtime）。"""
    os.makedirs(RUNTIME_DIR, exist_ok=True)
    return RUNTIME_DIR


def add_code_dir_to_path():
    """让同目录脚本可互相 import（生成脚本依赖 *_data.py）。"""
    if CODE_DIR not in sys.path:
        sys.path.insert(0, CODE_DIR)
