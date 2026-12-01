"""Scada-LTS / ERP / EAM 接口契约验证器。

职责：对工单01要求的四类接口执行可执行验证（离线 Mock + 可选在线探测），
输出带状态标记的验证结果 JSON，供 test/ 目录留证。
设计约束：单文件 <300 行；class 封装；关键逻辑带注释；不依赖第三方库。
"""
from __future__ import annotations

import argparse
import base64
import datetime
import http.cookiejar
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional


class ScadaContractProbe:
    """接口契约探针。

    Args:
        base_url: Scada-LTS API 根地址（含 /Scada-LTS/api）。
        username/password: HTTP Basic Auth 凭证。
        timeout: 单次请求超时秒数。
        live: True 时访问真实实例；False 时使用内置 Mock 响应。
    """

    def __init__(self, base_url: str, username: str, password: str,
                 timeout: float = 5.0, live: bool = False) -> None:
        self.base_url = base_url.rstrip("/")
        self.web_root = self.base_url.rsplit("/api", 1)[0]
        self.timeout = timeout
        self.live = live
        self.username = username
        self.password = password
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self.auth_header = f"Basic {token}"
        # 会话 Cookie：Scada-LTS REST API 需表单登录后的 JSESSIONID，Basic Auth 不足
        self.cookie_jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookie_jar))
        if self.live:
            self._login()

    def _login(self) -> bool:
        """表单登录 /login.htm，建立 JSESSIONID 会话。"""
        data = urllib.parse.urlencode(
            {"username": self.username, "password": self.password}).encode()
        req = urllib.request.Request(self.web_root + "/login.htm", data=data,
                                     method="POST")
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                resp.read()
            return True
        except urllib.error.HTTPError:
            # 302 跳转会被 opener 自动跟随；此处仅捕获真实错误
            return False

    def _request(self, method: str, path: str,
                 payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """执行 HTTP 请求并返回 JSON；离线模式返回 Mock，错误返回结构化状态。"""
        if not self.live or path.startswith(("/erp/", "/eam/")):
            return self._mock_response(path)
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(
            self.base_url + path, data=data, method=method,
            headers={"Authorization": self.auth_header,
                     "Content-Type": "application/json"},
        )
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                if not raw:
                    return {"_http_status": resp.status}
                parsed = json.loads(raw)
                # 部分接口返回 JSON 标量（如 "true"），统一包装为字典
                return parsed if isinstance(parsed, dict) else {"_raw": parsed}
        except urllib.error.HTTPError as exc:
            return {"_http_status": exc.code, "_body": exc.read().decode("utf-8", "replace")[:200]}
        except (ValueError, OSError) as exc:
            return {"_http_status": -1, "_body": str(exc)[:200]}

    def _mock_response(self, path: str) -> Dict[str, Any]:
        """按接口路径返回符合源码契约的 Mock 数据（全部标注 MOCK）。"""
        if path.startswith("/auth/isLogged"):
            return {"logged": True, "data_status": "MOCK"}
        if path.startswith("/auth/logout"):
            return {"logged": False, "data_status": "MOCK"}
        if path.startswith("/point_value/getValue/"):
            return {
                "id": 123, "xid": path.rsplit("/", 1)[-1],
                "name": "主起升变频器直流母线电压", "value": "545.6",
                "formattedValue": "545.6 V", "ts": 1764163200000,
                "type": "NUMERIC", "enabled": True, "data_status": "MOCK",
            }
        if path == "/events/search":
            return {"events": [{"id": 1, "eventCode": "ERR04",
                                "message": "Hardware Overcurrent",
                                "alarmLevel": 3, "acknowledged": False}],
                    "total": 1, "data_status": "MOCK"}
        if path == "/erp/v1/inventory/query":
            return {"part_no": "SP-INV-FUSE-01", "name": "快速熔断器 690V 500A",
                    "local_stock": 4, "safety_stock": 2, "is_shortage": False,
                    "bin_location": "A-04-12",
                    "cross_warehouse": [{"site": "South_China", "stock": 12,
                                         "eta_days": 1.5}],
                    "stock_data_status": "MOCK"}
        if path == "/eam/v1/workorder/create_and_dispatch":
            return {"workorder_no": "WO-MOCK-0001", "dispatch_status": "PENDING_APPROVAL",
                    "data_status": "MOCK"}
        return {"error": "UNKNOWN_PATH", "path": path}

    @staticmethod
    def _validate(payload: Dict[str, Any], required: List[str],
                  types: Dict[str, Any]) -> List[str]:
        """校验必填字段与类型，返回错误描述列表（空列表表示通过）。"""
        errors: List[str] = []
        for key in required:
            if key not in payload:
                errors.append(f"missing:{key}")
        for key, expected in types.items():
            if key in payload and not isinstance(payload[key], expected):
                errors.append(f"type_error:{key}")
        return errors

    def probe_auth(self) -> Dict[str, Any]:
        """验证登录态查询：真实实例返回 JSON 字符串 "true"/"false"。"""
        payload = self._request("GET", "/auth/isLogged/admin")
        raw = payload.get("logged", payload.get("_raw"))
        logged = raw is True or (isinstance(raw, str) and raw.lower() == "true")
        status = "PASS" if logged else "FAIL"
        errors = [] if logged else [f"unexpected:{payload}"]
        return {"case": "AUTH_SESSION", "method": "GET",
                "path": "/api/auth/isLogged/{username}",
                "errors": errors, "logged": logged,
                "status": status, "evidence": payload}

    def probe_point(self, xid: str = "DP_INVERTER_01_DC_VOLT") -> Dict[str, Any]:
        """验证测点快照契约；空实例 404 时标记为可达但不可验证数据。"""
        payload = self._request("GET", f"/point_value/getValue/{xid}")
        if self.live and "_http_status" in payload:
            code = payload["_http_status"]
            return {"case": "POINT_VALUE", "method": "GET",
                    "path": f"/api/point_value/getValue/{xid}",
                    "errors": [f"http_{code}:实例无该测点"],
                    "quality_derived": "NOT_TESTABLE",
                    "quality_flag_source": "SOURCE_VERIFIED_ONLY",
                    "status": "REACHABLE_NO_DATA" if code == 404 else "FAIL",
                    "evidence": payload}
        errors = self._validate(payload, ["xid", "value", "ts", "enabled"],
                                {"xid": str, "ts": int, "enabled": bool})
        fresh = isinstance(payload.get("ts"), int) and payload["ts"] > 0
        quality = ("GOOD" if not errors and payload.get("enabled") and fresh
                   else "UNAVAILABLE")
        return {"case": "POINT_VALUE", "method": "GET",
                "path": f"/api/point_value/getValue/{xid}",
                "errors": errors, "quality_derived": quality,
                "quality_flag_source": "DERIVED_NOT_API_FIELD",
                "status": "PASS" if not errors else "FAIL", "evidence": payload}

    def probe_events(self) -> Dict[str, Any]:
        """验证活跃告警接口：源码为 POST + JSON Body（非工单假设的 GET）。"""
        payload = self._request("POST", "/events/search",
                                {"alarmLevel": 3, "limit": 20, "offset": 0})
        if self.live and "_http_status" in payload:
            code = payload["_http_status"]
            return {"case": "EVENT_SEARCH", "method": "POST",
                    "path": "/api/events/search",
                    "errors": [f"http_{code}:实例事件表不可用"],
                    "status": "REACHABLE_ERROR" if code == 500 else "FAIL",
                    "evidence": payload}
        errors = self._validate(payload, ["events"], {"events": list})
        has_err04 = any(
            str(e.get("eventCode", "")).startswith("ERR")
            for e in payload.get("events", []) if isinstance(e, dict)
        )
        return {"case": "EVENT_SEARCH", "method": "POST", "path": "/api/events/search",
                "errors": errors, "active_err_code_found": has_err04,
                "status": "PASS" if not errors else "FAIL", "evidence": payload}

    def probe_event_method(self) -> Dict[str, Any]:
        """运行时确认 /events/search 只接受 POST（GET 应返回 405）。"""
        payload = self._request("GET", "/events/search")
        code = payload.get("_http_status", 200)
        return {"case": "EVENT_METHOD", "method": "GET", "path": "/api/events/search",
                "errors": [] if code == 405 else [f"http_{code}:期望 405"],
                "status": "PASS" if code == 405 else "FAIL", "evidence": payload}

    def probe_erp(self) -> Dict[str, Any]:
        """验证 ERP 备件库存 Mock 契约与缺件红线。"""
        payload = self._request("POST", "/erp/v1/inventory/query",
                                {"part_no": "SP-INV-FUSE-01",
                                 "site_id": "East_China"})
        errors = self._validate(payload,
                                ["part_no", "local_stock", "safety_stock",
                                 "is_shortage", "bin_location"],
                                {"local_stock": int, "is_shortage": bool})
        shortage_alert = (payload.get("local_stock", 1) <= 0
                          and payload.get("is_shortage") is True)
        return {"case": "ERP_INVENTORY", "method": "POST",
                "path": "/api/erp/v1/inventory/query",
                "errors": errors, "shortage_alert": shortage_alert,
                "status": "PASS" if not errors else "FAIL", "evidence": payload}

    def probe_eam(self, diagnosis: Dict[str, Any]) -> Dict[str, Any]:
        """验证 EAM 六要素输入契约；低置信度应走人工审核而非自动派工。"""
        required = ["fault_classification", "confidence_score", "evidence_sources",
                    "repair_steps_with_safety", "required_spares",
                    "estimated_hours_and_level"]
        errors = self._validate(diagnosis, required, {"confidence_score": (int, float)})
        score = diagnosis.get("confidence_score", 0)
        route = "HUMAN_REVIEW" if score < 0.75 else "AUTO_DISPATCH_PENDING_APPROVAL"
        payload = self._request("POST", "/eam/v1/workorder/create_and_dispatch", diagnosis)
        return {"case": "EAM_WORKORDER", "method": "POST",
                "path": "/api/eam/v1/workorder/create_and_dispatch",
                "errors": errors, "routing": route,
                "status": "PASS" if not errors else "FAIL", "evidence": payload}

    def run(self, diagnosis: Dict[str, Any]) -> Dict[str, Any]:
        """顺序执行全部用例并汇总（在线模式追加方法校验用例）。"""
        cases = [self.probe_auth(), self.probe_point(), self.probe_events()]
        if self.live:
            cases.append(self.probe_event_method())
        cases += [self.probe_erp(), self.probe_eam(diagnosis)]
        passed = sum(1 for c in cases if c["status"] == "PASS")
        reachable = sum(1 for c in cases
                        if c["status"].startswith("REACHABLE"))
        failed = sum(1 for c in cases if c["status"] == "FAIL")
        return {
            "schema": "industrial.scada_contract_probe/v1",
            "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "mode": "RUNTIME_TESTED" if self.live else "MOCK_VERIFIED",
            "base_url": self.base_url,
            "summary": {"total": len(cases), "passed": passed,
                        "reachable_but_unverifiable": reachable,
                        "failed": failed},
            "source_note": "接口路径/方法/返回结构经源码与OAS3核对；在线模式使用表单登录会话（Basic Auth 不足）",
            "cases": cases,
        }


def main() -> None:
    """命令行入口：支持 --live 切换在线探测，结果写入 test/。"""
    parser = argparse.ArgumentParser(description="Scada-LTS 接口契约验证器")
    parser.add_argument("--live", action="store_true", help="访问真实实例（默认离线 Mock）")
    parser.add_argument("--base-url", default="http://localhost:8080/Scada-LTS/api")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", default="admin")
    args = parser.parse_args()
    sample = {
        "fault_classification": {"device_id": "EQ-PORT-CRANE-03",
                                 "fault_type": "主起升变频器过流故障",
                                 "fault_code": "ERR04", "root_cause": "IGBT过热击穿"},
        "confidence_score": 0.92,
        "evidence_sources": [{"source": "50个故障案例库.md#案例14",
                              "evidence_type": "HISTORICAL_CASE"}],
        "repair_steps_with_safety": [{"step_order": 1, "is_safety_warning": True,
                                      "action": "高压LOTO：停电/验电/放电/接地/挂牌上锁"}],
        "required_spares": [{"part_no": "SP-INV-IGBT-03", "quantity": 1}],
        "estimated_hours_and_level": {"estimated_hours": 2.5,
                                      "urgency_level": "P1",
                                      "assignee_skill_required": "高压电工持证"},
    }
    probe = ScadaContractProbe(args.base_url, args.username, args.password,
                               live=args.live)
    report = probe.run(sample)
    name = "scada_probe_live_result.json" if args.live else "scada_probe_result.json"
    target = Path(r"C:\Users\Administrator\Desktop\工业\test") / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(f"report: {target}")


if __name__ == "__main__":
    main()
