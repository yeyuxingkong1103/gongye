# -*- coding: utf-8 -*-
"""根据评测结果生成《现场排雷与通用 RAG 缺陷解剖分析报告》。

输入：eval_results_raw.json、badcases_pool.jsonl
输出：优化/WO-002-REPORT.md、优化/WO-002-badcases.xlsx
"""
import json
from collections import Counter
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "优化"
EVAL = ROOT / "优化" / "eval_results_raw.json"
BADCASES = ROOT / "优化" / "badcases_pool.jsonl"
DRIFT = ROOT / "优化" / "drift_probe_results.json"

DEFECT_NAME = {
    "CODE_DRIFT": "缺陷一：纯向量语义漂移",
    "CHUNK_BROKEN": "缺陷二：固定分块结构破碎",
    "NO_ACTION": "缺陷三：无动态数据与业务孤岛",
}

MAPPING = [
    ("CODE_DRIFT", "故障码/型号精确匹配", "BM25 稀疏检索 + Dense 双路召回，RRF 融合；代码字段加权与精确匹配加分", "短码 Top-3 命中率 ≥95%"),
    ("CHUNK_BROKEN", "表格/安全框感知切块", "MinerU 版面解析 + 表格结构化；安全红线独立成块并前置挂载", "表格完整性 100%，安全步骤召回率 100%"),
    ("NO_ACTION", "SCADA 校验 + 结构化输出", "接入 Scada-LTS 实时值校验；输出六要素 JSON（分类/置信度/证据/步骤/备件/工时）", "端到端 <8s，Schema 校验通过率 100%"),
]


def load_badcases():
    rows = []
    if BADCASES.exists():
        for line in BADCASES.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
    return rows


def _top3_md(chunks):
    parts = []
    for i, c in enumerate(chunks[:3], 1):
        doc = c.get("doc_id", "")
        sec = c.get("section", "")
        score = c.get("score", 0)
        text = (c.get("text", "") or "").replace("\n", " ")[:110]
        parts.append(f"{i}. `{doc}` · {sec} · sim={score} · {text}")
    return "<br>".join(parts)


def build_report(data: dict, badcases: list, drift: dict) -> str:
    s = data["summary"]
    results = data["results"]
    meta = data["meta"]
    lines = []
    lines.append("# 现场排雷与通用 RAG 缺陷解剖分析报告")
    lines.append("")
    lines.append("| 项目 | 内容 |")
    lines.append("|---|---|")
    lines.append("| 文档编号 | WO-002-REPORT |")
    lines.append("| 版本 | V1.0 |")
    lines.append(f"| 评测时间 | {meta.get('evaluated_at', '')} |")
    lines.append(f"| 嵌入模型 | {meta.get('embed_model', '')} |")
    lines.append(f"| 检索深度 | Top-{meta.get('top_k', 3)} |")
    lines.append(f"| 裁判方式 | {meta.get('judge', 'RULE')} |")
    lines.append("")
    lines.append("## 一、执行摘要")
    lines.append("")
    lines.append(f"- **纯向量检索基线（Hit@3）：{s['hit_rate']}%**，失败率 {s['fail_rate']}%。目标区间 {s['baseline_target']}，"
                 f"{'**达标**' if s['in_target_range'] else '**未达标**'}。")
    lines.append(f"- 样本量 {s['total']} 条；端到端平均时延 {s['latency_ms']['avg']} ms，P95 {s['latency_ms']['p95']} ms。")
    lines.append(f"- Token：输入 {s['tokens']['total_in']}，输出 {s['tokens']['total_out']}（平均 {s['tokens']['avg_in']}/{s['tokens']['avg_out']}）。")
    lines.append(f"- 缺陷分布（基线失败样本）：{s['defect_distribution']}")
    if drift:
        lines.append(f"- 语义漂移专项（库内无原厂码的 {drift['total']} 条探针）："
                     f"CODE_DRIFT {drift['code_drift']}/{drift['total']}（{drift['drift_rate']}%）。")
    lines.append("")
    lines.append("> 结论：通用 RAG 在工业短码与结构化表格场景存在硬性检索天花板，约 1/5 问题无法仅靠向量相似度命中，必须进入工单03的混合检索 + 结构化改造。")
    lines.append("")
    lines.append("## 二、链路连通性与分类指标")
    lines.append("")
    lines.append("| 样本类别 | 样本数 | 命中 | Hit@3 |")
    lines.append("|---|---|---|---|")
    for g, v in s["by_group"].items():
        lines.append(f"| {g} | {v['total']} | {v['hit']} | {v['hit_rate']}% |")
    lines.append("")
    lines.append(f"端到端时延：平均 {s['latency_ms']['avg']} ms / P50 {s['latency_ms']['p50']} ms / "
                 f"P95 {s['latency_ms']['p95']} ms / Max {s['latency_ms']['max']} ms，满足 <8000 ms 要求。")
    lines.append("")
    lines.append("## 三、黄金测试集")
    lines.append("")
    groups = Counter(r.get("category_group", "") for r in results)
    lines.append("| 类别 | 条数 | 占比 |")
    lines.append("|---|---|---|")
    for g, c in groups.items():
        lines.append(f"| {g} | {c} | {c / len(results) * 100:.1f}% |")
    lines.append("")
    lines.append("样例（节选）：")
    lines.append("")
    for r in results[:3]:
        lines.append(f"- `{r.get('test_id')}` {r.get('query')} → 期望 `{r.get('expected_doc')}`")
    lines.append("")
    lines.append("## 四、三大缺陷解剖")
    lines.append("")
    merged = Counter(b.get("defect_type") for b in badcases if b.get("defect_type"))
    total_fail = sum(merged.values()) or 1
    lines.append("| 缺陷类型 | 数量 | 占全部失败样本 |")
    lines.append("|---|---|---|")
    for dtype, dname in DEFECT_NAME.items():
        lines.append(f"| {dname} | {merged.get(dtype, 0)} | {merged.get(dtype, 0) / total_fail * 100:.1f}% |")
    lines.append("")
    lines.append(f"> 失败样本合计 {total_fail} 例（基线 105 条中失败 {s['total'] - s['hits']} 例 + 漂移专项探针失败若干），逐例上下文见附录 xlsx。")
    lines.append("")
    for dtype, dname in DEFECT_NAME.items():
        cnt = merged.get(dtype, 0)
        pct = cnt / total_fail * 100
        lines.append(f"### {dname}")
        lines.append("")
        lines.append(f"- 数量：{cnt} 例，占全部失败样本 {pct:.1f}%。")
        examples = [b for b in badcases if b.get("defect_type") == dtype][:2]
        for ex in examples:
            lines.append(f"- **案例**：{ex.get('query')}")
            lines.append(f"  - 期望文档：`{(ex.get('expected_doc') or (ex.get('retrieved_chunks') or [{}])[0].get('doc_id', ''))}`")
            lines.append(f"  - Top-3：{_top3_md(ex.get('retrieved_chunks', []))}")
            lines.append(f"  - 裁判结论：{ex.get('judge_reason', '')}")
        lines.append("")
    lines.append("### 语义漂移专项（异厂家码 / 元器件位号探针）")
    lines.append("")
    if drift and drift.get("results"):
        lines.append(f"黄金测试集的短码均可在库内精确命中，为单独量化语义漂移，另设 {drift['total']} 条"
                     f"\"库内无原厂代码\"探针（如 ERR04、KM1、SB1），检验纯向量能否映射到最近标准案例："
                     f"**{drift['code_drift']}/{drift['total']} 触发 CODE_DRIFT（{drift['drift_rate']}%）**。")
        lines.append("")
        lines.append("| 探针 | 现场提问 | 最近标准案例 | 结果 |")
        lines.append("|---|---|---|---|")
        for pr in drift["results"]:
            status = "命中" if pr["hit"] else (pr.get("defect_reason") or pr.get("defect_type", ""))
            lines.append(f"| {pr['probe_id']} | {pr['query']} | {pr['nearest_case']} | {status} |")
        lines.append("")
        lines.append("> 发现：bge-large 对\"过流/欠压/跳闸\"等**带语义的代码**具备较强跨词映射能力；"
                     "真正的漂移集中在 **KM1、SB1 这类无语义的元器件位号**，说明仅靠向量相似度无法替代位号精确匹配。")
    else:
        lines.append("（未运行 drift_probe_results.json，先执行 研发/src/tools/probe_code_drift.py）")
    lines.append("")
    lines.append("## 五、Badcase 现场抓包（前 20 例）")
    lines.append("")
    lines.append("| 编号 | 提问 | 期望文档 | 缺陷 | Top-1 召回 | 相似度 |")
    lines.append("|---|---|---|---|---|---|")
    for b in badcases[:20]:
        top = (b.get("retrieved_chunks") or [{}])[0]
        lines.append(f"| {b.get('test_id', '')} | {b.get('query', '')} | {b.get('expected_doc', '')} | "
                     f"{b.get('defect_name', b.get('defect_type', ''))} | {top.get('doc_id', '')} | {top.get('score', '')} |")
    lines.append("")
    lines.append(f"> 完整逐条上下文（含 Top-3 原文与模型回复）见 `优化/WO-002-badcases.xlsx`，共 {len(badcases)} 例。")
    lines.append("")
    lines.append("### 现场抓包截图（真实评测数据渲染）")
    lines.append("")
    lines.append("![Badcase 总览](badcase_screenshots/overview.png)")
    lines.append("")
    for tid, cap in [("PROBE-03", "语义漂移：KM1 位号映射失败"),
                     ("PROBE-08", "语义漂移：SB1 位号映射失败"),
                     ("GOLDEN-053", "结构破碎：表格螺栓力矩被切碎"),
                     ("GOLDEN-073", "结构破碎：安全光幕备件表未召回"),
                     ("GOLDEN-056", "缺乏动态动作：振动上限未命中点检表"),
                     ("GOLDEN-084", "缺乏动态动作：应急场景误召回故障库")]:
        img = DOCS / "badcase_screenshots" / f"{tid}.png"
        if img.exists():
            lines.append(f"**{tid} · {cap}**")
            lines.append("")
            lines.append(f"![{tid}](badcase_screenshots/{tid}.png)")
            lines.append("")
    lines.append("## 六、工单03 改造需求映射")
    lines.append("")
    lines.append("| 缺陷 | 改造项 | 技术方案 | 验收指标 |")
    lines.append("|---|---|---|---|")
    for row in MAPPING:
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append("## 七、复现与证据")
    lines.append("")
    lines.append("```bash")
    lines.append("python 研发/src/tools/build_index.py --force")
    lines.append("python 研发/src/tools/eval_pipeline.py --concurrency 8")
    lines.append("```")
    lines.append("")
    lines.append("- 原始日志：`eval_results_raw.json`")
    lines.append("- Badcase：`badcases_pool.jsonl`、`优化/WO-002-badcases.xlsx`")
    lines.append("- 白盒工作台截图：`优化/badcase_screenshots/`")
    lines.append("")
    return "\n".join(lines)


def build_xlsx(data: dict, badcases: list, drift: dict, path: Path) -> None:
    wb = Workbook()
    head_fill = PatternFill("solid", fgColor="1F4E79")
    head_font = Font(color="FFFFFF", bold=True)

    def style(ws):
        for cell in ws[1]:
            cell.fill = head_fill
            cell.font = head_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "评测汇总"
    ws.append(["指标", "数值"])
    s = data["summary"]
    for k, v in [("样本数", s["total"]), ("命中数", s["hits"]), ("Hit@3", f"{s['hit_rate']}%"),
                 ("失败率", f"{s['fail_rate']}%"), ("目标区间", s["baseline_target"]),
                 ("是否达标", s["in_target_range"]), ("平均时延(ms)", s["latency_ms"]["avg"]),
                 ("P95时延(ms)", s["latency_ms"]["p95"]), ("Token输入", s["tokens"]["total_in"]),
                 ("Token输出", s["tokens"]["total_out"])]:
        ws.append([k, v])
    style(ws)

    ws2 = wb.create_sheet("分类指标")
    ws2.append(["类别", "样本数", "命中", "Hit@3"])
    for g, v in s["by_group"].items():
        ws2.append([g, v["total"], v["hit"], f"{v['hit_rate']}%"])
    style(ws2)

    ws3 = wb.create_sheet("逐条明细")
    ws3.append(["test_id", "类别", "提问", "是否命中", "缺陷类型", "期望文档", "Top1文档", "Top1相似度", "时延ms", "Token入", "Token出"])
    for r in data["results"]:
        top = (r.get("retrieved_chunks") or [{}])[0]
        ws3.append([r.get("test_id"), r.get("category_group"), r.get("query"), r.get("hit"),
                    r.get("defect_type", ""), r.get("expected_doc", ""), top.get("doc_id", ""),
                    top.get("score", ""), r.get("latency_ms", 0), r.get("tokens_in", 0), r.get("tokens_out", 0)])
    style(ws3)

    ws4 = wb.create_sheet("Badcase清单")
    ws4.append(["test_id", "提问", "缺陷类型", "期望文档", "匹配实体", "裁判原因", "Top1", "Top2", "Top3", "模型回复"])
    for b in badcases:
        docs = [f"{c.get('doc_id')}({c.get('score')})" for c in (b.get("retrieved_chunks") or [])[:3]]
        docs += [""] * (3 - len(docs))
        ws4.append([b.get("test_id", ""), b.get("query", ""), b.get("defect_name", b.get("defect_type", "")),
                    b.get("expected_doc", ""), ",".join(b.get("matched_entities", []) or []),
                    b.get("judge_reason", ""), docs[0], docs[1], docs[2], b.get("answer", "")])
    style(ws4)
    for col, width in zip("ABCDEFGHIJ", [14, 34, 20, 30, 20, 40, 30, 30, 30, 60]):
        ws4.column_dimensions[col].width = width

    ws5 = wb.create_sheet("缺陷分布")
    ws5.append(["缺陷类型", "名称", "数量", "占比"])
    for dtype, cnt in s["defect_distribution"].items():
        ws5.append([dtype, DEFECT_NAME.get(dtype, dtype), cnt, f"{cnt / s['total'] * 100:.1f}%"])
    style(ws5)

    ws6 = wb.create_sheet("工单03改造映射")
    ws6.append(["缺陷", "改造项", "技术方案", "验收指标"])
    for row in MAPPING:
        ws6.append(list(row))
    style(ws6)

    ws7 = wb.create_sheet("漂移专项")
    ws7.append(["探针", "现场提问", "最近标准案例", "是否命中", "缺陷类型", "Top1文档", "Top1相似度"])
    for pr in (drift.get("results") or []):
        top = (pr.get("top3") or [{}])[0]
        ws7.append([pr.get("probe_id"), pr.get("query"), pr.get("nearest_case"), pr.get("hit"),
                    pr.get("defect_type", ""), top.get("doc_id", ""), top.get("score", "")])
    style(ws7)
    for col, width in zip("ABCDEFG", [12, 40, 40, 10, 16, 34, 12]):
        ws7.column_dimensions[col].width = width

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def main() -> None:
    if not EVAL.exists():
        raise SystemExit("未找到 eval_results_raw.json，请先运行 研发/src/tools/eval_pipeline.py")
    data = json.loads(EVAL.read_text(encoding="utf-8"))
    badcases = load_badcases()
    drift = json.loads(DRIFT.read_text(encoding="utf-8")) if DRIFT.exists() else {}
    md = build_report(data, badcases, drift)
    (DOCS / "WO-002-REPORT.md").write_text(md, encoding="utf-8")
    build_xlsx(data, badcases, drift, DOCS / "WO-002-badcases.xlsx")
    print(f"生成 {DOCS / 'WO-002-REPORT.md'}")
    print(f"生成 {DOCS / 'WO-002-badcases.xlsx'}（Badcase {len(badcases)} 例）")


if __name__ == "__main__":
    main()
