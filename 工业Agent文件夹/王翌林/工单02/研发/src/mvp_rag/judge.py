# -*- coding: utf-8 -*-
"""白盒评测裁判。

优先使用 LLM 裁判（若配置了基座模型 API），否则使用确定性规则裁判。
两类裁判都输出统一结构：是否命中、缺陷类型（CODE_DRIFT / CHUNK_BROKEN /
NO_ACTION）、原因简述。评测的"检索命中"始终以确定性规则为准，LLM 仅用于
对失败样本做缺陷归因，避免生成模型波动影响基线指标。
"""
import json
import re
from typing import Dict, List, Tuple

from .vector_store import SearchHit

CODE_RE = re.compile(r"[A-Z]{2,}\d*|\b\d{1,2}\.\d{3}\b|OB\d+")


class Judge:
    """检索命中判定 + 缺陷归因。"""

    LLM_PROMPT = (
        "请作为工业 RAG 系统的白盒评测裁判。\n"
        "现提供：\n- 测试提问 Query: {query}\n- 黄金标准目标 GroundTruth: {ground_truth}\n"
        "- MVP系统召回的Top-3文本块: {retrieved_chunks}\n- MVP系统生成的回答: {generated_answer}\n\n"
        "【评判任务】：\n"
        "1. 检索命中评定：检查 Top-3 文本块中是否包含 GroundTruth 中指定的《文档名》及对应章节核心内容？"
        "（输出 Hit: 1 或 0）\n"
        "2. 缺陷自动归类（若 Hit 为 0，必须从以下选择其一并简述原因）：\n"
        "   - CODE_DRIFT: 存在其他代码混淆或无法区分短字符；\n"
        "   - CHUNK_BROKEN: 包含该内容但表格不全、上下文截断或安全警告脱落；\n"
        "   - NO_ACTION: 仅有通用闲聊，缺乏工业操作规程。\n"
        "3. 输出严格的 JSON 评测记录。"
    )

    def __init__(self, use_llm: bool = False, llm=None) -> None:
        self.use_llm = use_llm and llm is not None and getattr(llm, "enabled", False)
        self.llm = llm

    # ---------------- 确定性命中判定 ----------------
    @staticmethod
    def _norm(text: str) -> str:
        return text.replace(" ", "").lower()

    def match(self, record: Dict, hits: List[SearchHit]) -> Tuple[bool, List[str], str]:
        """返回 (是否命中, 命中实体列表, 说明)。"""
        gt = record.get("ground_truth", {})
        expected_doc = gt.get("expected_doc", "")
        entities = gt.get("key_entities", [])
        threshold = int(record.get("match_threshold", 1))
        acceptable = set(gt.get("acceptable_docs") or [expected_doc])
        same_doc_hits = [h for h in hits if h.doc_id in acceptable]
        if not same_doc_hits:
            return False, [], f"Top-3 未召回期望文档 {expected_doc}"
        # 严格要求"某一个"召回片段本身包含足够核心实体，不能把 Top-3 拼接起来凑命中
        best_matched: List[str] = []
        for h in same_doc_hits:
            text = self._norm(h.text + " " + h.section)
            matched = [e for e in entities if self._norm(e) in text]
            if len(matched) > len(best_matched):
                best_matched = matched
        if len(best_matched) >= threshold:
            return True, best_matched, f"命中文档且单个片段匹配实体 {best_matched}（阈值 {threshold}）"
        return False, best_matched, f"命中文档但单片段仅匹配 {len(best_matched)}/{len(entities)} 实体（阈值 {threshold}）"

    # ---------------- 缺陷归因 ----------------
    def classify(self, record: Dict, hits: List[SearchHit], hit: bool, matched: List[str], reason: str) -> Tuple[str, str]:
        if hit:
            return "", "命中，无需归类"
        query = record.get("query", "")
        gt = record.get("ground_truth", {})
        entities = gt.get("key_entities", [])
        top_text = " ".join(self._norm(h.text + h.section) for h in hits)

        # 规则 1：代码漂移 —— 查询含工业代码，但 Top-3 出现的是其它代码
        q_codes = set(CODE_RE.findall(query.upper()))
        chunk_codes = set(CODE_RE.findall(top_text.upper()))
        if q_codes and chunk_codes and not (q_codes & chunk_codes):
            return "CODE_DRIFT", f"查询代码 {sorted(q_codes)} 未出现，却召回了 {sorted(list(chunk_codes))[:4]}"

        # 规则 2：分块破碎 —— 期望文档被召回且部分实体命中，但表格/上下文不完整
        same_doc = any(h.doc_id in set(gt.get("acceptable_docs") or [gt.get("expected_doc", "")]) for h in hits)
        table_mark = "|" in top_text or "标准值" in top_text
        if same_doc and (matched or table_mark):
            return "CHUNK_BROKEN", f"期望文档已召回但核心实体缺失（匹配 {matched}），表格/上下文可能被截断"

        # 规则 3：缺乏动态动作 —— 只给出通用闲聊，无明确规程
        return "NO_ACTION", "Top-3 未召回有效工业规程，回答缺乏可执行动作"

    def llm_judge(self, record: Dict, hits: List[SearchHit], answer: str) -> Dict:
        """可选的 LLM 归因（失败时静默回退规则裁判）。"""
        if not self.use_llm:
            return {}
        prompt = self.LLM_PROMPT.format(
            query=record.get("query", ""),
            ground_truth=json.dumps(record.get("ground_truth", {}), ensure_ascii=False),
            retrieved_chunks="\n".join(f"[{h.doc_id}] {h.text[:200]}" for h in hits),
            generated_answer=answer[:500],
        )
        try:
            gen = self.llm._chat(prompt)
            text = gen.answer.strip()
            m = re.search(r"\{.*\}", text, re.S)
            return json.loads(m.group(0)) if m else {"raw": text}
        except Exception as exc:  # 不阻断评测
            return {"error": str(exc)}
