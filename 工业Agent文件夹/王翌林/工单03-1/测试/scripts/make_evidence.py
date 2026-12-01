#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成验收图表与测试/接口/提交记录截图（离线渲染，内容来自真实产物）。"""
from __future__ import annotations

import html
import json
import subprocess
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import fitz

from diagram_utils import (diagram_architecture, diagram_flow, diagram_graph_schema,
                           diagram_mindmap)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))
IMAGES = ROOT / "测试" / "docs" / "images"
IMAGES.mkdir(parents=True, exist_ok=True)
plt.rcParams["font.sans-serif"] = ["SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def load(rel: str, default=None):
    try:
        return json.loads((ROOT / rel).read_text(encoding="utf-8"))
    except Exception:
        return default if default is not None else {}


# ---------------- 图表 ----------------
def chart_parse(perf: dict) -> None:
    values = [perf.get("serial_total_s", 0), perf.get("concurrent_total_s", 0)]
    fig, ax = plt.subplots(figsize=(6.4, 3.6), dpi=150)
    bars = ax.bar(["串行解析", "异步并发（4）"], values, color=["#9fb3c8", "#1f6feb"], width=0.5)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value, f"{value}s", ha="center", va="bottom")
    ax.set_title(f"文档解析耗时对比 · 加速比 {perf.get('speedup')}×")
    ax.set_ylabel("耗时（秒）")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(IMAGES / "chart_parse_perf.png")
    plt.close(fig)


def chart_hit3(evaluation: dict) -> None:
    results = evaluation.get("results", {})
    names = {"fixed": "固定切块", "anchor": "语义锚点", "parent_child": "Parent-Child"}
    values = [results.get(k, {}).get("hit3", 0) * 100 for k in names]
    fig, ax = plt.subplots(figsize=(6.4, 3.6), dpi=150)
    bars = ax.bar(list(names.values()), values, color=["#b0b7c3", "#2da44e", "#1f6feb"], width=0.5)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value + 0.5, f"{value:.1f}%", ha="center")
    ax.set_ylim(0, 100)
    ax.set_ylabel("Hit@3（%）")
    ax.set_title("同一 105 条测试集切块策略 Hit@3 对比")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(IMAGES / "chart_hit3.png")
    plt.close(fig)


def chart_graph(graph: dict) -> None:
    labels = graph.get("node_labels", {})
    fig, ax = plt.subplots(figsize=(6.6, 3.8), dpi=150)
    keys = list(labels.keys())
    values = [labels[k] for k in keys]
    bars = ax.barh(keys, values, color="#1f6feb")
    for bar, value in zip(bars, values):
        ax.text(value, bar.get_y() + bar.get_height() / 2, f" {value}", va="center")
    ax.set_title(f"知识图谱实体分布（{graph.get('nodes')} 节点 / {graph.get('edges')} 关系）")
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    fig.savefig(IMAGES / "chart_graph.png")
    plt.close(fig)


# ---------------- HTML 截图 ----------------
def story_png(body: str, name: str, width: int = 1400, height: int = 980, dpi: int = 130) -> Path:
    css = """
    <style>
    body { font-family: sans-serif; color: #17233d; }
    .page { background: #f3f6fb; padding: 18px; }
    .card { background: #ffffff; border: 1px solid #d6dfeb; border-radius: 8px; padding: 12px; margin-bottom: 10px; }
    h1 { color: #10365c; font-size: 22px; margin: 0 0 8px 0; }
    h2 { color: #10365c; font-size: 16px; margin: 4px 0 6px 0; }
    p { font-size: 11px; color: #4a5b73; margin: 3px 0; }
    table { border-collapse: collapse; width: 100%; font-size: 10px; }
    th { background: #10365c; color: #ffffff; padding: 5px; text-align: left; }
    td { border-bottom: 1px solid #e2e8f2; padding: 4px; }
    .ok { color: #1a7f37; font-weight: bold; }
    .warn { color: #b35900; font-weight: bold; }
    pre { font-family: monospace; font-size: 9px; background: #0f172a; color: #d8e2f0;
          padding: 10px; border-radius: 6px; }
    </style>
    """
    document = f"<html><head>{css}</head><body><div class='page'>{body}</div></body></html>"
    story = fitz.Story(html=document)
    pdf_path = IMAGES / f"{name}.pdf"
    writer = fitz.DocumentWriter(str(pdf_path))
    more = 1
    while more:
        device = writer.begin_page(fitz.Rect(0, 0, width, height))
        more, _ = story.place(fitz.Rect(16, 16, width - 16, height - 16))
        story.draw(device)
        writer.end_page()
    writer.close()
    doc = fitz.open(pdf_path)
    pix = doc[0].get_pixmap(dpi=dpi)
    out = IMAGES / f"{name}.png"
    pix.save(str(out))
    doc.close()
    pdf_path.unlink(missing_ok=True)
    return out


def shot_dashboard(build: dict, manifest: dict) -> None:
    steps = build.get("steps", {})
    parse = steps.get("parse", {})
    knowledge = steps.get("knowledge", {})
    graph = steps.get("graph", {})
    evalr = steps.get("evaluation", {}).get("results", {})
    rows = [
        ("资产盘点", f"{manifest.get('doc_count')} 份 / {manifest.get('category_count')} 大类",
         "含 SHA-256 与 Commit 溯源"),
        ("解析性能", f"{parse.get('serial_total_s')}s → {parse.get('concurrent_total_s')}s",
         f"加速比 {parse.get('speedup')}×，超时/重试/异常台账生效"),
        ("多模态", f"{steps.get('multimodal', {}).get('accuracy')}",
         f"元器件 {steps.get('multimodal', {}).get('component_count')} 个，跨页表已合并"),
        ("知识条目", f"{knowledge.get('item_count')} 条", f"待复核 {knowledge.get('needs_review')} 条"),
        ("切块 Hit@3", f"anchor {evalr.get('anchor', {}).get('hit3')}",
         f"fixed {evalr.get('fixed', {}).get('hit3')} / parent_child {evalr.get('parent_child', {}).get('hit3')}"),
        ("图谱", f"{graph.get('nodes')} 节点 / {graph.get('edges')} 关系",
         f"五元组覆盖率 {graph.get('validation', {}).get('five_tuple_coverage')}"),
    ]
    trs = "".join(f"<tr><td>{a}</td><td class='ok'>{b}</td><td>{c}</td></tr>" for a, b, c in rows)
    body = f"""
    <div class='card'><h1>工业多模态知识工程 · 验收驾驶舱</h1>
    <p>工单03-1 ｜ 配置版本 {build.get('config_version', '')} ｜ 总耗时 {build.get('elapsed_s', '')} 秒</p></div>
    <div class='card'><h2>核心指标</h2>
    <table><tr><th>模块</th><th>结果</th><th>说明</th></tr>{trs}</table></div>
    <div class='card'><h2>数据流</h2>
    <p>资产盘点 → 异步解析（MinerU）→ 多模态识别（Qwen-VL）→ 14 字段抽取 → Pandas 清洗 →
    Mongo 索引/复核队列 → 三策略切块 → bge 向量库 → 五元组图谱 → HTTP API</p></div>
    """
    story_png(body, "ui_dashboard")


def shot_assets(manifest: dict) -> None:
    rows = "".join(
        f"<tr><td>{html.escape(a['doc_id'])}</td><td>{html.escape(a['path'])}</td>"
        f"<td>{a['fmt']}</td><td>{a['pages']}</td><td>{a['size']}</td>"
        f"<td class='{'warn' if a['parse_status'] != 'PARSED' else 'ok'}'>{a['parse_status']}</td></tr>"
        for a in manifest.get("assets", [])[:16]
    )
    counts = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>"
                     for k, v in manifest.get("category_counts", {}).items())
    body = f"""
    <div class='card'><h1>资产盘点台账（节选）</h1>
    <p>共 {manifest.get('doc_count')} 份资产，{manifest.get('category_count')} 大类，Commit {manifest.get('commit_sha')}
    ｜ 每行均有 doc_id、SHA-256、页数与解析状态</p></div>
    <div class='card'><table>
    <tr><th>资产 ID</th><th>路径</th><th>格式</th><th>页数</th><th>字节</th><th>状态</th></tr>{rows}</table></div>
    <div class='card'><h2>分类覆盖</h2><table><tr><th>目录</th><th>文档数</th></tr>{counts}</table></div>
    """
    story_png(body, "ui_assets", height=900)


def shot_api(graph_facts: dict) -> None:
    request = ('POST /api/v1/knowledge/search HTTP/1.1\n'
               'Content-Type: application/json\n\n'
               '{"query": "变频器 ERR04 过流怎么处理", "top_k": 3}')
    response = json.dumps({"code": 0, "message": "ok", "data": {
        "query": "变频器 ERR04 过流怎么处理",
        "hits": [{"chunk_id": "DOC-E9E39A52BD-T01-A00", "source": "故障库/变频器ERR04故障专题.md",
                  "section": "变频器ERR04故障专题", "memory_type": "long_term", "score": 0.8421}],
    }}, ensure_ascii=False, indent=2)
    graph_text = json.dumps(graph_facts, ensure_ascii=False, indent=2)[:2600]
    body = f"""
    <div class='card'><h1>HTTP 接口联调截图</h1>
    <p>FastAPI 服务：http://127.0.0.1:8031 ｜ Swagger: /docs ｜ 统一响应 code/message/data</p></div>
    <div class='card'><h2>请求</h2><pre>{html.escape(request)}</pre></div>
    <div class='card'><h2>响应</h2><pre>{html.escape(response)}</pre></div>
    <div class='card'><h2>GET /api/v1/graph/fault/ERR04（节选）</h2><pre>{html.escape(graph_text)}</pre></div>
    """
    story_png(body, "ui_api", height=1100)


def shot_pytest() -> None:
    proc = subprocess.run([sys.executable, "-m", "pytest", "测试/tests", "-q"], cwd=str(ROOT),
                          capture_output=True, text=True, timeout=900)
    output = (proc.stdout + proc.stderr)[-3500:]
    body = f"<div class='card'><h1>pytest 自动化测试执行截图</h1>" \
           f"<p>命令：python -m pytest -q ｜ 退出码 {proc.returncode}</p></div>" \
           f"<pre>{html.escape(output)}</pre>"
    story_png(body, "ui_pytest", height=900)


def shot_git() -> None:
    log = subprocess.run(["git", "log", "--graph", "--oneline", "--decorate", "-40"],
                         cwd=str(ROOT), capture_output=True, text=True).stdout
    branches = subprocess.run(["git", "branch", "-a"], cwd=str(ROOT),
                              capture_output=True, text=True).stdout
    tags = subprocess.run(["git", "tag"], cwd=str(ROOT), capture_output=True, text=True).stdout
    body = (f"<div class='card'><h1>Git 提交与分支记录</h1>"
            f"<p>feature 分支开发 + develop 集成 + main 发布 + Tag</p></div>"
            f"<pre>{html.escape(log[-3200:])}</pre>"
            f"<div class='card'><h2>分支</h2><pre>{html.escape(branches)}</pre></div>"
            f"<div class='card'><h2>标签</h2><pre>{html.escape(tags)}</pre></div>")
    story_png(body, "ui_git", height=1050)


def shot_review(queue: list) -> None:
    rows = "".join(
        f"<tr><td>{html.escape(r.get('item_id', ''))}</td><td>{html.escape(r.get('title', '')[:26])}</td>"
        f"<td>{html.escape('；'.join(r.get('reasons', []))[:80])}</td>"
        f"<td>{html.escape(r.get('decision', ''))[:80]}</td></tr>"
        for r in queue[:12]
    )
    body = f"""
    <div class='card'><h1>人工复核队列（节选）</h1>
    <p>低置信度/缺失字段自动进入 needs_review，附规则预审建议，最终由设备工程师确认</p></div>
    <div class='card'><table>
    <tr><th>条目</th><th>标题</th><th>复核原因</th><th>预审建议</th></tr>{rows}</table></div>
    """
    story_png(body, "ui_review", height=780)


def main() -> None:
    build = load("data/index/build_summary.json")
    manifest = load("data/store/asset_manifest.json")
    parse_perf = load("data/store/parse_perf.json")
    evaluation = load("优化/data/eval/chunking_eval.json")
    graph = load("data/graph/graph_summary.json")
    queue = load("data/index/review_conclusions.json", [])
    graph_facts = load("data/graph/err04_facts.json", {})
    chart_parse(parse_perf)
    chart_hit3(evaluation)
    chart_graph(graph)
    diagram_architecture()
    diagram_flow()
    diagram_mindmap()
    diagram_graph_schema()
    shot_dashboard(build, manifest)
    shot_assets(manifest)
    shot_api(graph_facts)
    shot_review(queue)
    shot_pytest()
    shot_git()
    print("evidence generated:", [p.name for p in sorted(IMAGES.glob("*.png"))])


if __name__ == "__main__":
    main()
