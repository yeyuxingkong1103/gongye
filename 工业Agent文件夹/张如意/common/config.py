"""统一配置：路径、模型、阈值。所有工单从这里读，不要硬编码。"""
from __future__ import annotations
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
KB = DATA / "knowledge" / "Electrical-Equipment-Maintenance-System-main"
ARTIFACTS = DATA / "artifacts"
CONFIGS = ROOT / "configs"

for d in (DATA, ARTIFACTS, CONFIGS):
    d.mkdir(parents=True, exist_ok=True)

# LLM
DEEPSEEK_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
LLM_MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")
LLM_TIMEOUT = int(os.environ.get("LLM_TIMEOUT", "40"))

# 业务阈值（工单03/05 共用）
CONFIDENCE_THRESHOLD = 0.75          # 低于此值转人工
RERANK_TIMEOUT = 3                   # Reranker 超时秒
RERANK_RETRY = 2                     # Reranker 重试次数
SCADA_TIMEOUT = 5
SCADA_RETRY = 2
EMBED_DIM = 1024                     # 基线声明维度（实际 hash 向量维度见 embedder）
TOP_K = 3
HIT3_BASELINE = 0.78                 # 工单02 纯向量基线
HIT3_TARGET = 0.917                  # 工单03-2 目标

# 事实底座标注
REAL_KB = "REAL_KB"
MOCK = "MOCK"
HISTORICAL_CASE = "HISTORICAL_CASE"

SLANG_MAP = {
    "汇川变频器跳红灯报04": ("变频器加速运行过电流故障", "ERR04/IGBT"),
    "跳红灯报04": ("变频器加速运行过电流故障", "ERR04/IGBT"),
    "报04": ("变频器加速运行过电流故障", "ERR04"),
    "ERR04": ("变频器加速运行过电流故障", "ERR04/IGBT"),
    "接触器打火吸不上": ("交流接触器主触头烧蚀/线圈欠压", "KM1/辅助触点"),
    "电机哼哼不转且发烫": ("三相异步电动机缺相运行", "缺相/热继电器"),
    "PLC从站红灯闪烁掉线": ("PROFINET现场总线通信中断", "BF红灯/屏蔽层接触"),
    "母线电压高": ("直流母线过压", "DC_LINK"),
}
