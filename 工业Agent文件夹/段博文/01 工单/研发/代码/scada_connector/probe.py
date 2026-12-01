"""Scada-LTS 契约探针（CLI）。

一次性验证 8 项契约能力，并输出机器可读 JSON 供验收脚本/优化对比引用：
1 连通性　2 单点取值　3 批量取值　4 异常 xid
5 未认证访问　6 告警检索　7 告警确认　8 会话过期自动重登

用法：python probe.py            （服务需已启动，默认 127.0.0.1:18080）
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List

import requests

try:  # 包内导入（python -m scada_connector.probe）
    from .client import ScadaClient, ScadaError, ScadaNotFoundError
    from .config import CODE_ROOT, ScadaConfig, Thresholds
except ImportError:  # 支持直接 python probe.py 运行
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scada_connector.client import ScadaClient, ScadaError, ScadaNotFoundError
    from scada_connector.config import CODE_ROOT, ScadaConfig, Thresholds

# 探针结果落盘位置：01 工单/测试/验收脚本/scada_probe_output.json
OUTPUT_PATH = CODE_ROOT.parent.parent / "测试" / "验收脚本" / "scada_probe_output.json"


class ScadaProbe:
    """按契约逐项探查，返回结构化结果列表。"""

    def __init__(self, base_url: str = ScadaConfig.BASE_URL) -> None:
        self.base_url = base_url
        self.client = ScadaClient(base_url=base_url)
        self.results: List[Dict[str, Any]] = []

    def _add(self, item: str, request: str, result: str, latency: Any, passed: bool, verdict: str) -> None:
        """追加一条探查结果。"""
        self.results.append(
            {
                "item": item,
                "request": request,
                "result": result,
                "latency": f"{latency} ms" if isinstance(latency, (int, float)) else latency,
                "verdict": verdict,
                "passed": passed,
            }
        )

    # ---------------------------------------------------------------- 各项探查
    def check_connectivity(self) -> None:
        """① 连通性：登录拿 JSESSIONID。"""
        started = time.perf_counter()
        try:
            info = self.client.login()
            cost = round((time.perf_counter() - started) * 1000, 2)
            cookie = self.client.session.cookies.get("JSESSIONID")
            self._add("连通性", "POST /api/login", f"200，userId={info.get('userId')}，Cookie={'有' if cookie else '无'}",
                      cost, bool(cookie), "通" if cookie else "不通")
        except ScadaError as exc:
            self._add("连通性", "POST /api/login", str(exc), "-", False, "不通")

    def check_single_value(self) -> None:
        """② 单点取值：取 IGBT 温度，校验字段齐全。"""
        try:
            res = self.client.get_value("DP_INVERTER_01_TEMP")
            data = res["data"]
            fields = {"id", "xid", "name", "value", "ts", "type", "quality"}
            ok = fields.issubset(data.keys()) and data["type"] == "NumericValue"
            self._add("单点取值", "GET /api/point_value/getValue/DP_INVERTER_01_TEMP",
                      f"{data['formattedValue']}，quality={data['quality']}，ts={data['ts']}",
                      res["latency_ms"], ok, "通，字段齐全" if ok else "字段缺失")
        except ScadaError as exc:
            self._add("单点取值", "GET /api/point_value/getValue/DP_INVERTER_01_TEMP", str(exc), "-", False, "失败")

    def check_batch_values(self) -> None:
        """③ 批量取值：8 个核心点一次取回，并对比串行耗时。"""
        xids = Thresholds.core_xids()
        try:
            batch = self.client.get_latest_values(xids)
            # 串行基线：逐点请求累计耗时（用于证明批量降时延）
            serial_start = time.perf_counter()
            for xid in xids:
                self.client.get_value(xid)
            serial_ms = round((time.perf_counter() - serial_start) * 1000, 2)
            ok = batch["count"] == len(xids)
            self._add("批量取值", f"GET /api/point_value/getLatestValues（{len(xids)} 点）",
                      f"一次返回 {batch['count']} 条；串行 {len(xids)} 次共 {serial_ms} ms",
                      batch["latency_ms"], ok,
                      f"通，较串行降 {round((1 - batch['latency_ms'] / serial_ms) * 100)}%" if ok else "条数不符")
        except ScadaError as exc:
            self._add("批量取值", "GET /api/point_value/getLatestValues", str(exc), "-", False, "失败")

    def check_bad_xid(self) -> None:
        """④ 异常 xid：应返回 404 明确错误。"""
        try:
            self.client.get_value("NOT_EXIST")
            self._add("异常 xid", "GET /api/point_value/getValue/NOT_EXIST", "未按预期返回 404", "-", False, "异常")
        except ScadaNotFoundError:
            self._add("异常 xid", "GET /api/point_value/getValue/NOT_EXIST",
                      "404 Data point not found", "-", True, "通，错误码明确")
        except ScadaError as exc:
            self._add("异常 xid", "GET /api/point_value/getValue/NOT_EXIST", str(exc), "-", False, "异常")

    def check_unauthenticated(self) -> None:
        """⑤ 未认证访问：不带 Cookie 应 401。"""
        started = time.perf_counter()
        try:
            resp = requests.get(
                f"{self.base_url}/api/point_value/getValue/DP_INVERTER_01_TEMP",
                timeout=ScadaConfig.TIMEOUT,
            )
            cost = round((time.perf_counter() - started) * 1000, 2)
            ok = resp.status_code == 401
            self._add("未认证访问", "无 Cookie 取值", f"{resp.status_code} Unauthorized",
                      cost, ok, "通，鉴权生效" if ok else "鉴权未生效")
        except requests.RequestException as exc:
            self._add("未认证访问", "无 Cookie 取值", str(exc), "-", False, "失败")

    def check_alarm_search(self) -> None:
        """⑥ 告警检索：关键词 ERR04，校验等级与确认状态。"""
        try:
            res = self.client.search_alarms(alarm_level=1, keywords="ERR04")
            hit = res["items"][0] if res["items"] else {}
            ok = res["total"] >= 1 and "ERR04" in hit.get("message", "")
            self._add("告警检索", "POST /api/events/search（alarmLevel=1, keywords=ERR04）",
                      f"total={res['total']}，{hit.get('message', '无命中')}，acknowledged={hit.get('acknowledged')}",
                      res["latency_ms"], ok, "通" if ok else "未命中")
        except ScadaError as exc:
            self._add("告警检索", "POST /api/events/search", str(exc), "-", False, "失败")

    def check_alarm_ack(self) -> None:
        """⑦ 告警确认：ack 后再次检索应为 acknowledged=true。"""
        try:
            acked = self.client.ack_event(8801)
            again = self.client.search_alarms(keywords="ERR04")
            hit = again["items"][0] if again["items"] else {}
            ok = acked["data"].get("acknowledged") is True and hit.get("acknowledged") is True
            self._add("告警确认", "POST /api/events/ack/8801",
                      f"200，再查 acknowledged={hit.get('acknowledged')}",
                      acked["latency_ms"], ok, "通，状态机正确" if ok else "状态未变更")
        except ScadaError as exc:
            self._add("告警确认", "POST /api/events/ack/8801", str(exc), "-", False, "失败")

    def check_session_expiry(self) -> None:
        """⑧ 会话过期：清 Cookie 后调用，客户端应自动重登恢复。"""
        try:
            self.client.clear_session()
            res = self.client.get_value("DP_INVERTER_01_DC_VOLT")
            ok = res["data"]["quality"] == "GOOD"
            self._add("会话过期", "清除 Cookie 后取值", "401 → 自动重登恢复",
                      res["latency_ms"], ok, "通，自动重登生效" if ok else "未恢复")
        except ScadaError as exc:
            self._add("会话过期", "清除 Cookie 后取值", str(exc), "-", False, "失败")

    # ------------------------------------------------------------------ 调度
    def run(self) -> List[Dict[str, Any]]:
        """依次执行 8 项探查。"""
        for step in (
            self.check_connectivity,
            self.check_single_value,
            self.check_batch_values,
            self.check_bad_xid,
            self.check_unauthenticated,
            self.check_alarm_search,
            self.check_alarm_ack,
            self.check_session_expiry,
        ):
            step()
        return self.results

    def dump(self, path: Path = OUTPUT_PATH) -> Path:
        """把探查结果写入 JSON 文件（含时间戳与通过率）。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        passed = sum(1 for r in self.results if r["passed"])
        payload = {
            "meta": {
                "tool": "scada_probe.py",
                "base_url": self.base_url,
                "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "total": len(self.results),
                "passed": passed,
                "pass_rate": f"{passed}/{len(self.results)}",
            },
            "items": self.results,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path


def main() -> int:
    """命令行入口：打印表格并落盘。"""
    probe = ScadaProbe()
    results = probe.run()
    print("=" * 96)
    print("Scada-LTS 契约探查（8 项）")
    print("=" * 96)
    print(f"{'#':<3}{'探查项':<12}{'结果':<52}{'耗时':<12}{'结论'}")
    print("-" * 96)
    for idx, row in enumerate(results, 1):
        print(f"{idx:<3}{row['item']:<12}{row['result'][:50]:<52}{row['latency']:<12}{row['verdict']}")
    print("-" * 96)
    passed = sum(1 for r in results if r["passed"])
    print(f"合计：{passed}/{len(results)} 通过")
    out = probe.dump()
    print(f"JSON 已写入：{out}")
    probe.client.close()
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
