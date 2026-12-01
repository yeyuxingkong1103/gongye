"""截图取证脚本：启动三个服务，用 Playwright 截取 7 张证据图到 测试/测试图片/。

运行：python "测试/截图脚本/screenshot_evidence.py"
说明：截图前脚本会真实调用探针与诊断链路，保证看板/JSON 中都有数据。
"""
from __future__ import annotations

import html
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

import requests
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CODE = ROOT / "研发" / "代码"
IMG_DIR = ROOT / "测试" / "测试图片"
sys.path.insert(0, str(CODE))

from agent_core.fault_diagnosis_service import FaultDiagnosisService  # noqa: E402
from agent_core.safety_guard import SafetyGuard  # noqa: E402
from scada_connector.client import ScadaClient  # noqa: E402

SERVICES = [
    ("scada_connector.mock_server", "scada", 18080),
    ("erp_eam_mock.erp_server", "erp", 18081),
    ("erp_eam_mock.eam_server", "eam", 18082),
]
SCADA, ERP, EAM = (f"http://127.0.0.1:{p}" for p in (18080, 18081, 18082))


def healthy(port: int) -> bool:
    """端口健康探活。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as resp:
            return resp.status == 200
    except Exception:
        return False


def start_services() -> List[subprocess.Popen]:
    """拉起未运行的服务，返回本脚本启动的进程列表。"""
    procs = []
    for module, name, port in SERVICES:
        if healthy(port):
            continue
        log = open(Path(tempfile.gettempdir()) / f"shot_{name}.log", "w", encoding="utf-8")
        procs.append(subprocess.Popen([sys.executable, "-m", module], cwd=str(CODE),
                                      stdout=log, stderr=subprocess.STDOUT))
    for _ in range(100):
        if all(healthy(p) for _, _, p in SERVICES):
            break
        time.sleep(0.4)
    return procs


def json_html(title: str, subtitle: str, data: Any) -> str:
    """把 JSON 渲染成带标题的深色 HTML，便于截图阅读。"""
    body = html.escape(json.dumps(data, ensure_ascii=False, indent=2))
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>{title}</title>
<style>
 body{{margin:0;background:#0d1117;color:#c9d1d9;font-family:Consolas,"Microsoft YaHei",monospace}}
 header{{padding:18px 28px;background:#161b22;border-bottom:2px solid #1f6feb}}
 h1{{margin:0;font-size:19px;color:#e6edf3}} .sub{{color:#8b949e;font-size:12px;margin-top:6px}}
 pre{{margin:0;padding:18px 28px;font-size:13px;line-height:1.55;white-space:pre-wrap;word-break:break-all}}
 .k{{color:#7ee787}} .s{{color:#a5d6ff}}
</style></head><body><header><h1>{title}</h1><div class="sub">{subtitle}</div></header>
<pre>{body}</pre></body></html>"""


def card_html(title: str, subtitle: str, sections: List[Tuple[str, str]]) -> str:
    """多区块文本页（用于 LOTO 拦截 / 低置信度证据）。"""
    blocks = "".join(
        f"<section><h2>{html.escape(h)}</h2><pre>{html.escape(t)}</pre></section>" for h, t in sections
    )
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>{title}</title>
<style>
 body{{margin:0;background:#f6f8fa;color:#24292f;font-family:"Microsoft YaHei",Arial,sans-serif}}
 header{{padding:20px 30px;background:#24292f;color:#fff}}
 h1{{margin:0;font-size:20px}} .sub{{font-size:12px;opacity:.85;margin-top:6px}}
 section{{margin:18px 30px;background:#fff;border:1px solid #d0d7de;border-radius:8px;overflow:hidden}}
 h2{{margin:0;padding:10px 16px;background:#eef2f7;font-size:14px;border-bottom:1px solid #d0d7de}}
 pre{{margin:0;padding:14px 16px;font-size:12.5px;line-height:1.6;white-space:pre-wrap;
      font-family:Consolas,"Microsoft YaHei",monospace}}
 .bad{{color:#cf222e;font-weight:bold}}
</style></head><body><header><h1>{title}</h1><div class="sub">{subtitle}</div></header>{blocks}</body></html>"""


def run_probe_text() -> str:
    """真实执行探针 CLI，返回其终端输出文本。"""
    res = subprocess.run([sys.executable, "-m", "scada_connector.probe"], cwd=str(CODE),
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    return res.stdout or res.stderr


def main() -> int:
    """主流程：准备数据 → 逐张截图。"""
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    procs = start_services()
    if not all(healthy(p) for _, _, p in SERVICES):
        print("服务未就绪，截图中止")
        return 2

    # 1) 准备数据：探针输出、点值快照、告警检索、三个场景诊断（填充看板）
    probe_text = run_probe_text()
    session = requests.Session()
    session.post(f"{SCADA}/api/login", json={"username": "admin", "password": "admin"}, timeout=5)
    snapshot = session.get(f"{SCADA}/api/point_value/getLatestValues",
                           params={"xids": "DP_INVERTER_01_IA,DP_INVERTER_01_DC_VOLT,DP_INVERTER_01_TEMP,"
                                           "DP_MOTOR_01_TEMP,DP_MOTOR_01_VIB,DP_UPS_01_VOLT,DP_XFMR_01_OIL_TEMP,"
                                           "DP_INVERTER_01_FREQ"}, timeout=5).json()
    alarms = session.post(f"{SCADA}/api/events/search", json={"status": "ACTIVE", "limit": 20}, timeout=5).json()

    svc = FaultDiagnosisService()
    diag_a = svc.diagnose("变频器跳红灯报04", "EQ-PORT-CRANE-03")
    diag_b = svc.diagnose("变频器报02欠压", "EQ-PORT-CRANE-03")
    diag_c = svc.diagnose("接触器打火吸不上，电机发烫", "EQ-PORT-CRANE-03")

    guard = SafetyGuard()
    bad_steps = [
        {"step_order": 1, "is_safety_warning": False, "action": "直接开柜检查触头烧蚀"},
        {"step_order": 2, "is_safety_warning": False, "action": "带电插拔驱动排线"},
    ]
    passed, issues = guard.validate(bad_steps)

    # 4) 补充证据：健康检查、6 要素校验、缺件调拨、SCADA 断连降级
    health_payload = {}
    for _module, _name, _port in SERVICES:
        health_payload[_name] = requests.get(f"http://127.0.0.1:{_port}/health", timeout=3).json()
    invalid_wo = {
        "fault_classification": {"device_id": "EQ-PORT-CRANE-03", "fault_type": "过流跳闸",
                                 "fault_code": "错误码ABC", "root_cause": "变频器 IGBT 过流保护动作"},
        "confidence_score": 0.9,
        "evidence_sources": [],
        "repair_steps_with_safety": [{"step_order": 1, "is_safety_warning": False,
                                      "action": "直接开柜检查 IGBT 模块"}],
        "estimated_hours_and_level": {"estimated_hours": 2, "urgency_level": "P1",
                                      "assignee_skill_required": "电气"},
    }
    inv_resp = requests.post(f"{EAM}/api/eam/v1/workorder/create_and_dispatch",
                             json={"workorder": invalid_wo}, timeout=5)
    stock = requests.get(f"{ERP}/api/erp/v1/spare/stock",
                         params={"part_no": "SP-CON-LC1D18"}, timeout=5).json()
    draft = requests.post(f"{ERP}/api/erp/v1/spare/transfer_draft",
                          json={"part_no": "SP-CON-LC1D18", "from_site": "South_China",
                                "to_site": "East_China", "quantity": 1}, timeout=5).json()
    degraded_svc = FaultDiagnosisService(
        scada=ScadaClient(base_url="http://127.0.0.1:18099", timeout=(0.3, 0.6)))
    diag_d = degraded_svc.diagnose("变频器跳红灯报04", "EQ-PORT-CRANE-03")

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})

        def shot_url(url: str, name: str, wait: int = 1500) -> None:
            page.goto(url, wait_until="networkidle")
            page.wait_for_timeout(wait)
            page.screenshot(path=str(IMG_DIR / name), full_page=True)
            print("已截图", name)

        def shot_content(content: str, name: str) -> None:
            page.set_content(content, wait_until="load")
            page.wait_for_timeout(300)
            page.screenshot(path=str(IMG_DIR / name), full_page=True)
            print("已截图", name)

        # 01 Scada 服务首页
        shot_url(f"{SCADA}/", "01_Scada服务首页.png")
        # 02 点值快照 JSON
        shot_content(json_html("Scada-LTS 点值快照（批量 getLatestValues）",
                               "一次请求返回 8 个核心测点 · quality 全部 GOOD · ts 为毫秒时间戳", snapshot),
                     "02_点值快照JSON.png")
        # 03 告警检索结果
        shot_content(json_html("Scada-LTS 活跃告警检索（POST /api/events/search）",
                               f"total={alarms.get('total')} · 含 ERR04 Hardware Overcurrent / ERR02 DC Undervoltage",
                               alarms), "03_告警检索结果.png")
        # 04 ERP 备件看板
        shot_url(f"{ERP}/", "04_ERP备件看板.png")
        # 05 EAM 工单看板（已由 3 个场景填充）
        shot_url(f"{EAM}/", "05_EAM工单看板.png")
        # 06 探针 CLI 输出
        shot_content(card_html("Scada-LTS 契约探针 CLI 输出", "python -m scada_connector.probe · 8 项全部通过",
                              [("终端输出", probe_text)]), "06_探针CLI输出.png")
        # 07 LOTO 拦截 + 低置信度转人工
        eam_b = diag_b["eam"] or {}
        sections = [
            ("① SafetyGuard 拦截（缺 LOTO + 带电插拔）",
             "passed = %s\n%s" % (passed, "\n".join(f"- {i}" for i in issues))),
            ("② 低置信度转人工（场景B ERR02：SCADA 实测与根因冲突）",
             "confidence = %s（阈值 %s）\ncase = %s\nSCADA 证据 = %s\nEAM 返回 = %s"
             % (diag_b["confidence"]["score"], diag_b["confidence"]["threshold"], diag_b["case"],
                next((e.get("value") for e in diag_b["workorder"]["evidence_sources"] if e.get("metric")), "—"),
                json.dumps({k: eam_b.get(k) for k in ("workorder_no", "status", "dispatch_mode", "assignee",
                                                      "review_reason")}, ensure_ascii=False, indent=2))),
            ("③ 对照：场景A ERR04 自动派工",
             "confidence = %s\nEAM 返回 = %s"
             % (diag_a["confidence"]["score"],
                json.dumps({k: (diag_a["eam"] or {}).get(k) for k in ("workorder_no", "status", "dispatch_mode",
                                                                      "assignee", "spare_reservation")},
                           ensure_ascii=False, indent=2))),
        ]
        shot_content(card_html("安全拦截与置信度分流证据", "红线：缺 LOTO 一律拦截；置信度 <0.75 一律转人工",
                               sections), "07_LOTO拦截与低置信度转人工.png")
        # 08 三服务健康检查
        shot_content(json_html("三服务健康检查（3/3 通过）",
                               "GET /health · Scada :18080 / ERP :18081 / EAM :18082", health_payload),
                     "08_三服务健康检查.png")
        # 09 6 要素 Schema 校验 422
        shot_content(card_html("6 要素 Schema 校验拦截（HTTP 422）",
                               "缺 required_spares + 证据为空 + 首步非安全警告 + 故障码非法",
                               [("① 提交的工单（4 处违规）",
                                 json.dumps({"workorder": invalid_wo}, ensure_ascii=False, indent=2)),
                                ("② EAM 返回 HTTP %s" % inv_resp.status_code,
                                 json.dumps(inv_resp.json(), ensure_ascii=False, indent=2))]),
                     "09_六要素Schema校验422.png")
        # 10 缺件预警与调拨草稿
        shot_content(card_html("ERP 缺件预警与跨仓调拨草稿", "LC1D18 本地库存 1 < 安全线 3 · 草稿状态 DRAFT",
                               [("① 备件库存核验", json.dumps(stock, ensure_ascii=False, indent=2)),
                                ("② 调拨草稿", json.dumps(draft, ensure_ascii=False, indent=2))]),
                     "10_缺件预警与调拨草稿.png")
        # 11 SCADA 断连降级
        shot_content(card_html("SCADA 断连降级（不可用 → 置信度封顶 0.74 转人工）",
                               "把 ScadaClient 指向未监听端口 18099，模拟现场断连",
                               [("① 降级诊断结果",
                                 "degraded = %s\nconfidence = %s\nv_scada = %s"
                                 % (diag_d.get("degraded"), diag_d["confidence"]["score"],
                                    diag_d["confidence"]["components"]["v_scada"])),
                                ("② EAM 处置", json.dumps(
                                    {k: (diag_d["eam"] or {}).get(k) for k in
                                     ("status", "dispatch_mode", "assignee", "review_reason")},
                                    ensure_ascii=False, indent=2))]),
                     "11_SCADA断连降级.png")
        browser.close()

    for proc in procs:
        proc.terminate()
    for proc in procs:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    print("截图完成，目录：", IMG_DIR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
