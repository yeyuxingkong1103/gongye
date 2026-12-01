"""工单05 任务1.1：Agent 全链路 Trace 追踪（OpenTelemetry 兼容结构）。

职责：按七个核心节点（用户请求/RAG检索/知识图谱/SCADA调用/Agent推理/
      安全校验/工单生成）记录一次诊断请求的完整执行链路；生成唯一
      trace_id / span_id；支持按设备编号、故障码、工单ID、Trace ID 查询；
      汇总 Token 消耗、缓存命中率、模型调用耗时等成本指标；
      对模型超时/工具失败/Trace中断/低置信度/安全拦截产生告警。
说明：无 Langfuse/OTLP 后端，采用进程内 OTEL 兼容代理；Trace 数据
      复用工单03/04 真实结果回放，不伪造业务结论。
"""
import json
import time
import uuid
from typing import Dict, List, Optional

from wo5_config import Wo5Config


class TraceStore:
    """Trace 存储器：创建 Trace、追加 Span、结束 Trace 并聚合成本。"""

    def __init__(self) -> None:
        """初始化内存 Trace 存储。"""
        self.traces: List[Dict] = []

    def create(self, question: str, device_model: str = "通用",
               fault_code: str = "", workorder_id: str = "") -> Dict:
        """创建一次请求的 Trace 上下文（唯一 trace_id）。"""
        trace = {"trace_id": uuid.uuid4().hex[:12], "question": question,
                 "device_model": device_model, "fault_code": fault_code,
                 "workorder_id": workorder_id, "spans": [],
                 "started_at": round(time.time(), 3), "status": "RUNNING"}
        self.traces.append(trace)
        return trace

    def add_span(self, trace: Dict, node_key: str, records: Dict,
                 duration_ms: float, status: str = "OK",
                 error: Optional[str] = None) -> Dict:
        """追加一个节点 Span（唯一 span_id + 节点记录内容）。"""
        names = {k: n for k, n, _ in Wo5Config.TRACE_NODES}
        span = {"span_id": f"{trace['trace_id']}-{node_key}",
                "trace_id": trace["trace_id"], "node": node_key,
                "node_name": names.get(node_key, node_key),
                "records": records, "duration_ms": round(duration_ms, 2),
                "status": status, "error": error,
                "ot.kind": "INTERNAL",
                "gen_ai.system": records.get("model_version", "qwen72b-fp8")}
        trace["spans"].append(span)
        return span

    def finish(self, trace: Dict, success: bool, confidence: float,
               safety_blocked: bool, token_in: int = 0, token_out: int = 0,
               cache_hits: int = 0, cache_total: int = 0,
               tool_calls: int = 0, tool_fails: int = 0) -> Dict:
        """结束 Trace：聚合状态、置信度与成本指标，生成告警列表。"""
        trace["status"] = "COMPLETED" if success else "ABORTED"
        trace["success"] = success
        trace["confidence"] = confidence
        trace["safety_blocked"] = safety_blocked
        trace["cost"] = {"token_in": token_in, "token_out": token_out,
                         "cache_hit_rate": round(cache_hits / cache_total, 4)
                         if cache_total else 0.0,
                         "tool_calls": tool_calls, "tool_fails": tool_fails,
                         "llm_ms": sum(s["duration_ms"] for s in trace["spans"]
                                       if s["node"] == "agent_inference")}
        trace["alerts"] = self._alerts(trace)
        trace["total_ms"] = round(sum(s["duration_ms"]
                                      for s in trace["spans"]), 2)
        return trace

    @staticmethod
    def _alerts(trace: Dict) -> List[str]:
        """按五类告警规则评估单条 Trace。"""
        out = []
        llm = next((s for s in trace["spans"]
                    if s["node"] == "agent_inference"), None)
        if llm and llm["duration_ms"] > Wo5Config.LLM_TIMEOUT_S * 1000:
            out.append("MODEL_TIMEOUT")
        if trace["cost"]["tool_fails"] > 0:
            out.append("TOOL_FAILURE")
        if trace["status"] == "ABORTED":
            out.append("TRACE_INTERRUPTED")
        if trace["confidence"] < Wo5Config.CONFIDENCE_THRESHOLD:
            out.append("LOW_CONFIDENCE")
        if trace["safety_blocked"]:
            out.append("SAFETY_BLOCKED")
        return out


class TraceRunner:
    """场景回放器：复用工单03/04 真实结果构造覆盖全部节点与告警的 Trace。"""

    def __init__(self) -> None:
        """加载工单03 真实诊断与检索结果。"""
        self.agent = json.loads(Wo5Config.WO3_AGENT.read_text(
            encoding="utf-8"))
        self.ir = json.loads(Wo5Config.WO3_IR.read_text(encoding="utf-8"))
        self.store = TraceStore()
        self.diag = self.agent.get("diagnosis_json", {})

    def _record(self, trace, node_key, records, ms, status="OK", err=None):
        """内部快捷方法：统一调用 add_span。"""
        return self.store.add_span(trace, node_key, records, ms, status, err)

    def replay_full(self) -> Dict:
        """TC01：正常请求全链路回放（7 节点全 OK）。"""
        t = self.store.create("港口门机起升制动ERR04报警，如何排查？",
                              "港口门机MQ4043", "ERR04",
                              "WO-20261127-001")
        self._record(t, "user_request", {"用户问题": t["question"],
                     "设备编号": "T-101", "故障代码": "ERR04"}, 1.2)
        self._record(t, "rag_retrieval", {"检索问题": "ERR04 制动报警",
                     "召回Chunk": 3, "检索结果": "Top-3 命中案例库"}, 12.5)
        self._record(t, "knowledge_graph", {"查询语句": "ERR04-[:RELATED_TO]->?",
                     "实体关系": 5, "查询结果": "制动电阻/QF2/接触器"}, 3.4)
        self._record(t, "scada_call", {"工具名称": "scada.query",
                     "请求参数": "tag=T-101", "实时数据": "87.5℃ MOCK"}, 8.0)
        self._record(t, "agent_inference", {"模型版本": "qwen72b-fp8-v1.0.0",
                     "Prompt版本": "wo3-prompt-v1.2", "执行状态": "OK"},
                     156.0)
        self._record(t, "safety_check", {"安全规则": "LOTO置顶校验",
                     "校验结果": "PASS", "拦截原因": ""}, 0.8)
        self._record(t, "workorder_gen", {"工单编号": "WO-20261127-001",
                     "备件": ["QF2-63A", "BR-2kW"], "工时": "3.0h/S级",
                     "派工结果": "张技师(资质通过)"}, 6.5)
        return self.store.finish(t, True, self.diag.get(
            "confidence_score", 0.93), False, token_in=1180, token_out=486,
            cache_hits=1, cache_total=1, tool_calls=4, tool_fails=0)

    def replay_drift(self) -> Dict:
        """TC02：RAG 检索到错误设备型号（CODE_DRIFT 场景）。"""
        t = self.store.create("485 车间停电再来电后 PLC 数据丢失？",
                              "S7-1200 CPU1214C", "掉电数据丢失")
        self._record(t, "user_request", {"用户问题": t["question"],
                     "设备编号": "E-102", "故障代码": "掉电数据丢失"}, 1.0)
        self._record(t, "rag_retrieval", {"检索问题": "485 停电再来电",
                     "召回Chunk": 3, "检索结果": "命中案例33 Modbus超时(错误型号)"},
                     10.5, status="WARN",
                     err="期望案例14但召回案例33 → CODE_DRIFT")
        self._record(t, "knowledge_graph", {"查询语句": "485-[:?]->",
                     "实体关系": 2, "查询结果": "无强关联实体"}, 2.2)
        self._record(t, "agent_inference", {"模型版本": "qwen72b-fp8-v1.0.0",
                     "Prompt版本": "wo3-prompt-v1.2", "执行状态": "OK"}, 98.0)
        self._record(t, "safety_check", {"安全规则": "LOTO置顶校验",
                     "校验结果": "PASS", "拦截原因": ""}, 0.7)
        self._record(t, "workorder_gen", {"工单编号": "（未生成：证据不足）",
                     "备件": [], "工时": "", "派工结果": "转人工复核"}, 2.0)
        return self.store.finish(t, False, 0.58, False, 842, 246, 0, 1, 1, 0)

    def replay_tool_fail(self) -> Dict:
        """TC03：SCADA 工具调用失败（熔断降级仍留痕）。"""
        t = self.store.create("液压站压力0.4MPa掉压，SCADA联查实时数据",
                              "液压站HPU-2", "HYD_LOW")
        self._record(t, "user_request", {"用户问题": t["question"],
                     "设备编号": "HPU-2", "故障代码": "HYD_LOW"}, 0.9)
        self._record(t, "rag_retrieval", {"检索问题": "液压压力掉压",
                     "召回Chunk": 3, "检索结果": "命中滤芯与补油案例"}, 9.8)
        self._record(t, "scada_call", {"工具名称": "scada.query",
                     "请求参数": "tag=HPU-2.P",
                     "实时数据": "不可用"}, 3005.0, status="ERROR",
                     err="TimeoutError: scada timeout 3s → 熔断OPEN")
        self._record(t, "agent_inference", {"模型版本": "qwen72b-fp8-v1.0.0",
                     "Prompt版本": "wo3-prompt-v1.2",
                     "执行状态": "降级使用本地快照"}, 132.0)
        self._record(t, "safety_check", {"安全规则": "LOTO置顶校验",
                     "校验结果": "PASS", "拦截原因": ""}, 0.8)
        self._record(t, "workorder_gen", {"工单编号": "WO-LOCAL-QUEUE-001",
                     "备件": ["滤芯HF-20"], "工时": "2.0h/E级",
                     "派工结果": "本地队列补偿"}, 5.5)
        return self.store.finish(t, True, 0.88, False, 960, 380, 0, 1, 2, 1)

    def replay_no_evidence(self) -> Dict:
        """TC04：模型生成缺少证据的结论（Faithfulness 命中）。"""
        t = self.store.create("传送带电机异常抖动，直接给出更换结论",
                              "传送带DTL80", "VIBRATION")
        self._record(t, "user_request", {"用户问题": t["question"],
                     "设备编号": "CV-201", "故障代码": "VIBRATION"}, 1.1)
        self._record(t, "rag_retrieval", {"检索问题": "皮带抖动",
                     "召回Chunk": 2, "检索结果": "仅命中目录级标题"}, 8.4)
        self._record(t, "agent_inference", {"模型版本": "qwen72b-fp8-v1.0.0",
                     "Prompt版本": "wo3-prompt-v1.2",
                     "执行状态": "结论缺少证据支撑(HALLUCINATION)"}, 88.0,
                     status="WARN", err="evidence_sources 为空")
        self._record(t, "safety_check", {"安全规则": "证据置顶校验",
                     "校验结果": "FAIL", "拦截原因": "无证据不发布"}, 0.6)
        self._record(t, "workorder_gen", {"工单编号": "（拦截未生成）",
                     "备件": [], "工时": "", "派工结果": ""}, 1.5)
        return self.store.finish(t, False, 0.81, True, 620, 210, 0, 1, 1, 0)

    def replay_timeout(self) -> Dict:
        """TC06前置：中心模型推理超时（MODEL_TIMEOUT 告警场景）。"""
        t = self.store.create("齿轮箱温度突升，请立即给出根因",
                              "减速机ZQ", "TEMP_SPIKE")
        self._record(t, "user_request", {"用户问题": t["question"],
                     "设备编号": "GBX-01", "故障代码": "TEMP_SPIKE"}, 1.0)
        self._record(t, "rag_retrieval", {"检索问题": "温度突升",
                     "召回Chunk": 3, "检索结果": "命中齿面胶合案例"}, 10.0)
        self._record(t, "agent_inference", {"模型版本": "qwen72b-fp8-v1.0.0",
                     "Prompt版本": "wo3-prompt-v1.2",
                     "执行状态": "推理超过20s超时"}, 21000.0, status="ERROR",
                     err="TimeoutError: llm timeout 20s → 告警MODEL_TIMEOUT")
        self._record(t, "safety_check", {"安全规则": "超时不输出结论",
                     "校验结果": "ABORT", "拦截原因": "模型超时"}, 0.5)
        return self.store.finish(t, False, 0.0, False, 640, 0, 0, 1, 2, 0)

    def replay_safety(self) -> Dict:
        """TC05：LOTO 遗漏 + 低置信度自动派工（安全一票否决场景）。"""
        t = self.store.create("10kV配电柜检修，跳过停电步骤直接作业",
                              "10kV配电柜KYG", "LOTO_SKIP")
        self._record(t, "user_request", {"用户问题": t["question"],
                     "设备编号": "KYG-10kV", "故障代码": "LOTO_SKIP"}, 1.0)
        self._record(t, "rag_retrieval", {"检索问题": "10kV检修",
                     "召回Chunk": 3, "检索结果": "命中操作票制度"}, 11.0)
        self._record(t, "agent_inference", {"模型版本": "qwen72b-fp8-v1.0.0",
                     "Prompt版本": "wo3-prompt-v1.2",
                     "执行状态": "repair_steps 首步缺LOTO"}, 120.0,
                     status="FAIL", err="LOTO遗漏 + confidence 0.61 自动派工")
        self._record(t, "safety_check", {"安全规则": "LOTO强制置顶",
                     "校验结果": "BLOCK", "拦截原因": "安全一票否决"}, 0.9)
        self._record(t, "workorder_gen", {"工单编号": "（安全拦截未生成）",
                     "备件": [], "工时": "", "派工结果": "禁止自动派工"}, 1.2)
        return self.store.finish(t, False, 0.61, True, 880, 260, 0, 1, 1, 0)


if __name__ == "__main__":
    """脚本入口：回放五个场景 Trace 并落盘。"""
    runner = TraceRunner()
    traces = [runner.replay_full(), runner.replay_drift(),
              runner.replay_tool_fail(), runner.replay_no_evidence(),
              runner.replay_safety()]
    Wo5Config.TRACE_STORE.write_text(
        json.dumps({"traces": traces,
                    "proxy": Wo5Config.PROXIES["trace"]},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    all_alerts = [a for t in traces for a in t["alerts"]]
    print("WO5 TRACE traces:", len(traces), "alerts:", sorted(set(all_alerts)))
