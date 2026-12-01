"""工单04 统一配置中心：私有化部署、推理加速、容器编排、多端与验收。

职责：集中管理模型规格、量化方案、中心-边缘路由、容器服务、网络分区、
      接口治理阈值、压测/灰度/回滚参数以及所有代理声明，避免常量散落。
重要：本机无真实 GPU / vLLM / Qwen-72B / Milvus / Neo4j / ERP / EAM，
      全部结果由可复现的离线等价物产生，必须标注 *_PROXY 或 *_SIMULATION，
      不得将模拟集成认定为真实生产系统集成。
"""
from pathlib import Path

from mvp_config import MvpConfig


class Wo4Config:
    """工单04 配置中心（类属性集中管理，禁止外部散落常量）。"""

    ROOT = MvpConfig.ROOT
    CODING = ROOT / "coding"
    DESIGN = ROOT / "design"
    TEST = ROOT / "test"
    DATA = TEST / "data"
    SHOTS = TEST / "screenshots"
    HTML = SHOTS / "html"
    OPTIMIZE = ROOT / "optimize"
    DEPLOY = ROOT / "deploy"

    # ---------------- 结果数据文件 ----------------
    MODEL_BENCH = DATA / "wo4_model_bench.json"          # 任务1 量化对比实测
    MODEL_SELECT = DATA / "wo4_model_selection.json"     # 任务1 选型矩阵
    MODEL_ROUTE = DATA / "wo4_routing_result.json"       # 任务1 中心-边缘路由
    MODEL_HEALTH = DATA / "wo4_health_restart.json"      # 任务1 健康检查/重启
    CONTAINER = DATA / "wo4_container_verify.json"       # 任务2 容器编排验证
    BACKUP = DATA / "wo4_backup_restore.json"            # 任务2 备份恢复
    NETWORK = DATA / "wo4_network_topology.json"         # 任务3 网络拓扑
    INTERFACE = DATA / "wo4_interface_result.json"       # 任务3 接口治理
    DEGRADE = DATA / "wo4_degradation_drill.json"        # 任务3 降级演练
    TERMINAL = DATA / "wo4_terminal_result.json"         # 任务4 多端验证
    STRESS = DATA / "wo4_stress_result.json"             # 任务5 并发压测
    MONITOR = DATA / "wo4_monitor_trace.json"            # 任务5 全链路监控
    RELEASE = DATA / "wo4_release_result.json"           # 任务5 灰度回滚
    REPORT = DESIGN / "WO-004-REPORT.xlsx"

    # ---------------- 任务1 模型规格 ----------------
    # 参数量与位宽来自公开模型规格；显存 = 参数量 × 位宽/8 × (1+开销系数)
    MODELS = {
        "center": {"name": "Qwen-72B", "params_b": 72.0, "context": 32768,
                   "max_tokens": 2048, "gpu_mem_gb_min": 48},
        "edge14": {"name": "Qwen2.5-14B-Instruct", "params_b": 14.0,
                   "context": 8192, "max_tokens": 1024, "gpu_mem_gb_min": 16},
        "edge7": {"name": "Qwen2.5-7B-Instruct", "params_b": 7.0,
                  "context": 8192, "max_tokens": 1024, "gpu_mem_gb_min": 8},
    }
    QUANTIZATIONS = {
        "FP16": {"bits": 16, "quality_factor": 1.000, "speed_factor": 1.00,
                 "mem_overhead": 0.20},
        "FP8": {"bits": 8, "quality_factor": 0.995, "speed_factor": 1.85,
                "mem_overhead": 0.14},
        "INT4": {"bits": 4, "quality_factor": 0.972, "speed_factor": 2.90,
                 "mem_overhead": 0.10},
    }
    # 安全红线与短代码不得因量化丢失：下列关键串必须逐字保留
    CRITICAL_TOKENS = ["LOTO", "ERR04", "ERR02", "KM1", "QF2", "上锁挂牌",
                       "禁止合闸", "10kV", "0.4MPa"]
    BENCH_PROMPTS = [
        "港口门机起升制动ERR04报警，如何排查？",
        "电机轴承温度高ERR02 histograms异常怎么处理？",
        "KM1接触器合闸后QF2跳闸，安全步骤是什么？",
        "液压站压力0.4MPa掉压，备件型号是什么？",
        "10kV配电柜检修需要执行哪些LOTO步骤？",
    ]
    CACHE_TTL_S = 300
    CACHE_MAX_ENTRIES = 512
    HEALTH_INTERVAL_S = 30
    HEALTH_MAX_FAIL = 3
    RESTART_COOLDOWN_S = 60

    # ---------------- 任务2 容器与部署 ----------------
    SERVICES = ["vllm-center", "vllm-edge", "api", "agent", "retrieval",
                "mysql", "milvus", "neo4j", "redis", "nginx", "prometheus"]
    NETWORKS = {"frontend": "10.20.0.0/24", "service": "10.20.1.0/24",
                "data": "10.20.2.0/24"}
    VOLUMES = ["mysql_data", "milvus_data", "neo4j_data", "redis_data",
               "model_cache", "kb_assets", "backup"]
    IMAGE_TAG_PREFIX = "agent-diag"
    BUILD_TAG = "v1.0.0-gf2bfbd4"

    # ---------------- 任务3 接口治理 ----------------
    ZONES = ["Agent服务区", "数据库区", "业务系统接入区"]
    TIMEOUT_S = {"scada": 3, "erp": 5, "eam": 5, "vllm": 20}
    RETRY = {"scada": 2, "erp": 1, "eam": 1, "vllm": 1}
    CIRCUIT_THRESHOLD = 5          # 连续失败次数触发熔断
    CIRCUIT_COOLDOWN_S = 30
    TOKEN_TTL_S = 3600
    TOKEN_ROTATE_S = 1800
    WEBHOOK_DEDUP_WINDOW_S = 600

    # ---------------- 任务5 压测/监控/发布 ----------------
    CONCURRENCY_LEVELS = [1, 4, 8, 16, 32, 64]
    BASELINE_WORKERS = 1           # 工单04初始部署版本（串行）
    OPTIMIZED_WORKERS = 8          # 优化后（批量+边缘+缓存）
    TARGET_SPEEDUP = 3.2
    GRAY_STAGES = [5, 50, 100]
    ROLLBACK_TARGET = "v0.4-03-4"
    TRACE_NODES = ["retrieval", "graph", "scada", "llm", "safety", "workorder"]
    ALERT_RULES = {
        "p95_latency_ms": 1500, "error_rate": 0.02, "cache_hit_min": 0.30,
        "safety_block_min": 0, "low_confidence_max": 0.15,
    }

    # ---------------- 代理声明（必须写入所有结果） ----------------
    PROXIES = {
        "inference": "VLLM_OPENAI_API_PROXY_NO_REAL_GPU_OR_QWEN_WEIGHTS",
        "quantization": "BITWIDTH_ANALYTICAL_MODEL_PLUS_LOCAL_LATENCY_MEASUREMENT",
        "vector_db": "IN_MEMORY_HNSW_PROXY_FOR_MILVUS",
        "graph_db": "IN_MEMORY_QUINTUPLE_PROXY_FOR_NEO4J",
        "cache": "IN_MEMORY_TTL_PROXY_FOR_REDIS",
        "mysql": "JSON_STORE_PROXY_FOR_MYSQL",
        "scada": "MOCK_SCADA_NOT_REALTIME",
        "erp": "MOCK_ERP_INVENTORY_NOT_REAL_ERP",
        "eam": "MOCK_EAM_WORKORDER_NOT_REAL_EAM",
        "monitor": "IN_PROCESS_TRACE_PROXY_FOR_OPENTELEMETRY_GENAI",
        "deploy": "COMPOSE_MANIFEST_GENERATED_NOT_EXECUTED_ON_REAL_HOST",
    }
