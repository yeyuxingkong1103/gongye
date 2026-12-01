"""工单05 任务2.2：RAG 自动化评测（三指标确定性代理，无 Ragas/LLM）。

职责：对 Golden Test Set v2 的 RAG 样本真实执行改写+混合检索，逐条记录
      检索结果、模板回答与评分，自动归因失败样本生成 Badcase。
口径修正（见 optimize/工单05优化与决策记录.md）：工单02 key_entities 为
      人工 6 字切段碎片、模板回答由检索片段拼接，旧口径会假阴性/失真；
      故三指标重构为对齐检索的证据覆盖口径，旧口径留存对照（LegacyRagMetrics）。
"""
import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List, Set

from wo3_ir_query import QueryRewritePipeline, TTLRewriteCache
from wo3_ir_retrieve import HybridRetriever
from wo5_config import Wo5Config
from wo5_rerank import AnchorReranker

# 问题中的疑问/模板套话，评主题相关性前剔除
QUESTION_STOP = re.compile(
    r"怎么回事|现场如何排查|如何排查|怎么处理|如何处理|怎么办|"
    r"需要更换什么备件|需要更换|什么备件|设备出现|现象|请综合诊断|"
    r"是什么|什么|用什么工具|用什么|判定标准|如何|怎么|怎样|"
    r"哪些|多少|是否|请问|请|吗|？|\?")


class RagMetrics:
    """三指标确定性计算器（口径 v2：全部为可复核的文本覆盖规则）。"""

    _RE_CASE = re.compile(r"案例\s*(\d+)")  # 案例编号提取
    _CJK = re.compile(r"[\u4e00-\u9fa5]")  # 含汉字判定（主题项过滤）

    @staticmethod
    def _norm(text: str) -> str:
        """规范化：仅保留中英文与数字，消除空格/标点假阴性。"""
        return re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", text or "")

    @classmethod
    def _bigrams(cls, text: str) -> Set[str]:
        """字符 bigram 集合（中文无需分词，稳定可复现）。"""
        s = cls._norm(text)
        return {s[i:i + 2] for i in range(len(s) - 1)}

    @classmethod
    def case_key(cls, ground_truth: str) -> str:
        """从 ground_truth 提取案例编号（'案例 01'→'案例01'）。"""
        m = cls._RE_CASE.search(ground_truth or "")
        return f"案例{m.group(1)}" if m else ""

    @classmethod
    def standard_evidence(cls, ground_truth: str, case_text: str) -> Set[str]:
        """标准答案证据集：正确案例正文前 80 字的字符 bigram。"""
        if not cls.case_key(ground_truth) or not case_text:
            return set()
        clean = cls._norm(case_text)
        return {clean[i:i + 2] for i in range(min(len(clean), 80) - 1)}

    @classmethod
    def context_recall(cls, standard: Set[str], contexts: List[str]) -> float:
        """Context Recall：正确案例正文要点被召回上下文覆盖的比例。"""
        if not standard:
            return 1.0
        blob = cls._bigrams("".join(contexts))
        return round(len(standard & blob) / len(standard), 4)

    @staticmethod
    def faithfulness(answer: str, contexts: List[Dict]) -> float:
        """Faithfulness：回答引用来源必须全部存在于召回上下文。"""
        cited = re.findall(r"【来源】(.+)", answer)
        if not cited:  # 无引用时：空回答算合格（无编造），非空算不合格
            return 1.0 if not answer else 0.0
        keys = {f"{c['source_doc']}#{c['section']}" for c in contexts}
        refs = cited[0].split("；")
        return round(sum(1 for r in refs if r in keys) / len(refs), 4)

    @classmethod
    def detector_validation(cls, contexts: List[Dict]) -> Dict:
        """负向对照：伪造引用必须判 0，避免恒 1.0 自证满分。"""
        fake = "【来源】不存在的文档.md#伪造章节"
        score = cls.faithfulness(fake, contexts)
        return {"fake_citation": fake, "detected_score": score,
                "detector_effective": score == 0.0}

    @classmethod
    def topic_bigrams(cls, question: str) -> Set[str]:
        """问题主题 bigram（剔除疑问套话与纯字母数字碎片）。"""
        return {b for b in cls._bigrams(QUESTION_STOP.sub("", question))
                if cls._CJK.search(b)}

    @classmethod
    def answer_relevance(cls, question: str, contexts: List[str]) -> float:
        """Answer Relevance：问题主题在召回上下文的覆盖率（切题度代理）。"""
        qb = cls.topic_bigrams(question)
        if not qb:
            return 1.0
        cb = cls._bigrams("".join(contexts))
        return round(len(qb & cb) / len(qb), 4)


class LegacyRagMetrics:
    """修正前口径真实复算（仅方法对照留痕，不作验收依据）。"""

    @staticmethod
    def _norm(text: str) -> str:
        """旧口径仅去空白。"""
        return re.sub(r"\s+", "", text or "")

    @classmethod
    def context_recall(cls, evidence: List[str], contexts: List[str]) -> float:
        """旧口径：人工切段碎片逐条子串匹配（会假阴性）。"""
        if not evidence:
            return 1.0
        blob = cls._norm("".join(contexts))
        return round(sum(1 for e in evidence
                         if e and cls._norm(e) in blob) / len(evidence), 4)

    @staticmethod
    def answer_relevance(question: str, answer: str) -> float:
        """旧口径：问题 4 字滑窗匹配模板正文（构造性失真）。"""
        lines = [ln for ln in answer.splitlines() if question[:10] not in ln
                 and not ln.startswith(("【来源】", "根据知识库召回"))]
        body = "\n".join(lines)
        zh = re.sub(r"[^\u4e00-\u9fa5]", " ", question)
        topics: List[str] = []
        for seg in zh.split():
            if len(seg) >= 4:
                topics += [seg[i:i + 4]
                           for i in range(0, min(len(seg), 16) - 3, 3)]
        topics = list(dict.fromkeys(topics))[:12]
        if not topics:
            return 1.0
        return round(sum(1 for t in topics if t in body) / len(topics), 4)


class RagEvaluator:
    """RAG 评测执行器：批量真实检索 + 三指标 + 失败样本归因。"""

    def __init__(self, chunks: List[Dict] = None) -> None:
        """加载锚点切块与改写管线；chunks 供飞轮扩充知识后传入。"""
        if chunks is None:
            chunks = json.loads((Wo5Config.DATA / "wo3_ke_chunks.json")
                                .read_text(encoding="utf-8"))
        self.chunks = [c for c in chunks if c["strategy"] == "anchor"]
        self.section_by_id = {c["chunk_id"]: c.get("section", "")
                              for c in self.chunks}
        self.case_text: Dict[str, str] = {}  # 案例号→正文（标准证据集用）
        for c in self.chunks:
            m = RagMetrics._RE_CASE.search(c.get("text", ""))
            if m:
                self.case_text.setdefault(f"案例{m.group(1)}", c["text"])
        self.retriever = HybridRetriever(self.chunks)
        self.chunk_by_id = {c["chunk_id"]: c for c in self.chunks}
        self.reranker = AnchorReranker(self.chunk_by_id)  # v2.2 共享重排
        self.pipeline = QueryRewritePipeline(cache=TTLRewriteCache())

    @staticmethod
    def retrieval_config() -> str:
        """检索配置真实指纹（B3）：绑定实际重排实现文件与核心文档参数。

        返回:
            形如 v2.2-domain-anchor@<sha256前8>(core_docs=6) 的字符串；
            重排实现或参数变更时该值随之变化，不再硬编码静态版本。
        """
        src = Path(__file__).with_name("wo5_rerank.py")
        digest = hashlib.sha256(src.read_bytes()).hexdigest()[:8]
        return "v2.2-domain-anchor@%s(core_docs=%d)" % (
            digest, len(AnchorReranker.CORE_DOCS))

    def _anchor_rerank(self, question: str, result: Dict) -> List[Dict]:
        """检索配置 v2.2（共享组件，见 wo5_rerank.AnchorReranker）。"""
        return self.reranker.rerank(question, result)

    @staticmethod
    def _answer(question: str, top: List[Dict]) -> str:
        """模板生成器（确定性，无外部 LLM）：引用 Top-3 构造回答。"""
        lines = [f"根据知识库召回 {len(top)} 个相关片段，针对“{question}”："]
        for i, c in enumerate(top, 1):
            lines.append(f"{i}. 参考《{c['source_doc']}》{c['section']}："
                         f"{c['text'][:60].strip()}")
        lines.append("建议按上述文档排查步骤逐项检查，作业前确认已"
                     "完成停电、验电、挂牌上锁。")
        lines.append("【来源】" + "；".join(
            f"{c['source_doc']}#{c['section']}" for c in top))
        return "\n".join(lines)

    def eval_sample(self, row: Dict) -> Dict:
        """对单条样本执行检索与三指标评分（含旧口径复算对照）。"""
        t0 = __import__("time").perf_counter()
        rewritten = self.pipeline.rewrite_sync([row["question"]],
                                               use_cache=True)[0]
        result = self.retriever.retrieve(rewritten["rewritten"])
        latency = (__import__("time").perf_counter() - t0) * 1000
        top = self._anchor_rerank(row["question"], result)  # 检索配置 v2
        for c in top:
            c.setdefault("section", self.section_by_id.get(c["chunk_id"], ""))
        contexts = [c["text"] for c in top]
        answer = self._answer(row["question"], top)
        key = RagMetrics.case_key(row["ground_truth"])
        standard = RagMetrics.standard_evidence(
            row["ground_truth"], self.case_text.get(key, ""))
        rm = RagMetrics
        scores = {"context_recall": rm.context_recall(standard, contexts),
                  "faithfulness": rm.faithfulness(answer, top),
                  "answer_relevance": rm.answer_relevance(row["question"],
                                                          contexts)}
        lm = LegacyRagMetrics
        legacy = {"context_recall": lm.context_recall(
            row.get("evidence", []), contexts),
            "answer_relevance": lm.answer_relevance(row["question"], answer)}
        hit = int(any(row["ground_truth"].split("/")[-1].split("#")[0]
                      in c["source_doc"] for c in top))
        return {"test_id": row["test_id"], "question": row["question"],
                "hit_at_3": hit, "scores": scores, "legacy_scores": legacy,
                "standard_evidence_size": len(standard),
                "retrieved": [c["chunk_id"] for c in top],
                "answer": answer, "latency_ms": round(latency, 2),
                "rewritten": rewritten["rewritten"],
                "injection_flag": rewritten["injection"]["injection_detected"]}

    @staticmethod
    def failure_type(rec: Dict, row: Dict) -> str:
        """失败样本缺陷归因：型号漂移/切块破碎/无动作。"""
        if rec["hit_at_3"] == 0:
            return "CODE_DRIFT" if "/" in row["ground_truth"] else "NO_ACTION"
        if rec["scores"]["context_recall"] < 0.6:
            return "CHUNK_BROKEN"
        return "NONE"

    def run(self, dataset: List[Dict]) -> Dict:
        """批量评测 RAG 轨道样本并输出整体/分类指标。"""
        # 仅 WO2_BASELINE 具备可验证 ground_truth；补充24条归 Agent 评测
        rag_rows = [r for r in dataset if r["source"] == "WO2_BASELINE"]
        details = [self.eval_sample(r) for r in rag_rows]
        n = len(details)
        overall = {
            "context_recall": round(sum(d["scores"]["context_recall"]
                                        for d in details) / n, 4),
            "faithfulness": round(sum(d["scores"]["faithfulness"]
                                      for d in details) / n, 4),
            "answer_relevance": round(sum(d["scores"]["answer_relevance"]
                                          for d in details) / n, 4),
            "hit_at_3": round(sum(d["hit_at_3"] for d in details) / n, 4),
        }
        lm_keys = ("context_recall", "answer_relevance")
        legacy_overall = {k: round(sum(d["legacy_scores"][k]
                                       for d in details) / n, 4)
                          for k in lm_keys}
        legacy_overall["note"] = "修正前口径真实复算，仅作方法对照，不作验收依据"
        agg: Dict[str, List] = {}
        for row, d in zip(rag_rows, details):
            s = agg.setdefault(row.get("device_model", "通用"), [0, 0.0, 0])
            s[0] += 1
            s[1] += d["scores"]["context_recall"]
            s[2] += d["hit_at_3"]
        by_cat = {k: {"n": v[0], "context_recall": round(v[1] / v[0], 4),
                      "hit_at_3": round(v[2] / v[0], 4)}
                  for k, v in sorted(agg.items())}
        failures = [{"test_id": d["test_id"], "question": d["question"],
                     "error_type": ft, "scores": d["scores"],
                     "retrieved": d["retrieved"],
                     "trace_id": f"EVAL-{d['test_id']}"}
                    for row, d in zip(rag_rows, details)
                    if (ft := self.failure_type(d, row)) != "NONE"]
        detector = RagMetrics.detector_validation(
            [{"source_doc": "50个故障案例库.md", "section": "案例01"}])
        return {"schema": "wo5.rag_eval/v2", "evaluated": n,
                "retrieval_config": RagEvaluator.retrieval_config(),
                "overall": overall, "legacy_metrics_comparison": legacy_overall,
                "faithfulness_detector_validation": detector,
                "by_device_category": by_cat,
                "targets": Wo5Config.RAG_TARGETS,
                "failures": failures, "details": details,
                "latency": self.retriever.latency_stats(),
                "proxy": Wo5Config.PROXIES["rag_eval"]}


if __name__ == "__main__":
    """脚本入口：加载 v2 数据集并执行 RAG 三指标评测。"""
    dataset = [json.loads(line) for line in
               Wo5Config.DATASET_V2.read_text(encoding="utf-8").splitlines()
               if line.strip()]
    out = RagEvaluator().run(dataset)
    Wo5Config.RAG_EVAL.write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WO5 RAG EVAL n:", out["evaluated"], out["overall"],
          "failures:", len(out["failures"]))
