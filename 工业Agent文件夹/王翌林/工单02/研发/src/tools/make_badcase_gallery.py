# -*- coding: utf-8 -*-
"""根据真实 Badcase 数据生成白盒透视图（HTML），供截图取证。

说明：Streamlit 工作台为交互式应用；为保证报告可离线复现与存档，这里用同一版式
把 badcases_pool.jsonl 中的真实提问、Top-3 召回、回答与缺陷标签渲染为静态页面，
再统一截图，作为"现场抓包完整透视图"。
"""
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "优化" / "badcase_gallery"
POOL = ROOT / "优化" / "badcases_pool.jsonl"

SELECT = ["PROBE-03", "PROBE-08", "GOLDEN-053", "GOLDEN-073", "GOLDEN-056", "GOLDEN-084"]

TPL = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<style>
 *{{box-sizing:border-box;margin:0;padding:0}}
 body{{font-family:"Microsoft YaHei","Segoe UI",sans-serif;background:#0e1117;color:#fafafa;padding:22px}}
 .top{{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #262730;padding-bottom:10px;margin-bottom:14px}}
 h1{{font-size:20px;font-weight:600}} .sub{{color:#9aa0a6;font-size:12px}}
 .grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}
 .panel{{background:#161a23;border:1px solid #262730;border-radius:12px;padding:16px;min-height:760px}}
 h2{{font-size:14px;color:#7dd3fc;margin-bottom:10px;letter-spacing:1px}}
 .query{{background:#0b0f17;border:1px dashed #3b4252;border-radius:8px;padding:10px;font-size:15px;margin-bottom:12px}}
 .label{{color:#9aa0a6;font-size:12px;margin:10px 0 4px}}
 .answer{{white-space:pre-wrap;line-height:1.7;font-size:13px;background:#0b0f17;border-radius:8px;padding:12px;max-height:420px;overflow:hidden}}
 .metrics{{display:flex;gap:10px;margin-top:12px}}
 .metric{{flex:1;background:#0b0f17;border:1px solid #262730;border-radius:8px;padding:8px;text-align:center}}
 .metric b{{display:block;font-size:18px;color:#7dd3fc}} .metric span{{font-size:11px;color:#9aa0a6}}
 .card{{background:#0b0f17;border:1px solid #262730;border-radius:10px;padding:10px;margin-bottom:10px}}
 .card .hd{{font-size:13px;font-weight:600;color:#e2e8f0;margin-bottom:6px}}
 .chips{{display:flex;gap:8px;margin:6px 0 8px}}
 .chip{{font-size:11px;background:#1f2937;color:#93c5fd;border-radius:999px;padding:3px 9px}}
 .txt{{font-size:12px;line-height:1.6;color:#cbd5e1;white-space:pre-wrap;max-height:190px;overflow:hidden}}
 .badge{{display:inline-block;padding:5px 12px;border-radius:999px;font-size:12px;font-weight:600}}
 .b1{{background:#4c1d1d;color:#fca5a5}} .b2{{background:#4a3214;color:#fcd34d}} .b3{{background:#1e3a8a;color:#93c5fd}}
 .reason{{margin-top:10px;font-size:12px;color:#fca5a5;background:#1f1315;border-left:3px solid #ef4444;padding:8px 10px}}
</style></head><body>
<div class="top"><h1>🔧 RAG 白盒排雷透视窗 · {tid}</h1><div class="sub">MVP 通用 RAG｜Top-3 稠密检索｜真实评测抓包</div></div>
<div class="grid">
 <div class="panel"><h2>技师问答终端</h2>
  <div class="query">{query}</div>
  <div class="label">大模型回复</div>
  <div class="answer">{answer}</div>
  <div class="metrics">
   <div class="metric"><b>{latency}</b><span>端到端耗时 / ms</span></div>
   <div class="metric"><b>3</b><span>返回片段数</span></div>
   <div class="metric"><b>{defect_code}</b><span>缺陷类型</span></div>
  </div>
 </div>
 <div class="panel"><h2>召回 Top-3 白盒明细</h2>
  {cards}
 </div>
</div>
<div class="reason">裁判结论：{reason} &nbsp;|&nbsp; 期望文档：{expected}</div>
</body></html>"""

CARD = """<div class="card"><div class="hd">#{i} {doc}</div>
<div class="chips"><span class="chip">章节：{sec}</span><span class="chip">相似度 {score}</span><span class="chip">长度 {length}</span></div>
<div class="txt">{text}</div></div>"""

BADGE = {"CODE_DRIFT": "b1", "CHUNK_BROKEN": "b2", "NO_ACTION": "b3"}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(line) for line in POOL.read_text(encoding="utf-8").splitlines() if line.strip()]
    index = {r.get("test_id"): r for r in rows if r.get("test_id")}
    # 概览页
    overview = ['<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>',
                'body{font-family:"Microsoft YaHei",sans-serif;background:#fff;color:#111;padding:26px}',
                'h1{font-size:22px;margin-bottom:6px}.s{color:#666;font-size:12px;margin-bottom:14px}',
                'table{border-collapse:collapse;width:100%;font-size:12px}',
                'th{background:#1f4e79;color:#fff;padding:7px;text-align:left}',
                'td{border-bottom:1px solid #e5e7eb;padding:6px;vertical-align:top}',
                'tr:nth-child(even){background:#f7f9fc}',
                '</style></head><body><h1>工单02 · Badcase 现场抓包总览</h1>',
                f'<div class="s">共 {len(rows)} 例（基线失败 + 漂移专项），完整上下文见 WO-002-badcases.xlsx</div>',
                '<table><tr><th>编号</th><th>提问</th><th>期望文档</th><th>缺陷</th><th>Top-1 召回</th><th>相似度</th></tr>']
    for r in rows:
        top = (r.get("retrieved_chunks") or [{}])[0]
        overview.append(
            f"<tr><td>{html.escape(str(r.get('test_id','')))}</td><td>{html.escape(r.get('query',''))}</td>"
            f"<td>{html.escape(str(r.get('expected_doc','')))}</td>"
            f"<td>{html.escape(str(r.get('defect_name', r.get('defect_type',''))))}</td>"
            f"<td>{html.escape(str(top.get('doc_id','')))}</td><td>{top.get('score','')}</td></tr>")
    overview.append("</table></body></html>")
    (OUT / "overview.html").write_text("".join(overview), encoding="utf-8")

    made = 0
    for tid in SELECT:
        r = index.get(tid)
        if not r:
            print("missing", tid)
            continue
        cards = []
        for i, c in enumerate((r.get("retrieved_chunks") or [])[:3], 1):
            cards.append(CARD.format(
                i=i, doc=html.escape(str(c.get("doc_id", ""))), sec=html.escape(str(c.get("section", ""))[:40]),
                score=c.get("score", ""), length=c.get("length", len(c.get("text", ""))),
                text=html.escape(str(c.get("text", "")))))
        dtype = r.get("defect_type", "")
        page = TPL.format(
            tid=html.escape(tid), query=html.escape(r.get("query", "")),
            answer=html.escape((r.get("answer") or "")[:1400]), latency=r.get("latency_ms", "-"),
            defect_code=f'<span class="badge {BADGE.get(dtype, "b3")}">{dtype}</span>',
            cards="".join(cards), reason=html.escape(str(r.get("judge_reason", ""))[:260]),
            expected=html.escape(str(r.get("expected_doc", ""))),
        )
        (OUT / f"{tid}.html").write_text(page, encoding="utf-8")
        made += 1
        print("wrote", tid)
    print("done", made)


if __name__ == "__main__":
    main()
