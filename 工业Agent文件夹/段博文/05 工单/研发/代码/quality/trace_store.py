"""
Trace 采集与归一化。

数据源为工单04 的 OTel 风格 JSONL：每个节点一行 span，另有一行 kind=trace 的汇总。
本模块只读文件，不修改 04；输出统一的 trace 对象，供质量平台查询、监控与 Badcase 关联。
"""
import json
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import qconfig


class TraceStore:
    """JSONL Trace 存储：增量扫描 + 内存索引 + 查询统计。"""

    def __init__(self, directories: Optional[Iterable[Path]] = None) -> None:
        self.directories = [Path(d) for d in (directories or [qconfig.TRACE_DIR])]
        self.traces: Dict[str, Dict] = {}
        self._file_state: Dict[str, Tuple[float, int]] = {}
        self._lock = threading.Lock()

    # ---------- 加载 ----------
    def load(self, force: bool = False) -> "TraceStore":
        """扫描目录内所有 trace-*.jsonl，按文件 mtime+size 增量更新。"""
        with self._lock:
            for directory in self.directories:
                if not directory.exists():
                    continue
                for path in sorted(directory.glob("*.jsonl")):
                    state = (path.stat().st_mtime, path.stat().st_size)
                    if not force and self._file_state.get(str(path)) == state:
                        continue
                    self._scan(path)
                    self._file_state[str(path)] = state
        return self

    def _scan(self, path: Path) -> None:
        """读取单个文件；对写入中的半行做容错跳过。"""
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    self._absorb(record)
        except OSError:
            return

    def _absorb(self, record: Dict) -> None:
        """把一行记录合并进对应 trace 对象。"""
        trace_id = record.get("trace_id")
        if not trace_id:
            return
        item = self.traces.get(trace_id)
        if item is None:
            item = {"trace_id": trace_id, "name": "diagnosis", "start_ms": None,
                    "end_ms": None, "duration_ms": 0.0, "status": "INCOMPLETE",
                    "attrs": {}, "spans": [], "has_summary": False}
            self.traces[trace_id] = item
        if record.get("kind") == "trace":
            item["has_summary"] = True
            item["name"] = record.get("name", item["name"])
            item["start_ms"] = record.get("start_ms", item["start_ms"])
            item["end_ms"] = record.get("end_ms", item["end_ms"])
            item["duration_ms"] = float(record.get("duration_ms", 0) or 0)
            item["status"] = record.get("status", "OK")
            item["attrs"] = record.get("attrs", {}) or {}
        else:
            span_id = record.get("span_id", "")
            if any(s.get("span_id") == span_id for s in item["spans"]):
                return  # 文件增量重扫时避免重复 span
            item["spans"].append({
                "span_id": record.get("span_id", ""),
                "parent_id": record.get("parent_id"),
                "name": record.get("name", ""),
                "node": record.get("node", ""),
                "start_ms": float(record.get("start_ms", 0) or 0),
                "end_ms": float(record.get("end_ms", 0) or 0),
                "duration_ms": float(record.get("duration_ms", 0) or 0),
                "status": record.get("status", "OK"),
                "error": record.get("error", ""),
                "attrs": record.get("attrs", {}) or {},
                "ts": record.get("ts", ""),
            })
            if item["start_ms"] is None:
                item["start_ms"] = record.get("start_ms")

    # ---------- 查询 ----------
    def finalize(self) -> "TraceStore":
        """补齐未写汇总行的 trace，并计算耗时（用于 Trace 中断告警）。"""
        for item in self.traces.values():
            item["spans"].sort(key=lambda s: s["start_ms"])
            if item["start_ms"] is None and item["spans"]:
                item["start_ms"] = item["spans"][0]["start_ms"]
            if not item["has_summary"] and item["spans"]:
                end = max((s["end_ms"] or s["start_ms"]) for s in item["spans"])
                item["end_ms"] = end
                item["duration_ms"] = round(end - (item["start_ms"] or end), 3)
                item["status"] = "INCOMPLETE"
            if item["start_ms"] and item["end_ms"]:
                item["duration_ms"] = item["duration_ms"] or round(
                    item["end_ms"] - item["start_ms"], 3)
        return self

    def get(self, trace_id: str) -> Optional[Dict]:
        """按 Trace ID 查询完整链路。"""
        return self.traces.get(trace_id)

    def list_traces(self, device_no: str = "", fault_code: str = "",
                    work_order_no: str = "", trace_id: str = "",
                    status: str = "", limit: int = 50) -> List[Dict]:
        """按设备编号、故障码、工单号、Trace ID 过滤，按时间倒序。"""
        hits: List[Dict] = []
        for item in sorted(self.traces.values(), key=lambda x: x.get("start_ms") or 0,
                           reverse=True):
            attrs = item.get("attrs", {})
            if trace_id and item["trace_id"] != trace_id:
                continue
            if device_no and attrs.get("device_no") != device_no:
                continue
            if fault_code and str(attrs.get("fault_code", "")).upper() != fault_code.upper():
                continue
            if work_order_no and attrs.get("work_order_no") != work_order_no:
                continue
            if status and item.get("status") != status:
                continue
            hits.append(item)
            if len(hits) >= limit:
                break
        return hits

    # ---------- 监控 ----------
    def metrics(self, window_minutes: int = 0) -> Dict:
        """QPS、成功率、P95、Token、成本、缓存命中率与告警统计。"""
        items = list(self.traces.values())
        if window_minutes and items:
            newest = max((i.get("end_ms") or 0) for i in items)
            floor = newest - window_minutes * 60 * 1000
            items = [i for i in items if (i.get("end_ms") or 0) >= floor]
        durations = sorted(float(i.get("duration_ms", 0)) for i in items)
        ok = [i for i in items if i.get("status") in ("OK", "BLOCKED")]
        tokens_in = tokens_out = 0
        cost = 0.0
        cache_hits = cache_total = 0
        for item in items:
            for span in item.get("spans", []):
                attrs = span.get("attrs", {})
                if span.get("name") == "llm_generate":
                    tokens_in += int(attrs.get("tokens_in", 0) or 0)
                    tokens_out += int(attrs.get("tokens_out", 0) or 0)
                    cost += float(attrs.get("cost", 0) or 0)
                if span.get("name") == "cache_lookup":
                    cache_total += 1
                    cache_hits += 1 if attrs.get("hit") else 0
        span_ms = 60000.0
        if items:
            starts = [i.get("start_ms") or 0 for i in items]
            ends = [i.get("end_ms") or (i.get("start_ms") or 0) for i in items]
            span_ms = max(1000.0, max(ends) - min(starts))
        p95 = durations[int(0.95 * (len(durations) - 1))] if durations else 0.0
        return {
            "traces": len(items), "qps": round(len(items) / (span_ms / 1000.0), 3),
            "success_rate": round(len(ok) / len(items), 4) if items else 0.0,
            "p95_ms": round(p95, 1), "avg_ms": round(sum(durations) / len(durations), 1) if durations else 0.0,
            "tokens_in": tokens_in, "tokens_out": tokens_out,
            "cost_yuan": round(cost, 6),
            "cache_hit_rate": round(cache_hits / cache_total, 4) if cache_total else 0.0,
            "alerts": len(self.alerts()),
            "by_status": {s: sum(1 for i in items if i.get("status") == s)
                          for s in sorted({i.get("status", "") for i in items})},
        }

    def alerts(self) -> List[Dict]:
        """五类告警：模型超时、工具失败、Trace 中断、低置信度、安全校验失败。"""
        out: List[Dict] = []
        for item in self.traces.values():
            attrs = item.get("attrs", {})
            confidence = attrs.get("confidence")
            for span in item.get("spans", []):
                name, sattrs = span.get("name"), span.get("attrs", {})
                if name == "llm_generate" and (span.get("duration_ms", 0) > 30000
                                               or "timeout" in str(span.get("error", "")).lower()):
                    out.append(self._alert(item, "MODEL_TIMEOUT", "P2",
                                           f"llm_generate 耗时 {span['duration_ms']}ms"))
                degraded = bool(sattrs.get("degraded"))
                if span.get("node") == "tool" and (span.get("status") == "ERROR" or degraded
                                                   or sattrs.get("status") in ("DEGRADED", "FAIL")):
                    # 未识别设备时 SCADA 无测点属于预期降级，不记为工具故障
                    if not (name == "scada_query" and not attrs.get("device_no")):
                        out.append(self._alert(item, "TOOL_FAILURE", "P2",
                                               f"{name} 状态={sattrs.get('status') or span.get('status')}"))
                if name == "safety_check" and int(sattrs.get("violations", 0) or 0) > 0:
                    out.append(self._alert(item, "SAFETY_FAILURE", "P0",
                                           f"安全校验违规 {sattrs.get('violations')} 条"))
            if not item.get("has_summary") or item.get("status") == "INCOMPLETE":
                out.append(self._alert(item, "TRACE_BROKEN", "P2", "缺少 trace 汇总行，链路中断"))
            # 信息不足（无故障码且已转人工）不属于低置信度误诊告警
            if confidence is not None and float(confidence) < 0.60 and attrs.get("fault_code"):
                out.append(self._alert(item, "LOW_CONFIDENCE", "P2",
                                       f"置信度 {confidence} 低于 0.60"))
            if attrs.get("safety_blocked"):
                out.append(self._alert(item, "SAFETY_FAILURE", "P0", "请求被安全前置拦截"))
        # 同一 trace 同类告警去重
        seen, unique = set(), []
        for alert in out:
            key = (alert["trace_id"], alert["type"])
            if key not in seen:
                seen.add(key)
                unique.append(alert)
        return sorted(unique, key=lambda a: a["ts"], reverse=True)

    @staticmethod
    def _alert(item: Dict, alert_type: str, severity: str, detail: str) -> Dict:
        ts = datetime.fromtimestamp((item.get("start_ms") or 0) / 1000).isoformat(
            timespec="seconds") if item.get("start_ms") else ""
        return {"trace_id": item["trace_id"], "type": alert_type, "severity": severity,
                "detail": detail, "ts": ts}

    def summary_stats(self) -> Dict:
        """Trace 总量与节点耗时排行，供监控面板。"""
        node_ms: Dict[str, List[float]] = {}
        for item in self.traces.values():
            for span in item.get("spans", []):
                node_ms.setdefault(span.get("name", "unknown"), []).append(span.get("duration_ms", 0))
        ranking = [{"node": k, "count": len(v), "avg_ms": round(sum(v) / len(v), 2)}
                   for k, v in sorted(node_ms.items(), key=lambda kv: -sum(kv[1]))[:12]]
        return {"traces": len(self.traces), "node_ranking": ranking}


def tail_jsonl(path: Path, max_lines: int = 2000) -> List[Dict]:
    """读取文件末尾若干行并解析（用于从 04 大文件抽样，不整体加载）。"""
    records: List[Dict] = []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in deque(fh, maxlen=max_lines):
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return records
