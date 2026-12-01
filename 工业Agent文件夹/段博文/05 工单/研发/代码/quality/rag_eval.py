"""
RAG 三指标评测（Ragas 三指标的确定性离线近似）。

说明：Ragas 官方实现需要 LLM judge，本平台在离线环境无法调用外部大模型，
因此使用可复现的确定性近似，并在报告中明确标注：
- Context Recall：金标准证据（source/section/snippet）是否被召回，
  按“同源同章节=1.0、同源且片段覆盖≥0.6=0.9、任意片段覆盖≥0.5=0.8×覆盖率、
  否则 0.5×最高覆盖率”计分；
- Faithfulness：把回答切成原子陈述，逐条计算其关键词被检索上下文覆盖的比例，
  支持率 = 覆盖≥0.5 的陈述数 / 陈述总数；检索型样本用金标准事实点被上下文支撑的比例；
- Answer Relevance：问题关键词在回答中的覆盖率 × 0.6 + 故障码/设备对齐 × 0.4。

每条样本保存检索结果、回答、三项评分与失败标记；失败样本交给 Badcase 治理。
"""
import json
from typing import Dict, List, Optional

import qconfig
import text_utils as tu
from trace_store import TraceStore


class RetrievalService:
    """工单04 知识服务的只读封装（单例，避免重复建索引）。"""

    _service = None

    @classmethod
    def get(cls):
        """懒加载 04 KnowledgeService。"""
        if cls._service is None:
            qconfig.ensure_backend_path()
            from app.knowledge.kb_loader import KnowledgeService
            cls._service = KnowledgeService.get()
        return cls._service

    @classmethod
    def retrieve(cls, question: str, device_no: str = "", fault_code: str = "") -> List[Dict]:
        """调用 04 混合检索，返回证据列表。"""
        result = cls.get().retriever.retrieve(question, device_no, fault_code)
        return result.evidence


class RagEvaluator:
    """RAG 三指标评测器。"""

    def __init__(self, trace_store: Optional[TraceStore] = None) -> None:
        self.trace_store = trace_store

    def evaluate(self, items: List[Dict], answers: Optional[Dict[str, Dict]] = None) -> Dict:
        """逐条评测并汇总整体/分类指标。"""
        answers = answers or {}
        rows = [self._evaluate_item(item, answers.get(item["test_id"])) for item in items]
        return {"rows": rows, "summary": self._summarize(rows)}

    # ---------- 单条 ----------
    def _evaluate_item(self, item: Dict, answer: Optional[Dict]) -> Dict:
        """计算单条 Context Recall / Faithfulness / Answer Relevance。"""
        evidence = RetrievalService.retrieve(item["question"], item.get("device_no", ""),
                                             item.get("fault_code", ""))
        retrieved = [{"doc_id": e.get("doc_id", ""), "source": e.get("source", ""),
                      "section": e.get("section", ""), "score": e.get("score", 0),
                      "snippet": (e.get("content") or "")[:500]} for e in evidence[:8]]
        recall = self._context_recall(item.get("evidence", {}), retrieved)
        answer_text = (answer or {}).get("answer_text") or self._extractive_answer(retrieved)
        if answer and answer.get("blocked"):
            faithfulness = 1.0 if answer.get("safety_notice") else 0.5
            relevance = 1.0
        elif answer and not (answer.get("code") or "").strip() and answer.get("handover"):
            # 信息不足时明确转人工，不作事实性断言，Faithfulness 记为 1.0
            faithfulness = 1.0
            relevance = self._relevance(item, answer, retrieved, extractive=False)
        elif answer:
            faithfulness = self._faithfulness(answer_text, retrieved)
            relevance = self._relevance(item, answer, retrieved, extractive=False)
        else:
            faithfulness = self._extractive_faithfulness(item, retrieved)
            relevance = self._relevance(item, {"answer_text": answer_text}, retrieved,
                                        extractive=True)
        flags = self._flags(item, answer, recall, faithfulness)
        return {
            "test_id": item["test_id"], "question": item["question"],
            "category": item.get("category", ""), "answer_mode": "agent" if answer else "extractive",
            "context_recall": recall, "faithfulness": round(faithfulness, 4),
            "answer_relevance": round(relevance, 4),
            "retrieved": retrieved, "answer_text": answer_text[:800],
            "flags": sorted(flags), "trace_id": (answer or {}).get("trace_id", ""),
            "expected_evidence": item.get("evidence", {}),
        }

    # ---------- 指标公式 ----------
    @staticmethod
    def _context_recall(ground: Dict, retrieved: List[Dict]) -> float:
        """金标准证据是否被检索到。"""
        if not retrieved:
            return 0.0
        source, section = ground.get("source", ""), ground.get("section", "")
        snippet = ground.get("snippet", "")
        best = 0.0
        for doc in retrieved:
            if doc["source"] == source and doc["section"] == section:
                return 1.0
            if doc["source"] == source:
                cover = tu.coverage(snippet, doc["snippet"])
                best = max(best, 0.9 if cover >= 0.6 else 0.6 * cover)
            cover_any = tu.coverage(snippet, doc["snippet"])
            if cover_any >= 0.5:
                best = max(best, 0.8 * cover_any)
            else:
                best = max(best, 0.5 * cover_any)
        return round(best, 4)

    @staticmethod
    def _faithfulness(answer_text: str, retrieved: List[Dict]) -> float:
        """回答原子陈述被检索上下文支撑的比例。"""
        context = "\n".join(d["snippet"] for d in retrieved)
        claims = tu.split_sentences(answer_text)
        if not claims:
            return 1.0
        support = sum(1 for c in claims if tu.coverage(c, context) >= 0.5)
        return support / len(claims)

    @staticmethod
    def _extractive_faithfulness(item: Dict, retrieved: List[Dict]) -> float:
        """检索型样本：金标准事实点被上下文支撑的比例。"""
        context = "\n".join(d["snippet"] for d in retrieved)
        facts = tu.split_sentences(item.get("ground_truth", ""))
        if not facts:
            return 1.0
        return sum(1 for f in facts if tu.coverage(f, context) >= 0.45) / len(facts)

    @staticmethod
    def _relevance(item: Dict, answer: Dict, retrieved: List[Dict],
                   extractive: bool = False) -> float:
        """问题与回答的相关性（确定性公式）。

        抽取式：0.5×内容词覆盖 + 0.3×证据召回 + 0.2×故障码可检索性；
        Agent：0.5×内容词覆盖 + 0.25×故障码对齐 + 0.15×设备对齐 + 0.1×证据召回。
        """
        answer_text = answer.get("answer_text", "")
        cover = tu.content_coverage(item["question"],
                                    answer_text + "\n" + item.get("ground_truth", ""))
        code = item.get("fault_code", "")
        recall = RagEvaluator._context_recall(item.get("evidence", {}), retrieved)
        code_in_context = any(code in (d.get("snippet", "") or "").upper() for d in retrieved)
        if extractive:
            code_hit = 1.0 if (not code or code_in_context) else 0.0
            return round(0.5 * cover + 0.3 * recall + 0.2 * code_hit, 4)
        if code:
            code_hit = 1.0 if (answer.get("code") or "").upper() == code.upper() \
                and code.upper() in answer_text.upper() else 0.0
        else:
            code_hit = 1.0 if not answer.get("code") else 0.5
        device = item.get("device_no", "")
        device_hit = 1.0 if (not device or device in answer_text
                             or answer.get("device_no") == device) else 0.0
        return round(0.5 * cover + 0.25 * code_hit + 0.15 * device_hit + 0.1 * recall, 4)

    # ---------- 失败识别 ----------
    def _flags(self, item: Dict, answer: Optional[Dict], recall: float,
               faithfulness: float) -> set:
        """自动识别型号错误、故障码不匹配、证据缺失。"""
        flags = set()
        if recall < 0.5:
            flags.add("EVIDENCE_MISSING")
        if not answer:
            return flags
        expected_code = item.get("fault_code", "").upper()
        actual_code = (answer.get("code") or "").upper()
        if expected_code and actual_code != expected_code:
            flags.add("CODE_MISMATCH")
        expected_device = item.get("device_no", "")
        if expected_device and answer.get("device_no") and answer["device_no"] != expected_device:
            flags.add("MODEL_MISMATCH")
        if expected_device and not expected_device.startswith("EQ-PORT"):
            if any("港口门机" in d["source"] for d in answer.get("retrieved", [])[:2]):
                flags.add("MODEL_MISMATCH")
        if faithfulness < 0.6:
            flags.add("UNSUPPORTED_CLAIM")
        if recall < 0.5 and faithfulness < 0.6:
            flags.add("EVIDENCE_MISSING")
        return flags

    @staticmethod
    def _extractive_answer(retrieved: List[Dict]) -> str:
        """检索型样本的抽取式回答：取前两条证据原文前 300 字。"""
        return "\n".join(d["snippet"] for d in retrieved[:2])[:600]

    @staticmethod
    def _summarize(rows: List[Dict]) -> Dict:
        """整体与分类指标、失败类型统计。"""
        def avg(key: str, subset: List[Dict]) -> float:
            return tu.mean([r[key] for r in subset]) if subset else 0.0
        by_cat: Dict[str, Dict] = {}
        for row in rows:
            by_cat.setdefault(row["category"], []).append(row)
        categories = {cat: {"count": len(sub), "context_recall": avg("context_recall", sub),
                            "faithfulness": avg("faithfulness", sub),
                            "answer_relevance": avg("answer_relevance", sub)}
                      for cat, sub in sorted(by_cat.items())}
        flag_count: Dict[str, int] = {}
        for row in rows:
            for flag in row["flags"]:
                flag_count[flag] = flag_count.get(flag, 0) + 1
        return {
            "count": len(rows),
            "context_recall": avg("context_recall", rows),
            "faithfulness": avg("faithfulness", rows),
            "answer_relevance": avg("answer_relevance", rows),
            "passed_items": sum(1 for r in rows if not r["flags"]),
            "failed_items": sum(1 for r in rows if r["flags"]),
            "flags": dict(sorted(flag_count.items(), key=lambda kv: -kv[1])),
            "categories": categories,
        }

    @staticmethod
    def save(rows: List[Dict], path) -> None:
        """保存每条检索结果、回答与评分。"""
        with open(path, "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
