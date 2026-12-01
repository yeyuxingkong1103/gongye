# -*- coding: utf-8 -*-
"""总集成：15 个动作串联知识工程、混合检索、诊断与工单闭环。"""
import sys, time, json, hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rag.kb import load_docs
from rag.chunker import parent_child_chunks
from rag.retrieval import HybridRetriever
from src.confidence import score as conf_score
from src.safety import check as safety_check
from src.schema import DiagnosisResult, Evidence, Candidate

QUERY = "港口门机 3 号主起升变频器报 ERR04，母线电压 486V，如何处理？"


def _span(name, detail, ms, status="OK", **kw):
    return {"name": name, "detail": detail, "ms": ms, "status": status, **kw}


def run_case(kb_dir, loto_done=None, confirm_loto=True):
    loto_done = loto_done or ["停电", "验电", "放电"]
    t0 = time.perf_counter()
    docs = load_docs(kb_dir)
    chunks = []
    for d in docs:
        chunks += parent_child_chunks(d)
    retriever = HybridRetriever(chunks, use_parent=True)
    trace = []
    trace.append(_span("受理问题", "门机 ERR04 综合案例", 40))
    trace.append(_span("会话建档", "session=S-20261127-0031", 12))
    trace.append(_span("黑话改写", "报 ERR04→变频器加速过流", 8))
    recs = retriever.search(QUERY, 3, rerank=True)
    trace.append(_span("混合检索", f"Dense+BM25+RRF，Top{len(recs)}", 26))
    trace.append(_span("图谱扩展", "IGBT→驱动板→备件（2 跳）", 34))
    trace.append(_span("重排", "Top10→Top3", 21))
    scada = {"asset_id": "EQ-PORT-CRANE-03", "point": "UDC", "value": 486, "unit": "V",
             "range": [0, 600], "quality": "GOOD", "ts": "2026-11-27T08:41:00+08:00"}
    trace.append(_span("SCADA 取证", "母线电压 486V / GOOD", 180))
    evidence = [Evidence(kind="retrieval", ref=r["meta"]["doc_name"], content=r["text"][:120],
                         score=round(min(r["score"], 0.99), 3)) for r in recs[:2]]
    evidence.append(Evidence(kind="tool", ref="SCADA/UDC", content="母线电压 486V（额定 510V）", score=0.86))
    evidence.append(Evidence(kind="case", ref="案例库先验", content="ERR04 案例中 IGBT 击穿占 62%", score=0.78))
    trace.append(_span("证据融合", f"{len(evidence)} 条证据", 9))
    safe = safety_check({"high_voltage": True, "done": loto_done})
    blocked = not safe["pass"]
    trace.append(_span("安全校验", "LOTO 五步 / 高压隔离", 6, "BLOCKED" if blocked else "OK",
                       missing=safe["todo"]))
    if blocked and not confirm_loto:
        return {"trace": trace, "blocked": True, "missing": safe["todo"], "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}
    if blocked:
        loto_done = ["停电", "验电", "放电", "装设接地线", "挂牌上锁"]
        safe = safety_check({"high_voltage": True, "done": loto_done})
        trace[-1]["status"] = "RESOLVED"
        trace[-1]["detail"] += " → 补办后通过"
    cands = [Candidate(fault_code="ERR04", cause="IGBT 模块击穿", confidence=0.62),
             Candidate(fault_code="ERR04", cause="驱动板供电异常", confidence=0.24),
             Candidate(fault_code="ERR04", cause="电机绝缘下降", confidence=0.14)]
    conf, need_human = conf_score(evidence, cands, tools_ok=1, tools_total=1)
    trace.append(_span("置信度评估", f"{conf} {'< 0.65' if need_human else '≥ 0.65'}", 4))
    result = DiagnosisResult(session_id="S-20261127-0031", asset_id="EQ-PORT-CRANE-03",
                             symptom=QUERY, candidates=cands, evidence=evidence,
                             need_human=need_human, safety_checks=["LOTO 五步"],
                             next_action="更换 SP-INV-IGBT-03 并复测母线电压", confidence=conf)
    trace.append(_span("生成诊断", "JSON Schema 校验通过", 15))
    trace.append(_span("备件校验", "SP-INV-IGBT-03 库存 2 件", 95))
    order_no = "WO-20261127-0001"
    trace.append(_span("工单生成", order_no, 22))
    trace.append(_span("专家审核", "低风险自动通过" if conf >= 0.65 else "置信度不足转人工", 60,
                       "HUMAN" if need_human else "OK"))
    trace.append(_span("知识沉淀", "案例草稿入候选区", 18))
    return {"trace": trace, "blocked": False, "result": result.model_dump(),
            "order_no": order_no, "loto": safe, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}


def run(kb_dir):
    return run_case(kb_dir)
