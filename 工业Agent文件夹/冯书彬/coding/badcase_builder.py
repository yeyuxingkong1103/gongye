"""Badcase 排雷档案生成器（≥20 例，三类缺陷齐全）。

职责：① 从 100 条评测的失败样本中提取真实 Badcase；
      ② 通过"相近短码"探针构造 CODE_DRIFT 专项 Badcase（ERR04→ERR02 等）；
      ③ 写入 badcases_pool.jsonl 供工单03做修复前后对比。
说明：每条 Badcase 含完整上下文（Query、Top-3 Chunks、回复、耗时/Token、缺陷类型）。
"""
import json
from typing import Dict, List

from mvp_config import MvpConfig
from mvp_pipeline import MvpPipeline
from mvp_vectordb import MemoryVectorDB

# 代码漂移探针：用易混淆的相近代码提问，观察 Top-3 是否命中其他代码
DRIFT_PROBES = [
    ("ERR04", "主起升汇川变频器报 ERR04 过流怎么修？"),
    ("ERR02", "主起升汇川变频器报 ERR02 欠压怎么修？"),
    ("ERR05", "汇川变频器 ERR05 运行过电流排查步骤？"),
    ("OC", "伺服使能报 OC 过流报警怎么处理？"),
    ("OV", "伺服减速时报 OV 母线过压怎么处理？"),
    ("A.810", "伺服报 A.810 编码器通讯错误怎么排查？"),
]


class BadcaseBuilder:
    """生成并持久化三类缺陷的 Badcase 排雷档案。"""

    def __init__(self, pipeline: MvpPipeline) -> None:
        """注入 MVP 主链用于代码漂移探测。"""
        self.pipeline = pipeline

    def build(self, eval_raw: Dict) -> List[Dict]:
        """合成完整 Badcase 列表：评测失败样本 + 代码漂移专项。"""
        cases = [r for r in eval_raw["cases"] if r["hit"] == 0]
        for c in cases:
            c["source"] = "GOLDEN_EVAL_FAILURE"
        cases += self._probe_code_drift()
        return cases

    def _probe_code_drift(self) -> List[Dict]:
        """用相近短码提问，检测召回是否漂移（召回不含目标代码）。"""
        out = []
        for code, query in DRIFT_PROBES:
            result = self.pipeline.answer(query)
            full = " ".join(c["text"] for c in result["retrieved"]).upper()
            drifted = code.upper() not in full
            out.append({
                "test_id": f"DRIFT-{code.replace('.', '')}",
                "query": query,
                "category": "代码漂移专项探针",
                "retrieved": result["retrieved"],
                "generated_answer": result["answer"],
                "hit": 0 if drifted else 1,
                "defect_type": "CODE_DRIFT" if drifted else "-",
                "source": "CODE_DRIFT_PROBE",
                "observability": result["observability"],
            })
        return out

    def save(self, cases: List[Dict]) -> int:
        """写入 badcases_pool.jsonl（覆盖式，保证可复现）。"""
        path = MvpConfig.BADCASE_POOL
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for c in cases:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        return len(cases)


def main() -> None:
    """命令行入口：建库 → 生成 Badcase → 落盘。"""
    db = MemoryVectorDB()
    from mvp_ingest import MvpIngestor
    MvpIngestor().build_index(db)
    eval_raw = json.loads(MvpConfig.EVAL_RAW.read_text(encoding="utf-8"))
    builder = BadcaseBuilder(MvpPipeline(db))
    cases = builder.build(eval_raw)
    n = builder.save(cases)
    import collections
    print("badcases:", n, collections.Counter(c["defect_type"] for c in cases))


if __name__ == "__main__":
    main()
