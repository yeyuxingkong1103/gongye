#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单01 接口契约生成器（Scada-LTS / ERP / EAM）。
以结构化数据固化工单原文第 7–10 页的接口契约，并提供：
EAM 6 大要素校验、置信度路由（<0.75 转人工）、ERP 缺件红线判定。

作者：工业设备故障智能诊断与工单管理Agent 项目组（教学演示）
日期：2026-11-27
说明：真实网关路径、凭证、xid 全集均为 UNKNOWN（现场探查确认），
     示例中出现的数值为演示 Mock，禁止当作现场真实数据。
"""
from __future__ import annotations

from typing import Any


class ContractGenerator:
    """接口契约生成器与业务红线校验器。

    职责：
    1. 内置 4 个核心接口的契约（方法/路径/字段/错误码）；
    2. 校验 EAM 工单 JSON 是否完整包含 6 大要素且 LOTO 安全步骤前置；
    3. 实现置信度双阈值路由与 ERP 缺件红线判定。
    """

    # EAM 必填的 6 大要素（工单原文第 9 页）
    REQUIRED_EAM_FIELDS: tuple[str, ...] = (
        "fault_classification", "confidence_score", "evidence_sources",
        "repair_steps_with_safety", "required_spares", "estimated_hours_and_level",
    )
    # 低置信度人工兜底阈值（工单原文红线）
    CONFIDENCE_THRESHOLD: float = 0.75

    def __init__(self) -> None:
        """构造 4 个接口契约字典。"""
        self.contracts: dict[str, dict[str, Any]] = {
            "scada_point_value": self._scada_point_contract(),
            "scada_events": self._scada_events_contract(),
            "erp_spares_stock": self._erp_contract(),
            "eam_workorder": self._eam_contract(),
        }

    @staticmethod
    def _scada_point_contract() -> dict[str, Any]:
        """Scada-LTS 测点实时值接口契约。"""
        return {
            "name": "实时测点数据获取 (DataPoint Snapshot)",
            "method": "GET",
            "path": "/api/point_value/getValue/{xid}",
            "auth": "HTTP Basic Auth 或 Session Cookie（/api/login）",
            "request_fields": [
                {"field": "xid", "type": "string", "location": "path", "required": True,
                 "desc": "测点标识，如 DP_INVERTER_01_DC_VOLT"},
            ],
            "response_example": {
                "xid": "DP_INVERTER_01_DC_VOLT", "value": 712.5, "unit": "V",
                "timestamp": "2026-11-27T10:32:15+08:00", "quality_flag": "GOOD",
                "note": "演示 Mock 数值，非现场真实读数",
            },
            "error_codes": {"40401": "xid 不存在", "40101": "认证失效", "50301": "采集器离线"},
            "agent_rule": "实测值超点检阈值 → 诊断置信度拉升至 0.90+",
        }

    @staticmethod
    def _scada_events_contract() -> dict[str, Any]:
        """Scada-LTS 活跃告警接口契约。"""
        return {
            "name": "活跃告警检索 (Active Alarm / Event Search)",
            "method": "GET",
            "path": "/api/events/search?acknowledged=false&alarmLevel={level}",
            "auth": "HTTP Basic Auth 或 Session Cookie",
            "request_fields": [
                {"field": "acknowledged", "type": "boolean", "location": "query", "required": True,
                 "desc": "false 表示仅活跃告警"},
                {"field": "alarmLevel", "type": "string", "location": "query", "required": False,
                 "desc": "告警等级，取值集合 UNKNOWN（现场探查）"},
            ],
            "response_example": {
                "total": 1,
                "events": [{"event_id": "EVT-DEMO-0001", "alarm_code": "ERR04",
                            "alarm_text": "Hardware Overcurrent", "acknowledged": False,
                            "note": "演示 Mock 事件；ERR04 为工单原文指定硬编码事件"}],
            },
            "error_codes": {"40002": "参数非法", "40101": "认证失效", "50002": "事件库查询失败"},
            "agent_rule": "命中活跃告警 → 黑话转写 + 图谱快速锚定；Level-1 转总工",
        }

    @staticmethod
    def _erp_contract() -> dict[str, Any]:
        """ERP 备件库存与跨仓调拨接口契约。"""
        return {
            "name": "ERP 备件库存与跨仓调拨",
            "method": "GET",
            "path": "UNKNOWN（现场探查；Mock 路径 /api/erp/v1/spares/stock）",
            "auth": "UNKNOWN（现场确认）",
            "request_fields": [
                {"field": "part_no", "type": "string", "location": "query", "required": True,
                 "desc": "物料编码，如 SP-INV-FUSE-01"},
                {"field": "site_id", "type": "string", "location": "query", "required": True,
                 "desc": "基地标识：华东/华南/西南（以现场主数据为准）"},
            ],
            "response_example": {
                "part_no": "SP-INV-FUSE-01", "local_stock": 0, "safety_stock": 2,
                "is_shortage": True, "bin_location": "A-04-12",
                "cross_warehouse": [{"site": "South_China", "stock": 12, "eta_days": 1.5}],
                "note": "演示 Mock 数值，非现场真实库存",
            },
            "error_codes": {"40402": "物料编码不存在", "50302": "ERP 不可用（降级标记 UNKNOWN）"},
            "agent_rule": "local_stock<=0 且 is_shortage=true → 备件缺失预警 + 跨仓调拨申请单",
        }

    @staticmethod
    def _eam_contract() -> dict[str, Any]:
        """EAM 工单创建与派工接口契约。"""
        return {
            "name": "EAM 智能工单创建与派工",
            "method": "POST",
            "path": "/api/eam/v1/workorder/create_and_dispatch",
            "auth": "UNKNOWN（现场确认）",
            "request_fields": [{"field": f, "type": "object/array/number", "location": "body",
                                "required": True, "desc": "6 大要素之一，详见接口文档.md"} for f in ContractGenerator.REQUIRED_EAM_FIELDS],
            "response_example": {
                "workorder_id": "WO-DEMO-20261127-001", "route": "AUTO_DISPATCH",
                "assignee": "UNKNOWN（按技能标签+负荷匹配，现场探查）", "note": "演示 Mock 响应",
            },
            "error_codes": {"40004": "6 要素缺失或无 LOTO 安全首步", "42204": "低置信度未转人工",
                            "40404": "device_id 不在台账", "50304": "EAM 不可用，本地落盘重放"},
            "agent_rule": "confidence<0.75 转人工专家审核；≥0.75 自动派工",
        }

    def get_contract(self, key: str) -> dict[str, Any] | None:
        """按契约键名获取契约；不存在返回 None。"""
        return self.contracts.get(key)

    def list_contracts(self) -> list[str]:
        """返回全部契约键名。"""
        return list(self.contracts)

    def build_confidence_route(self, score: float) -> str:
        """按置信度返回工单路由。

        Args:
            score: 诊断置信度（0~1）。
        Returns:
            "MANUAL_REVIEW"（<0.75 转人工）/ "AUTO_DISPATCH"（≥0.75 自动派工）。
        Raises:
            ValueError: score 超出 [0,1] 时拒绝。
        """
        if not 0.0 <= score <= 1.0:
            raise ValueError("confidence_score 必须在 0~1 之间")
        # 低于阈值强制人工兜底，避免专家时间被低风险问题占用却漏掉高风险误判
        return "MANUAL_REVIEW" if score < self.CONFIDENCE_THRESHOLD else "AUTO_DISPATCH"

    def validate_eam_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """校验 EAM 工单 6 大要素与 LOTO 强制前置。

        Returns:
            {"valid": bool, "missing": list[str], "loto_ok": bool, "route": str}
        """
        missing = [f for f in self.REQUIRED_EAM_FIELDS if f not in payload]
        steps = payload.get("repair_steps_with_safety", [])
        # LOTO 红线：第一步必须标记安全警告，且引用断电/挂牌/验电流程
        loto_ok = bool(steps) and bool(steps[0].get("is_safety_warning")) and "LOTO" in steps[0].get("action", "")
        score = float(payload.get("confidence_score", 0.0))
        return {"valid": not missing and loto_ok, "missing": missing,
                "loto_ok": loto_ok, "route": self.build_confidence_route(score)}

    @staticmethod
    def evaluate_erp_stock(stock: dict[str, Any]) -> dict[str, Any]:
        """判定 ERP 缺件红线（local_stock<=0 且 is_shortage=true）。"""
        shortage = float(stock.get("local_stock", 0)) <= 0 and bool(stock.get("is_shortage"))
        return {"spare_alert": shortage,
                "action": "生成跨仓调拨申请单草稿" if shortage else "库存可用，无需调拨",
                "part_no": stock.get("part_no", "UNKNOWN")}

    def to_json(self) -> dict[str, Any]:
        """导出全部契约。"""
        return {"contracts": self.contracts,
                "disclaimer": "真实路径/凭证/xid 全集为 UNKNOWN（现场探查），示例数值为演示 Mock"}


def _demo() -> None:
    """命令行演示：打印契约清单与置信度路由结果。"""
    gen = ContractGenerator()
    print("工单01 · 接口契约清单：", ", ".join(gen.list_contracts()))
    for score in (0.62, 0.92):
        print(f"confidence={score} → {gen.build_confidence_route(score)}")
    print("ERP 缺件判定：", gen.evaluate_erp_stock({"part_no": "SP-INV-FUSE-01", "local_stock": 0, "is_shortage": True}))


if __name__ == "__main__":
    _demo()
