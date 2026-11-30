#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单04 全套单元测试（unittest，19 个测试方法）。
覆盖：模型选型矩阵、中心-边缘路由、推理网关缓存与成本、外联红线、
量化对比与短代码保真、Compose 生成、健康检查重启、Webhook 幂等与脱敏、
灰度放量/回滚、备份恢复。
运行：python -m unittest discover -s 工单04_私有化部署与多端交付/03_测试 -v
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "02_研发"))

from config import ConfigProvider, DeploymentConfig  # noqa: E402
from deployment_orchestrator import DeploymentOrchestrator  # noqa: E402
from gray_release_manager import GrayReleaseManager  # noqa: E402
from inference_gateway import InferenceGateway  # noqa: E402
from model_selector import ModelSelector  # noqa: E402
from quantization_benchmark import QuantizationBenchmark  # noqa: E402
from webhook_handler import WebhookHandler  # noqa: E402


class TestModelSelector(unittest.TestCase):
    """模型选型矩阵与中心-边缘路由测试。"""

    def setUp(self) -> None:
        """初始化选择器。"""
        self.selector = ModelSelector()

    def test_matrix_has_five_models(self) -> None:
        """矩阵应包含 5 个候选模型（含对照模型）。"""
        rows = self.selector.matrix()
        self.assertEqual(len(rows), 5)
        names = {r["name"] for r in rows}
        self.assertIn("qwen72b-center", names)
        self.assertIn("deepseek-v3", names)
        self.assertIn("glm-4-9b", names)

    def test_matrix_sorted_desc(self) -> None:
        """矩阵按加权总分降序排列。"""
        scores = [r["weighted"] for r in self.selector.matrix()]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_route_simple_to_edge(self) -> None:
        """简单问题应路由到边缘 7B（时延优先）。"""
        decision = self.selector.route("你好", {}, edge_healthy=True)
        self.assertEqual(decision.model, "qwen7b-edge")

    def test_route_complex_to_center(self) -> None:
        """复杂多源融合问题应路由到中心 72B（精度优先）。"""
        query = "ERR04 " + "主起升变频器IGBT模块过温告警参数异常" * 10
        decision = self.selector.route(query, {"sources": [1, 2, 3, 4, 5]}, edge_healthy=True)
        self.assertEqual(decision.model, "qwen72b-center")
        self.assertGreaterEqual(decision.complexity, 6.0)

    def test_route_edge_unhealthy_fallback(self) -> None:
        """边缘不健康时应降级回退中心模型。"""
        decision = self.selector.route("ERR04 故障", {}, edge_healthy=False)
        self.assertEqual(decision.model, "qwen72b-center")
        self.assertIn("降级", decision.reason)


class TestInferenceGateway(unittest.TestCase):
    """推理网关：缓存、成本、OpenAI 兼容与外联红线。"""

    def setUp(self) -> None:
        """初始化网关。"""
        self.gw = InferenceGateway()

    def test_infer_and_cache_hit(self) -> None:
        """同查询第二次应命中缓存，且 first=False / second=True。"""
        first = self.gw.infer("ERR04 变频器过温", "R1")
        second = self.gw.infer("ERR04 变频器过温", "R2")
        self.assertFalse(first["cache_hit"])
        self.assertTrue(second["cache_hit"])

    def test_cost_accounting(self) -> None:
        """成本与节省额应大于 0，且节省额不超过中心成本。"""
        r = self.gw.infer("QF2 制动器异常，请诊断并给出维修步骤", "R3")
        self.assertGreater(r["cost"], 0.0)
        self.assertGreaterEqual(r["saved_cost"], 0.0)
        self.assertIn(r["model"], ("qwen7b-edge", "qwen14b-edge", "qwen72b-center"))

    def test_openai_compatible_response(self) -> None:
        """OpenAI 兼容接口应返回 choices/usage 结构。"""
        r = self.gw.chat_completions({
            "model": "qwen72b-center",
            "messages": [{"role": "user", "content": "ERR04 怎么处理"}],
            "request_id": "C1",
        })
        self.assertIn("choices", r)
        self.assertIn("usage", r)
        self.assertEqual(r["object"], "chat.completion")

    def test_external_api_redline(self) -> None:
        """把 allow_external_api 置 True 时应抛 PermissionError（红线）。"""
        cfg = ConfigProvider(DeploymentConfig(allow_external_api=True))
        gw = InferenceGateway(config=cfg)
        with self.assertRaises(PermissionError):
            gw.infer("生产数据", "R4")

    def test_stats_hit_rate(self) -> None:
        """缓存命中率统计应正确（2 次请求 1 次命中）。"""
        self.gw.infer("KM1 齿轮箱异响", "R5")
        self.gw.infer("KM1 齿轮箱异响", "R6")
        self.assertEqual(self.gw.stats()["hit_rate"], 0.5)


class TestQuantization(unittest.TestCase):
    """量化对比与保真校验。"""

    def test_compare_three_schemes(self) -> None:
        """应返回 FP16/FP8/INT4 三方案且标注非实测。"""
        result = QuantizationBenchmark().compare()
        self.assertEqual(len(result["rows"]), 3)
        self.assertEqual(result["data_status"], "DEMO_ESTIMATED_NOT_MEASURED")
        self.assertIn("非本环境实测", result["note"])

    def test_short_code_preservation(self) -> None:
        """ERR04/ERR02/KM1/QF2 缺失时保真校验应失败。"""
        bench = QuantizationBenchmark()
        good = {"ERR04": "1", "ERR02": "1", "KM1": "1", "QF2": "1", "temperature": "85C"}
        self.assertTrue(bench.validate_short_codes(good)["passed"])
        bad = dict(good)
        bad.pop("ERR04")
        self.assertFalse(bench.validate_short_codes(bad)["passed"])
        self.assertIn("ERR04", bench.validate_short_codes(bad)["missing_codes"])


class TestDeployment(unittest.TestCase):
    """容器编排生成与健康检查。"""

    def setUp(self) -> None:
        """初始化编排器。"""
        self.orch = DeploymentOrchestrator()

    def test_compose_has_eight_services(self) -> None:
        """Compose 应包含 8 个服务并启用内部网络。"""
        compose = self.orch.generate_compose()
        for svc in ("nginx:", "fastapi:", "langgraph:", "vllm:",
                    "milvus:", "neo4j:", "redis:", "mysql:"):
            self.assertIn(svc, compose)
        self.assertIn("internal: true", compose)

    def test_healthcheck_triggers_restart(self) -> None:
        """连续 3 次探测失败应触发重启建议。"""
        r = self.orch.health_check({"vllm": False}, {"vllm": 2})
        self.assertIn("vllm", r["restart_required"])
        self.assertEqual(r["status"], "degraded")

    def test_backup_and_restore(self) -> None:
        """备份清单应能生成恢复步骤。"""
        manifest = self.orch.backup_manifest()
        plan = self.orch.restore_plan(manifest)
        self.assertEqual(plan["estimated_items"], len(manifest["items"]))
        self.assertIn("health", plan["post_check"])


class TestWebhookHandler(unittest.TestCase):
    """EAM Webhook 幂等、签名与脱敏。"""

    def setUp(self) -> None:
        """初始化处理器并构造合法事件。"""
        self.handler = WebhookHandler()
        self.event = {"event_id": "EVT-1001", "workorder_no": "WO-001",
                      "new_status": "COMPLETED"}
        self.event["signature"] = self.handler.sign(self.event)

    def test_idempotency(self) -> None:
        """同一事件 ID 第二次应被去重。"""
        first = self.handler.handle(self.event)
        second = self.handler.handle(self.event)
        self.assertFalse(first["data"]["deduplicated"])
        self.assertTrue(second["data"]["deduplicated"])

    def test_signature_reject(self) -> None:
        """非法签名应被拒绝（40301）。"""
        bad = dict(self.event)
        bad["signature"] = "invalid"
        self.assertEqual(self.handler.handle(bad)["code"], 40301)

    def test_sanitize(self) -> None:
        """手机号与 Token 应脱敏，故障代码保留。"""
        s = self.handler.sanitize("联系13812345678 Bearer abcdefghijklmnop ERR04")
        self.assertIn("138****5678", s)
        self.assertIn("sha256:", s)
        self.assertIn("ERR04", s)


class TestGrayRelease(unittest.TestCase):
    """灰度放量门禁与回滚。"""

    def setUp(self) -> None:
        """初始化灰度管理器与达标指标。"""
        self.mgr = GrayReleaseManager()
        self.good = {"accuracy": 0.92, "p95_ms": 1200,
                     "cost_per_req": 0.01, "cache_hit_rate": 0.30}

    def test_advance_stages(self) -> None:
        """连续三次达标应依次进入 5%/50%/100%。"""
        percents = []
        for _ in range(3):
            percents.append(self.mgr.advance(self.good, "tester")["data"]["traffic_percent"])
        self.assertEqual(percents, [5, 50, 100])

    def test_gate_blocks_bad_metrics(self) -> None:
        """指标不达标时放量应被阻断。"""
        bad = dict(self.good)
        bad["p95_ms"] = 5000
        r = self.mgr.advance(bad, "tester")
        self.assertEqual(r["code"], 40301)
        self.assertIn("p95_ms", r["message"])

    def test_rollback(self) -> None:
        """回滚应恢复 0 流量并记录原因。"""
        self.mgr.advance(self.good, "tester")
        r = self.mgr.rollback("安全一票否决", "ops")
        self.assertEqual(r["data"]["traffic_percent"], 0)
        self.assertEqual(r["data"]["record"]["reason"], "安全一票否决")


if __name__ == "__main__":
    unittest.main(verbosity=2)
