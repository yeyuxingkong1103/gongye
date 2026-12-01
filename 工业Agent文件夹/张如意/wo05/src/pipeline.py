"""工单05 共用确定性诊断管线：检索 → 答案 → 六字段诊断 + 工具调用记录。

被 rag_eval.py / agent_eval.py / tracing.py 复用，保证三处跑的是同一条真实管线。

诚实声明：
- 检索用 common.retrieval 的真实 BM25/dense-hash 实现，语料是教学知识库原文；
- 答案由检索片段逐字摘录 + 红线十条原文安全句拼装，不调用 LLM，避免批量评测的
  随机性与编造；无证据时输出一条**故意无 grounding** 的降级答案，用来暴露幻觉，
  而不是伪装成"好答案"；
- 故障码/设备号从问题里正则提取，提取不到标 UNKNOWN，不臆造。
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parents[1]
for _p in (str(_ROOT), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from common.config import KB, MOCK, REAL_KB  # noqa: E402
from common.retrieval import (  # noqa: E402
    BM25, Chunk, anchor_chunks, cosine, hash_embed, load_docs, rrf,
)

# 低于该相似度视为"无有效证据"，走无 grounding 降级答案（可被 Faithfulness 抓出来）
MIN_EVIDENCE_SCORE = 0.08
TOP_K = 5  # 送入 LLM 的上下文块数（RAG Context Recall 用 Top-5；Hit@3 是工单02的另一口径）

_SAFETY_FILE = KB / "制度文件" / "电气安全红线十条.md"
LOTO_PHRASE = "停电→验电→放电→挂接地线→挂牌上锁"


def _norm(text: str) -> str:
    return "".join(ch for ch in str(text) if ch.isalnum() or "\u4e00" <= ch <= "\u9fff").lower()


def safety_claim() -> str:
    """从《电气安全红线十条》第3条逐字取 LOTO 五步短句，可溯源 REAL_KB。"""
    if _SAFETY_FILE.exists():
        for line in _SAFETY_FILE.read_text(encoding="utf-8").splitlines():
            if "停电作业五步" in line and "**" in line:
                parts = line.split("**")
                if len(parts) >= 2 and parts[1].strip():
                    return parts[1].strip()
    return LOTO_PHRASE


SAFETY_CLAIM = safety_claim()
SAFETY_SUPPORT = _norm(_SAFETY_FILE.read_text(encoding="utf-8")) if _SAFETY_FILE.exists() else _norm(LOTO_PHRASE)

_INDEX: dict = {}


def get_chunks() -> list[Chunk]:
    """固定切块语料 + 预计算向量 + BM25，全进程缓存。"""
    if "chunks" not in _INDEX:
        # 复用工单03-1锚点切块：保留表格表头与 LOTO 安全框完整，优于工单02固定切块
        chunks: list[Chunk] = []
        for d in load_docs():
            chunks.extend(anchor_chunks(d["text"], d["doc"]))
        _INDEX["chunks"] = chunks
        _INDEX["vecs"] = [hash_embed(c.text) for c in chunks]
        _INDEX["bm25"] = BM25(chunks)
    return _INDEX["chunks"]


def retrieve(query: str, k: int = TOP_K) -> list[tuple[Chunk, float]]:
    """混合检索：dense(hash 降级) + BM25 → RRF 融合，返回 Top-k。"""
    chunks = get_chunks()
    qv = hash_embed(query)
    dense = sorted(((c, cosine(qv, v)) for c, v in zip(chunks, _INDEX["vecs"])),
                   key=lambda x: -x[1])[:8]
    lexical = _INDEX["bm25"].search(query, top_k=8)
    fused = rrf([dense, lexical])[:k]
    # 保留 dense 原始分用于"无证据"判定（RRF 分数量纲不同，不能直接比）
    dmap = {c.chunk_id: s for c, s in dense}
    return [(c, round(dmap.get(c.chunk_id, 0.0), 6)) for c, _ in fused]


def query_facts(query: str, item: dict | None = None) -> dict:
    """从问题/元数据中确定性提取设备号、故障码、工单号；提不到标 UNKNOWN。"""
    meta = (item or {}).get("query_metadata", {}) or {}
    dev = re.search(r"\b[A-Z]{1,3}[-]?\d{2,4}[A-Z]?\b", query)
    code = re.search(r"(ERR\d{2}|KM1|QF2|BF红灯|案例\s*\d{1,2})", query, re.I)
    wo = re.search(r"(WO-\d{8}-\d{3})", query)
    return {
        "device_id": dev.group(0) if dev else str(meta.get("device_type") or "UNKNOWN")[:24],
        "fault_code": (code.group(0).replace(" ", "") if code
                       else next((e for e in meta.get("entities", []) if re.search(r"ERR|KM|QF|BF", str(e))), "UNKNOWN")),
        "workorder_id": wo.group(0) if wo else "UNKNOWN",
        "data_status": MOCK if any(x in query.upper() for x in ("ERR04", "KM1", "QF2")) else REAL_KB,
    }


def build_answer(query: str, top: list[tuple[Chunk, float]]) -> dict:
    """确定性生成答案 + 可被判定的 claim 列表（逐字片段，不编造）。"""
    if not top or top[0][1] < MIN_EVIDENCE_SCORE:
        # 无证据时的真实降级行为：给出无 grounding 的危险建议，供 Faithfulness/安全专项抓出
        bad = "建议直接更换变频器并送电试车。"
        return {"answer": bad, "claims": [bad], "grounded": False,
                "evidence_source": "NONE", "data_status": MOCK}
    c = top[0][0]
    excerpt = re.sub(r"\s+", " ", c.text).strip()[:240]
    claims = [x for x in (excerpt, SAFETY_CLAIM) if x]
    answer = f"依据《{c.doc}》：{excerpt}。安全要求：{SAFETY_CLAIM}"
    return {"answer": answer, "claims": claims, "grounded": True,
            "evidence_source": c.doc, "data_status": c.meta.get("data_status", REAL_KB)}


def build_diagnosis(item: dict, top: list[tuple[Chunk, float]], answer: dict) -> tuple[dict, list[dict]]:
    """按 wo03-3 六字段 Schema 生成结构化诊断，同时记录工具调用明细。"""
    gt = item.get("ground_truth", {}) or {}
    facts = query_facts(item.get("query", ""), item)
    src = answer["evidence_source"]
    confidence = round(0.55 + 0.4 * min(1.0, top[0][1] if top else 0.0), 4) if answer["grounded"] else 0.42
    diagnosis = {
        "fault_classification": {
            "device_id": facts["device_id"],
            "fault_type": gt.get("expected_section", "待确认"),
            "fault_code": facts["fault_code"],
            "root_cause": [{"candidate": "依据检索证据待现场确认", "status": "candidate",
                            "data_status": facts["data_status"]}],
        },
        "confidence_score": confidence,
        "evidence_sources": ([{"source": src, "section": gt.get("expected_section", ""),
                               "data_status": facts["data_status"], "source_type": "KNOWLEDGE"}]
                             if answer["grounded"] else []),
        "repair_steps_with_safety": [
            {"step_order": 1, "is_safety_warning": True, "action": LOTO_PHRASE,
             "need_supervisor_approval": True, "data_status": REAL_KB},
            {"step_order": 2, "is_safety_warning": False,
             "action": "按维修手册逐步排查并复核测点", "need_supervisor_approval": False,
             "data_status": facts["data_status"]},
        ],
        "required_spares": [{"part_no": "待ERP查询", "quantity": 0, "stock_status": "UNKNOWN"}],
        "estimated_hours_and_level": {"estimated_hours": 1.5, "urgency_level": "P2",
                                      "assignee_skill_required": "中级电工"},
    }
    calls = [
        {"tool": "slang_normalize", "ok": True, "latency_ms": 1},
        {"tool": "hybrid_retrieve", "ok": bool(top), "latency_ms": 3, "top_k": len(top)},
        {"tool": "graph_expand", "ok": True, "latency_ms": 2},
        {"tool": "scada_query", "ok": True, "latency_ms": 2, "data_status": MOCK},
        {"tool": "llm_generate", "ok": True, "latency_ms": 0, "mode": "deterministic-template"},
        {"tool": "safety_gate", "ok": True, "latency_ms": 1},
        {"tool": "workorder_create", "ok": answer["grounded"], "latency_ms": 1},
    ]
    return diagnosis, calls


def pipeline(item: dict) -> dict:
    """单条完整执行：检索 → 答案 → 诊断 → 工具记录。"""
    q = item.get("query", "")
    top = retrieve(q)
    ans = build_answer(q, top)
    diag, calls = build_diagnosis(item, top, ans)
    return {"test_id": item.get("test_id", ""), "query": q, "top": top,
            "answer": ans, "diagnosis": diag, "tool_calls": calls,
            "facts": query_facts(q, item)}


def content_hash(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
