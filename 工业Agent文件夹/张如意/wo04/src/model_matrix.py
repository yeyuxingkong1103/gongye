"""模型选型对比矩阵、中心-边缘任务分配、量化方案与成本缓存统计。

诚实性约定（呼应 _CONVENTIONS.md 第4.2/5节）：
- 所有显存/Token速度/TTFT 数字均为「设计值/未实测」，本机 RTX4060 8GB 无法承载 72B/vLLM。
- 成本单价为内部核算模拟口径，不是采购报价；缓存命中率来自本地确定性模拟，不是生产实测。
- ERR04/ERR02/KM1/QF2 属母胎 MOCK 扩展短码，教学知识库原文出现次数为 0，量化保真校验列为「未实测」。
"""
from __future__ import annotations

from collections import Counter

DATA_STATUS = "DESIGN_ONLY_NOT_MEASURED"
SHORT_CODES = ["ERR04", "ERR02", "KM1", "QF2"]

# 四维打分：1~5 分，5 分最优。分数为方案评估值（设计值），非实测基准分。
WEIGHTS = {"accuracy": 0.35, "latency": 0.20, "token_cost": 0.20, "privacy": 0.25}
WEIGHTS_CENTER = {"accuracy": 0.50, "latency": 0.15, "token_cost": 0.10, "privacy": 0.25}
WEIGHTS_EDGE = {"accuracy": 0.20, "latency": 0.35, "token_cost": 0.30, "privacy": 0.15}

MODELS = [
    {
        "name": "Qwen2.5-72B-Instruct",
        "role": "中心模型候选",
        "scores": {"accuracy": 4.8, "latency": 2.2, "token_cost": 3.0, "privacy": 4.8},
        "rationale": "复杂多源证据融合与工业短码诊断准确率最高；开源权重可完全私有化，需 4×A100/H800 级显卡（设计值）。",
        "weight_requirement": "FP8 约 80GB 显存（设计值/未实测），本机 8GB 不满足",
    },
    {
        "name": "DeepSeek-V3 (671B MoE 本地权重)",
        "role": "中心模型备选",
        "scores": {"accuracy": 4.7, "latency": 2.0, "token_cost": 2.2, "privacy": 3.2},
        "rationale": "效果接近但 MoE 671B 参数需超大显存/多机部署，边缘无法下沉；官方 API 为外部服务，红线禁止传生产数据。",
        "weight_requirement": "多机多卡（设计值/未实测），私有化难度最高",
    },
    {
        "name": "GLM-4-9B",
        "role": "边缘模型候选",
        "scores": {"accuracy": 3.8, "latency": 4.2, "token_cost": 4.5, "privacy": 4.6},
        "rationale": "体积小、首 Token 快、单卡可私有化；仅承担简单查询/短码映射，复杂诊断仍回中心 72B。",
        "weight_requirement": "FP16 约 18~20GB（设计值/未实测），单卡 24GB 可承载",
    },
]


def _score(model: dict, weights: dict) -> float:
    return round(sum(model["scores"][k] * w for k, w in weights.items()), 3)


def model_selection_matrix() -> dict:
    """四维打分矩阵 + 角色加权结论。分数为设计评估值，不是实测。"""
    rows = []
    for m in MODELS:
        rows.append({
            "name": m["name"],
            "role": m["role"],
            "scores": dict(m["scores"]),
            "score_general": _score(m, WEIGHTS),
            "score_center_weighted": _score(m, WEIGHTS_CENTER),
            "score_edge_weighted": _score(m, WEIGHTS_EDGE),
            "rationale": m["rationale"],
            "weight_requirement": m["weight_requirement"],
            "data_status": DATA_STATUS,
        })
    center_best = max(rows, key=lambda r: r["score_center_weighted"])
    edge_best = max(rows, key=lambda r: r["score_edge_weighted"])
    return {
        "weights": WEIGHTS,
        "weights_center": WEIGHTS_CENTER,
        "weights_edge": WEIGHTS_EDGE,
        "scale": "1~5 分，5 分最优；评估值为设计值/未实测",
        "rows": rows,
        "conclusion": (
            f"中心选 {center_best['name']}（准确率权重 0.50 时加权得分 "
            f"{center_best['score_center_weighted']} 最高，开源权重可完全私有化）；"
            f"边缘选 {edge_best['name']} + Qwen2.5-14B 兜底（时延/成本权重下得分 "
            f"{edge_best['score_edge_weighted']} 最高）。DeepSeek 官方 API 属外部服务，"
            "生产数据禁止外发，仅保留本地权重方案备选。"
        ),
        "center_model": center_best["name"],
        "edge_primary": edge_best["name"],
        "measurement_status": DATA_STATUS,
    }


def center_edge_routing() -> dict:
    """中心-边缘任务分配策略（可配置的路由规则，非实测调度结果）。"""
    return {
        "edge_tasks": [
            {"task": "高频重复问题缓存命中", "route": "edge", "reason": "无需生成，边缘直接返回缓存结果"},
            {"task": "备件库存简单查询/工单状态查询", "route": "edge", "reason": "结构化查询，短响应"},
            {"task": "工业短码字典映射（ERR04/ERR02/KM1/QF2，MOCK）", "route": "edge", "reason": "规则匹配，无需大模型"},
            {"task": "语音转写后意图分类", "route": "edge", "reason": "低时延要求"},
        ],
        "center_tasks": [
            {"task": "多源证据融合诊断", "route": "center", "reason": "需要长上下文与复杂推理"},
            {"task": "低置信度（<0.75）复核与转人工前再评估", "route": "center", "reason": "安全优先"},
            {"task": "安全红线校验与LOTO步骤生成", "route": "center", "reason": "一票否决，必须最强模型+规则双校验"},
            {"task": "工单六要素生成与派工建议", "route": "center", "reason": "结构化复杂输出"},
        ],
        "fallback": "中心超时/不可用时边缘仅返回『已降级，复杂诊断暂不可用』提示，不擅自生成维修步骤",
        "safe_rule": "任何维修步骤首步必须为 LOTO 停电→验电→放电→挂接地线→挂牌上锁；缺安全步骤一律拦截",
        "measurement_status": DATA_STATUS,
    }


def quantization_schemes() -> dict:
    """FP16/FP8/INT4 对比：所有性能数字标设计值/未实测，禁止编造实测。"""
    schemes = [
        {
            "name": "FP16",
            "precision": "16-bit 浮点",
            "vram_72b_gb_design": 155,
            "token_speed_design_tok_s": 18,
            "ttft_design_ms": 420,
            "quality": "基线，短代码与关键参数保真度最高",
            "pros": "实现最简单，兼容 vLLM 默认加载",
            "cons": "72B 需多卡 A100/H800，成本最高",
        },
        {
            "name": "FP8",
            "precision": "8-bit 浮点",
            "vram_72b_gb_design": 82,
            "token_speed_design_tok_s": 30,
            "ttft_design_ms": 300,
            "quality": "设计上接近 FP16；ERR04/ERR02/KM1/QF2 与关键维修参数保真须实测校验",
            "pros": "显存约减半，吞吐提升， Hopper 系显卡原生支持",
            "cons": "需 vLLM 量化配置与硬件支持；本机 RTX4060 无 FP8 Tensor Core 加速",
        },
        {
            "name": "INT4 (AWQ/GPTQ)",
            "precision": "4-bit 整型",
            "vram_72b_gb_design": 46,
            "token_speed_design_tok_s": 42,
            "ttft_design_ms": 260,
            "quality": "精度损失风险最高；短代码失真/安全红线遗漏风险必须专项评测",
            "pros": "显存最低，可在较少显卡上部署",
            "cons": "量化误差可能吞掉低概率短码 token，未通过保真评测不得上线",
        },
    ]
    for s in schemes:
        s["measurement_status"] = DATA_STATUS
        s["note"] = "显存/速度/TTFT 均为设计值，未实测；数字来自容量估算，不是 benchmark 结果"
    return {
        "schemes": schemes,
        "recommendation": "中心 FP8（设计值，需实测保真后定稿）；边缘 7B/14B FP16 或 INT4 需分别评测",
        "fidelity_gate": {
            "short_codes": SHORT_CODES,
            "data_status": "MOCK（母胎扩展设定，教学库原文出现次数 0）",
            "rule": "量化后短代码识别、LOTO 安全红线、关键维修参数必须全量回归；未实测不得认定通过",
            "status": "未实测",
        },
        "local_capability": "RTX4060 Laptop 8GB：FP16/FP8/INT4 的 72B 均无法本地加载，仅交方案与选型矩阵",
        "measurement_status": DATA_STATUS,
    }


def cost_and_cache_stats() -> dict:
    """Token 成本与缓存降本：本地确定性模拟，口径明确，不是生产实测。"""
    # 内部核算模拟单价（元/百万 Token），非采购报价
    price = {
        "center_72b": {"input_per_mtoken": 4.0, "output_per_mtoken": 8.0},
        "edge_7b_14b": {"input_per_mtoken": 1.0, "output_per_mtoken": 2.0},
    }
    # 20 次模拟请求，其中 8 次命中高频缓存（含重复短码查询）
    queries = [
        "主起升变频器跳红灯报04怎么处理", "直流母线电压高怎么排查", "接触器打火吸不上",
        "PLC从站红灯闪烁掉线", "备件库存查询", "工单状态查询", "电机哼哼不转且发烫",
    ] * 2 + [
        "ERR04", "ERR02", "KM1", "QF2", "ERR04", "ERR02", "KM1", "QF2",
    ]
    cache: dict[str, dict] = {}
    hits = 0
    saved_input_tokens = 0
    saved_output_tokens = 0
    for q in queries:
        if q in cache:
            hits += 1
            saved_input_tokens += cache[q]["input_tokens"]
            saved_output_tokens += cache[q]["output_tokens"]
        else:
            cache[q] = {"input_tokens": 320, "output_tokens": 180}  # 模拟 Token 计量
    total = len(queries)
    hit_rate = round(hits / total, 4)
    saved = (saved_input_tokens * price["center_72b"]["input_per_mtoken"]
             + saved_output_tokens * price["center_72b"]["output_per_mtoken"]) / 1_000_000
    return {
        "price_internal_mock_cny_per_mtoken": price,
        "simulated_requests": total,
        "cache_hits": hits,
        "cache_hit_rate": hit_rate,
        "saved_input_tokens": saved_input_tokens,
        "saved_output_tokens": saved_output_tokens,
        "saved_cost_cny": round(saved, 6),
        "routed_to_edge": 8,
        "edge_saving_note": "8 次简单查询路由边缘，按单价差核算降本；边缘路由为策略模拟",
        "data_status": "MOCK_LOCAL_SIMULATION",
        "measurement_status": "本地确定性模拟，非生产实测；不用于对外承诺降本比例",
    }


def build_all() -> dict:
    return {
        "model_selection_matrix": model_selection_matrix(),
        "center_edge_routing": center_edge_routing(),
        "quantization": quantization_schemes(),
        "cost_cache": cost_and_cache_stats(),
    }
