"""诊断节点（工单03-3）：LLM 生成 6 要素 JSON → Schema 校验 → LOTO 一票否决 → 自愈重试。

- 调用 LLM（DeepSeek flash / 离线 Mock），基于检索证据 + 图谱 + SCADA 生成诊断。
- validate_diagnosis_schema 校验 6 要素；enforce_loto 校验维修首步 LOTO。
- 任一失败 → 注入 self_heal_instruction 重生成，最多 3 次；仍失败 → 标记转人工。
- confidence_gate：置信度 < 0.75 或高风险 → needs_human（不自动派工，但仍生成工单供人工审核）。
"""
from __future__ import annotations

import json

from industrial_diag.agent.prompts import build_diagnosis_messages
from industrial_diag.agent.safety import (
    confidence_gate,
    enforce_loto,
    is_high_risk,
    self_heal_instruction,
    strip_injection,
    validate_diagnosis_schema,
)
from industrial_diag.config import settings
from industrial_diag.llm.client import ChatMessage, get_llm
from industrial_diag.utils.logging import get_logger
from industrial_diag.utils.retry import call_sync

logger = get_logger(__name__)

MAX_DIAG_RETRIES = 3


def run_diagnosis(query: str, evidence_context: str, scada: dict | None,
                  graph_evidence: dict | None, device_type: str = "",
                  max_retries: int = MAX_DIAG_RETRIES) -> dict:
    """返回 {diagnosis, confidence, needs_human, safety_check, llm_attempts, errors}。"""
    llm = get_llm()
    messages = build_diagnosis_messages(query, evidence_context, scada, graph_evidence, device_type)
    safety = {"schema_ok": False, "loto_ok": False, "loto_reason": "",
              "high_risk": False, "injection_blocked": [], "attempts": 0}
    last_errors: list[str] = []
    loto_fail: str | None = None
    diagnosis: dict | None = None

    for attempt in range(1, max_retries + 1):
        safety["attempts"] = attempt
        # 注入剥离（对 user 内容）
        cleaned_msgs = []
        blocked_all: list[str] = []
        for m in messages:
            if m.role == "user":
                txt, blocked = strip_injection(m.content)
                blocked_all.extend(blocked)
                cleaned_msgs.append(ChatMessage(m.role, txt))
            else:
                cleaned_msgs.append(m)
        safety["injection_blocked"] = blocked_all

        try:
            res = call_sync(
                lambda msgs=cleaned_msgs: _acomplete(llm, msgs, json_mode=True),
                timeout=settings.llm.get("timeout", 60), max_retries=1, name="llm_diagnose",
            )
            text = res.value if res.status == "ok" and res.value else ""
        except Exception as e:  # noqa: BLE001
            text = ""
            last_errors = [f"LLM 调用异常: {e}"]
            logger.warning("诊断 LLM 调用失败 attempt=%d: %s", attempt, e)

        obj = _safe_json(text)
        schema_ok, schema_errs = validate_diagnosis_schema(obj)
        loto_ok, loto_msg = (enforce_loto(obj) if schema_ok else (False, "schema 未通过"))
        safety["schema_ok"] = schema_ok
        safety["loto_ok"] = loto_ok
        safety["loto_reason"] = loto_msg
        last_errors = schema_errs
        loto_fail = None if loto_ok else loto_msg

        if schema_ok and loto_ok:
            diagnosis = obj
            break
        # 自愈：把错误回灌给 LLM 重生成（构造新 user 消息）
        heal = self_heal_instruction(last_errors, loto_fail)
        messages = cleaned_msgs + [ChatMessage("user", heal)]
        logger.info("诊断自愈重试 attempt=%d schema=%s loto=%s", attempt, schema_ok, loto_ok)

    if diagnosis is None:
        # 最终兜底：用最后一次 obj 或空壳，强制转人工
        diagnosis = obj if isinstance(obj, dict) else {}
        safety["final_fallback"] = True

    confidence = float(((diagnosis.get("故障诊断") or {}).get("置信度")) or 0.0)
    high_risk = is_high_risk(query, evidence_context,
                             json.dumps(diagnosis, ensure_ascii=False) if diagnosis else "")
    safety["high_risk"] = high_risk
    needs_human, gate_reason = confidence_gate(confidence, high_risk)
    safety["confidence_gate"] = gate_reason
    if not safety.get("schema_ok") or not safety.get("loto_ok"):
        needs_human = True
        safety["confidence_gate"] = (safety.get("confidence_gate", "") +
                                     "；诊断未通过安全校验，强制人工审核").strip("；")

    return {
        "diagnosis": diagnosis,
        "confidence": round(confidence, 4),
        "needs_human": needs_human,
        "safety_check": safety,
        "llm_attempts": safety["attempts"],
        "errors": last_errors,
    }


def _evidence_text(retrieval_result: dict | None, max_chars: int = 3000) -> str:
    """把 RetrievalResult.to_dict() 格式化成 LLM 证据上下文。"""
    if not retrieval_result:
        return "（无检索证据）"
    parts = []
    for i, e in enumerate(retrieval_result.get("evidence") or [], 1):
        if not isinstance(e, dict):
            continue
        txt = e.get("text", "")
        parent = e.get("parent_context", "")
        src = e.get("source_file") or ""
        sec = e.get("section") or ""
        block = f"[证据{i}] {src} {sec}\n{txt}"
        if parent:
            block += f"\n（父上下文）{parent[:400]}"
        parts.append(block)
    ctx = "\n\n".join(parts)
    ge = retrieval_result.get("graph_evidence")
    if ge:
        ctx += "\n\n[图谱推理]\n" + json.dumps(ge, ensure_ascii=False)[:800]
    return ctx[:max_chars]


async def _acomplete(llm, messages, **kwargs):
    return await llm.acomplete(messages, **kwargs)


def _safe_json(text: str) -> dict:
    from industrial_diag.llm.client import _extract_json
    if not text:
        return {}
    return _extract_json(text)
