"""工单03-4 补强：真实 MCP stdio Server（子进程）动态发现 + 写操作审批门禁。"""
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
SERVER = WO / "mcp_server.py"


class Client:
    def __init__(self):
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        self.p = subprocess.Popen([sys.executable, str(SERVER)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                  bufsize=1, env=env)
        self.i = 0

    def req(self, method, params=None):
        self.i += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.i,
                                       "method": method, "params": params or {}},
                                      ensure_ascii=False) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def notify(self, method):
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.p.stdin.flush()

    def call(self, name, args):
        r = self.req("tools/call", {"name": name, "arguments": args})
        text = r["result"]["content"][0]["text"]
        return json.loads(text)

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=5)
        except Exception:  # noqa: BLE001
            self.p.kill()


def test_stdio_initialize_discover_and_call_with_approval_gate():
    c = Client()
    try:
        init = c.req("initialize", {"protocolVersion": "2024-11-05",
                                    "clientInfo": {"name": "pytest", "version": "1"}})
        assert init["result"]["protocolVersion"] == "2024-11-05"
        assert init["result"]["serverInfo"]["name"] == "industrial-maintenance-tools"
        c.notify("notifications/initialized")
        tools = c.req("tools/list")["result"]["tools"]
        assert len(tools) >= 3
        for t in tools:
            assert t["name"] and t["description"] and t["inputSchema"]
            assert "requiresApproval" in t.get("annotations", {})
        point = c.call("scada_get_point", {"xid": "DP_INVERTER_01_TEMP"})
        assert point["ok"] is True and point["result"]["xid"] == "DP_INVERTER_01_TEMP"
        denied = c.call("erp_deduct_inventory",
                        {"part_no": "SP-INV-IGBT-03", "quantity": 1, "_user": "agent"})
        assert denied["ok"] is False and denied["reason"] == "APPROVAL_REQUIRED"
        approved = c.call("erp_deduct_inventory",
                          {"part_no": "SP-INV-IGBT-03", "quantity": 1,
                           "_user": "supervisor", "_approval": True})
        assert approved["ok"] is True
    finally:
        c.close()


def test_tool_contracts_match_runtime_and_migration_exists():
    sys.path.insert(0, str(DELIVERY))
    sys.path.insert(0, str(WO / "src"))
    from mcp import TOOLS
    runtime = {t["name"]: t for t in TOOLS}
    contracts = {}
    for p in (DELIVERY / "contracts" / "tools").glob("*.yaml"):
        cfg = yaml.safe_load(p.read_text(encoding="utf-8"))
        contracts[cfg["name"]] = cfg
    assert len(contracts) >= 3
    for name, cfg in contracts.items():
        assert name in runtime, name
        assert cfg["input_schema"] == runtime[name]["inputSchema"]
        assert bool(cfg["permissions"]["requires_approval"]) == bool(runtime[name]["requiresApproval"])
        assert cfg["contract_version"] and cfg["output_schema"]
    assert any(c["permissions"]["kind"] == "write" for c in contracts.values())
    sql = (WO / "migrations" / "001_init.sql").read_text(encoding="utf-8")
    for table in ("workorders", "workorder_state_logs", "security_alerts"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql
    assert "idempotency_key" in sql
