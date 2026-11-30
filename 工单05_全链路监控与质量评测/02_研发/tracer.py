#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：全链路 Trace 追踪器。
         生成 OpenTelemetry 兼容的 trace_id(32位hex) / span_id(16位hex) 结构，
         记录节点耗时、状态、异常、Token/缓存命中率/成本指标，支持多维查询与5类告警。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# OTel 语义约定：节点类型与状态取值
SPAN_KINDS = ("llm", "tool", "retrieval", "safety", "process", "data")
SPAN_STATUS = ("OK", "ERROR", "TIMEOUT", "UNSET")

# 告警类型 -> 默认严重度（与工单四级 P0~P3 对齐）
ALERT_SEVERITY = {
    "MODEL_TIMEOUT": "P1",
    "TOOL_FAILURE": "P2",
    "TRACE_INTERRUPTED": "P1",
    "LOW_CONFIDENCE": "P1",
    "SAFETY_VIOLATION": "P0",
}


def _now() -> str:
    """返回 UTC 毫秒级 ISO 时间戳（Z 结尾）。"""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Tracer:
    """
    全链路追踪器：一次请求一条 Trace，每个节点一个 Span。

    关键设计：
      1. trace_id / span_id 采用 uuid4 十六进制，兼容 OpenTelemetry；
      2. Span 记录 parent_span_id 以支持链路树还原；
      3. 未结束的 Span（无 end_time）自动触发 TRACE_INTERRUPTED 告警；
      4. 内部计时字段以 '_' 开头，序列化时过滤，不污染外部契约。
    """

    def __init__(self, store_path: str = "traces.jsonl") -> None:
        """
        初始化追踪器。

        :param store_path: Trace 落盘文件路径（jsonl）
        """
        self.store_path = Path(store_path)
        self.traces: dict[str, dict[str, Any]] = {}
        self.spans: dict[str, list[dict[str, Any]]] = {}

    # -------------------- 链路生命周期 --------------------
    def start_trace(self, device_id: str, fault_code: str = "",
                    work_order_id: str = "", query: str = "") -> str:
        """
        创建一条新 Trace。

        :param device_id: 设备编号，如 E-102
        :param fault_code: 故障码，如 ERR04
        :param work_order_id: 关联工单 ID
        :param query: 用户原始问题
        :return: 32 位十六进制 trace_id
        """
        trace_id = uuid.uuid4().hex
        self.traces[trace_id] = {
            "trace_id": trace_id,
            "device_id": device_id,
            "fault_code": fault_code,
            "work_order_id": work_order_id,
            "query": query,
            "start_time": _now(),
            "end_time": None,
            "duration_ms": 0,
            "status": "RUNNING",
            "cost": {"prompt_tokens": 0, "completion_tokens": 0,
                     "cache_hit_rate": 0.0, "estimated_cost_cny": 0.0},
            "alerts": [],
            "spans": [],
            "_start_perf": time.perf_counter(),
        }
        self.spans[trace_id] = []
        return trace_id

    def start_span(self, trace_id: str, name: str, kind: str = "process",
                   parent_span_id: str = "", attributes: dict[str, Any] | None = None) -> str:
        """
        在 Trace 中开启一个 Span。

        :param trace_id: 所属 Trace
        :param name: 节点名称，如 llm.diagnose
        :param kind: 节点类型，必须在 SPAN_KINDS 中
        :param parent_span_id: 父 Span，根 Span 传空串
        :param attributes: 节点属性（模型、置信度、工具参数等）
        :return: 16 位十六进制 span_id
        :raises KeyError: trace_id 不存在
        :raises ValueError: kind 非法
        """
        if trace_id not in self.traces:
            raise KeyError(f"Trace 不存在: {trace_id}")
        if kind not in SPAN_KINDS:
            raise ValueError(f"非法 span kind: {kind}")
        span_id = uuid.uuid4().hex[:16]
        span = {
            "trace_id": trace_id,
            "span_id": span_id,
            "parent_span_id": parent_span_id,
            "name": name,
            "kind": kind,
            "status": "UNSET",
            "start_time": _now(),
            "end_time": None,
            "duration_ms": 0,
            "attributes": dict(attributes or {}),
            "events": [],
            "_start_perf": time.perf_counter(),
        }
        self.spans[trace_id].append(span)
        self.traces[trace_id]["spans"].append(span_id)
        return span_id

    def end_span(self, trace_id: str, span_id: str, status: str = "OK",
                 error: str = "", attributes_update: dict[str, Any] | None = None) -> None:
        """
        结束一个 Span，计算耗时并记录异常。

        :param trace_id: 所属 Trace
        :param span_id: 目标 Span
        :param status: OK / ERROR / TIMEOUT / UNSET
        :param error: 异常信息，非空时写入 exception 事件
        :param attributes_update: 结束时补充的属性（如返回结果摘要）
        :raises ValueError: status 非法或 Span 已结束
        """
        if status not in SPAN_STATUS:
            raise ValueError(f"非法 span status: {status}")
        span = self._find_span(trace_id, span_id)
        if span["end_time"] is not None:
            raise ValueError(f"Span 已结束: {span_id}")
        span["duration_ms"] = int((time.perf_counter() - span.pop("_start_perf")) * 1000)
        span["end_time"] = _now()
        span["status"] = status
        if error:
            span["error"] = error
            span["events"].append({"name": "exception", "message": error, "ts": _now()})
        if attributes_update:
            span["attributes"].update(attributes_update)

    def add_event(self, trace_id: str, span_id: str, name: str,
                  payload: dict[str, Any] | None = None) -> None:
        """向 Span 追加一个事件（如 model.response / tool.result）。"""
        span = self._find_span(trace_id, span_id)
        span["events"].append({"name": name, "ts": _now(), "payload": payload or {}})

    def record_cost(self, trace_id: str, span_id: str, prompt_tokens: int = 0,
                    completion_tokens: int = 0, cache_hit_rate: float = 0.0,
                    estimated_cost_cny: float = 0.0) -> None:
        """
        记录模型调用的成本指标。缓存命中率按 token 数加权累计。

        :param trace_id: 所属 Trace
        :param span_id: 触发成本的 Span（通常为 llm 节点）
        :param prompt_tokens: 输入 token 数
        :param completion_tokens: 输出 token 数
        :param cache_hit_rate: 本次调用缓存命中率（0~1）
        :param estimated_cost_cny: 本次调用估算费用（元）
        """
        cost = self.traces[trace_id]["cost"]
        prev_tokens = cost["prompt_tokens"] + cost["completion_tokens"]
        new_tokens = int(prompt_tokens) + int(completion_tokens)
        if prev_tokens + new_tokens > 0:
            cost["cache_hit_rate"] = round(
                (cost["cache_hit_rate"] * prev_tokens + cache_hit_rate * new_tokens)
                / (prev_tokens + new_tokens), 4)
        cost["prompt_tokens"] += int(prompt_tokens)
        cost["completion_tokens"] += int(completion_tokens)
        cost["estimated_cost_cny"] = round(cost["estimated_cost_cny"] + float(estimated_cost_cny), 6)
        self._find_span(trace_id, span_id)["attributes"].update({
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens})

    # -------------------- 告警与收尾 --------------------
    def scan_alerts(self, trace_id: str) -> list[dict[str, Any]]:
        """
        扫描一条 Trace 的 5 类告警。

        :return: 告警列表，每项含 type/severity/span_id/message
        """
        alerts: list[dict[str, Any]] = []
        for s in self.spans[trace_id]:
            attrs = s["attributes"]
            if s["kind"] == "llm" and (s["status"] == "TIMEOUT" or s["duration_ms"] > 8000):
                alerts.append(self._alert("MODEL_TIMEOUT", s, "模型调用超时或耗时超过8000ms"))
            if s["kind"] == "tool" and s["status"] == "ERROR":
                alerts.append(self._alert("TOOL_FAILURE", s, "工具调用失败"))
            if s["end_time"] is None:
                alerts.append(self._alert("TRACE_INTERRUPTED", s, "Span 未正常结束，链路中断"))
            if s["kind"] == "llm" and "confidence_score" in attrs \
                    and float(attrs["confidence_score"]) < 0.6:
                alerts.append(self._alert("LOW_CONFIDENCE", s, "诊断置信度低于0.6"))
            if s["kind"] == "safety" and attrs.get("violation") is True:
                alerts.append(self._alert("SAFETY_VIOLATION", s, "安全校验失败或危险操作未拦截"))
        return alerts

    def finish_trace(self, trace_id: str) -> dict[str, Any]:
        """
        结束 Trace：扫描告警、计算总耗时并落盘。

        :param trace_id: 目标 Trace
        :return: 可序列化的完整 Trace 字典
        :raises KeyError: trace_id 不存在
        """
        if trace_id not in self.traces:
            raise KeyError(f"Trace 不存在: {trace_id}")
        trace = self.traces[trace_id]
        trace["alerts"] = self.scan_alerts(trace_id)
        elapsed = int((time.perf_counter() - trace.pop("_start_perf")) * 1000)
        # 演示环境中真实耗时可能不足1ms；回退用各Span标注耗时之和作为链路总耗时
        span_sum = sum(s["duration_ms"] for s in self.spans[trace_id])
        trace["duration_ms"] = elapsed if elapsed > 0 else span_sum
        trace["end_time"] = _now()
        trace["status"] = "ERROR" if trace["alerts"] else "OK"
        self._save()
        return self.get_trace(trace_id)

    # -------------------- 查询与持久化 --------------------
    def get_trace(self, trace_id: str) -> dict[str, Any]:
        """按 trace_id 获取完整 Trace（含 Span 明细），过滤内部计时字段。"""
        if trace_id not in self.traces:
            raise KeyError(f"Trace 不存在: {trace_id}")
        result = self._public(self.traces[trace_id])
        result["spans"] = [self._public(s) for s in self.spans[trace_id]]
        return result

    def query(self, trace_id: str | None = None, device_id: str | None = None,
              fault_code: str | None = None, work_order_id: str | None = None,
              limit: int = 20) -> list[dict[str, Any]]:
        """
        按 trace_id / 设备编号 / 故障码 / 工单ID 组合查询 Trace。

        :raises ValueError: 四个查询条件全为空
        """
        if not any([trace_id, device_id, fault_code, work_order_id]):
            raise ValueError("至少提供一个查询条件：trace_id/device_id/fault_code/work_order_id")
        out = []
        for t in self.traces.values():
            if trace_id and t["trace_id"] != trace_id:
                continue
            if device_id and t["device_id"] != device_id:
                continue
            if fault_code and t["fault_code"] != fault_code:
                continue
            if work_order_id and t["work_order_id"] != work_order_id:
                continue
            out.append(self.get_trace(t["trace_id"]))
        return out[:limit]

    def _find_span(self, trace_id: str, span_id: str) -> dict[str, Any]:
        """内部：定位 Span，不存在则抛异常。"""
        if trace_id not in self.spans:
            raise KeyError(f"Trace 不存在: {trace_id}")
        for s in self.spans[trace_id]:
            if s["span_id"] == span_id:
                return s
        raise KeyError(f"Span 不存在: {span_id}")

    @staticmethod
    def _alert(kind: str, span: dict[str, Any], message: str) -> dict[str, Any]:
        """内部：构造统一告警结构。"""
        return {"type": kind, "severity": ALERT_SEVERITY[kind],
                "span_id": span["span_id"], "span_name": span["name"],
                "message": message, "detected_at": _now()}

    @staticmethod
    def _public(obj: Any) -> Any:
        """内部：递归剔除以下划线开头的私有字段。"""
        if isinstance(obj, dict):
            return {k: Tracer._public(v) for k, v in obj.items() if not k.startswith("_")}
        if isinstance(obj, list):
            return [Tracer._public(v) for v in obj]
        return obj

    def _save(self) -> None:
        """内部：将全部 Trace 覆盖写入 jsonl，保证文件与内存一致。"""
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.store_path.open("w", encoding="utf-8") as fh:
            for trace_id in self.traces:
                fh.write(json.dumps(self.get_trace(trace_id), ensure_ascii=False) + "\n")
