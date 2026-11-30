#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：FP16 / FP8 / INT4 三方案量化对比框架。
包含：(1) 明确的 DEMO 参考数据（非实测，禁止冒充）；
      (2) 真实测量接入点 measure()，传入 vLLM 客户端即可产出实测数据；
      (3) 量化后安全红线/故障代码保真校验（ERR04/ERR02/KM1/QF2 不得丢失）。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Protocol

from config import CRITICAL_CODES, QUANTIZATION_DEMO


class VLLMClientProtocol(Protocol):
    """真实 vLLM 客户端需实现的接口协议（便于 Mock 与真实环境互换）。"""

    def metrics(self) -> dict[str, float]:
        """返回显存占用 GB、生成速度 tok/s、首 Token 时延 ms。"""
        ...


@dataclass
class QuantResult:
    """单次量化方案结果：显存、速度、准确率、首 Token 时延、数据来源。"""

    scheme: str
    vram_gb: float
    tokens_per_s: float
    accuracy: float
    first_token_ms: float
    source: str

    def as_dict(self) -> dict[str, Any]:
        """转为可序列化字典，供报告与截图渲染使用。"""
        return asdict(self)


class QuantizationBenchmark:
    """量化方案对比器：参考数据对比 + 保真校验 + 实测框架。"""

    def __init__(self, demo_data: dict[str, dict[str, Any]] | None = None) -> None:
        """初始化，缺省使用 config 中明确标注 DEMO 的参考数据。"""
        self.demo_data = demo_data or QUANTIZATION_DEMO

    def reference_results(self) -> list[QuantResult]:
        """返回三方案 DEMO 参考结果（显式标注来源，绝不当作实测）。"""
        return [
            QuantResult(
                scheme=scheme,
                vram_gb=float(data["vram_gb"]),
                tokens_per_s=float(data["tokens_per_s"]),
                accuracy=float(data["accuracy"]),
                first_token_ms=float(data["first_token_ms"]),
                source=str(data["source"]),
            )
            for scheme, data in self.demo_data.items()
        ]

    def compare(self) -> dict[str, Any]:
        """对比三方案：相对 FP16 的显存降幅与速度倍数，并给出生产建议。"""
        base = self.demo_data["FP16"]
        rows: list[dict[str, Any]] = []
        for r in self.reference_results():
            rows.append({
                **r.as_dict(),
                "vram_reduction_x": round(base["vram_gb"] / r.vram_gb, 2),
                "speedup_x": round(r.tokens_per_s / base["tokens_per_s"], 2),
            })
        return {
            "data_status": "DEMO_ESTIMATED_NOT_MEASURED",
            "note": "以下为公开资料/算法估算，非本环境实测；实测请用 measure() 接入 GPU。",
            "rows": rows,
            "recommendation": "中心默认 FP8（显存减半、速度约1.7x）；边缘 INT4；高精度基线 FP16。",
        }

    def validate_short_codes(self, decoded: dict[str, str]) -> dict[str, Any]:
        """校验量化后 ERR04/ERR02/KM1/QF2 等关键短代码与维修参数是否保真。"""
        missing = [code for code in CRITICAL_CODES if code not in decoded]
        # 维修参数示例：温度值不得因量化而丢失
        param_ok = "temperature" in decoded and bool(decoded["temperature"])
        return {
            "passed": not missing and param_ok,
            "missing_codes": missing,
            "param_preserved": param_ok,
            "detail": "量化不得导致安全红线、故障代码、关键维修参数丢失（一票否决）",
        }

    def measure(self, scheme: str, client: VLLMClientProtocol) -> QuantResult:
        """真实测量入口：传入已部署该精度模型的 vLLM 客户端，读取真实指标。

        本演示环境无 GPU，不会调用此方法；接入真实 GPU 后调用即可覆盖 DEMO 数据。
        """
        m = client.metrics()
        return QuantResult(
            scheme=scheme,
            vram_gb=float(m["vram_gb"]),
            tokens_per_s=float(m["tokens_per_s"]),
            accuracy=float(m.get("accuracy", 0.0)),
            first_token_ms=float(m["first_token_ms"]),
            source="REAL_MEASURED_VLLM_METRICS",
        )
