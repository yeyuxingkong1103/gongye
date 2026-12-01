"""工单02 MVP 基线统一配置。

职责：集中管理路径、检索参数、降级声明，供所有 MVP 模块引用，避免常量散落。
说明：本机无 torch / sentence-transformers / bge 模型缓存，
      因此 Embedding 使用确定性的字符哈希投影到 1024 维，作为 bge-large-zh-v1.5 的
      可复现代理（DETERMINISTIC_PROXY），绝不在报告中声称使用了真实 bge 模型。
"""
from pathlib import Path


class MvpConfig:
    """MVP 基线的配置中心（全部为类属性，便于统一修改）。"""

    # 项目根目录（五阶段规范）
    ROOT = Path(r"C:\Users\Administrator\Desktop\工业")

    # 知识库源压缩包（工单01确立的 17 份 Markdown 资产）
    KB_ZIP = Path(
        r"D:\QQfile\人工智能NLP-工业设备故障智能诊断与工单管理Agent"
        r"\人工智能NLP-工业设备故障智能诊断与工单管理Agent\附件\知识库文件"
        r"\Electrical-Equipment-Maintenance-System-main .zip"
    )
    KB_PREFIX = "Electrical-Equipment-Maintenance-System-main/"

    # 固定切块参数（工单强制：无语义感知）
    CHUNK_SIZE = 500
    CHUNK_OVERLAP = 50
    SEPARATORS = ["\n\n", "\n", " ", ""]

    # 向量与检索参数（工单强制：1024 维 / 余弦 / Top-3）
    EMBED_DIM = 1024
    TOP_K = 3

    # 交付数据路径
    GOLDEN_SET = ROOT / "test" / "data" / "golden_qa_v1.jsonl"
    EVAL_RAW = ROOT / "test" / "data" / "eval_results_raw.json"
    BADCASE_POOL = ROOT / "test" / "data" / "badcases_pool.jsonl"
    REPORT_DATA = ROOT / "test" / "data" / "report_data.json"

    # 降级声明（写入所有结果文件，防止冒充真实模型）
    EMBED_PROXY = "DETERMINISTIC_CHAR_HASH_1024_PROXY_FOR_BGE_LARGE_ZH_V1_5"
    GENERATOR_PROXY = "TEMPLATE_PROMPT_CONCAT_NO_EXTERNAL_LLM"
    VECTORDB_PROXY = "IN_MEMORY_COSINE_INDEX_EQUIVALENT_TO_HNSW_EXHAUSTIVE"
