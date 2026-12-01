#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""验收图表与截图（全部内容来自真实产物：评测 JSON、Trace、pytest、git）。"""
from __future__ import annotations

import html
import json
import subprocess
import sys
from pathlib import Path

import fitz
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from diagram_utils import build_all as build_diagrams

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
        return {} if default is None else default


# ---------------- 图表 ----------------
def chart_hit3(comp: dict) -> None:
    names = ["Dense-only 基线", "混合检索", "图谱增强"]
    values = [comp.get("baseline_hit3", 0) * 100, comp.get("hybrid_hit3", 0) * 100,
              comp.get("graphrag_hit3", 0) * 100]
    fig, ax = plt.subplots(figsize=(7, 3.9), dpi=150)
    bars = ax.bar(names, values, color=["#b0b7c3", "#1f6feb", "#6d28d9"], width=0.5)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value + 0.8, f"{value:.2f}%", ha="center")
    ax.axhline(91.7, color="#b91c1c", linestyle="--", linewidth=1.2)
    ax.text(2.35, 92.3, "验收线 91.7%", color="#b91c1c", fontsize=9)
    ax.set_ylim(0, 100)
    ax.set_ylabel("Hit@3（%）")
    ax.set_title("同一 105 条 Golden Set · Top-3 命中率")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(IMAGES / "chart_hit3.png")
    plt.close(fig)


def chart_cost(comp: dict) -> None:
    exp = comp.get("cache_experiment", {})
    cold_tokens = exp.get("cold_tokens", 0)
    warm_tokens = exp.get("warm_tokens", 0)
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 3.8), dpi=150)
    axes[0].bar(["无缓存", "有缓存（热）"], [cold_tokens, warm_tokens],
                color=["#b0b7c3", "#166534"], width=0.45)
    for i, value in enumerate([cold_tokens, warm_tokens]):
        axes[0].text(i, value, f"{value}", ha="center", va="bottom", fontsize=9)
    axes[0].set_title(f"Token 总量（降幅 {exp.get('token_reduction', 0) * 100:.1f}%）")
    axes[0].grid(axis="y", alpha=0.3)
    axes[1].bar(["无缓存 P50", "无缓存 P95", "有缓存 P50", "有缓存 P95"],
                [exp.get("cold_p50_ms", 0), exp.get("cold_p95_ms", 0),
                 exp.get("warm_p50_ms", 0), exp.get("warm_p95_ms", 0)],
                color=["#9fb3c8", "#9fb3c8", "#2da44e", "#2da44e"], width=0.5)
    axes[1].set_title("时延对比（ms）")
    axes[1].grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(IMAGES / "chart_cost.png")
    plt.close(fig)


def chart_latency(comp: dict) -> None:
    labels = ["Dense-only", "Hybrid", "GraphRAG"]
    keys = ["baseline", "hybrid", "graphrag"]
    p50 = [comp.get(f"{k}_p50_ms", 0) for k in keys]
    p95 = [comp.get(f"{k}_p95_ms", 0) for k in keys]
    x = range(len(labels))
    fig, ax = plt.subplots(figsize=(7.2, 3.8), dpi=150)
    ax.bar([i - 0.18 for i in x], p50, width=0.34, label="P50", color="#1f6feb")
    ax.bar([i + 0.18 for i in x], p95, width=0.34, label="P95", color="#93c5fd")
    for i, (a, b) in enumerate(zip(p50, p95)):
        ax.text(i - 0.18, a, f"{a:.0f}", ha="center", va="bottom", fontsize=8)
        ax.text(i + 0.18, b, f"{b:.0f}", ha="center", va="bottom", fontsize=8)
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylabel("毫秒")
    ax.set_title("单次检索时延（CPU，含精排）")
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(IMAGES / "chart_latency.png")
    plt.close(fig)


# ---------------- HTML 截图 ----------------
CSS = """
<style>
body { font-family: "Noto Sans CJK SC", sans-serif; background: #eef2f7; margin: 0; }
.page { padding: 14px; }
.card { background: #ffffff; border-radius: 10px; padding: 12px 16px; margin-bottom: 10px;
        border: 1px solid #dbe3ee; }
h1 { font-size: 19px; color: #10365c; margin: 4px 0; }
h2 { font-size: 13px; color: #10365c; margin: 6px 0; }
p { font-size: 10.5px; color: #45556c; margin: 3px 0; }
table { border-collapse: collapse; width: 100%; font-size: 9.5px; }
th { background: #10365c; color: #fff; padding: 5px; text-align: left; }
td { border-bottom: 1px solid #e4eaf3; padding: 4px; color: #1f2937; }
.ok { color: #15803d; font-weight: bold; }
.warn { color: #b45309; font-weight: bold; }
pre { font-family: monospace; font-size: 8.5px; background: #0f172a; color: #d8e2f0;
      padding: 9px; border-radius: 6px; white-space: pre-wrap; }
</style>
"""


def story_png(body: str, name: str, width: float = 1000, height: float = 760, dpi: int = 130):
    document = f"<html><head>{CSS}</head><body><div class='page'>{body}</div></body></html>"
    story = fitz.Story(html=document)
    pdf_path = IMAGES / f"{name}.pdf"
    writer = fitz.DocumentWriter(str(pdf_path))
    more = 1
    while more:
        device = writer.begin_page(fitz.Rect(0, 0, width, height))
        more, _ = story.place(fitz.Rect(14, 14, width - 14, height - 14))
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


def shot_dashboard(comp: dict, build: dict) -> None:
    exp = comp.get("cache_experiment", {})
    badcase_total = build.get("badcase")
    if not badcase_total:
        badcase_total = load("优化/data/eval/badcase_report.json").get("repaired", 0)
    rows = [
        ("Golden Set", f"{comp.get('golden_count', 105)} 条", "三类问题：精确短码 / 多表参数 / 高危应急"),
        ("基线 Hit@3", f"{comp.get('baseline_hit3', 0):.2%}", "工单02 Dense-only Top-3 复测"),
        ("混合检索 Hit@3", f"<span class='ok'>{comp.get('hybrid_hit3', 0):.2%}</span>",
         f"MRR {comp.get('hybrid_mrr', 0):.3f}，验收线 91.7%"),
        ("图谱增强 Hit@3", f"{comp.get('graphrag_hit3', 0):.2%}",
         "五元组事实按证据重合度加权融合，权重见 graphrag.yaml"),
        ("Token 成本", f"↓ {exp.get('token_reduction', 0) * 100:.1f}%",
         f"{exp.get('cold_tokens', 0)} → {exp.get('warm_tokens', 0)} tokens（有缓存组）"),
        ("缓存命中率", f"{exp.get('cache_stats', {}).get('hit_rate', 0):.1%}",
         f"配置版本键 · TTL {exp.get('cache_stats', {}).get('ttl_s', 3600)}s"),
        ("精排状态", json.dumps(comp.get("hybrid_reranker_status", {}), ensure_ascii=False),
         "超时 3s / 重试 2 次 / 失败 fallback"),
        ("Badcase", f"{badcase_total} 条修复", "逐条前后对照并关联 Commit"),
    ]
    trs = "".join(f"<tr><td>{a}</td><td>{b}</td><td>{c}</td></tr>" for a, b, c in rows)
    body = f"""
    <div class='card'><h1>工业混合检索与知识图谱增强引擎 · 验收驾驶舱</h1>
    <p>工单03-2 ｜ {comp.get('config_version', '')} ｜ Commit {comp.get('commit_sha', '')}</p></div>
    <div class='card'><h2>核心指标</h2>
    <table><tr><th>指标</th><th>结果</th><th>说明</th></tr>{trs}</table></div>
    <div class='card'><h2>链路</h2><p>注入剥离 → 黑话改写 → Dense/BM25 并发召回 → RRF → BGE 精排 →
    图谱五元组融合 → Top-3 + 来源/证据/耗时/Token/配置版本/Commit</p></div>
    """
    story_png(body, "ui_dashboard", height=820)


def shot_search(trace: dict) -> None:
    hits = trace.get("hits", [])
    rows = "".join(
        f"<tr><td>{i + 1}</td><td>{html.escape(str(h.get('section'))[:24])}</td>"
        f"<td>{html.escape(str(h.get('source'))[:36])}</td>"
        f"<td>{h.get('dense_score', '-')}</td><td>{h.get('bm25_score', '-')}</td>"
        f"<td>{h.get('rrf_score', '-')}</td><td>{h.get('rerank_score', '-')}</td></tr>"
        for i, h in enumerate(hits))
    body = f"""
    <div class='card'><h1>检索结果与证据链</h1>
    <p>Query：{html.escape(trace.get('query', ''))}</p>
    <p>标准化：{html.escape(trace.get('normalized_query', ''))[:150]}</p>
    <p>实体：{html.escape(json.dumps(trace.get('entities', {}), ensure_ascii=False))}</p></div>
    <div class='card'><h2>Top-3（Dense / BM25 / RRF / Rerank 分数）</h2>
    <table><tr><th>#</th><th>章节</th><th>来源文档</th><th>Dense</th><th>BM25</th><th>RRF</th><th>Rerank</th></tr>
    {rows}</table></div>
    <div class='card'><h2>运行指标</h2>
    <p>耗时 {trace.get('timings', {})}</p>
    <p>Token {trace.get('tokens', {})} ｜ 成本 ¥{trace.get('cost', {}).get('cny', 0):.6f}
    ｜ 配置 {trace.get('config_version')} ｜ Commit {trace.get('commit_sha')}</p></div>
    """
    story_png(body, "ui_search", height=780)


def shot_badcase(report: dict) -> None:
    rows = "".join(
        f"<tr><td>{b['badcase_id']}</td><td>{b['type']}</td>"
        f"<td>{html.escape(b['query'])[:34]}</td>"
        f"<td class='warn'>{'未命中' if not b['before'].get('hit') else '第' + str(b['before']['rank']) + '位'}</td>"
        f"<td class='ok'>{'未命中' if not b['after'].get('hit') else '第' + str(b['after']['rank']) + '位'}</td>"
        f"<td>{b['fix_commit']}</td></tr>"
        for b in report.get("badcases", [])[:14])
    body = f"""
    <div class='card'><h1>Badcase 修复对照（节选）</h1>
    <p>共 {report.get('total')} 条，复测通过 {report.get('repaired')} 条；
    类型分布 {html.escape(json.dumps(report.get('by_type', {}), ensure_ascii=False))}</p></div>
    <div class='card'><table>
    <tr><th>编号</th><th>类型</th><th>Query</th><th>修复前</th><th>修复后</th><th>Commit</th></tr>
    {rows}</table></div>
    """
    story_png(body, "ui_badcase", height=760)


def shot_api() -> None:
    from fastapi.testclient import TestClient  # 延迟导入，避免无依赖时失败

    from wo032.api.server import create_app

    app = create_app("hybrid")
    with TestClient(app) as client:
        health = client.get("/health").json()
        rewrite = client.post("/api/v1/rewrite", json={"query": "主起升变频器跳红灯报04"}).json()
        search = client.post("/api/v1/search", json={"query": "变频器 ERR04 过流怎么处理",
                                                     "top_k": 3}).json()
    pretty = lambda obj: html.escape(json.dumps(obj, ensure_ascii=False, indent=1)[:1500])  # noqa: E731
    body = f"""
    <div class='card'><h1>HTTP 接口联调</h1><p>统一响应 code/message/data；实机 TestClient 调用</p></div>
    <div class='card'><h2>GET /health</h2><pre>{pretty(health)}</pre></div>
    <div class='card'><h2>POST /api/v1/rewrite</h2><pre>{pretty(rewrite)}</pre></div>
    <div class='card'><h2>POST /api/v1/search（截断）</h2><pre>{pretty({k: search['data'][k] for k in ('trace_id', 'config_version', 'reranker_status')})}</pre></div>
    """
    story_png(body, "ui_api", height=900)


def shot_pytest() -> None:
    env = {"PYTHONPATH": str(ROOT / "研发" / "src"), "PATH": "/usr/local/bin:/usr/bin:/bin"}
    result = subprocess.run([sys.executable, "-m", "pytest", "测试/tests", "-q"], cwd=str(ROOT),
                            env={**env, **dict(__import__("os").environ)},
                            capture_output=True, text=True)
    output = (result.stdout or "")[-1600:] + (result.stderr or "")[-400:]
    body = f"""
    <div class='card'><h1>pytest 自动化测试</h1>
    <p>说明：单元测试覆盖改写/注入/BM25/RRF/精排降级/图谱/API/评测判定</p></div>
    <div class='card'><pre>{html.escape(output)}</pre></div>
    """
    story_png(body, "ui_pytest", height=720)


def shot_git() -> None:
    def run(cmd):
        return subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True).stdout

    log = run(["git", "log", "--graph", "--oneline", "--decorate", "-40"])
    branches = run(["git", "branch", "-a"])
    tags = run(["git", "tag"])
    body = (f"<div class='card'><h1>Git 提交、分支与 Tag</h1>"
            f"<p>feature 分支开发 + develop 集成 + main 发布</p></div>"
            f"<pre>{html.escape(log[-3000:])}</pre>"
            f"<div class='card'><h2>分支</h2><pre>{html.escape(branches)}</pre></div>"
            f"<div class='card'><h2>标签</h2><pre>{html.escape(tags)}</pre></div>")
    story_png(body, "ui_git", height=1020)


def main() -> None:
    build_diagrams()
    comp = load("优化/data/eval/retrieval_eval.json")
    build = load("优化/data/eval/build_summary.json")
    if comp:
        chart_hit3(comp)
        chart_cost(comp)
        chart_latency(comp)
        shot_dashboard(comp, build)
    traces = [json.loads(line) for line in
              (ROOT / "data/store/mongo_eval/retrieval_traces.jsonl").read_text(
                  encoding="utf-8").splitlines() if line.strip()] if \
        (ROOT / "data/store/mongo_eval/retrieval_traces.jsonl").exists() else []
    if traces:
        target = next((t for t in traces if "ERR04" in t.get("query", "")), traces[0])
        shot_search(target)
    badcase = load("优化/data/eval/badcase_report.json")
    if badcase:
        shot_badcase(badcase)
    shot_api()
    shot_pytest()
    shot_git()
    print("evidence generated:", sorted(p.name for p in IMAGES.glob("*.png")))


if __name__ == "__main__":
    main()
