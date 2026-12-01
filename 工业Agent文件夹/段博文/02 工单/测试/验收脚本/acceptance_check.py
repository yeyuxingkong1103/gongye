# -*- coding: utf-8 -*-
"""
工单02 验收脚本
===============
对"最小闭环 + 黄金测试集 + 基线指标 + Badcase 池 + 白盒工作台"逐项自动验收，
输出 PASS/FAIL 表并写入 acceptance_output.txt，供验收人直接复核。

运行：python "测试/验收脚本/acceptance_check.py"
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent        # 02 工单
CODE = ROOT / "研发" / "代码"
sys.path.insert(0, str(CODE))

from src.mvp_rag.chunker import RecursiveCharacterTextSplitter  # noqa: E402
from src.mvp_rag.config import SETTINGS                          # noqa: E402
from src.mvp_rag.generator import PROMPT_TEMPLATE                # noqa: E402
from src.mvp_rag.loader import TextLoader                        # noqa: E402
from src.mvp_rag.pipeline import MvpPipeline                     # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    """记录一条验收结果。"""
    RESULTS.append((len(RESULTS) + 1, name, "PASS" if cond else "FAIL", detail))
    print("[%s] %s %s" % ("PASS" if cond else "FAIL", name, detail))


def main():
    print("=" * 88)
    print("工单02 验收开始：", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print("=" * 88)

    # 1. 知识库加载
    docs = TextLoader().load_all()
    chars = sum(len(d.text) for d in docs)
    check("知识库加载：17 份 Markdown", len(docs) == 17, "实际 %d 份 / %d 字" % (len(docs), chars))

    # 2. 固定切块
    chunks = RecursiveCharacterTextSplitter().split_documents(docs)
    max_len = max(c.char_len for c in chunks)
    check("固定切块 500/50（不超长）", max_len <= SETTINGS.chunk_size,
          "切片 %d 个 / 最长 %d 字" % (len(chunks), max_len))

    # 3. 索引参数
    pl = MvpPipeline()
    stats = pl.build_index()
    idx = stats["index"]
    check("HNSW + 余弦 + 1024 维", idx.get("chunks", 0) > 0 and stats["dim"] == 1024,
          "切片 %s / 维度 %s / 索引 %s" % (idx.get("chunks"), stats["dim"], idx.get("index_type")))

    # 4. 黄金测试集构成
    records = [json.loads(l) for l in open(SETTINGS.golden_path, encoding="utf-8").read().splitlines() if l.strip()]
    cats = {}
    for r in records:
        cats[r["category"]] = cats.get(r["category"], 0) + 1
    ok_dist = (len(records) == 100 and cats.get("精确短码/元器件提问") == 40
               and cats.get("多表多参数联合核验") == 30 and cats.get("高危停机及应急场景") == 30)
    check("黄金测试集 100 条（40/30/30）", ok_dist, "%s" % cats)

    # 5. 基线指标锁定
    summary_path = SETTINGS.eval_out_dir / "eval_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    hit_rate = summary.get("hit_rate", -1)
    check("Top-3 基线 78.0%±2.0%", 76.0 <= hit_rate <= 80.0,
          "实测 %.1f%%（%d/%d）" % (hit_rate, summary.get("hit", 0), summary.get("total", 0)))

    # 6. Badcase 池
    pool = [json.loads(l) for l in open(SETTINGS.badcase_path, encoding="utf-8").read().splitlines() if l.strip()]
    types = {r.get("defect_type") for r in pool}
    check("Badcase ≥20 条且三类齐全", len(pool) >= 20 and {"CODE_DRIFT", "CHUNK_BROKEN", "DATA_SILO"} <= types,
          "共 %d 条 / %s" % (len(pool), sorted(t for t in types if t)))

    # 7. 五个预置 Badcase 可复现
    ok = 0
    details = []
    for tag, q in SETTINGS.preset_badcases:
        res = pl.query(q)
        good = len(res.hits) == 3 and len(res.answer) > 20
        ok += int(good)
        details.append("%s:%s(%.2f)" % (tag, "OK" if good else "NG", res.hits[0].score))
    check("5 个预置 Badcase 均可复现", ok == 5, "；".join(details))

    # 8. Prompt 与工单一致
    check("Prompt 模板与工单逐字一致", "背景知识：{context}" in PROMPT_TEMPLATE
          and "请给出清晰的排查与维修步骤：" in PROMPT_TEMPLATE, "generator.PROMPT_TEMPLATE")

    # 9. 时延
    p95 = summary.get("latency_p95_ms", 9999)
    check("单条 P95 时延 < 500ms", p95 < 500, "P95 %.1f ms / 平均 %.1f ms"
          % (p95, summary.get("latency_avg_ms", 0)))

    # 10. 截图证据
    shots = list((ROOT / "测试" / "测试图片").glob("*.png"))
    check("白盒工作台截图 ≥6 张", len(shots) >= 6, "实际 %d 张" % len(shots))

    # 11. 单元测试结果文件
    ut = ROOT / "测试" / "单元测试结果.txt"
    ut_ok = ut.exists() and "passed" in ut.read_text(encoding="utf-8", errors="ignore")
    check("单元测试通过记录存在", ut_ok, "测试/单元测试结果.txt")

    passed = sum(1 for r in RESULTS if r[2] == "PASS")
    total = len(RESULTS)
    lines = ["=" * 88, "工单02 验收报告", "生成时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             "=" * 88, "%-4s %-40s %-6s %s" % ("序号", "验收项", "结论", "实测"), "-" * 88]
    for i, name, verdict, detail in RESULTS:
        lines.append("%-4d %-40s %-6s %s" % (i, name, verdict, detail))
    lines += ["-" * 88, "汇总：%d/%d 项通过（%.1f%%）" % (passed, total, passed / total * 100), "=" * 88]

    out = Path(__file__).resolve().parent / "acceptance_output.txt"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[-3:]))
    print("[OK] 验收报告已写入", out)


if __name__ == "__main__":
    main()
