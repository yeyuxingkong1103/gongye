"""MVP 自动化压测与缺陷归类脚本。

职责：遍历 100 条黄金测试集，计算 Top-3 Recall（Hit@3）、时延与 Token 统计，
      对未命中样本按 CODE_DRIFT / CHUNK_BROKEN / NO_ACTION 自动归类。
说明：LLM 裁判在本环境中以规则化判定替代（RULE_BASED_JUDGE），不冒充真实 LLM。
"""
import json
import re
from typing import Dict, List

from mvp_config import MvpConfig
from mvp_ingest import MvpIngestor
from mvp_pipeline import MvpPipeline
from mvp_vectordb import MemoryVectorDB


class MvpEvaluator:
    """批量评测器：加载黄金集与索引，逐条判定命中与缺陷类型。"""

    def __init__(self, pipeline: MvpPipeline) -> None:
        """注入待评测的 MVP 主链。"""
        self.pipeline = pipeline

    @staticmethod
    def load_golden(path: str = None) -> List[Dict]:
        """读取 .jsonl 黄金测试集。"""
        path = path or str(MvpConfig.GOLDEN_SET)
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def evaluate(self, golden: List[Dict]) -> Dict:
        """对全部样本执行检索评测，返回汇总与逐条原始记录。"""
        raw: List[Dict] = []
        for case in golden:
            gt = case["ground_truth"]
            result = self.pipeline.answer(case["query"])
            hit = self._judge_hit(gt, result["retrieved"])
            defect = "-" if hit else self._classify_defect(case, result)
            raw.append({
                "test_id": case["test_id"], "query": case["query"],
                "category": case["category"],
                "expected_doc": gt["expected_doc"],
                "expected_section": gt["expected_section"],
                "retrieved": result["retrieved"],
                "generated_answer": result["answer"],
                "hit": hit, "defect_type": defect,
                "observability": result["observability"],
            })
        return self._summarize(raw)

    @staticmethod
    def _judge_hit(gt: Dict, retrieved: List[Dict]) -> int:
        """判定 Top-3 是否命中期望文档与核心章节（规则化裁判）。

        案例类：核对文档 + 案例号/标题（精确到具体案例）。
        表/红线类：核对该文档即可（章节是整张表或整份红线清单）。
        """
        expected = gt["expected_doc"]
        is_case = "案例" in gt["expected_section"]
        for chunk in retrieved:
            doc_ok = expected.split("/")[-1] in chunk["source_doc"] \
                or chunk["source_doc"] == expected
            if not doc_ok:
                continue
            if not is_case:
                return 1  # 表/红线类：文档命中即视为核心章节命中
            title = gt["expected_section"].split("｜")[-1]
            case_no = re.search(r"案例\s*(\d+)", title)
            if case_no:
                # 案例中必须有案例编号标识（如 "案例 03" 或 "案例03"）
                pat = rf"案例\s*0*{int(case_no.group(1))}\b"
                if re.search(pat, chunk["text"]) or \
                   f"案例 {int(case_no.group(1)):02d}" in chunk["section"]:
                    return 1
            elif title[:8] in chunk["text"] or title[:8] in chunk["section"]:
                return 1
        return 0

    @staticmethod
    def _classify_defect(case: Dict, result: Dict) -> str:
        """按未命中的真实特征归类到三类工业 RAG 缺陷。

        CODE_DRIFT  —— query 含故障码/型号，但召回片段不含该代码（语义漂移）
        CHUNK_BROKEN —— query 指向表格/安全红线，但召回表格不全或安全框丢失
        NO_ACTION   —— 召回仅为泛化文本，缺乏可执行操作规程/结构化动作
        """
        q = case["query"]
        gt = case["ground_truth"]
        chunks = result["retrieved"]
        full_text = " ".join(c["text"] for c in chunks)

        # 缺陷一：query 中的代码/型号未出现在召回内容（被其他代码漂移替代）
        # 覆盖 ERR04、SF/ERR、PROFIBUS、A.810、485、6208-2Z 等短码/型号
        codes = re.findall(r"[A-Z]{2,}[/]?[A-Z0-9]*|[A-Z]\.\d{3}|\b\d{3,5}[A-Z]?\b", q)
        codes = [c for c in codes if len(c) >= 2]
        upper_text = full_text.upper()
        if codes and not any(c.upper() in upper_text for c in codes):
            return "CODE_DRIFT"

        # 缺陷二：期望安全红线/表格，但召回内容缺失核心安全步骤或表头
        if "安全红线" in gt["expected_doc"] or "红线" in gt["expected_section"]:
            if "LOTO" not in full_text and "挂牌" not in full_text:
                return "CHUNK_BROKEN"
        if "点检表" in gt["expected_doc"] or "备件" in gt["expected_doc"]:
            if "| " not in full_text or gt["expected_section"][:6] not in full_text:
                return "CHUNK_BROKEN"

        # 缺陷三：缺乏结构化动作（默认泛化召回）
        return "NO_ACTION"

    @staticmethod
    def _summarize(raw: List[Dict]) -> Dict:
        """汇总 Hit@3、时延、Token 与缺陷分布。"""
        total = len(raw)
        hits = sum(r["hit"] for r in raw)
        lats = [r["observability"]["latency_ms"] for r in raw]
        tin = [r["observability"]["token_in"] for r in raw]
        tout = [r["observability"]["token_out"] for r in raw]
        defects = {}
        for r in raw:
            if r["hit"] == 0:
                defects[r["defect_type"]] = defects.get(r["defect_type"], 0) + 1
        return {
            "schema": "industrial.mvp_eval/v1",
            "judge_mode": "RULE_BASED_JUDGE_NOT_LLM",
            "embed_proxy": MvpConfig.EMBED_PROXY,
            "summary": {
                "total": total, "hits": hits,
                "hit_at_3": round(hits / total, 4),
                "failure_rate": round((total - hits) / total, 4),
                "avg_latency_ms": round(sum(lats) / total, 1),
                "max_latency_ms": max(lats),
                "avg_token_in": round(sum(tin) / total, 1),
                "avg_token_out": round(sum(tout) / total, 1),
                "defect_distribution": defects,
            },
            "cases": raw,
        }


def main() -> None:
    """命令行入口：建库 → 评测 → 落盘原始日志。"""
    db = MemoryVectorDB()
    manifest = MvpIngestor().build_index(db)
    print(f"indexed chunks: {len(manifest)}")
    evaluator = MvpEvaluator(MvpPipeline(db))
    report = evaluator.evaluate(evaluator.load_golden())
    MvpConfig.EVAL_RAW.parent.mkdir(parents=True, exist_ok=True)
    MvpConfig.EVAL_RAW.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
