#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：任务1 —— 标准化工单 Schema 生成与智能建单。
承接 03-3 诊断 JSON，执行三类拦截、14 字段映射、幂等写入与三层存储留痕。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import time
from typing import Any

from config import CACHE_TTL_WORKORDER
from models import WORKORDER_FIELDS, DiagnosisPayload, Workorder
from mock_storage import InMemoryMongoDB, InMemoryMySQL, InMemoryRedis

INITIAL_STATUS = "PENDING_CREATE"  # 待创建，与状态机枚举值对齐
APPROVAL_PENDING = "PENDING"


class WorkorderGenerator:
    """标准工单生成器：Schema 映射 + 拦截 + 幂等 + 三层存储写入。"""

    def __init__(self, mysql: InMemoryMySQL, redis: InMemoryRedis,
                 mongodb: InMemoryMongoDB) -> None:
        """注入三层存储实例，便于测试替换为内存 Mock。"""
        self.mysql = mysql
        self.redis = redis
        self.mongodb = mongodb
        self.mongodb.create_index("workorders", "workorder_id")
        self.mongodb.create_index("state_events", "workorder_id")

    def generate(self, diagnosis: dict[str, Any], operator: str,
                 idempotency_key: str | None = None) -> dict[str, Any]:
        """
        生成标准工单。
        :param diagnosis: 03-3 诊断 Agent 输出的结构化 JSON
        :param operator: 操作人（审计留痕）
        :param idempotency_key: 幂等键，默认取 diagnosis_id
        :return: 统一响应字典，含 ok/workorder_id/created/fields_count
        """
        payload = DiagnosisPayload.from_dict(diagnosis)
        key = idempotency_key or payload.diagnosis_id

        # 幂等前置查重：网络重试时直接返回既有工单，绝不重复建单
        existing = self.mysql.find_by_idempotency(key)
        if existing:
            return {"ok": True, "created": False, "code": "OK_IDEMPOTENT",
                    "workorder_id": existing["workorder_id"], "status": existing["workorder_status"],
                    "fields_count": sum(1 for k in WORKORDER_FIELDS if k in existing)}

        # 三类拦截：诊断不完整 / 证据缺失 / 安全校验失败
        check = payload.validate()
        if not check.ok:
            return {"ok": False, "created": False, "code": check.errors[0].split(":")[0],
                    "errors": check.errors}

        # 幂等锁：同一幂等键同一时刻只允许一个生成流程
        if not self.redis.setnx(f"lock:wo:{key}"):
            return {"ok": False, "created": False, "code": "ERR_DUPLICATE",
                    "message": "同一幂等键正在处理中"}

        wo_id = self._next_workorder_id()
        data = self._map_fields(payload, wo_id)
        workorder = Workorder(data=data, idempotency_key=key, operator=operator,
                              created_at=time.strftime("%Y-%m-%dT%H:%M:%S+08:00"))
        inserted = self.mysql.insert_if_absent(
            wo_id, {**data, "idempotency_key": key, "_operator": operator,
                    "created_at": workorder.created_at})
        if not inserted:
            # 极端并发下唯一键冲突：回读并返回既有工单
            return {"ok": True, "created": False, "code": "ERR_DUPLICATE",
                    "workorder_id": wo_id, "message": "唯一键冲突，返回既有工单"}

        self._write_to_stores(workorder, operator)
        return {"ok": True, "created": True, "code": "OK", "workorder_id": wo_id,
                "status": data["workorder_status"], "fields_count": workorder.field_count(),
                "storage": {"mysql": "written", "redis": "cached", "mongodb": "indexed"}}

    def _next_workorder_id(self) -> str:
        """生成 WO-YYYYMMDD-XXXX 格式工单号，序号来自当日已有工单数。"""
        day = time.strftime("%Y%m%d")
        seq = sum(1 for wid in self.mysql.rows if wid.startswith(f"WO-{day}")) + 1
        return f"WO-{day}-{seq:04d}"

    def _map_fields(self, p: DiagnosisPayload, wo_id: str) -> dict[str, Any]:
        """把诊断 JSON 映射为扫描件规定的 14 个标准字段。"""
        steps = list(p.repair_steps_with_safety)
        # 安全警告与维修步骤合并落库，保证维修员可见安全约束
        steps.extend(f"安全警告：{w}" for w in p.safety_warnings)
        return {
            "workorder_id": wo_id,
            "device_id": p.device_id,
            "site_id": p.site_id,
            "fault_classification": p.fault_classification,
            "fault_code": p.fault_code,
            "confidence_score": p.confidence_score,
            "evidence_sources": p.evidence_sources,
            "repair_steps_with_safety": steps,
            "required_spares": p.required_spares,
            "estimated_hours": p.estimated_hours,
            "urgency_level": p.urgency_level,
            "assignee_skills_required": p.assignee_skills_required or ["IGBT"],
            "approval_status": APPROVAL_PENDING,
            "workorder_status": INITIAL_STATUS,
            "diagnosis_id": p.diagnosis_id,
        }

    def _write_to_stores(self, workorder: Workorder, operator: str) -> None:
        """分层写入：MySQL 主数据 / Redis 状态与队列 / MongoDB 全文与事件。"""
        wid = workorder.data["workorder_id"]
        self.redis.set(f"wo:{wid}", workorder.data["workorder_status"], CACHE_TTL_WORKORDER)
        self.redis.lpush("dispatch:pending", wid)
        self.mongodb.insert("workorders", {"workorder_id": wid, **workorder.to_dict()})
        self.mongodb.insert("state_events", {
            "workorder_id": wid, "from": None, "to": INITIAL_STATUS,
            "operator": operator, "event": "WORKORDER_CREATED",
        })
