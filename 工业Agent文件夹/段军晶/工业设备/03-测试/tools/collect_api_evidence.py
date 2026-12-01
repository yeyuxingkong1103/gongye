# -*- coding: utf-8 -*-
"""
接口证据采集脚本
----------------
调用运行中的本地服务，将关键接口响应落盘为 JSON，作为测试报告的可复核证据。
运行：python "03-测试\\tools\\collect_api_evidence.py"
"""
from __future__ import annotations

import json
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8010"
OUT = Path(r"d:\项目\工业设备\03-测试\证据")

ENDPOINTS = {
    "01-health.json": "/api/health",
    "02-dashboard.json": "/api/dashboard",
    "03-knowledge-stats.json": "/api/knowledge/stats",
    "04-knowledge-graph-ERR04.json": "/api/knowledge/graph?code=ERR04",
    "05-workorders.json": "/api/workorders?limit=50",
    "06-metrics.json": "/api/metrics",
    "07-traces.json": "/api/traces?limit=20",
    "08-badcases.json": "/api/badcases?limit=100",
    "09-eval-latest.json": "/api/eval/latest",
    "10-mcp-tools.json": "/api/mcp/tools",
    "11-inventory.json": "/api/inventory?part_no=SP-INV-IGBT-03&site_id=East_China",
    "12-technicians.json": "/api/technicians?site_id=East_China&required_certificate=%E9%AB%98%E5%8E%8B%E7%94%B5%E5%B7%A5%E6%8C%81%E8%AF%81&required_skill=%E5%8F%98%E9%A2%91%E5%99%A8",
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    summary = {}
    with httpx.Client(base_url=BASE, timeout=60.0) as client:
        for name, path in ENDPOINTS.items():
            resp = client.get(path)
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
            (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            summary[name] = resp.status_code
            print(f"{resp.status_code} {path} -> {name}")
    (OUT / "00-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
