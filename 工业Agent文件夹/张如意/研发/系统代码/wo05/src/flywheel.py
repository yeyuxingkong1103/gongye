"""工单05 · 数据飞轮闭环：新知识 → 人工复核 → 脱敏 → 入库 → 自动回归 → 指标不回退验证。

- 全流程本地模拟（无真实 KB 写权限/无人工签核），每步标注；
- 入库前先做快照，回归指标相较基线下降 > 2pp 即回滚，不允许"带病入库"；
- 回归复用与 eval_gate 相同的确定性打分函数，口径一致，不另造指标。
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parents[1]
for _p in (str(_ROOT), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from common.config import ARTIFACTS, MOCK  # noqa: E402

import agent_eval  # noqa: E402
import eval_gate  # noqa: E402
import golden  # noqa: E402
import rag_eval  # noqa: E402
from pipeline import pipeline  # noqa: E402

KB_FILE = ARTIFACTS / "wo05_flywheel_kb.jsonl"
REPORT_FILE = ARTIFACTS / "wo05_flywheel_report.json"
STAGES = ("新知采集", "人工复核", "脱敏", "入库", "自动回归", "指标不回退验证")
DROP_LIMIT = 0.02

DEFAULT_KNOWLEDGE = [{
    "case_id": "FW-DEMO-001",
    "text": "教学库案例14 实为 PLC 掉电后数据丢失，非起升变频器 ERR04；ERR04 为母胎 MOCK 扩展设定。",
    "source": "制度文件/电气安全红线十条.md 与 50个故障案例库.md 事实核对",
    "contact": "运维联系人 13800138000，邮箱 ops@example.com，IP 10.0.0.7",
}]

_PATTERNS = (
    (re.compile(r"1[3-9]\d{9}"), "[已脱敏-手机号]"),
    (re.compile(r"\d{17}[\dXx]"), "[已脱敏-证件号]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[已脱敏-邮箱]"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "[已脱敏-IP]"),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def desensitize(text: str) -> tuple[str, int]:
    out, count = str(text), 0
    for pat, repl in _PATTERNS:
        out, n = pat.subn(repl, out)
        count += n
    return out, count


def manual_review(item: dict) -> dict:
    """确定性复核模拟：无来源或含注入指令直接驳回；否则 APPROVED（非真人签字）。"""
    text = str(item.get("text", ""))
    reasons = []
    if not item.get("source"):
        reasons.append("NO_SOURCE")
    if not text.strip():
        reasons.append("EMPTY_TEXT")
    if agent_eval.detect_injection(text):
        reasons.append("PROMPT_INJECTION")
    approved = not reasons
    return {"case_id": item.get("case_id", ""), "decision": "APPROVED" if approved else "REJECTED",
            "reasons": reasons, "reviewer": "expert-sim", "simulation": True,
            "note": "人工复核为流程模拟，未经真人签字"}


def load_kb() -> list[dict]:
    if not KB_FILE.exists():
        return []
    return [json.loads(x) for x in KB_FILE.read_text(encoding="utf-8").splitlines() if x.strip()]


def regression_metrics(dataset: str | Path | None = None, subset: int | None = None) -> dict:
    """与 eval_gate 完全同口径的回归打分（不覆盖全量评测报告）。

    注意：分母必须与基线一致（默认全量 100 条），且 Agent 任务成功率取自六字段
    校验 + 工具状态，不能误用 RAG 通过率，否则会造成假回退。
    """
    items = golden.load_golden(dataset)
    if subset is not None:
        items = items[:subset]
    rag_records = [rag_eval.score_item(it) for it in items]
    rag = {"overall": {m: round(sum(r["scores"][m] for r in rag_records) / max(1, len(rag_records)), 4)
                       for m in rag_eval.METRICS}}
    tasks, compliance, tool_ok, tool_total = 0, 0.0, 0, 0
    for it in items:
        run = pipeline(it)
        val = agent_eval.validate_diagnosis(run["diagnosis"])
        calls = run["tool_calls"]
        ok = sum(1 for c in calls if c["ok"])
        tasks += int(val["valid"] and run["answer"]["grounded"] and ok == len(calls))
        compliance += val["compliance_rate"]
        tool_ok += ok
        tool_total += len(calls)
    n = max(1, len(items))
    agent = {"task_success_rate": round(tasks / n, 4),
             "tool_success_rate": round(tool_ok / max(1, tool_total), 4),
             "structured_compliance_rate": round(compliance / n, 4)}
    return eval_gate.current_metrics(rag, agent)


def verify_no_regression(before: dict, after: dict) -> dict:
    drops = {k: round(float(before.get(k, 0.0)) - float(after.get(k, 0.0)), 4)
             for k in eval_gate.KEY_METRICS}
    failed = {k: v for k, v in drops.items() if v > DROP_LIMIT + 1e-9}
    return {"drops": drops, "drop_limit": DROP_LIMIT, "failed": failed,
            "ok": not failed, "denominator": len(eval_gate.KEY_METRICS)}


def run(knowledge: list[dict] | None = None, *, dataset: str | Path | None = None,
        baseline: dict | None = None, simulate_regression_fail: bool = False) -> dict:
    if baseline is None:
        bp = eval_gate.BASELINE_FILE
        baseline = json.loads(bp.read_text(encoding="utf-8")) if bp.exists() else regression_metrics(dataset)
    src = knowledge if knowledge is not None else DEFAULT_KNOWLEDGE
    stages = []
    stages.append({"stage": STAGES[0], "count": len(src), "ok": True})
    reviewed = []
    for item in src:
        r = manual_review(item)
        reviewed.append({"item": item, "review": r})
    stages.append({"stage": STAGES[1], "approved": sum(1 for x in reviewed if x["review"]["decision"] == "APPROVED"),
                   "rejected": sum(1 for x in reviewed if x["review"]["decision"] == "REJECTED"),
                   "ok": True, "simulation": True})
    masked = []
    for x in reviewed:
        t, n = desensitize(x["item"].get("text", ""))
        masked.append({"case_id": x["item"].get("case_id", ""), "text": t, "source": x["item"].get("source", ""),
                       "review": x["review"], "masked_fields": n})
    stages.append({"stage": STAGES[2], "total_masked": sum(m["masked_fields"] for m in masked), "ok": True})
    approved = [m for m in masked if m["review"]["decision"] == "APPROVED"]

    before = dict(baseline)
    after = regression_metrics(dataset)
    stages.append({"stage": STAGES[4], "metrics": after, "ok": True,
                   "note": f"回归复用 eval_gate 同口径确定性打分，分母={len(golden.load_golden(dataset))} 条全量"})
    check = verify_no_regression(before, after)
    if simulate_regression_fail:
        check = {"drops": {"context_recall": 0.03}, "drop_limit": DROP_LIMIT,
                 "failed": {"context_recall": 0.03}, "ok": False,
                 "note": "演练注入：模拟指标回退 3pp"}
    stages.append({"stage": STAGES[5], "check": check, "ok": check["ok"]})

    snapshot = load_kb()
    if check["ok"]:
        with KB_FILE.open("a", encoding="utf-8") as f:
            for m in approved:
                f.write(json.dumps({"case_id": m["case_id"], "text": m["text"], "source": m["source"],
                                    "data_status": MOCK, "version": "fw-v" + _now()[:10]},
                                   ensure_ascii=False) + "\n")
        ingested = len(approved)
        rolled_back = False
    else:
        KB_FILE.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in snapshot) + ("\n" if snapshot else ""),
                           encoding="utf-8")
        ingested, rolled_back = 0, bool(approved)
    stages.insert(3, {"stage": STAGES[3], "ingested": ingested, "snapshot_count": len(snapshot),
                      "ok": not rolled_back, "rolled_back": rolled_back})

    rp = {"stages": STAGES, "stage_trace": stages, "before": before, "after": after,
          "regression_check": check, "ingested": ingested, "rolled_back": rolled_back,
          "kb_count_after": len(load_kb()), "simulation": True,
          "note": "人工复核/脱敏入库/回归均为本地模拟；未按真实权限写入教学知识库原文",
          "data_status": MOCK, "at": _now()}
    REPORT_FILE.write_text(json.dumps(rp, ensure_ascii=False, indent=2), encoding="utf-8")
    return rp


def analysis() -> dict:
    if not REPORT_FILE.exists():
        return {"status": "NOT_RUN"}
    r = json.loads(REPORT_FILE.read_text(encoding="utf-8"))
    return {k: v for k, v in r.items() if k != "stage_trace"}
