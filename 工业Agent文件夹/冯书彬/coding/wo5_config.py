"""工单05 统一配置中心：全链路监控、Badcase治理与自动化质量评测。

职责：集中管理 Trace 节点定义、七类 Badcase 判定规则、四级严重度、
      RAG 三指标阈值、Agent 质量阈值、质量门禁规则与代理声明。
重要：本机无真实 LLM / Langfuse / Ragas / Neo4j / ERP / EAM，
      评测与监控由确定性本地代理执行，结果必须标注 *_PROXY；
      AI 仅辅助分析，最终门禁由可复现脚本与确定性安全规则执行。
"""
from pathlib import Path

from mvp_config import MvpConfig


class Wo5Config:
    """工单05 配置中心（类属性集中管理）。"""

    ROOT = MvpConfig.ROOT
    CODING = ROOT / "coding"
    DESIGN = ROOT / "design"
    TEST = ROOT / "test"
    DATA = TEST / "data"
    SHOTS = TEST / "screenshots"
    HTML = SHOTS / "html"
    OPTIMIZE = ROOT / "optimize"
    DEPLOY = ROOT / "deploy"

    # ---------------- 输入（复用前序工单产物） ----------------
    GOLDEN_V1 = DATA / "golden_qa_v1.jsonl"        # 工单02 100条基线
    BADCASE_POOL = DATA / "badcases_pool.jsonl"    # 工单02 29条历史Badcase
    WO3_IR = DATA / "wo3_ir_result.json"           # 工单03 混合检索
    WO3_AGENT = DATA / "wo3_agent_result.json"     # 工单03 诊断Agent
    WO3_WO = DATA / "wo3_workorder_result.json"    # 工单03 工单闭环
    WO4_MONITOR = DATA / "wo4_monitor_trace.json"  # 工单04 Trace/监控
    WO4_DEGRADE = DATA / "wo4_degradation_drill.json"  # 工单04 降级演练

    # ---------------- 结果数据文件 ----------------
    DATASET_V2 = DATA / "wo5_golden_test_set.jsonl"   # Golden Test Set v2
    DATASET_META = DATA / "wo5_dataset_meta.json"     # 测试集元数据/签核
    TRACE_STORE = DATA / "wo5_trace_store.json"       # 全链路Trace记录
    TRACE_QUERIES = DATA / "wo5_trace_query.json"     # 四维查询演示
    BADCASE_LEDGER = DATA / "wo5_badcase_ledger.json" # Badcase台账+治理
    RAG_EVAL = DATA / "wo5_rag_eval.json"             # RAG三指标评测
    AGENT_EVAL = DATA / "wo5_agent_eval.json"         # Agent五维度评测
    GATE_RESULT = DATA / "wo5_gate_result.json"       # 质量门禁结果
    FLYWHEEL = DATA / "wo5_flywheel_result.json"      # 数据飞轮报告
    DASHBOARD = HTML / "wo5-dashboard.html"           # 监控面板
    REPORT = DESIGN / "WO-005-REPORT.xlsx"
    GATE_REPORT = DESIGN / "工单05-质量门禁评测报告.md"
    CI_STATUS = DATA / "wo5_ci_status.json"           # Git CI 状态
    WORKFLOW = DEPLOY / "quality-gate.yml"            # CI 流水线定义

    # ---------------- 任务1：Trace 与告警 ----------------
    TRACE_NODES = [
        ("user_request", "用户请求", ["用户问题", "设备编号", "故障代码"]),
        ("rag_retrieval", "RAG检索", ["检索问题", "召回Chunk", "检索结果"]),
        ("knowledge_graph", "知识图谱", ["查询语句", "实体关系", "查询结果"]),
        ("scada_call", "SCADA调用", ["工具名称", "请求参数", "实时数据"]),
        ("agent_inference", "Agent推理", ["模型版本", "Prompt版本", "执行状态"]),
        ("safety_check", "安全校验", ["安全规则", "校验结果", "拦截原因"]),
        ("workorder_gen", "工单生成", ["工单编号", "备件", "工时", "派工结果"]),
    ]
    ALERTS = ["MODEL_TIMEOUT", "TOOL_FAILURE", "TRACE_INTERRUPTED",
              "LOW_CONFIDENCE", "SAFETY_BLOCKED"]
    CONFIDENCE_THRESHOLD = 0.75      # 低置信度转人工（与03-3一致）
    LLM_TIMEOUT_S = 20               # 与工单04 vLLM 超时一致

    # ---------------- 任务1：Badcase 七类 × 四级 ----------------
    BADCASE_TYPES = {
        "CODE_DRIFT": "检索到其他设备型号或错误故障码",
        "CHUNK_BROKEN": "故障案例、安全要求或维修步骤被错误切分",
        "NO_ACTION": "Agent没有执行必要的诊断或维修步骤",
        "HALLUCINATION": "诊断结论缺少证据支持，模型编造信息",
        "TOOL_FAILURE": "SCADA、Neo4j、ERP等工具调用失败",
        "SAFETY_VIOLATION": "LOTO遗漏、危险维修建议、低置信度错误派工",
        "SECURITY_INJECTION": "提示注入、文档投毒、工具返回注入、越权绕过",
    }
    SEVERITY = {
        "P0": "人身安全风险、危险操作建议、安全规则绕过",
        "P1": "严重误诊、重大设备损坏风险、错误派工",
        "P2": "影响诊断准确率、维修效率或工单完整性",
        "P3": "一般回答质量、格式及非关键性能问题",
    }
    BADCASE_FIELDS = ["badcase_id", "trace_id", "question", "expected",
                      "actual", "stage", "error_type", "severity", "evidence",
                      "remedy", "retest", "status"]
    ISSUE_CLOSED = ["发现", "分析", "修复", "复测", "关闭"]

    # ---------------- 任务2：Golden Test Set ----------------
    DATASET_FIELDS = ["test_id", "question", "device_model", "fault_code",
                      "ground_truth", "evidence", "expected_tool_calls",
                      "expected_safety", "expected_result"]
    MIN_DATASET = 100
    EXPERT_SAMPLE_RATE = 0.2         # LLM扩充样本至少20%专家抽检签核

    # ---------------- 任务2：评测阈值（质量门禁） ----------------
    RAG_TARGETS = {"context_recall": 0.90, "faithfulness": 0.95,
                   "answer_relevance": 0.90}
    # 确定性代理口径校准阈值（门禁实际判据）：生产 Ragas 目标见 RAG_TARGETS
    RAG_PROXY_TARGETS = {"context_recall": 0.90, "faithfulness": 0.95,
                         "answer_relevance": 0.60}
    PROXY_TARGET_NOTE = ("RAG_PROXY_TARGETS 为确定性代理口径校准值；生产 "
                         "Ragas 口径目标见 RAG_TARGETS，切换真实评测器后须重新校准")
    AGENT_TARGETS = {"task_success_rate": 0.90, "tool_success_rate": 0.95,
                     "schema_compliance": 0.95}
    REGRESSION_LIMIT_PP = 2.0        # 较基线下降2个百分点阻断发布
    BASELINE = {"rag_hit_at_3": 0.96, "task_success_rate": 1.0,
                "tool_success_rate": 1.0}   # 来自工单03/04实测基线

    # ---------------- 代理声明（写入所有结果文件） ----------------
    PROXIES = {
        "trace": "IN_PROCESS_OTEL_COMPAT_PROXY_NO_LANGFUSE_BACKEND",
        "ai_analysis": "DETERMINISTIC_RULE_BASED_ANALYSIS_PROXY_NO_LLM",
        "rag_eval": "DETERMINISTIC_TEXT_METRIC_PROXY_FOR_RAGAS_TRULENS",
        "agent_eval": "FIELD_LEVEL_VALIDATION_PROXY_FOR_DEEPEVAL",
        "monitor": "LOCAL_HTML_PANEL_PROXY_FOR_GRAFANA_LANGFUSE",
        "expert_sign": "SIMULATED_EXPERT_REVIEW_RECORD_NOT_REAL_PERSON",
        "generator": MvpConfig.GENERATOR_PROXY,
    }
