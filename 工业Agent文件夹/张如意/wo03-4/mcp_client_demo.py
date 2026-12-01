"""工单03-4 MCP Client 演示：拉起 stdio Server → 动态发现 → 调用工具 → 落盘证据。

产物：wo03-4/data/artifacts/wo03-4_mcp_stdio_demo.json
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

WO = Path(__file__).resolve().parent
ART = WO / "data" / "artifacts"
SERVER = WO / "mcp_server.py"


class MCPClient:
    def __init__(self) -> None:
        import os
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        self.proc = subprocess.Popen(
            [sys.executable, str(SERVER)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1, env=env,
        )
        self.next_id = 1
        self.trace: list[dict] = []

    def request(self, method: str, params: dict | None = None) -> dict:
        mid = self.next_id
        self.next_id += 1
        msg = {"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}}
        t0 = time.perf_counter()
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        resp = json.loads(line)
        self.trace.append({"method": method, "params": params, "response": resp,
                           "latency_ms": elapsed})
        return resp

    def notify(self, method: str) -> None:
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.proc.stdin.flush()

    def close(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            self.proc.kill()


def call_tool(client: MCPClient, name: str, args: dict) -> dict:
    resp = client.request("tools/call", {"name": name, "arguments": args})
    result = resp.get("result", {})
    text = (result.get("content") or [{}])[0].get("text", "{}")
    return json.loads(text)


def main() -> int:
    c = MCPClient()
    try:
        init = c.request("initialize", {"protocolVersion": "2024-11-05",
                                        "clientInfo": {"name": "wo03-4-demo", "version": "1.0"}})
        c.notify("notifications/initialized")
        tools = c.request("tools/list").get("result", {}).get("tools", [])
        point = call_tool(c, "scada_get_point", {"xid": "DP_INVERTER_01_TEMP"})
        stock = call_tool(c, "erp_query_inventory",
                          {"part_no": "SP-INV-IGBT-03", "site_id": "East_China"})
        denied = call_tool(c, "erp_deduct_inventory",
                           {"part_no": "SP-INV-IGBT-03", "quantity": 1, "_user": "agent"})
        approved = call_tool(c, "erp_deduct_inventory",
                             {"part_no": "SP-INV-IGBT-03", "quantity": 1,
                              "_user": "supervisor", "_approval": True})
    finally:
        c.close()

    out = {
        "transport": "stdio JSON-RPC 2.0 (newline-delimited)",
        "server": init.get("result", {}).get("serverInfo"),
        "protocol": init.get("result", {}).get("protocolVersion"),
        "discovered_tools": [{"name": t["name"], "requiresApproval":
                              t.get("annotations", {}).get("requiresApproval")}
                             for t in tools],
        "discovered_count": len(tools),
        "calls": {
            "scada_get_point": point,
            "erp_query_inventory": stock,
            "erp_deduct_without_approval": denied,
            "erp_deduct_with_approval": approved,
        },
        "checks": {
            "dynamic_discovery": len(tools) >= 3,
            "read_tool_ok": point.get("ok") is True,
            "write_tool_blocked_without_approval": denied.get("reason") == "APPROVAL_REQUIRED",
            "write_tool_ok_with_approval": approved.get("ok") is True,
        },
        "trace": c.trace,
        "data_status": "MOCK（ERP/SCADA 为 Mock；MCP 传输与审批门禁为真实执行）",
    }
    ART.mkdir(parents=True, exist_ok=True)
    p = ART / "wo03-4_mcp_stdio_demo.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out["checks"], ensure_ascii=False))
    print("tools", len(tools), "->", p)
    return 0 if all(out["checks"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
