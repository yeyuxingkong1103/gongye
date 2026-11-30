"""工单8（04）单元测试：模型选型/路由/量化/容错/审计/Webhook/备份/网关。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单8_私有化部署与推理加速" / "研发" / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from model_router import ModelRouter, QUANT_SCHEMES          # noqa: E402
from resilience import CircuitBreaker, RetryPolicy, call_with_policy  # noqa: E402
from ops import AuditLogger, BackupManager, WebhookHandler   # noqa: E402
from gateway import GatewayService, app                       # noqa: E402


class TestModelRouter(unittest.TestCase):
    def test_selection(self):
        """中心/边缘选型应有结果。"""
        r = ModelRouter()
        self.assertTrue(r.rank_models("center"))
        self.assertTrue(r.rank_models("edge"))

    def test_quant_vram(self):
        """INT4 显存应低于 FP16。"""
        r = ModelRouter()
        self.assertLess(r.vram_gb(72, "INT4"), r.vram_gb(72, "FP16"))
        self.assertIn("awq", r.vllm_launch_cmd("/m", "INT4"))

    def test_route(self):
        """低复杂度走边缘，高复杂度走中心。"""
        r = ModelRouter()
        low = r.route("轴承温度高", 0.2)
        high = r.route("主起升变频器ERR04复杂排查与安全评估", 0.9)
        self.assertEqual(low.tier, "edge")
        self.assertEqual(high.tier, "center")

    def test_cache_and_cost(self):
        """重复查询命中缓存，成本被计量。"""
        r = ModelRouter()
        r.route("电机过热", 0.2)
        d2 = r.route("电机过热", 0.2)
        self.assertTrue(d2.cache_hit)
        self.assertGreater(r.cost_report()["total_cost_yuan"], 0)


class TestResilience(unittest.TestCase):
    def test_retry_then_success(self):
        """前两次失败第三次成功。"""
        calls = {"n": 0}
        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise RuntimeError("boom")
            return "ok"
        self.assertEqual(call_with_policy(flaky, RetryPolicy(max_retry=3)), "ok")

    def test_fallback(self):
        """失败后降级。"""
        res = call_with_policy(lambda: (_ for _ in ()).throw(RuntimeError("x")),
                               RetryPolicy(max_retry=1), fallback=lambda: "fallback")
        self.assertEqual(res, "fallback")

    def test_circuit_breaker(self):
        """连续失败打开熔断。"""
        cb = CircuitBreaker(failure_threshold=2, reset_timeout_s=60)
        for _ in range(2):
            cb.record_failure()
        self.assertFalse(cb.allow())


class TestOps(unittest.TestCase):
    def test_audit_redaction(self):
        """密钥应被脱敏。"""
        a = AuditLogger()
        e = a.log("u", "login", "sys", "ok",
                  {"api_key": "sk-abcdef1234567890", "password": "secret123"})
        self.assertNotIn("abcdef1234567890", str(e["payload"]))
        self.assertEqual(e["payload"]["api_key"].count("*"), 4)

    def test_webhook_idempotent(self):
        """重复 event_id 只处理一次。"""
        h = WebhookHandler()
        ev = {"event_id": "E1", "workorder_id": "WO1", "status": "维修中"}
        self.assertFalse(h.handle(ev)["duplicate"])
        self.assertTrue(h.handle(ev)["duplicate"])

    def test_backup_restore(self):
        """备份后可恢复。"""
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "data"; src.mkdir()
            (src / "a.txt").write_text("hello", encoding="utf-8")
            bm = BackupManager(Path(tmp) / "backups")
            archive = bm.backup([src])
            self.assertTrue(archive.exists())
            n = bm.restore(archive, Path(tmp) / "restored")
            self.assertGreaterEqual(n, 1)
            self.assertTrue(bm.list_backups())


class TestGateway(unittest.TestCase):
    def test_handle_chat(self):
        """网关返回 OpenAI 兼容结构。"""
        res = GatewayService().handle_chat("电机过热怎么办", 0.2)
        self.assertIn("choices", res)
        self.assertIn("usage", res)
        self.assertIn("routing", res)

    def test_endpoints(self):
        """HTTP 端点可用。"""
        from fastapi.testclient import TestClient
        client = TestClient(app)
        self.assertEqual(client.get("/health").status_code, 200)
        r = client.post("/v1/chat/completions",
                        json={"messages": [{"role": "user", "content": "变频器ERR04"}]})
        self.assertEqual(r.status_code, 200)
        self.assertIn("choices", r.json())


class TestDeployAssets(unittest.TestCase):
    def test_docker_assets_exist(self):
        """Docker 资产应存在（不要求运行 Docker）。"""
        deploy = ROOT / "工单8_私有化部署与推理加速" / "部署"
        for name in ["docker-compose.yml", "Dockerfile", "nginx.conf", "install.sh", "start.sh", "stop.sh"]:
            self.assertTrue((deploy / name).exists(), f"缺少 {name}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
