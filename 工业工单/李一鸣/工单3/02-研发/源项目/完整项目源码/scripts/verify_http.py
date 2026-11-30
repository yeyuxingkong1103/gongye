"""Exercise actual HTTP authentication, approval and loop. No credentials in reports."""

import concurrent.futures
import json
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8765"


def request(path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(
        URL + path,
        data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return res.status, json.load(res)
    except urllib.error.HTTPError as exc:
        return exc.code, json.load(exc)


def main():
    credentials = {}
    for line in (ROOT / "data/runtime/demo_credentials.txt").read_text("utf-8").splitlines()[1:]:
        name, password = line.split()
        credentials[name] = password
    tokens = {}
    for username in credentials:
        status, result = request("/api/login", {"username": username, "password": credentials[username]})
        assert status == 200
        tokens[username] = result["token"]
    checks = []

    def check(name, condition):
        assert condition, name
        checks.append({"name": name, "passed": True})

    code, diagnosis = request("/api/diagnose", {"query": "ERR04变频器报错", "device_id": "EQ-HTTP-ERR04"})
    check("ERR04 evidence gap", code == 200 and diagnosis["evidence_gap"])
    status, _ = request("/api/workorders", {"diagnosis": diagnosis, "role": "maintenance_supervisor"})
    check("unauthenticated forged role blocked", status == 403)
    status, order = request("/api/workorders", {"diagnosis": diagnosis}, tokens["technician"])
    check("authenticated draft", status == 201)
    wid = order["workorder_id"]
    status, _ = request(
        f"/api/workorders/{wid}/approve",
        {"decision": "approve", "role": "maintenance_supervisor"},
        tokens["technician"],
    )
    check("technician forged supervisor body blocked", status == 403)
    status, order = request(
        f"/api/workorders/{wid}/approve",
        {"decision": "approve", "note": "本地自动验收，不代表真实授权"},
        tokens["supervisor"],
    )
    check("evidence gap cannot dispatch", status == 200 and order["status"] == "APPROVED_PENDING_EVIDENCE")
    _, diagnosis = request("/api/diagnose", {"query": "案例 04｜电机轴承温度高", "device_id": "EQ-HTTP-MOCK"})
    _, order = request("/api/workorders", {"diagnosis": diagnosis}, tokens["technician"])
    wid = order["workorder_id"]
    _, order = request(
        f"/api/workorders/{wid}/approve",
        {"decision": "approve", "note": "模拟流程验收"},
        tokens["supervisor"],
    )
    check("simulated dispatch with approval", order["status"] == "DISPATCHED_SIMULATED")
    _, order = request(f"/api/workorders/{wid}/start", {}, tokens["technician"])
    check("start", order["status"] == "IN_PROGRESS")
    _, order = request(
        f"/api/workorders/{wid}/feedback",
        {
            "confirmed_root_cause": "模拟确认；联系13800138000",
            "actual_steps": "模拟执行LOTO后按规程检查",
            "actual_hours": 1.5,
            "trial_result": "模拟试运通过",
        },
        tokens["technician"],
    )
    check("feedback redaction", order["status"] == "PENDING_REVIEW" and "13800138000" not in str(order))
    _, order = request(
        f"/api/workorders/{wid}/review",
        {"decision": "approve", "note": "自动流程验收；不是工业专家Golden签核"},
        tokens["expert"],
    )
    check("expert role review simulation", order["status"] == "CLOSED")

    def sample(i):
        started = time.perf_counter()
        status, _ = request("/api/search", {"query": f"电机轴承温度高{i % 5}", "use_cache": False})
        return status, (time.perf_counter() - started) * 1000

    start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        timings = list(pool.map(sample, range(40)))
    elapsed = time.perf_counter() - start
    values = sorted(t[1] for t in timings)
    result = {
        "checks": checks,
        "check_count": len(checks),
        "status": "PASS",
        "load_test": {
            "environment": "local proxy search only, no LLM",
            "requests": 40,
            "concurrency": 8,
            "success": sum(c == 200 for c, _ in timings),
            "elapsed_seconds": elapsed,
            "requests_per_second": 40 / elapsed,
            "p50_ms": statistics.median(values),
            "p95_ms": values[int(len(values) * 0.95) - 1],
            "production_concurrency_gain": None,
        },
        "at": time.time(),
    }
    (ROOT / "reports/http_acceptance.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
