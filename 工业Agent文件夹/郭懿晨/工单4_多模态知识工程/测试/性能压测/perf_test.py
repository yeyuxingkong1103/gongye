"""工单4 性能测试：图谱查询与锚点检索的并发 QPS/时延。"""
from __future__ import annotations
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单4_多模态知识工程" / "研发" / "src"
SHOT = ROOT / "工单4_多模态知识工程" / "测试" / "截图"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                       # noqa: E402
from farmind.perf import sweep                # noqa: E402
from farmind.store import VectorStore         # noqa: E402
from farmind.text import AnchorChunker        # noqa: E402
from graph_builder import FiveTupleGraphBuilder  # noqa: E402

LEVELS = [1, 4, 8, 16, 32]
TOTAL = 200


def main() -> dict:
    graph = FiveTupleGraphBuilder().build()
    store = VectorStore(); store.upsert(AnchorChunker().chunk_all())

    def graph_q():
        graph.query_root_causes("ERR04")

    def search_q():
        store.search("主起升变频器 ERR04 过流", top_k=3)

    g = sweep(graph_q, LEVELS, TOTAL)
    s = sweep(search_q, LEVELS, TOTAL)
    rows = {"graph": {c: g[c].to_dict() for c in LEVELS},
            "search": {c: s[c].to_dict() for c in LEVELS}}

    viz.line_chart(LEVELS, {"图谱查询QPS": [rows["graph"][c]["qps"] for c in LEVELS],
                            "锚点检索QPS": [rows["search"][c]["qps"] for c in LEVELS]},
                   "工单4 并发-QPS 曲线", SHOT / "06_QPS并发曲线.png",
                   xlabel="并发数", ylabel="QPS")
    viz.line_chart(LEVELS, {"图谱p95": [rows["graph"][c]["p95_ms"] for c in LEVELS],
                            "检索p95": [rows["search"][c]["p95_ms"] for c in LEVELS]},
                   "工单4 并发-p95 时延曲线", SHOT / "07_并发时延曲线.png",
                   xlabel="并发数", ylabel="p95(ms)")
    out = Path(__file__).resolve().parent
    (out / "perf_report.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: rows[k][16] for k in rows}, ensure_ascii=False, indent=2))
    return rows


if __name__ == "__main__":
    main()
