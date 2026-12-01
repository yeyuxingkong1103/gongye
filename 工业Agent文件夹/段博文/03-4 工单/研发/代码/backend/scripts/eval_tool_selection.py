"""03-4 MCP 工具选择评测：动态发现 vs 硬编码，并验证 stdio 协议可运行。"""
import csv
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.mcp.router import StdioMCPClient, compare_routers

OUT = BACKEND.parents[2] / "优化"
OUT.mkdir(parents=True, exist_ok=True)
CASES = [json.loads(line) for line in
         (BACKEND / "data" / "golden_tool_cases.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def main():
    result = compare_routers(CASES)
    with open(OUT / "tool_selection_results.csv", "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=["query", "expected", "hardcoded", "mcp",
                                                "hardcoded_ok", "mcp_ok"])
        writer.writeheader()
        writer.writerows(result["details"])

    # 真实 stdio MCP 协议验证：启动 server 子进程，动态发现工具
    stdio_ok = False
    tool_names = []
    try:
        client = StdioMCPClient()
        init = client.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                             "clientInfo": {"name": "eval", "version": "1.0"}})
        listed = client.request("tools/list")
        tool_names = [t["name"] for t in listed["result"]["tools"]]
        stdio_ok = init["result"]["serverInfo"]["name"] == "industrial-tool-server" and len(tool_names) == 3
        client.close()
    except Exception as exc:
        stdio_ok = False
        tool_names = [f"stdio error: {exc}"]

    summary = {k: v for k, v in result.items() if k != "details"}
    summary.update({"stdio_protocol_ok": stdio_ok, "stdio_tools": tool_names})
    (OUT / "tool_selection_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
