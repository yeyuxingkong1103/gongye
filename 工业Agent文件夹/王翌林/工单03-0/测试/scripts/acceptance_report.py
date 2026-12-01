# -*- coding: utf-8 -*-
"""验收报告渲染：Markdown + 自包含 HTML 看板。"""
from __future__ import annotations

from pathlib import Path
from typing import Dict


def write_markdown(result: Dict, root: Path) -> None:
    lines = ["# 工单03-0 端到端综合验收报告", "",
             f"- 生成时间：{result['generated_at']}", f"- 场景：{result['scenario']}",
             f"- 结论：{'全部通过' if result['all_passed'] else '存在未通过项'}", "",
             "## 一、验收指标（目标 vs 实测）", "",
             "| ID | 指标 | 实测 | 目标 | 结论 |", "|---|---|---|---|---|"]
    for m in result["metrics"]:
        lines.append(f"| {m['id']} | {m['name']} | {m['actual']} | {m['target']} | {'PASS' if m['passed'] else 'FAIL'} |")
    lines += ["", "## 二、15 个业务动作", "", "| 动作 | 名称 | 执行 | 证据 |", "|---|---|---|---|"]
    for a in result["actions"]:
        lines.append(f"| {a['id']} | {a['name']} | {'YES' if a['performed'] else 'NO'} | {a['evidence']} |")
    lines += ["", "## 三、一票否决项（9 条）", "", "| 编号 | 否决项 | 结论 |", "|---|---|---|"]
    for v in result["vetoes"]:
        lines.append(f"| {v['id']} | {v['name']} | {'通过' if v['passed'] else '触发'} |")
    lines += ["", "## 四、端到端业务闭环", "",
              f"- 工单号：{result['e2e']['workorder_id']}",
              f"- 状态：{result['e2e']['status']}",
              f"- 诊断置信度：{result['e2e']['confidence']}",
              f"- Agent 交接次数：{result['e2e']['handoffs']}",
              f"- 知识飞轮：{result['e2e']['flywheel']}", "",
              "## 五、诊断准确率明细", "", "| 用例 | 查询 | 故障码 | 置信度 | 结论 |", "|---|---|---|---|---|"]
    for r in result["diagnosis_eval"]:
        lines.append(f"| {r['id']} | {r['query']} | {r['code']} | {r['confidence']} | {'PASS' if r['correct'] else 'FAIL'} |")
    (root / "测试" / "docs" / "验收报告.md").write_text("\n".join(lines), encoding="utf-8")


def write_html(result: Dict, root: Path) -> None:
    rows = "".join(
        f"<tr class='{'ok' if m['passed'] else 'bad'}'><td>{m['id']}</td><td>{m['name']}</td>"
        f"<td>{m['actual']}</td><td>{m['target']}</td><td>{'PASS' if m['passed'] else 'FAIL'}</td></tr>"
        for m in result["metrics"])
    acts = "".join(f"<li>{'✅' if a['performed'] else '❌'} <b>{a['id']}</b> {a['name']}"
                   f"<span>{a['evidence']}</span></li>" for a in result["actions"])
    veto = "".join(f"<li>{'✅' if v['passed'] else '❌'} {v['id']} {v['name']}</li>"
                   for v in result["vetoes"])
    html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>工单03-0 验收看板</title><style>
body{{font-family:'Microsoft YaHei',Arial;background:#f4f6fa;margin:0;padding:32px;color:#1f2937}}
h1{{margin:0 0 6px}} .sub{{color:#6b7280;margin-bottom:24px}}
.cards{{display:flex;gap:16px;flex-wrap:wrap;margin-bottom:24px}}
.card{{background:#fff;border-radius:12px;padding:18px 22px;box-shadow:0 2px 10px #0001;min-width:170px}}
.card .v{{font-size:26px;font-weight:700;color:{'#059669' if result['all_passed'] else '#dc2626'}}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 2px 10px #0001}}
th,td{{padding:10px 12px;text-align:left;border-bottom:1px solid #eef1f5;font-size:14px}}
th{{background:#eef2ff}} tr.ok td:last-child{{color:#059669;font-weight:700}}
tr.bad td:last-child{{color:#dc2626;font-weight:700}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:24px;margin-top:24px}}
ul{{background:#fff;border-radius:12px;padding:16px 28px;box-shadow:0 2px 10px #0001;line-height:2}}
li span{{color:#6b7280;margin-left:8px;font-size:12px}}
</style></head><body>
<h1>工单03-0 母胎智能化路径 · 综合验收看板</h1>
<div class="sub">场景：{result['scenario']}　|　生成：{result['generated_at']}</div>
<div class="cards">
<div class="card"><div>指标通过</div><div class="v">{result['metrics_passed']}/{result['metrics_total']}</div></div>
<div class="card"><div>业务动作</div><div class="v">{sum(1 for a in result['actions'] if a['performed'])}/15</div></div>
<div class="card"><div>一票否决</div><div class="v">{sum(1 for v in result['vetoes'] if v['passed'])}/9</div></div>
<div class="card"><div>工单号</div><div class="v" style="font-size:18px">{result['e2e']['workorder_id']}</div></div>
</div>
<table><thead><tr><th>ID</th><th>指标</th><th>实测</th><th>目标</th><th>结论</th></tr></thead><tbody>{rows}</tbody></table>
<div class="grid"><div><h3>15 个业务动作</h3><ul>{acts}</ul></div>
<div><h3>9 条一票否决项</h3><ul>{veto}</ul></div></div>
</body></html>"""
    (root / "测试" / "docs" / "验收看板.html").write_text(html, encoding="utf-8")
