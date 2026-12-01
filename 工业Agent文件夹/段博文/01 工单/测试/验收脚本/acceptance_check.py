"""端到端验收脚本：启动三个 Mock 服务，逐项验收并输出 PASS/FAIL 表。

运行：python "测试/验收脚本/acceptance_check.py"
产物：同目录 acceptance_output.txt（含时间戳）、scada_probe_output.json
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import requests

ROOT = Path(__file__).resolve().parents[2]          # 01 工单
CODE = ROOT / "研发" / "代码"
OUT_DIR = Path(__file__).resolve().parent
OUT_FILE = OUT_DIR / "acceptance_output.txt"
sys.path.insert(0, str(CODE))

from agent_core.fault_diagnosis_service import FaultDiagnosisService, LOTO_ACTION  # noqa: E402
from agent_core.safety_guard import SafetyGuard  # noqa: E402
from scada_connector.probe import ScadaProbe  # noqa: E402

SERVICES = [
    ("scada_connector.mock_server", "scada", 18080),
    ("erp_eam_mock.erp_server", "erp", 18081),
    ("erp_eam_mock.eam_server", "eam", 18082),
]
SCADA, ERP, EAM = (f"http://127.0.0.1:{p}" for p in (18080, 18081, 18082))


class ServiceManager:
    """以子进程方式拉起/回收三个 Mock 服务。"""

    def __init__(self) -> None:
        self.procs: List[Tuple[subprocess.Popen, str]] = []
        self.reused: List[str] = []

    @staticmethod
    def healthy(port: int) -> bool:
        """健康探活：/health 返回 200 即视为可用。"""
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as resp:
                return resp.status == 200
        except Exception:
            return False

    def start(self) -> None:
        """优先复用已在跑的服务，其余拉起子进程（日志写临时文件避免管道阻塞）。"""
        for module, name, port in SERVICES:
            if self.healthy(port):
                self.reused.append(name)
                continue
            log = open(Path(tempfile.gettempdir()) / f"accept_{name}.log", "w", encoding="utf-8")
            proc = subprocess.Popen(
                [sys.executable, "-m", module], cwd=str(CODE), stdout=log, stderr=subprocess.STDOUT
            )
            self.procs.append((proc, name))

    def wait_ready(self, timeout: float = 40.0) -> bool:
        """等待三个端口全部健康。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if all(self.healthy(p) for _, _, p in SERVICES):
                return True
            time.sleep(0.4)
        return False

    def stop(self) -> None:
        """只回收本脚本拉起的进程，避免误杀外部服务。"""
        for proc, _ in self.procs:
            proc.terminate()
        for proc, _ in self.procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def _workorder(confidence: float = 0.72, dispatch: str = "MANUAL_REVIEW", steps=None) -> Dict:
    """构造用于 EAM 契约测试的 6 要素工单。"""
    return {
        "fault_classification": {"device_id": "EQ-PORT-CRANE-03", "fault_type": "主起升变频器过流故障",
                                 "fault_code": "ERR04", "root_cause": "IGBT 模块过热击穿"},
        "confidence_score": confidence,
        "evidence_sources": [{"source": "50个故障案例库.md", "section": "案例 21", "match_rate": 0.9}],
        "repair_steps_with_safety": steps or [
            {"step_order": 1, "is_safety_warning": True,
             "warning_source": "电气安全红线十条.md 第3条", "action": LOTO_ACTION},
            {"step_order": 2, "is_safety_warning": False, "action": "测输出电缆绝缘 ≥5MΩ"},
        ],
        "required_spares": [{"part_no": "SP-INV-IGBT-03", "part_name": "IGBT 模块 FF450R12KE4",
                             "quantity": 1, "bin_location": "A-02-08", "stock_status": "INSTOCK"}],
        "estimated_hours_and_level": {"estimated_hours": 2.5, "urgency_level": "P1",
                                      "assignee_skill_required": "高压电工持证"},
        "spare_shortage_warning": False,
        "dispatch_mode": dispatch,
        "site_id": "East_China",
    }


class Acceptance:
    """验收项集合：每项返回 (名称, 是否通过, 说明)。"""

    def __init__(self) -> None:
        self.results: List[Tuple[str, bool, str]] = []
        self.details: Dict[str, object] = {}

    def add(self, name: str, passed: bool, detail: str) -> None:
        self.results.append((name, passed, detail))

    # ------------------------------------------------------------------ 1 健康
    def check_health(self) -> None:
        items = []
        for _, name, port in SERVICES:
            ok = ServiceManager.healthy(port)
            items.append(f"{name}:{port}={'UP' if ok else 'DOWN'}")
        self.add("1. 服务健康", all("DOWN" not in i for i in items), "、".join(items))

    # ------------------------------------------------------------- 2 Scada 探查
    def check_scada_probe(self) -> None:
        probe = ScadaProbe(base_url=SCADA)
        rows = probe.run()
        out = probe.dump()
        probe.client.close()
        passed = all(r["passed"] for r in rows) and len(rows) == 8
        failed = [r["item"] for r in rows if not r["passed"]]
        self.details["probe"] = rows
        self.add("2. Scada 8 项探查", passed,
                 f"{sum(r['passed'] for r in rows)}/8 通过，JSON→{out.name}" + (f"，失败：{failed}" if failed else ""))

    # --------------------------------------------------------------- 3 ERP 契约
    def check_erp_contract(self) -> None:
        resp = requests.get(f"{ERP}/api/erp/v1/spare/stock",
                            params={"part_no": "SP-INV-IGBT-03", "site_id": "East_China"}, timeout=5)
        data = resp.json()
        required = ["part_no", "name", "local_stock", "safety_stock", "is_shortage",
                    "bin_location", "cross_warehouse"]
        missing = [k for k in required if k not in data]
        passed = resp.status_code == 200 and not missing
        self.add("3. ERP 备件契约字段", passed,
                 f"HTTP {resp.status_code}，字段缺失={missing or '无'}，is_shortage={data.get('is_shortage')}")

    # --------------------------------------------------------------- 4 Schema
    def check_eam_schema(self) -> None:
        bad = _workorder()
        bad.pop("required_spares")                      # 故意删掉第 5 要素
        bad["fault_classification"]["fault_code"] = "E04"  # 非法故障码
        resp = requests.post(f"{EAM}/api/eam/v1/workorder/create_and_dispatch",
                             json={"workorder": bad}, timeout=5)
        body = resp.json()
        passed = resp.status_code == 422 and len(body.get("errors", [])) >= 2
        self.add("4. EAM 6 要素校验", passed,
                 f"HTTP {resp.status_code}，错误 {len(body.get('errors', []))} 条：{body.get('errors', [''])[0][:60]}")

    # ---------------------------------------------------- 5 低置信度强制转人工
    def check_low_confidence(self) -> None:
        resp = requests.post(f"{EAM}/api/eam/v1/workorder/create_and_dispatch",
                             json={"workorder": _workorder(0.72)}, timeout=5)
        data = resp.json()
        passed = (resp.status_code == 200 and data["status"] == "PENDING_EXPERT_REVIEW"
                  and data.get("assignee") is None and data["dispatch_mode"] == "MANUAL_REVIEW")
        self.details["low_confidence"] = data
        self.add("5. 置信度<0.75 转人工", passed,
                 f"{data.get('workorder_no')} status={data.get('status')} assignee={data.get('assignee')}")

    # ------------------------------------------------------ 6 缺件预警+调拨草稿
    def check_spare_shortage(self, svc: FaultDiagnosisService) -> Dict:
        res = svc.diagnose("接触器打火吸不上，电机发烫", "EQ-PORT-CRANE-03")
        wo, draft = res["workorder"], (res["erp"] or {}).get("draft") or {}
        passed = bool(wo["spare_shortage_warning"]) and draft.get("status") == "DRAFT" \
            and draft.get("draft_no", "").startswith("TR-")
        self.details["shortage"] = res
        self.add("6. 缺件预警+调拨草稿", passed,
                 f"warning={wo['spare_shortage_warning']}，draft={draft.get('draft_no')}，"
                 f"from={draft.get('from_site')}，eta={draft.get('eta_days')}天")
        return res

    # ---------------------------------------------------------- 7 LOTO 拦截
    def check_loto_block(self) -> None:
        guard = SafetyGuard()
        bad_steps = [
            {"step_order": 1, "is_safety_warning": False, "action": "直接开柜检查触头烧蚀"},
            {"step_order": 2, "is_safety_warning": False, "action": "带电插拔驱动排线"},
        ]
        passed_guard, issues = guard.validate(bad_steps)
        # 第二层：即使绕过守卫，EAM Schema 的 contains(首条 LOTO) 也必须拒绝
        resp = requests.post(f"{EAM}/api/eam/v1/workorder/create_and_dispatch",
                             json={"workorder": _workorder(0.9, "AUTO", bad_steps)}, timeout=5)
        blocked = (not passed_guard) and resp.status_code == 422
        self.details["loto"] = {"issues": issues, "eam_status": resp.status_code}
        self.add("7. LOTO 拦截", blocked,
                 f"守卫拦截={not passed_guard}（{issues[0][:32]}…），EAM Schema={resp.status_code}")

    # ------------------------------------------------------ 8/9/10 端到端场景
    def check_scenarios(self, svc: FaultDiagnosisService) -> None:
        cases = [
            ("8. 场景A ERR04 过流自动派工", "变频器跳红灯报04", "DISPATCHED", True),
            ("9. 场景B ERR02 欠压转人工", "变频器报02欠压", "PENDING_EXPERT_REVIEW", False),
        ]
        for name, query, expect_status, expect_auto in cases:
            res = svc.diagnose(query, "EQ-PORT-CRANE-03")
            eam = res["eam"] or {}
            conf = res["confidence"]["score"]
            ok = eam.get("status") == expect_status and eam.get("dispatch_mode") == ("AUTO" if expect_auto else "MANUAL_REVIEW")
            self.details[name] = res
            self.add(name, ok,
                     f"{eam.get('workorder_no')} status={eam.get('status')} conf={conf} "
                     f"assignee={(eam.get('assignee') or {}).get('name', '待人工')}")

    def check_scenario_c(self) -> None:
        """场景 C 复用第 6 项诊断结果，确认"缺件仍可派工 + 预警随单下发"。"""
        res = self.details.get("shortage") or {}
        eam = res.get("eam") or {}
        wo = res.get("workorder") or {}
        passed = (eam.get("status") == "DISPATCHED" and eam.get("dispatch_mode") == "AUTO"
                  and wo.get("spare_shortage_warning") is True)
        self.add("10. 场景C KM1 缺件预警派工", passed,
                 f"{eam.get('workorder_no')} status={eam.get('status')} conf={res.get('confidence', {}).get('score')} "
                 f"spares={[s['part_no'] for s in wo.get('required_spares', [])]}")

    def run(self, manager: ServiceManager) -> bool:
        """按顺序执行全部验收项。"""
        self.check_health()
        self.check_scada_probe()
        self.check_erp_contract()
        self.check_eam_schema()
        self.check_low_confidence()
        svc = FaultDiagnosisService()
        self.check_spare_shortage(svc)
        self.check_loto_block()
        self.check_scenarios(svc)
        self.check_scenario_c()
        print(f"服务来源：复用 {manager.reused or '无'}，新拉起 {[n for _, n in manager.procs]}")
        return all(p for _, p, _ in self.results)


def write_report(acc: Acceptance, started: str, cost: float) -> None:
    """把验收结果写成带时间戳的纯文本报告。"""
    passed = sum(1 for _, p, _ in acc.results if p)
    lines = [
        "工业设备故障智能诊断 Agent · 端到端验收报告",
        "=" * 86,
        f"执行时间：{started}　总耗时：{cost:.2f}s",
        f"Python：{sys.version.split()[0]}　验收脚本：测试/验收脚本/acceptance_check.py",
        "-" * 86,
        f"{'编号与验收项':<34}{'结果':<8}说明",
        "-" * 86,
    ]
    for name, ok, detail in acc.results:
        lines.append(f"{name:<34}{'PASS' if ok else 'FAIL':<8}{detail}")
    lines += [
        "-" * 86,
        f"汇总：{passed}/{len(acc.results)} 通过，失败 {len(acc.results) - passed} 项",
        "=" * 86,
    ]
    OUT_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def main() -> int:
    """入口：拉服务 → 跑验收 → 写报告 → 回收服务。"""
    started_ts = time.strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.time()
    manager = ServiceManager()
    manager.start()
    if not manager.wait_ready():
        print("服务启动失败，请检查端口 18080/18081/18082 是否被占用")
        manager.stop()
        return 2
    acc = Acceptance()
    ok = acc.run(manager)
    write_report(acc, started_ts, time.time() - t0)
    manager.stop()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
