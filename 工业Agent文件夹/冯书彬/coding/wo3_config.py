"""工单03 统一配置中心（四个子工单共用）。

职责：集中管理知识工程、混合检索、诊断Agent、工单闭环的路径、阈值、代理声明，
      避免常量散落；所有降级代理在此统一声明，防止结果文件冒充真实组件。
重要：本机无 Neo4j / Milvus / Redis / MongoDB / MySQL / 真实 LLM，
      全部用可复现的离线等价物实现，结果中必须标注 *_PROXY。
"""
from pathlib import Path

from mvp_config import MvpConfig


class Wo3Config:
    """工单03 配置中心（类属性集中管理）。"""

    ROOT = MvpConfig.ROOT
    CODING = ROOT / "coding"
    DESIGN = ROOT / "design"
    TEST = ROOT / "test"
    DATA = TEST / "data"
    SHOTS = TEST / "screenshots"
    OPTIMIZE = ROOT / "optimize"
    DEPLOY = ROOT / "deploy"

    # 各子工单输出数据文件
    KE_ASSETS = DATA / "wo3_ke_assets.json"            # 03-1 资产台账+解析产物
    KE_CHUNKS = DATA / "wo3_ke_chunks.json"            # 03-1 三方案切块
    KE_GRAPH = DATA / "wo3_ke_graph.json"              # 03-1 五元组图谱
    KE_EVAL = DATA / "wo3_ke_eval.json"                # 03-1 三方案Hit@3对比
    IR_RESULT = DATA / "wo3_ir_result.json"            # 03-2 混合检索评测
    IR_BADCASE = DATA / "wo3_ir_badcase_fixes.json"    # 03-2 Badcase修复对照
    AG_RESULT = DATA / "wo3_agent_result.json"         # 03-3 Agent综合测试
    WO_RESULT = DATA / "wo3_workorder_result.json"     # 03-4 工单闭环测试
    E2E_RESULT = DATA / "wo3_e2e_result.json"          # 03-0 综合实战结果

    # 03-1 知识工程参数
    PARSE_TIMEOUT_S = 120
    PARSE_MAX_RETRY = 3
    CHUNK_SIZE = 500
    CHUNK_OVERLAP = 50

    # 03-2 检索参数
    RRF_K = 60
    DENSE_TOP = 20
    BM25_TOP = 20
    RERANK_TIMEOUT_S = 3
    RERANK_MAX_RETRY = 2
    CACHE_TTL_S = 300

    # 03-3 Agent参数
    CONFIDENCE_THRESHOLD = 0.75      # 低于此值转人工（一票否决项）
    HIGH_CONFIDENCE = 0.90
    MAX_STEPS = 20
    MAX_TOOL_CALLS = 15
    MAX_HANDOFFS = 8

    # 03-4 工单参数
    DISPATCH_WEIGHTS = {"S": 0.35, "E": 0.25, "W": 0.20, "L": 0.20}

    # 代理声明（写入所有结果文件）
    PROXIES = {
        "parser": "MARKDOWN_STRUCTURE_PARSER_PROXY_FOR_MINERU_QWEN_VL_OCR",
        "vector_store": MvpConfig.VECTORDB_PROXY,
        "embedding": MvpConfig.EMBED_PROXY,
        "graph_db": "IN_MEMORY_QUINTUPLE_GRAPH_PROXY_FOR_NEO4J_MERGE_CYPHER",
        "reranker": "HEURISTIC_RERANK_PROXY_FOR_BGE_RERANKER",
        "cache": "IN_MEMORY_TTL_CACHE_PROXY_FOR_REDIS",
        "document_store": "JSON_FILE_STORE_PROXY_FOR_MONGODB_MYSQL",
        "llm": MvpConfig.GENERATOR_PROXY,
        "scada": "MOCK_SCADA_SNAPSHOT_NOT_REALTIME_FROM_LTS",
        "erp": "MOCK_ERP_INVENTORY_NOT_REAL_ERP",
        "eam": "MOCK_EAM_WORKORDER_NOT_REAL_EAM",
    }
