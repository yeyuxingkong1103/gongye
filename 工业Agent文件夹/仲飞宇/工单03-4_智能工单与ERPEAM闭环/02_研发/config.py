#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单03-4全局配置 —— 角色权限矩阵、Mock 数据源、派工评分权重、错误码。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：所有外部系统数据均为教学演示 Mock，严禁当作真实生产数据使用。
"""
from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# 一、角色与权限（工程红线：写操作一律需要主管审批）
# ---------------------------------------------------------------------------
ROLE_PERMISSIONS: dict[str, set[str]] = {
    "viewer": {"read_workorder", "query_stock"},
    "technician": {"read_workorder", "query_stock", "submit_feedback"},
    "supervisor": {"read_workorder", "query_stock", "submit_feedback",
                   "create_workorder", "deduct_stock", "transfer_stock", "dispatch", "approve"},
    "admin": {"read_workorder", "query_stock", "submit_feedback", "create_workorder",
              "deduct_stock", "transfer_stock", "dispatch", "approve", "rollback"},
}

# 写操作集合：MCP 工具据此自动设置 requiresApproval=true
WRITE_ACTIONS: set[str] = {
    "create_workorder", "deduct_stock", "transfer_stock", "dispatch", "approve", "rollback",
}

# 派工评分权重：扫描件指定 Score = 0.35S + 0.25E + 0.20W + 0.20L
SCORE_WEIGHTS: dict[str, float] = {"S": 0.35, "E": 0.25, "W": 0.20, "L": 0.20}

# 跨仓适配度：本地 1.0，异地 0.4（模拟地理与差旅成本）
SITE_MATCH_SCORE: float = 1.0
SITE_MISMATCH_SCORE: float = 0.4

# ---------------------------------------------------------------------------
# 二、Mock ERP 数据（无真实 ERP 环境，stock_data_status 固定为 MOCK）
# ---------------------------------------------------------------------------
MOCK_INVENTORY: dict[str, dict[str, Any]] = {
    "SP-INV-IGBT-03": {
        "name": "IGBT模块",
        "sites": {
            "East_China": {"local_stock": 0, "safety_stock": 2, "bin_location": None},
            "South_China": {"local_stock": 12, "safety_stock": 3, "bin_location": "B-03-12"},
            "West_China": {"local_stock": 0, "safety_stock": 2, "bin_location": None},
        },
    },
    "SP-MTR-7.5KW": {
        "name": "7.5kW电机",
        "sites": {
            "East_China": {"local_stock": 8, "safety_stock": 2, "bin_location": "A-01-05"},
            "South_China": {"local_stock": 4, "safety_stock": 2, "bin_location": "C-02-08"},
            "West_China": {"local_stock": 0, "safety_stock": 1, "bin_location": None},
        },
    },
    # 用于"所有基地无库存"场景
    "SP-NOSTK-001": {
        "name": "稀缺备件",
        "sites": {
            "East_China": {"local_stock": 0, "safety_stock": 1, "bin_location": None},
            "South_China": {"local_stock": 0, "safety_stock": 1, "bin_location": None},
            "West_China": {"local_stock": 0, "safety_stock": 1, "bin_location": None},
        },
    },
}

# 跨仓预计到货天数（天）
MOCK_ETA_DAYS: dict[tuple[str, str], float] = {
    ("SP-INV-IGBT-03", "South_China"): 1.5,
    ("SP-MTR-7.5KW", "South_China"): 2.0,
    ("SP-MTR-7.5KW", "West_China"): 3.0,
}

# ---------------------------------------------------------------------------
# 三、Mock EAM 人员数据（资质 / 技能 / 经验 / 负荷 / 排班）
# ---------------------------------------------------------------------------
MOCK_TECHNICIANS: list[dict[str, Any]] = [
    {"name": "王强", "site": "East_China", "skills": ["IGBT", "变频器"],
     "certificates": ["高压电工"], "experience": 0.90, "load": 0.20, "shift": "白班"},
    {"name": "李某", "site": "East_China", "skills": ["IGBT"],
     "certificates": [], "experience": 1.00, "load": 0.10, "shift": "白班"},
    {"name": "赵敏", "site": "South_China", "skills": ["IGBT", "变频器"],
     "certificates": ["高压电工"], "experience": 0.75, "load": 0.45, "shift": "白班"},
    {"name": "陈工", "site": "East_China", "skills": ["IGBT"],
     "certificates": ["高压电工"], "experience": 0.60, "load": 0.80, "shift": "夜班"},
]

# ---------------------------------------------------------------------------
# 四、Mock SCADA 测点
# ---------------------------------------------------------------------------
MOCK_SCADA_POINTS: dict[str, dict[str, Any]] = {
    "PT-ERR04-01": {"site": "East_China", "value": 690.0, "unit": "V", "status": "MOCK"},
    "PT-ERR04-02": {"site": "East_China", "value": 112.0, "unit": "A", "status": "MOCK"},
}

# ---------------------------------------------------------------------------
# 五、统一错误码
# ---------------------------------------------------------------------------
ERROR_CODES: dict[str, str] = {
    "ERR_INCOMPLETE_DIAGNOSIS": "诊断 JSON 必填字段缺失，禁止建单",
    "ERR_MISSING_EVIDENCE": "证据源缺失，禁止建单",
    "ERR_SAFETY_CHECK_FAILED": "安全校验失败，禁止建单",
    "ERR_DUPLICATE": "幂等命中，返回既有工单",
    "ERR_PART_NOT_FOUND": "物料编码不存在",
    "ERR_ERP_TIMEOUT": "ERP 超时，库存状态未知",
    "ERR_STOCK_UNKNOWN_BLOCK": "库存未知，阻断派工",
    "ERR_APPROVAL_REQUIRED": "缺少主管审批，写操作被拦截",
    "ERR_NO_QUALIFIED_CANDIDATE": "资质硬过滤后无合格人员",
    "ERR_FORBIDDEN": "越权操作，已记录安全告警",
    "ERR_TOOL_NOT_FOUND": "MCP 工具未注册",
    "ERR_SCHEMA_INVALID": "入参不满足 inputSchema",
    "ERR_PROMPT_INJECTION": "命中指令注入过滤",
    "ERR_ILLEGAL_STATE": "非法状态转移",
    "ERR_NOT_APPROVED": "未通过专家审核，禁止进入知识库",
    "ERR_DUPLICATE_CASE": "重复案例，进入异常队列",
}

# 缓存 TTL（秒）
CACHE_TTL_INVENTORY: int = 300
CACHE_TTL_WORKORDER: int = 3600


class Config:
    """全局配置类：以面向对象方式封装所有配置常量。

    设计说明：
        模块级常量保留以兼容既有 `from config import XXX` 引用；
        本类把同类配置聚合为类属性，便于通过 `Config.ROLE_PERMISSIONS`
        统一访问、扩展子类覆盖、以及依赖注入，满足"class 封装"工程规范。
    """

    # 权限与评分
    ROLE_PERMISSIONS = ROLE_PERMISSIONS
    WRITE_ACTIONS = WRITE_ACTIONS
    SCORE_WEIGHTS = SCORE_WEIGHTS
    SITE_MATCH_SCORE = SITE_MATCH_SCORE
    SITE_MISMATCH_SCORE = SITE_MISMATCH_SCORE

    # Mock 数据源
    MOCK_INVENTORY = MOCK_INVENTORY
    MOCK_ETA_DAYS = MOCK_ETA_DAYS
    MOCK_TECHNICIANS = MOCK_TECHNICIANS
    MOCK_SCADA_POINTS = MOCK_SCADA_POINTS

    # 错误码与缓存
    ERROR_CODES = ERROR_CODES
    CACHE_TTL_INVENTORY = CACHE_TTL_INVENTORY
    CACHE_TTL_WORKORDER = CACHE_TTL_WORKORDER

    @classmethod
    def has_permission(cls, role: str, action: str) -> bool:
        """校验角色是否拥有某项权限。

        参数：
            role: 角色名（viewer/technician/supervisor/admin）。
            action: 操作名（如 dispatch/deduct_stock）。
        返回：
            True 表示允许。
        """
        return action in cls.ROLE_PERMISSIONS.get(role, set())

    @classmethod
    def is_write_action(cls, action: str) -> bool:
        """判断操作是否为写操作（写操作需 requiresApproval=true）。"""
        return action in cls.WRITE_ACTIONS
