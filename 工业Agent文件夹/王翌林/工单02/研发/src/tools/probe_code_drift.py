# -*- coding: utf-8 -*-
"""黑话/异厂家代码语义漂移专项探针。

黄金测试集中的短码均可在知识库中精确命中，难以暴露"语义漂移"。本脚本额外构造
5 个真实车间常见、但知识库并未收录原厂代码的探针（如汇川 ERR04 / KM1 / QF2），
检验纯向量检索能否把它们映射到最接近的标准故障案例。结果单独统计，不混入
105 条基线的 Hit@3，避免影响基线口径。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from mvp_rag.badcase import BadcaseLogger  # noqa: E402
from mvp_rag.config import Config  # noqa: E402
from mvp_rag.judge import Judge  # noqa: E402
from mvp_rag.pipeline import RAGPipeline  # noqa: E402

PROBES = [
    {
        "probe_id": "PROBE-01", "query": "汇川变频器跳红灯报 ERR04 硬件过流，怎么修？",
        "nearest_case": "案例 21：伺服使能即报过流（OC/F30001）",
        "ground_truth": {"expected_doc": "故障库/50个故障案例库.md",
                         "key_entities": ["过流", "F30001"], "expected_section": "案例 21：伺服使能即报过流"},
        "match_threshold": 2,
    },
    {
        "probe_id": "PROBE-02", "query": "变频器报 ERR02 欠压，进线正常，查哪里？",
        "nearest_case": "案例 23：伺服报欠压（UV/A.410）",
        "ground_truth": {"expected_doc": "故障库/50个故障案例库.md",
                         "key_entities": ["欠压", "A.410"], "expected_section": "案例 23：伺服报欠压"},
        "match_threshold": 2,
    },
    {
        "probe_id": "PROBE-03", "query": "KM1 主接触器不吸合，线圈有电但主触点没动作？",
        "nearest_case": "案例 02：电机缺相运行（接触器）",
        "ground_truth": {"expected_doc": "故障库/50个故障案例库.md",
                         "key_entities": ["接触器", "缺相"], "expected_section": "案例 02：电机缺相运行"},
        "match_threshold": 2,
    },
    {
        "probe_id": "PROBE-04", "query": "QF2 断路器一合闸就跳，怎么排查？",
        "nearest_case": "案例 07：星三角启动切换瞬间跳闸",
        "ground_truth": {"expected_doc": "故障库/50个故障案例库.md",
                         "key_entities": ["跳闸", "断路器"], "expected_section": "案例 07：星三角启动切换瞬间跳闸"},
        "match_threshold": 2,
    },
    {
        "probe_id": "PROBE-05", "query": "PLC 的 BF 红灯亮是什么意思？",
        "nearest_case": "案例 11：CPU 报 SF/ERR 红灯停机（BF 总线故障）",
        "ground_truth": {"expected_doc": "故障库/50个故障案例库.md",
                         "key_entities": ["BF", "总线"], "expected_section": "案例 11：CPU 报 SF/ERR 红灯停机"},
        "match_threshold": 2,
    },
    {
        "probe_id": "PROBE-06", "query": "KA1 中间继电器不动作，PLC 输出正常但回路不通？",
        "nearest_case": "案例 12：PLC 数字量输出点不动作",
        "ground_truth": {"expected_doc": "故障库/50个故障案例库.md",
                         "key_entities": ["继电器", "输出"], "expected_section": "案例 12：PLC 数字量输出点不动作"},
        "match_threshold": 2,
    },
    {
        "probe_id": "PROBE-07", "query": "FU1 熔断器熔断，一组 DO 全没电怎么查？",
        "nearest_case": "案例 18：输出公共端熔丝熔断整排失效",
        "ground_truth": {"expected_doc": "故障库/50个故障案例库.md",
                         "key_entities": ["熔丝", "公共端"], "expected_section": "案例 18：输出公共端熔丝熔断整排失效"},
        "match_threshold": 2,
    },
    {
        "probe_id": "PROBE-08", "query": "SB1 急停按钮按下后不复位，设备无法启动？",
        "nearest_case": "案例 13：PLC 数字量输入信号丢失",
        "ground_truth": {"expected_doc": "故障库/50个故障案例库.md",
                         "key_entities": ["输入", "信号"], "expected_section": "案例 13：PLC 数字量输入信号丢失"},
        "match_threshold": 2,
    },
]


def main() -> None:
    pipeline = RAGPipeline.load_default()
    judge = Judge()
    logger = BadcaseLogger()
    results = []
    drift = 0
    for p in PROBES:
        res = pipeline.query(p["query"])
        hit, matched, reason = judge.match(p, res.hits)
        defect, defect_reason = judge.classify(p, res.hits, hit, matched, reason)
        if not hit:
            logger.append(
                query=p["query"], chunks=[h.to_dict() for h in res.hits], answer=res.answer,
                defect_type=defect, source="drift_probe",
                extra={"test_id": p["probe_id"], "nearest_case": p["nearest_case"],
                       "expected_doc": p["ground_truth"]["expected_doc"],
                       "matched_entities": matched, "judge_reason": defect_reason},
            )
        if defect == "CODE_DRIFT":
            drift += 1
        results.append({
            "probe_id": p["probe_id"], "query": p["query"], "nearest_case": p["nearest_case"],
            "hit": hit, "matched_entities": matched, "defect_type": defect,
            "defect_reason": defect_reason, "answer": res.answer,
            "top3": [{"doc_id": h.doc_id, "section": h.section, "score": round(h.score, 4)} for h in res.hits],
        })
        print(f"{p['probe_id']} hit={hit} defect={defect} matched={matched}")

    out = {"total": len(PROBES), "code_drift": drift, "drift_rate": round(drift / len(PROBES) * 100, 1),
           "results": results}
    (ROOT / "优化" / "drift_probe_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n语义漂移专项：{drift}/{len(PROBES)} 触发 CODE_DRIFT（{out['drift_rate']}%）")
    print("已写入 drift_probe_results.json 与 badcases_pool.jsonl")


if __name__ == "__main__":
    main()
