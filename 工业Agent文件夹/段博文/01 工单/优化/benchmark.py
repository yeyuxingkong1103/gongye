"""接口探查实测：单点串行 vs 批量取值、告警检索、ERP/EAM 调用耗时。

运行：python "优化/benchmark.py"
产物：优化/接口探查实测数据.csv（UTF-8 with BOM，Excel 可直接打开）
"""
from __future__ import annotations

import csv
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List

import requests

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / "研发" / "代码"
OUT_CSV = Path(__file__).resolve().parent / "接口探查实测数据.csv"
sys.path.insert(0, str(CODE))

from agent_core.fault_diagnosis_service import FaultDiagnosisService, LOTO_ACTION  # noqa: E402
from scada_connector.client import ScadaClient  # noqa: E402
from scada_connector.config import Thresholds  # noqa: E402

SERVICES = [("scada_connector.mock_server", 18080),
            ("erp_eam_mock.erp_server", 18081),
            ("erp_eam_mock.eam_server", 18082)]
ITERATIONS = 20


def healthy(port: int) -> bool:
    """端口探活。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def ensure_services() -> List[subprocess.Popen]:
    """确保三个服务在线，返回需回收的进程。"""
    procs = []
    for module, port in SERVICES:
        if not healthy(port):
            log = open(Path(tempfile.gettempdir()) / f"bench_{port}.log", "w", encoding="utf-8")
            procs.append(subprocess.Popen([sys.executable, "-m", module], cwd=str(CODE),
                                          stdout=log, stderr=subprocess.STDOUT))
    for _ in range(100):
        if all(healthy(p) for _, p in SERVICES):
            break
        time.sleep(0.4)
    return procs


def stats(samples: List[float]) -> Dict[str, float]:
    """计算均值 / P50 / P95 / 极值（P95 用 nearest-rank）。"""
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))
    return {
        "avg": round(statistics.mean(samples), 2),
        "p50": round(ordered[len(ordered) // 2], 2),
        "p95": round(ordered[idx], 2),
        "min": round(ordered[0], 2),
        "max": round(ordered[-1], 2),
    }


def measure(fn: Callable[[], object], iterations: int = ITERATIONS) -> Dict[str, float]:
    """预热 2 次后计时，避免首请求建连影响均值。"""
    for _ in range(2):
        fn()
    samples = []
    for _ in range(iterations):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000)
    return stats(samples)


def workorder(confidence: float = 0.9) -> Dict:
    """构造性能测试用 6 要素工单。"""
    return {
        "workorder": {
            "fault_classification": {"device_id": "EQ-PORT-CRANE-03", "fault_type": "主起升变频器过流故障",
                                     "fault_code": "ERR04", "root_cause": "IGBT 模块过热击穿"},
            "confidence_score": confidence,
            "evidence_sources": [{"source": "50个故障案例库.md", "section": "案例 21"}],
            "repair_steps_with_safety": [
                {"step_order": 1, "is_safety_warning": True,
                 "warning_source": "电气安全红线十条.md 第3条", "action": LOTO_ACTION},
                {"step_order": 2, "is_safety_warning": False, "action": "测输出电缆绝缘 ≥5MΩ"}],
            "required_spares": [{"part_no": "SP-INV-IGBT-03", "part_name": "IGBT 模块",
                                 "quantity": 1, "bin_location": "A-02-08", "stock_status": "INSTOCK"}],
            "estimated_hours_and_level": {"estimated_hours": 2.5, "urgency_level": "P1",
                                          "assignee_skill_required": "低压电工持证"},
            "dispatch_mode": "AUTO",
            "site_id": "East_China",
        }
    }


def main() -> int:
    """逐项计时并写 CSV。"""
    procs = ensure_services()
    if not all(healthy(p) for _, p in SERVICES):
        print("服务未就绪")
        return 2

    client = ScadaClient()
    client.login()
    xids = Thresholds.core_xids()

    def serial_get() -> None:
        """串行逐点取值：8 次 RTT。"""
        for xid in xids:
            client.get_value(xid)

    def batch_get() -> None:
        """批量取值：1 次 RTT 取回 8 点。"""
        client.get_latest_values(xids)

    session = requests.Session()
    session.post("http://127.0.0.1:18080/api/login",
                 json={"username": "admin", "password": "admin"}, timeout=5)

    rows = [
        ("单点串行（8 点 × getValue）", "GET ×8", measure(serial_get),
         "优化前基线：每个测点独立请求，累计 8 个 RTT"),
        ("批量 getLatestValues（8 点）", "GET ×1", measure(batch_get),
         "优化后：一次请求返回全部测点"),
        ("活跃告警检索 events/search", "POST", measure(
            lambda: session.post("http://127.0.0.1:18080/api/events/search",
                                 json={"status": "ACTIVE", "limit": 20}, timeout=5)), "含关键词过滤与分页"),
        ("ERP 备件查询 spare/stock", "GET", measure(
            lambda: requests.get("http://127.0.0.1:18081/api/erp/v1/spare/stock",
                                 params={"part_no": "SP-CON-LC1D18"}, timeout=5)), "单件核验"),
        ("ERP 调拨草稿 transfer_draft", "POST", measure(
            lambda: requests.post("http://127.0.0.1:18081/api/erp/v1/spare/transfer_draft",
                                  json={"part_no": "SP-CON-LC1D18", "from_site": "South_China",
                                        "to_site": "East_China", "quantity": 1}, timeout=5)), "缺件时生成草稿"),
        ("EAM 建单派工 create_and_dispatch", "POST", measure(
            lambda: requests.post("http://127.0.0.1:18082/api/eam/v1/workorder/create_and_dispatch",
                                  json=workorder(), timeout=5)), "含 Schema 校验 + 技师匹配"),
    ]

    with OUT_CSV.open("w", newline="", encoding="utf-8-sig") as fp:
        writer = csv.writer(fp)
        writer.writerow(["序号", "接口场景", "请求方式", "迭代次数", "均值ms", "P50ms", "P95ms",
                         "最小ms", "最大ms", "备注"])
        for idx, (name, method, st, note) in enumerate(rows, 1):
            writer.writerow([idx, name, method, ITERATIONS, st["avg"], st["p50"], st["p95"],
                             st["min"], st["max"], note])
            print(f"{idx}. {name:<38} 均值 {st['avg']:>7.2f} ms  P95 {st['p95']:>7.2f} ms")

    # 全链路诊断单独计时（含 7 个节点），也写入 CSV 供对比
    svc = FaultDiagnosisService(scada=client)
    diag = measure(lambda: svc.diagnose("变频器跳红灯报04", "EQ-PORT-CRANE-03"), iterations=10)
    with OUT_CSV.open("a", newline="", encoding="utf-8-sig") as fp:
        csv.writer(fp).writerow([7, "全链路诊断 diagnose(ERR04)", "本地调用", 10, diag["avg"], diag["p50"],
                                 diag["p95"], diag["min"], diag["max"], "归一→检索→SCADA→守卫→核件→派工"])
    print(f"7. 全链路诊断 diagnose(ERR04) 均值 {diag['avg']:.2f} ms  P95 {diag['p95']:.2f} ms")

    client.close()
    for p in procs:
        p.terminate()
    print("CSV 已写入：", OUT_CSV)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
