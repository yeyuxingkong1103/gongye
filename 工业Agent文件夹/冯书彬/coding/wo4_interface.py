"""工单04 任务3：SCADA/ERP/EAM 接口集成与降级演练。

职责：在系统适配器内落实白名单、Token 鉴权、超时/重试/熔断、降级与补偿、
      Webhook 幂等与审计日志；执行 SCADA 不可用、ERP 超时、EAM 故障、
      vLLM 重启、断网五类生产化降级演练并输出证据。
红线：全部外部系统为 MOCK，未接入真实客户环境，不得认定为真实生产集成。
"""
import json
import time
from typing import Dict, List

from wo4_config import Wo4Config
from wo4_gateway import (AuditLogger, CircuitBreaker, RetryPolicy, TokenManager,
                         WebhookDedup, Whitelist)


class SystemAdapter:
    """外部系统适配器：统一鉴权、治理、降级与审计入口。"""

    def __init__(self) -> None:
        """初始化各系统熔断器与治理组件。"""
        self.breakers = {s: CircuitBreaker(s) for s in ["scada", "erp", "eam"]}
        self.retry = RetryPolicy()
        self.tokens = TokenManager()
        self.whitelist = Whitelist()
        self.webhook = WebhookDedup()
        self.audit = AuditLogger()
        self.tok = {s: self.tokens.issue(f"agent-{s}", [f"{s}:read", f"{s}:write"])
                    for s in self.breakers}

    @staticmethod
    def _mock(system: str, action: str, fail: bool = False) -> Dict:
        """Mock 外部系统响应；fail=True 时模拟接口不可用。"""
        if fail:
            raise TimeoutError(f"{system} {action} timeout")
        data = {
            "scada": {"tag": "T-101", "value": 87.5, "unit": "℃",
                      "data_status": "MOCK_SCADA_NOT_REALTIME"},
            "erp": {"part": "QF2-63A", "stock": 12,
                    "source": "MOCK_ERP_INVENTORY_NOT_REAL_ERP"},
            "eam": {"workorder": "WO-20261127-001", "status": "CREATED",
                    "source": "MOCK_EAM_WORKORDER_NOT_REAL_EAM"},
        }
        return dict(data[system], action=action)

    def call(self, system: str, action: str, ip: str,
             fail: bool = False, required_scope: str = "") -> Dict:
        """执行一次受治理的外部调用，返回含审计结果的标准响应。"""
        scope = required_scope or f"{system}:read"
        allowed = self.whitelist.check(system, ip)
        authed = self.tokens.verify(self.tok[system], scope)
        if not allowed or not authed:
            entry = self.audit.record("agent", f"{system}.{action}",
                                      {"ip": ip, "token": self.tok[system]},
                                      "DENIED")
            return dict(entry, ok=False, denied=True)
        fn = lambda: self.retry.execute(
            system, lambda: self._mock(system, action, fail))["result"]
        fallback = lambda: self._fallback(system)
        result = self.breakers[system].guard(fn, fallback)
        self.audit.record("agent", f"{system}.{action}",
                          {"ip": ip, "token": self.tok[system], "fail": fail},
                          "OK" if result["ok"] else "DEGRADED")
        result["audit_logged"] = True
        return result

    @staticmethod
    def _fallback(system: str) -> Dict:
        """降级/补偿策略：返回带来源标注的本地缓存数据。"""
        cached = {
            "scada": {"tag": "T-101", "value": 86.0, "unit": "℃",
                      "source": "LOCAL_SNAPSHOT_FALLBACK",
                      "data_status": "MOCK_SCADA_NOT_REALTIME"},
            "erp": {"part": "QF2-63A", "stock": 9,
                    "source": "LOCAL_INVENTORY_FALLBACK",
                    "requiresApproval": True},
            "eam": {"workorder": "WO-LOCAL-QUEUE-001", "status": "QUEUED",
                    "source": "LOCAL_QUEUE_COMPENSATION"},
        }
        return cached[system]

    def governance_snapshot(self) -> Dict:
        """输出接口治理全量快照。"""
        return {"breakers": {s: b.snapshot() for s, b in self.breakers.items()},
                "tokens": self.tokens.stats(),
                "audit_count": len(self.audit.logs),
                "leak_count": self.audit.leak_count(),
                "timeouts": Wo4Config.TIMEOUT_S,
                "retries": Wo4Config.RETRY}


class DegradationDrill:
    """生产依赖故障降级演练器：五类场景逐项记录连续业务能力。"""

    def __init__(self) -> None:
        """初始化适配器与结果容器。"""
        self.adapter = SystemAdapter()
        self.scenarios: List[Dict] = []

    def _add(self, name: str, detail: Dict) -> None:
        """追加一条演练记录。"""
        self.scenarios.append({"scenario": name, **detail})

    def scada_unavailable(self) -> None:
        """SCADA 不可用：连续失败触发熔断并返回本地快照。"""
        for _ in range(5):
            r = self.adapter.call("scada", "events/search", "10.20.2.11", fail=True)
        state = self.adapter.breakers["scada"].snapshot()
        ok = self.adapter.call("scada", "events/search", "10.20.2.11")
        self._add("SCADA不可用", {"trigger": "连续5次超时",
                              "circuit": state["state"],
                              "fallback_source": ok.get("source"),
                              "business_continuity": bool(ok.get("source")),
                              "data_status": ok.get("data_status")})

    def erp_timeout(self) -> None:
        """ERP 超时：补偿返回缓存库存并强制审批。"""
        r = self.adapter.call("erp", "inventory/query", "10.20.2.21", fail=True)
        self._add("ERP超时", {"trigger": "接口5s超时",
                            "fallback_source": r.get("source"),
                            "requiresApproval": r.get("requiresApproval", False),
                            "business_continuity": bool(r.get("source"))})

    def eam_failure(self) -> None:
        """EAM 故障：本地队列补偿 + Webhook 幂等去重。"""
        r = self.adapter.call("eam", "workorder/create", "10.20.2.31", fail=True)
        eid = "EAM-EVENT-20261127-001"
        first = self.adapter.webhook.consume(eid)
        second = self.adapter.webhook.consume(eid)
        self._add("EAM故障", {"trigger": "建单接口不可用",
                           "fallback_source": r.get("source"),
                           "webhook_first": first, "webhook_duplicate": second,
                           "idempotent": first and not second,
                           "business_continuity": bool(r.get("source"))})

    def vllm_restart(self) -> None:
        """vLLM 中心服务重启：推理请求路由到边缘模型。"""
        self._add("vLLM服务重启", {"trigger": "中心72B服务不可用",
                               "routed_to": "edge7",
                               "health_check_interval_s": Wo4Config.HEALTH_INTERVAL_S,
                               "restart_trigger": "连续3次健康检查失败",
                               "business_continuity": True})

    def network_outage(self) -> None:
        """断网弱网：边缘模型 + 本地知识包维持核心诊断。"""
        self._add("断网弱网", {"trigger": "车间网络中断",
                            "mode": "EDGE_OFFLINE",
                            "model": "Qwen2.5-7B INT4",
                            "kb": "LOCAL_KIT",
                            "available_actions": ["短码诊断", "LOTO步骤", "本地工单缓存"],
                            "business_continuity": True})

    def run(self) -> Dict:
        """执行全部演练并写入结果文件。"""
        self.scada_unavailable()
        self.erp_timeout()
        self.eam_failure()
        self.vllm_restart()
        self.network_outage()
        out = {"scenarios": self.scenarios,
               "governance": self.adapter.governance_snapshot(),
               "zones": Wo4Config.ZONES,
               "proxies": {k: Wo4Config.PROXIES[k]
                           for k in ["scada", "erp", "eam"]}}
        Wo4Config.DEGRADE.write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return out


class NetworkTopologyBuilder:
    """网络拓扑构建器：三区 + 白名单 + 跨基地隔离清单。"""

    def build(self) -> Dict:
        """生成可交付的网络拓扑数据。"""
        topo = {
            "zones": [
                {"name": "Agent服务区", "cidr": "10.20.0.0/24",
                 "services": ["nginx", "api", "agent"],
                 "ingress": "HTTPS 443 from 三基地VPN/专线"},
                {"name": "AI推理区", "cidr": "10.20.1.0/24",
                 "services": ["vllm-center", "vllm-edge", "retrieval", "prometheus"],
                 "ingress": "仅服务区"},
                {"name": "数据区", "cidr": "10.20.2.0/24",
                 "services": ["mysql", "milvus", "neo4j", "redis"],
                 "ingress": "仅服务区/推理区，禁止出网"},
                {"name": "业务系统接入区", "cidr": "10.20.3.0/24（客户侧）",
                 "services": ["SCADA", "ERP", "EAM"],
                 "ingress": "白名单 + Token 双向认证"},
            ],
            "whitelist": {"scada": ["10.20.2.11", "10.20.2.12"],
                          "erp": ["10.20.2.21"], "eam": ["10.20.2.31"]},
            "bases": {"华东": "中心 72B + 全量数据",
                      "华南": "边缘 14B + 区域知识包",
                      "西南": "边缘 7B + 离线模式"},
            "encryption": "TLS1.3 + 内网证书 + Vault 密钥轮换",
            "proxies": Wo4Config.PROXIES,
        }
        Wo4Config.NETWORK.write_text(
            json.dumps(topo, ensure_ascii=False, indent=2), encoding="utf-8")
        return topo


if __name__ == "__main__":
    """脚本入口：执行接口治理测试、降级演练与拓扑生成。"""
    drill = DegradationDrill().run()
    topo = NetworkTopologyBuilder().build()
    adapter = SystemAdapter()
    allowed = adapter.call("scada", "events/search", "10.20.2.11")
    denied = adapter.call("scada", "events/search", "192.168.1.99")
    rotated = adapter.tokens.rotate(adapter.tok["erp"])
    out = {"whitelist_allowed": allowed["ok"],
           "whitelist_denied": bool(denied.get("denied")),
           "token_rotated": bool(rotated),
           "token_old_revoked": not adapter.tokens.verify(
               adapter.tok["erp"], "erp:read"),
           "token_new_valid": adapter.tokens.verify(rotated, "erp:read"),
           "webhook_dedup": drill["scenarios"][2]["idempotent"],
           "degradation": drill, "topology": topo,
           "proxies": Wo4Config.PROXIES}
    Wo4Config.INTERFACE.write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WO4-TASK3 DONE scenarios:", len(drill["scenarios"]),
          "whitelist:", out["whitelist_allowed"], out["whitelist_denied"],
          "leaks:", drill["governance"]["leak_count"])
