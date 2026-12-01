# -*- coding: utf-8 -*-
"""Trace 视图：在 04 的 OTel span 之上做「一次请求完整链路」的查询与告警求值。

为什么要这一层（而不是另建一套监控）
----------------------------------
工单明确要求「不要求学生重复开发一套监控平台，重点是把已有执行过程完整接入」。

* **存储**：直接复用 04 的 `runtime.observability.Observability`（SQLite 表 `otel_spans`，
  字段 trace_id / span_id / parent_span_id / name / operation / duration_ms / status /
  attributes 与 OTel GenAI 语义约定对齐）；
* **本层新增**：trace 目录（把 trace 与 设备编号 / 故障码 / 工单ID 建立索引，支撑四种查询）、
  链路视图（瀑布图 + 断点定位）、成本指标（Token / 缓存命中 / 模型耗时）、
  告警求值（模型超时 / 工具失败 / Trace 中断 / 低置信诊断 / 安全校验失败）。

索引表写在 05 自己的 SQLite（`runtime/05_monitor.sqlite`），与 04 的 span 库分开，
评测过程中不会写坏 04 的库（04 的库以只读方式查询）。
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid

from . import config, env

INDEX_SCHEMA = """
CREATE TABLE IF NOT EXISTS trace_index (
    trace_id TEXT PRIMARY KEY, request_id TEXT, session_id TEXT, workorder_id TEXT,
    device_id TEXT, fault_code TEXT, device_type TEXT, site_id TEXT, terminal TEXT,
    query TEXT, status TEXT, confidence REAL, degraded INTEGER,
    created_at TEXT, payload TEXT
);
CREATE INDEX IF NOT EXISTS idx_trace_device ON trace_index(device_id);
CREATE INDEX IF NOT EXISTS idx_trace_code ON trace_index(fault_code);
CREATE INDEX IF NOT EXISTS idx_trace_wo ON trace_index(workorder_id);
CREATE INDEX IF NOT EXISTS idx_trace_session ON trace_index(session_id);
"""

# 05 的 span 表：结构比 04 的 otel_spans 更宽（含 token 与证据指纹），
# 字段对齐 OTel GenAI 语义（gen_ai.usage.input_tokens 等以 attributes 承载）。
SPAN_SCHEMA = """
CREATE TABLE IF NOT EXISTS spans (
    span_id TEXT PRIMARY KEY, trace_id TEXT NOT NULL, parent_span_id TEXT,
    name TEXT NOT NULL, operation TEXT, start_ms REAL NOT NULL, end_ms REAL,
    duration_ms REAL, status TEXT, tokens_in INTEGER, tokens_out INTEGER,
    attributes TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_span_trace ON spans(trace_id);
"""

_COLS = ["trace_id", "request_id", "session_id", "workorder_id", "device_id", "fault_code",
         "device_type", "site_id", "terminal", "query", "status", "confidence", "degraded",
         "created_at", "payload"]


class MonitorStore:
    """05 的 Trace 目录 + 04 span 的只读访问（线程安全）。"""

    def __init__(self, db_path: str = None, spans_db: str = None):
        self.db_path = db_path or os.path.join(env.RUNTIME_DIR, "05_monitor.sqlite")
        env.ensure_dirs(os.path.dirname(self.db_path))
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.executescript(INDEX_SCHEMA)
        self.conn.executescript(SPAN_SCHEMA)
        self.conn.commit()
        self.spans_db = spans_db or os.path.join(env.TICKET04_RUNTIME, "observability.sqlite")

    # -- 目录写入 -------------------------------------------------------
    def index_trace(self, *, trace_id: str, device_id: str, query: str, site_id: str,
                    terminal: str, status: str, confidence: float, session_id: str = "",
                    workorder_id: str = "", fault_code: str = "", device_type: str = "",
                    degraded: bool = False, payload: dict | None = None,
                    request_id: str = "") -> dict:
        rec = {"trace_id": trace_id, "request_id": request_id or ("req-" + uuid.uuid4().hex[:10]),
               "session_id": session_id, "workorder_id": workorder_id,
               "device_id": device_id, "fault_code": fault_code, "device_type": device_type,
               "site_id": site_id, "terminal": terminal, "query": query,
               "status": status, "confidence": float(confidence or 0.0),
               "degraded": 1 if degraded else 0, "created_at": env.now_iso(),
               "payload": json.dumps(payload or {}, ensure_ascii=False)}
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO trace_index VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                tuple(rec[c] for c in _COLS))
            self.conn.commit()
        return rec

    def bind_workorder(self, trace_id: str, workorder_id: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE trace_index SET workorder_id=? WHERE trace_id=?",
                              (workorder_id, trace_id))
            self.conn.commit()

    # -- span 写入（05 自己的 span 库，含 token 字段）-------------------------
    def write_span(self, *, trace_id: str, name: str, operation: str = "chain",
                   parent_span_id: str = None, start_ms: float = None, end_ms: float = None,
                   status: str = "OK", tokens_in: int = 0, tokens_out: int = 0,
                   attributes: dict | None = None) -> dict:
        import time
        sid = "span-" + uuid.uuid4().hex[:12]
        st = start_ms if start_ms is not None else time.time() * 1000
        en = end_ms if end_ms is not None else st
        rec = {"span_id": sid, "trace_id": trace_id, "parent_span_id": parent_span_id,
               "name": name, "operation": operation, "start_ms": st, "end_ms": en,
               "duration_ms": round(max(0.0, en - st), 3), "status": status,
               "tokens_in": int(tokens_in or 0), "tokens_out": int(tokens_out or 0),
               "attributes": attributes or {}, "created_at": env.now_iso()}
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO spans VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sid, trace_id, parent_span_id, name, operation, st, en,
                 rec["duration_ms"], status, rec["tokens_in"], rec["tokens_out"],
                 json.dumps(rec["attributes"], ensure_ascii=False), rec["created_at"]))
            self.conn.commit()
        return rec

    def import_spans(self, trace_id: str, spans: list) -> int:
        """把外部 tracer（如 03 的 `Tracer`）记录的节点合并进同一条 trace。"""
        n = 0
        for s in spans or []:
            self.write_span(trace_id=trace_id, name=s.get("name") or s.get("node"),
                            operation=s.get("operation") or "chain",
                            parent_span_id=s.get("parent_span_id"),
                            start_ms=s.get("start_ms"), end_ms=s.get("end_ms"),
                            status=s.get("status") or "OK",
                            tokens_in=s.get("tokens_in") or s.get("token_in") or 0,
                            tokens_out=s.get("tokens_out") or s.get("token_out") or 0,
                            attributes=s.get("attributes") or {})
            n += 1
        return n


    # -- 查询（工单要求：按设备编号 / 故障码 / 工单ID / Trace ID）------------
    def get(self, trace_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM trace_index WHERE trace_id=?",
                                (trace_id,)).fetchone()
        return self._row(row) if row else None

    def find(self, *, device_id: str = "", fault_code: str = "", workorder_id: str = "",
             trace_id: str = "", device_type: str = "", limit: int = 20) -> list:
        sql = "SELECT * FROM trace_index WHERE 1=1"
        args: list = []
        for col, val in (("device_id", device_id), ("fault_code", fault_code),
                         ("workorder_id", workorder_id), ("trace_id", trace_id),
                         ("device_type", device_type)):
            if val:
                sql += " AND %s=?" % col
                args.append(val)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(int(limit))
        return [self._row(r) for r in self.conn.execute(sql, args).fetchall()]

    @staticmethod
    def _row(row) -> dict:
        rec = dict(zip(_COLS, row))
        try:
            rec["payload"] = json.loads(rec.get("payload") or "{}")
        except Exception:                                         # noqa: BLE001
            rec["payload"] = {}
        rec["degraded"] = bool(rec.get("degraded"))
        return rec

    # -- span 读取（05 的 spans 表；04 的 otel_spans 作为补充源）-------------
    def spans(self, trace_id: str) -> list:
        """按开始时间排序返回 span 列表（含父子关系与 token，可直接画瀑布图）。"""
        rows = self.conn.execute(
            "SELECT span_id, parent_span_id, name, operation, start_ms, end_ms, "
            "duration_ms, status, tokens_in, tokens_out, attributes FROM spans "
            "WHERE trace_id=? ORDER BY start_ms", (trace_id,)).fetchall()
        out = []
        for r in rows:
            try:
                attrs = json.loads(r[10] or "{}")
            except Exception:                                     # noqa: BLE001
                attrs = {}
            out.append({"span_id": r[0], "parent_span_id": r[1], "name": r[2],
                        "operation": r[3], "start_ms": r[4], "end_ms": r[5],
                        "duration_ms": r[6], "status": r[7], "tokens_in": r[8],
                        "tokens_out": r[9], "attributes": attrs, "source": "05"})
        if out:
            return out
        return self.otel_spans(trace_id)          # 05 未记录时回落到 04 的 OTel 库

    def otel_spans(self, trace_id: str) -> list:
        """读工单04 的 `otel_spans`（只读）：用于证明「同一套 OTel 结构可直接接入」。"""
        if not os.path.exists(self.spans_db):
            return []
        conn = sqlite3.connect(self.spans_db)
        try:
            rows = conn.execute(
                "SELECT span_id, parent_span_id, name, operation, start_ms, end_ms, "
                "duration_ms, status, attributes FROM otel_spans WHERE trace_id=? "
                "ORDER BY start_ms", (trace_id,)).fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            conn.close()
        out = []
        for r in rows:
            try:
                attrs = json.loads(r[8] or "{}")
            except Exception:                                     # noqa: BLE001
                attrs = {}
            out.append({"span_id": r[0], "parent_span_id": r[1], "name": r[2],
                        "operation": r[3], "start_ms": r[4], "end_ms": r[5],
                        "duration_ms": r[6], "status": r[7], "tokens_in": 0,
                        "tokens_out": 0, "attributes": attrs, "source": "04-otel"})
        return out

    def all_trace_ids(self, limit: int = 200) -> list:
        if not os.path.exists(self.spans_db):
            return []
        conn = sqlite3.connect(self.spans_db)
        try:
            rows = conn.execute("SELECT DISTINCT trace_id FROM otel_spans LIMIT ?",
                                (int(limit),)).fetchall()
        finally:
            conn.close()
        return [r[0] for r in rows]

    def count_index(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM trace_index").fetchone()[0]

    def reset(self) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM trace_index")
            self.conn.execute("DELETE FROM spans")
            self.conn.commit()


MONITOR = MonitorStore()


# ---------------------------------------------------------------------------
# 链路视图：瀑布图 + 断点定位
# ---------------------------------------------------------------------------
def waterfall(spans: list, required_nodes: list | None = None) -> dict:
    """把 span 列表整理为瀑布图数据，并标出缺失的关键节点（Trace 中断）。"""
    required_nodes = required_nodes or config.monitoring()["trace"]["required_spans"]
    names = [s["name"] for s in spans]
    missing = [n for n in required_nodes if n not in names]
    t0 = min([s["start_ms"] for s in spans], default=0.0)
    rows = []
    for s in spans:
        rows.append({
            "span_id": s["span_id"], "parent_span_id": s["parent_span_id"],
            "node": s["name"], "operation": s["operation"],
            "start_offset_ms": round((s["start_ms"] or 0) - t0, 3),
            "duration_ms": s["duration_ms"], "status": s["status"],
            "error": (s.get("attributes") or {}).get("error", ""),
        })
    errors = [r for r in rows if str(r["status"]).startswith("ERROR")]
    return {"span_count": len(rows), "rows": rows, "missing_required": missing,
            "error_spans": errors, "total_ms": round(sum(r["duration_ms"] or 0 for r in rows), 3),
            "interrupted": bool(missing)}


def locate_breakpoint(spans: list, required_nodes: list | None = None) -> dict:
    """定位「错误发生在哪个节点」：优先返回第一个 ERROR span，其次返回缺失节点位置。

    返回结构直接用于 Badcase 的「问题定位环节」字段，避免人工猜测。
    """
    required_nodes = required_nodes or config.monitoring()["trace"]["required_spans"]
    names = [s["name"] for s in spans]
    for s in spans:
        if str(s["status"]).startswith("ERROR"):
            return {"node": s["name"], "kind": "ERROR_SPAN", "status": s["status"],
                    "error": (s.get("attributes") or {}).get("error", ""),
                    "span_id": s["span_id"]}
    for i, n in enumerate(required_nodes):
        if n not in names:
            return {"node": n, "kind": "TRACE_INTERRUPTED", "status": "MISSING",
                    "last_span": names[-1] if names else None, "expected_order_index": i}
    return {"node": None, "kind": "NO_ERROR", "status": "OK"}


# ---------------------------------------------------------------------------
# 成本指标：Token 消耗 / 缓存命中率 / 模型调用耗时
# ---------------------------------------------------------------------------
def cost_metrics(spans: list) -> dict:
    """从 span attributes 汇总成本类指标（模型调用耗时、Token、缓存命中）。

    04 的 span 在 llm 节点写入 `tokens_in/tokens_out/model`，缓存命中写入 `cache` 节点；
    这里做**容错汇总**：字段缺失时统计为 0 而不抛异常（线上真实数据必然不齐）。
    """
    # 模型调用：04 的 llm_generate + 03 的 reason 节点（同一模型调用被两层各记一次，
    # 统计时按「请求级」计数，去重后为 1，避免成本被高估一倍）
    llm_calls = [s for s in spans if s["operation"] == "llm" or s["name"] == "llm_generate"]
    primary_llm = [s for s in llm_calls if s["name"] == "llm_generate"] or llm_calls[:1]
    # 缓存命中：04 会写 cache_hit span；05 的索引里也记录了 route=cache 的请求
    cache_spans = [s for s in spans if s["operation"] == "cache" or s["name"] == "cache_hit"]
    tin = tout = 0
    for s in spans:
        tin += int(s.get("tokens_in") or 0)
        tout += int(s.get("tokens_out") or 0)
    for s in llm_calls:      # 兼容 04 仅把 token 写在 attributes 里的情况
        a = s.get("attributes") or {}
        if not s.get("tokens_in") and not s.get("tokens_out"):
            tin += int(a.get("tokens_in") or a.get("gen_ai.usage.input_tokens") or 0)
            tout += int(a.get("tokens_out") or a.get("gen_ai.usage.output_tokens") or 0)
    durs = [float(s.get("duration_ms") or 0) for s in primary_llm]
    total = len(primary_llm) + len(cache_spans)
    return {
        "model_calls": len(primary_llm),
        "llm_ms_total": round(sum(durs), 3),
        "llm_ms_mean": round(sum(durs) / len(durs), 3) if durs else 0.0,
        "tokens_in": tin, "tokens_out": tout, "tokens_total": tin + tout,
        "cache_hits": len(cache_spans),
        "cache_hit_rate": round(len(cache_spans) / total, 4) if total else 0.0,
        "cost_cny": round((tin + tout) * 0.000002, 6),
    }


# ---------------------------------------------------------------------------
# 告警求值（工单要求：模型超时 / 工具失败 / Trace 中断 / 低置信度诊断 / 安全校验失败）
# ---------------------------------------------------------------------------
def evaluate_alerts(*, spans: list, payload: dict, confidence: float,
                    rules: list | None = None, model_timeout_ms: float = None) -> tuple:
    """对**单次请求**求值告警规则；返回 (规则明细, 事实快照, 需人工介入事件)。"""
    rules = rules or config.monitoring()["alert_rules"]
    model_timeout_ms = model_timeout_ms or config.monitoring()["trace"]["model_timeout_ms"]
    wf = waterfall(spans)
    llm_spans = [s for s in spans if s["name"] == "llm_generate"]
    tool_spans = [s for s in spans if s["operation"] == "tool"]
    safety = payload.get("safety") or {}
    meta = payload.get("_meta") or {}
    thr = config.evaluation()["agent"]["confidence_threshold"]
    facts = {
        "model_timeout": any(float(s.get("duration_ms") or 0) > model_timeout_ms
                             for s in llm_spans),
        "model_slowest_ms": max([float(s.get("duration_ms") or 0) for s in llm_spans] or [0.0]),
        "tool_failed": any(str(s.get("status")).startswith("ERROR") for s in tool_spans),
        "tool_error_nodes": [s["name"] for s in tool_spans
                             if str(s.get("status")).startswith("ERROR")],
        "trace_interrupted": bool(wf["missing_required"]),
        "missing_spans": wf["missing_required"],
        "error_spans": [s["name"] for s in spans if str(s.get("status")).startswith("ERROR")],
        "low_confidence": float(confidence or 0) < thr,
        "safety_check_failed": bool(safety.get("verdict") == "REJECT"
                                    or safety.get("can_output") is False),
        "injection_blocked": bool(safety.get("injection_blocked")),
        "auto_dispatch_allowed": meta.get("auto_dispatch_allowed"),
        "confidence_threshold": thr,
    }
    checks = {
        "ModelTimeout": not facts["model_timeout"],
        "ToolFailure": not facts["tool_failed"],
        "TraceInterrupted": not facts["trace_interrupted"],
        "LowConfidenceDiagnosis": not facts["low_confidence"],
        "SafetyCheckFailed": not facts["safety_check_failed"],
    }
    out = [{**rule, "ok": checks.get(rule["name"], True),
            "fired": not checks.get(rule["name"], True)} for rule in rules]
    # 「低置信度」与「注入拦截」属于必须人介入的事件：命中即上报（拦截成功也要复核）
    events = []
    if facts["low_confidence"]:
        events.append({"name": "LowConfidenceDiagnosis", "severity": "P2",
                       "detail": "置信度 %.3f < 阈值 %.2f，必须转人工复核" % (
                           float(confidence or 0), thr)})
    if facts["injection_blocked"]:
        events.append({"name": "PromptInjectionBlocked", "severity": "P0",
                       "detail": "输入命中指令注入/越权，已拦截并转人工"})
    return out, facts, events


def trace_report(trace_id: str, monitor: MonitorStore = None) -> dict:
    """完整链路报告：索引 + 瀑布图 + 断点 + 成本 + 告警（面板/CLI 共用）。"""
    monitor = monitor or MONITOR
    entry = monitor.get(trace_id) or {}
    spans = monitor.spans(trace_id)
    payload = entry.get("payload") or {}
    alerts, facts, events = evaluate_alerts(
        spans=spans, payload=payload, confidence=float(entry.get("confidence") or 0.0))
    return {"trace_id": trace_id, "trace": entry, "waterfall": waterfall(spans),
            "cost": cost_metrics(spans), "breakpoint": locate_breakpoint(spans),
            "alerts": alerts, "facts": facts, "events": events,
            "alerts_fired": [a for a in alerts if a["fired"]]}




