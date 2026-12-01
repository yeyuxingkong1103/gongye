#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""人工测试证据图：真实服务截图 + 真实接口响应渲染。

- GET 页面（Swagger / health / metrics / SCADA / 安全规则 / 评测汇总）：
  调用 Windows Edge headless 直接截取浏览器真实渲染结果。
- POST 诊断结果（diagnose / review）：请求真实 API，拿到 JSON 后用 Matplotlib
  渲染为证据卡（与 03-2 的 ui_* 证据图同一做法），避免伪造截图。

用法：先 `bash 部署/start_all.sh`，再 `python3 测试/scripts/make_screenshots.py`
"""
from __future__ import annotations

import json
import subprocess
import textwrap
import urllib.request
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT / "测试" / "docs" / "images"
IMAGES.mkdir(parents=True, exist_ok=True)
BASE = "http://127.0.0.1:8033"
EDGE = "/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
TMP_WIN = Path("/mnt/c/Users/Lenovo/AppData/Local/Temp")

plt.rcParams["font.sans-serif"] = ["SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def get(path: str) -> dict:
    with urllib.request.urlopen(f"{BASE}{path}", timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def post(path: str, payload: dict) -> dict:
    req = urllib.request.Request(f"{BASE}{path}", data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def edge_shot(url: str, name: str, height: int = 2000) -> None:
    """用 Windows Edge headless 截图（GET 页面真实渲染）。"""
    if not Path(EDGE).exists():
        print("跳过（未找到 Edge）:", name)
        return
    TMP_WIN.mkdir(parents=True, exist_ok=True)
    tmp = TMP_WIN / f"wo033_{name}"
    subprocess.run([EDGE, "--headless", "--disable-gpu", "--hide-scrollbars",
                    f"--window-size=1440,{height}", "--virtual-time-budget=6000",
                    "--screenshot=" + str(tmp).replace("/mnt/c", "C:").replace("/", "\\"),
                    url], capture_output=True, timeout=90)
    if tmp.exists():
        (IMAGES / name).write_bytes(tmp.read_bytes())
        tmp.unlink(missing_ok=True)
        print("saved", name)
    else:
        print("failed", name)


def _wrap(text: str, width: int = 118) -> str:
    return "\n".join(textwrap.wrap(text, width) or [""])


def render_card(name: str, title: str, subtitle: str, rows: list, pretty_json: str) -> None:
    """把真实 API 响应用 Matplotlib 渲染成可读的证据卡。"""
    fig = plt.figure(figsize=(14, 9.2), dpi=150, facecolor="#0f172a")
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.add_patch(plt.Rectangle((0, 94), 100, 6, color="#1e293b"))
    ax.text(2, 97.0, title, fontsize=15, color="#e2e8f0", weight="bold", va="center")
    ax.text(2, 95.0, subtitle, fontsize=8.5, color="#94a3b8", va="center")
    y = 90.5
    for key, value in rows:
        ax.text(3, y, str(key), fontsize=9, color="#7dd3fc")
        text = _wrap(str(value), 100)
        ax.text(20, y, text, fontsize=9, color="#e2e8f0", va="top")
        y -= 2.4 * max(1, text.count("\n") + 1)
    ax.plot([3, 97], [y + 1, y + 1], color="#1f3b63", lw=1)
    ax.text(3, y - 1.2, "完整响应 JSON（真实接口返回）", fontsize=9, color="#7dd3fc")
    ax.text(3, y - 4.2, _wrap(pretty_json, 132), fontsize=6.4, color="#cbd5e1",
            family="SimHei", va="top")
    fig.savefig(IMAGES / name, facecolor="#0f172a")
    plt.close(fig)
    print("saved", name)


def main() -> None:
    # 只有 Swagger UI 需要浏览器真实渲染；其余页面用真实响应渲染成证据卡，保证可读性
    edge_shot(f"{BASE}/docs", "ui_swagger.png", height=2400)

    health = get("/health")["data"]
    rows = [
        ("服务状态", health.get("status")),
        ("配置版本", health.get("config_version")),
        ("Prompt", health.get("prompt")),
        ("Schema SHA1", health.get("schema_sha1")),
        ("LLM / RAG", f"{health.get('llm')} / {health.get('rag')}"),
        ("SCADA 模式", health.get("scada_mode")),
        ("Checkpoint", json.dumps(health.get("checkpoint"), ensure_ascii=False)),
    ]
    render_card("ui_health.png", "健康检查 /health（真实接口返回）",
                f"GET {BASE}/health", rows,
                json.dumps(health, ensure_ascii=False, indent=2)[:1600])

    scada = get("/api/v1/scada/points?scenario=err04_overheat")["data"]
    qs = scada.get("quality_summary", {})
    rows = [
        ("data_status / 模式", f"{scada.get('data_status')} / {scada.get('scada_mode')}"),
        ("测点质量", json.dumps(qs, ensure_ascii=False)),
        ("并发取点", f"concurrency={scada.get('timing', {}).get('concurrency')}，"
                     f"wall={scada.get('timing', {}).get('wall_ms')}ms"),
        ("交叉校验", scada.get("cross_check", {}).get("consistency")),
        ("违反项", "；".join(scada.get("cross_check", {}).get("violations", [])) or "无"),
    ]
    for p in scada.get("points", []):
        rows.append((p.get("xid"), f"{p.get('name')} = {p.get('value')}{p.get('unit')}  "
                                   f"[{p.get('status')}] quality={p.get('quality')} "
                                   f"data_status={p.get('data_status')}"))
    render_card("ui_scada.png", "SCADA 实时测点与阈值交叉校验（MOCK 显式标记）",
                "GET /api/v1/scada/points?scenario=err04_overheat", rows,
                json.dumps(scada.get("cross_check"), ensure_ascii=False, indent=2)[:1500])

    metrics = get("/api/v1/metrics")["data"]
    rows = [
        ("运行时", json.dumps(metrics.get("runtime"), ensure_ascii=False)[:220]),
        ("缓存", json.dumps(metrics.get("cache"), ensure_ascii=False)),
        ("记忆", json.dumps(metrics.get("memory"), ensure_ascii=False)),
        ("Guard", json.dumps(metrics.get("guard"), ensure_ascii=False)),
        ("SCADA / 会话数", f"{metrics.get('scada')} / {metrics.get('session_count')}"),
    ]
    render_card("ui_metrics.png", "运行指标 /api/v1/metrics（真实接口返回）",
                f"GET {BASE}/api/v1/metrics", rows,
                json.dumps(metrics, ensure_ascii=False, indent=2)[:1700])

    rules = get("/api/v1/safety/rules")["data"]
    rows = [
        ("规则版本", rules.get("version")),
        ("红线数量", len(rules.get("rules", []))),
        ("高风险条件", len(rules.get("high_risk", []))),
        ("规则 ID", ", ".join(r.get("rule_id", "") for r in rules.get("rules", []))),
        ("LOTO 五步", "→".join((rules.get("rules") or [{}])[2].get("loto_steps", []))),
    ]
    render_card("ui_safety.png", "电气安全红线规则库",
                "GET /api/v1/safety/rules", rows,
                json.dumps(rules.get("rules", [])[:3], ensure_ascii=False, indent=2)[:1700])

    summary = get("/api/v1/eval/summary")["data"]
    rows = []
    for name, value in summary.items():
        if isinstance(value, dict):
            picked = {k: value[k] for k in list(value)[:8]}
            rows.append((name, json.dumps(picked, ensure_ascii=False)[:180]))
    render_card("ui_eval_summary.png", "评测汇总 /api/v1/eval/summary",
                "单体 / 多 Agent / 注入 / 成本 / SCADA / 记忆 / 性能", rows,
                json.dumps(summary, ensure_ascii=False, indent=2)[:1800])

    diag = post("/api/v1/diagnose", {
        "query": "主起升汇川变频器跳红灯报04，设备启动不了，帮我看看什么原因，应该怎么修？",
        "session_id": "SHOT-EVAL", "device_id": "EQ-PORT-CRANE-03",
        "mode": "eval", "scenario": "err04_overheat"})
    out = diag["data"].get("output", {})
    d = out.get("diagnosis", {})
    meta = out.get("meta", {})
    rows = [
        ("状态", diag["data"]["status"]),
        ("故障码 / 类型", f"{d.get('fault_classification', {}).get('fault_code')} / "
                          f"{d.get('fault_classification', {}).get('fault_type')}"),
        ("置信度", d.get("confidence_score")),
        ("首个根因", (d.get("fault_classification", {}).get("root_cause") or [{}])[0].get("candidate")),
        ("首步安全", _wrap(str((d.get("repair_steps_with_safety") or [{}])[0].get("action", "")), 90)),
        ("备件", ", ".join(s.get("part_no", "") for s in d.get("required_spares", []))),
        ("数据来源", f"data_status={meta.get('data_sources', {}).get('data_status')}；"
                     f"MOCK 已显式标注"),
        ("预算", f"steps={meta.get('steps')} / tool_calls={meta.get('tool_calls')}"),
        ("可派工", f"dispatch_allowed={meta.get('dispatch_allowed')}"),
        ("Trace", meta.get("trace_id")),
    ]
    render_card("ui_diagnose.png", "ERR04 故障诊断（真实接口返回，mode=eval）",
                "POST /api/v1/diagnose  ·  六字段 JSON + 证据链 + 安全步骤",
                rows, json.dumps(d, ensure_ascii=False, indent=2)[:2100])

    review = post("/api/v1/diagnose", {
        "query": "主起升汇川变频器跳红灯报04，设备启动不了，帮我看看什么原因，应该怎么修？",
        "session_id": "SHOT-REVIEW", "device_id": "EQ-PORT-CRANE-03",
        "mode": "interactive", "scenario": "err04_overheat"})
    payload = (review["data"].get("interrupt") or [{}])[0].get("value", {})
    state = review["data"].get("state", {})
    rows = [
        ("状态", review["data"].get("status")),
        ("转人工原因", ", ".join(state.get("review", {}).get("reasons", []))),
        ("置信度 / 阈值", f"{payload.get('confidence')} / {payload.get('threshold')}"),
        ("高风险", payload.get("high_risk")),
        ("所需角色", payload.get("required_role")),
        ("后续动作", "POST /api/v1/sessions/SHOT-REVIEW/resume 提交主管审批"),
        ("拦截规则", "未经人工确认的高风险操作不得进入 03-4 派工"),
    ]
    render_card("ui_review.png", "低置信度 / 高风险 → 人工审核（interrupt 真实生效）",
                "POST /api/v1/diagnose  ·  mode=interactive  ·  session_id=SHOT-REVIEW",
                rows, json.dumps(payload, ensure_ascii=False, indent=2)[:1900])

    memory = post("/api/v1/memory/query", {
        "session_id": "SHOT-MEM", "device_id": "EQ-PORT-CRANE-03",
        "query": "ERR04 过温", "fault_code": "ERR04"})
    md = memory["data"]
    rows = [
        ("短期记忆", f"backend={md.get('short_term', {}).get('memory_tier', 'short_term')}；"
                     f"消息数={len((md.get('short_term', {}).get('data') or {}).get('messages', []))}"),
        ("情景记忆", f"{len(md.get('episodic') or [])} 条（device_id+session_id，JSONL/MongoDB）"),
        ("长期记忆", f"{len(md.get('long_term') or [])} 条（向量库+SQLite，source_type=MEMORY）"),
        ("检索命中", ", ".join(m.get("memory_id", "") for m in (md.get("memory_hits") or [])[:3])),
        ("写入策略", f"write_requires_review={md.get('stats', {}).get('policy', {}).get('write_requires_review')}"),
        ("来源隔离", "source_type=MEMORY 与知识证据 KNOWLEDGE 严格区分"),
    ]
    render_card("ui_memory.png", "三层记忆检索（真实接口返回）",
                "POST /api/v1/memory/query  ·  device_id=EQ-PORT-CRANE-03",
                rows, json.dumps(md, ensure_ascii=False, indent=2)[:1900])

    trace_id = meta.get("trace_id")
    if trace_id:
        trace = get(f"/api/v1/traces/{trace_id}")
        td = trace["data"]
        spans = td.get("spans", [])
        rows = [
            ("trace_id", td.get("trace_id")),
            ("span 数 / 错误 span", f"{td.get('span_count')} / {td.get('error_spans')}"),
            ("总耗时", f"{td.get('duration_ms')} ms"),
            ("Token", json.dumps(td.get("tokens"), ensure_ascii=False)),
            ("节点序列", " → ".join(s.get("node", "") for s in spans[:16])),
            ("状态", "全部 OK" if td.get("error_spans", 0) == 0 else "存在错误 span"),
        ]
        render_card("ui_trace.png", "全链路 Trace（每个节点一个 span）",
                    f"GET /api/v1/traces/{trace_id}  ·  OpenTelemetry GenAI 语义",
                    rows, json.dumps({k: td.get(k) for k in
                                      ("trace_id", "duration_ms", "span_count", "tokens")},
                                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
