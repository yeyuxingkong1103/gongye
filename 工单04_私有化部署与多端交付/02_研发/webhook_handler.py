#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：EAM 工单状态变更 Webhook 处理。
以事件 ID 幂等去重（Redis SETNX 语义，内存字典模拟），防止重复消费；
对调用日志执行脱敏（手机号/身份证/Token/姓名），保留故障代码与维修参数。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from typing import Any


class WebhookHandler:
    """EAM Webhook 处理器：签名校验 + 幂等去重 + 日志脱敏 + 审计留痕。"""

    # 内存去重表，模拟 Redis 的 SET key NX EX ttl
    def __init__(self, store: dict[str, float] | None = None,
                 secret: str = "demo-webhook-secret", ttl: int = 86400) -> None:
        """初始化去重存储、HMAC 密钥与事件 TTL（秒）。"""
        self.store: dict[str, float] = store if store is not None else {}
        self.secret = secret
        self.ttl = ttl
        self.audit_logs: list[dict[str, Any]] = []

    @staticmethod
    def sanitize(text: str) -> str:
        """对文本脱敏：手机号/身份证/Token/姓名，保留 ERR04 等故障代码。"""
        s = str(text)
        # 手机号：13812345678 -> 138****5678
        s = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", lambda m: m.group()[:3] + "****" + m.group()[-4:], s)
        # 身份证：18 位 -> 前3后4
        s = re.sub(r"(?<!\d)\d{17}[\dXx](?!\d)", lambda m: m.group()[:3] + "***********" + m.group()[-4:], s)
        # Token / 密钥：替换为哈希摘要，避免明文留存
        s = re.sub(r"(Bearer\s+)[A-Za-z0-9._-]{12,}",
                   lambda m: m.group(1) + "sha256:" + hashlib.sha256(m.group().encode()).hexdigest()[:12], s)
        # 中文姓名（示例：张三丰 -> 张**），仅匹配 2~3 字姓名模式
        s = re.sub(r"(?<=联系人[:：])[\u4e00-\u9fa5]{2,3}", lambda m: m.group()[0] + "*" * (len(m.group()) - 1), s)
        return s

    def sign(self, payload: dict[str, Any]) -> str:
        """对事件体生成 HMAC-SHA256 签名（按 key 排序保证稳定）。"""
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hmac.new(self.secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()

    def verify(self, event: dict[str, Any]) -> bool:
        """校验事件签名是否合法，防止伪造回调。"""
        provided = event.get("signature", "")
        body = {k: v for k, v in event.items() if k != "signature"}
        expected = self.sign(body)
        return hmac.compare_digest(str(provided), expected)

    def _dedupe(self, event_id: str) -> bool:
        """SETNX 语义：首次事件写入并返回 True；TTL 内重复事件返回 False。"""
        now = time.time()
        expired = self.store.get(event_id, 0) < now
        if expired:
            self.store[event_id] = now + self.ttl
            return True
        return False

    def handle(self, event: dict[str, Any]) -> dict[str, Any]:
        """处理 Webhook：签名校验 → 幂等去重 → 状态变更记录。

        重复事件返回 200 但 deduplicated=True，业务侧不得重复建单/改单。
        """
        if not self.verify(event):
            return {"code": 40301, "message": "signature invalid",
                    "data": {"event_id": event.get("event_id")}}
        event_id = str(event.get("event_id", ""))
        if not event_id or not event.get("workorder_no"):
            return {"code": 40001, "message": "event_id/workorder_no required", "data": None}

        first = self._dedupe(event_id)
        result = {
            "code": 0,
            "message": "accepted" if first else "duplicate ignored",
            "data": {
                "event_id": event_id,
                "deduplicated": not first,
                "workorder_no": event.get("workorder_no"),
                "new_status": event.get("new_status"),
            },
        }
        self.audit(event, result)
        return result

    def audit(self, event: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        """记录脱敏后的调用审计日志：谁、何时、调用了什么、结果。"""
        record = {
            "event_id": self.sanitize(str(event.get("event_id", ""))),
            "workorder_no": self.sanitize(str(event.get("workorder_no", ""))),
            "new_status": event.get("new_status"),
            "operator": self.sanitize(str(event.get("operator", "eam-system"))),
            "result_code": result["code"],
            "deduplicated": result["data"]["deduplicated"] if result.get("data") else False,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        self.audit_logs.append(record)
        return record
