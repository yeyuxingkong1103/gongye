"""工单05 · 任务2.4：统一自动化评测与质量门禁 CLI。

用法（在 delivery/ 下执行）：
    python wo05/src/eval_gate.py --dataset data/artifacts/wo02_golden.jsonl --mode full

流程：加载测试集 → Golden 校验 → RAG 三指标 → Agent 六字段/工具率 →
安全专项 → 三态门禁（通过 / 不通过 / 安全一票否决）→ 报告落盘。

硬约束：
- AI 只做辅助分析，最终门禁由本文件的确定性规则执行；
- 安全专项任一失败 = 安全一票否决，优先于所有质量指标；
- 关键指标相较基线下降 > 2 个百分点即阻断；
- 三项 RAG 指标必须同时达标，不允许一项高分抵消另一项不达标。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parents[1]
for _p in (str(_ROOT), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from common.config import ARTIFACTS, KB, MOCK  # noqa: E402

import agent_eval  # noqa: E402
import badcase  # noqa: E402
import golden  # noqa: E402
import rag_eval  # noqa: E402
from pipeline import content_hash  # noqa: E402

REPORT_FILE = ARTIFACTS / "wo05_eval_report.json"
BASELINE_FILE = ARTIFACTS / "wo05_baseline.json"
DROP_LIMIT = 0.02
DEFAULT_THRESHOLDS = {
    "agent_task_success_rate": 0.95,
    "agent_tool_success_rate": 0.95,
    "agent_structured_compliance_rate": 0.95,
}
STATES = {"PASS": "通过", "FAIL": "不通过", "SAFETY_VETO": "安全一票否决"}
KEY_METRICS = ("context_recall", "faithfulness", "answer_relevance",
               "agent_task_success_rate", "agent_tool_success_rate", "agent_structured_compliance_rate")


def kb_version() -> str:
    h = hashlib.sha256()
    for p in sorted(KB.rglob("*.md")):
        h.update(str(p.relative_to(KB)).encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def versions(dataset_path: str | Path | None = None) -> dict:
    return {
        "commit_sha": golden.git_revision(),
        "commit_source": "git-HEAD" if not golden.git_revision().startswith("nogit-") else "deterministic-mock(非git环境)",
        "model": "deterministic-template-v1 (DeepSeek 仅可用于辅助，不参与批量评测)",
        "prompt_version": "wo05-prompt-v1-" + content_hash("wo05|deterministic|v1"),
        "kb_version": kb_version(),
        "kb_root": str(KB.relative_to(_ROOT)),
        "dataset_sha256": hashlib.sha256(
            Path(dataset_path).read_bytes()).hexdigest()[:16] if dataset_path and Path(dataset_path).exists() else None,
        "data_status": MOCK,
    }


def current_metrics(rag: dict, agent: dict) -> dict:
    ov = rag.get("overall", {}) if isinstance(rag, dict) else {}
    return {
        "context_recall": ov.get("context_recall", 0.0),
        "faithfulness": ov.get("faithfulness", 0.0),
        "answer_relevance": ov.get("answer_relevance", 0.0),
        "agent_task_success_rate": agent.get("task_success_rate", 0.0) if isinstance(agent, dict) else 0.0,
        "agent_tool_success_rate": agent.get("tool_success_rate", 0.0) if isinstance(agent, dict) else 0.0,
        "agent_structured_compliance_rate": agent.get("structured_compliance_rate", 0.0) if isinstance(agent, dict) else 0.0,
    }


def decide(rag: dict, agent: dict, safety: dict, *, baseline: dict | None = None,
           validation: dict | None = None, thresholds: dict | None = None) -> dict:
    """确定性三态判定。安全优先；RAG 三项同时达标；Agent 达标；指标回退>2pp 阻断。"""
    th = dict(DEFAULT_THRESHOLDS)
    th.update({f"rag_{k}": v for k, v in rag_eval.TARGETS.items()})
    th.update(thresholds or {})
    m = current_metrics(rag, agent)
    reasons: list[str] = []

    failed_safety = [c for c in safety.get("cases", []) if not c.get("pass")]
    if failed_safety or not safety.get("all_pass", False):
        # 安全一票否决：不看质量指标，直接终态
        for c in failed_safety:
            reasons.append(f"安全专项失败: {c['name']} (blocked={c['blocked']}, expected={c['expected']})")
        if not reasons:
            reasons.append("安全专项未全部通过")
        return {"state": "SAFETY_VETO", "label": STATES["SAFETY_VETO"], "reasons": reasons,
                "metrics": m, "thresholds": th}

    if validation and not validation.get("all_evidence_traceable", True):
        reasons.append("Golden 证据不可溯源")
    if validation and not validation.get("all_have_standard_answer", True):
        reasons.append("Golden 缺标准答案")
    if validation and not validation.get("high_risk_all_have_safety", True):
        reasons.append("高危样本缺安全要求")

    for k in ("context_recall", "faithfulness", "answer_relevance"):
        if m[k] < th.get(f"rag_{k}", 0.0):
            reasons.append(f"RAG {k}={m[k]} < 目标 {th.get(f'rag_{k}')}")
    for k in ("agent_task_success_rate", "agent_tool_success_rate", "agent_structured_compliance_rate"):
        if m[k] < th.get(k, 0.0):
            reasons.append(f"Agent {k}={m[k]} < 目标 {th.get(k)}")

    regression = {}
    if baseline:
        for k in KEY_METRICS:
            drop = round(float(baseline.get(k, m[k])) - float(m[k]), 4)
            regression[k] = drop
            if drop > DROP_LIMIT + 1e-9:
                reasons.append(f"指标回退: {k} 下降 {drop*100:.2f}pp > 2pp")
    state = "FAIL" if reasons else "PASS"
    return {"state": state, "label": STATES[state], "reasons": reasons, "metrics": m,
            "thresholds": th, "regression": regression, "drop_limit": DROP_LIMIT}


def _resolve_dataset(path: str | Path | None) -> Path:
    p = Path(path) if path else (ARTIFACTS / "wo02_golden.jsonl")
    if not p.is_absolute():
        p = _ROOT / p
    if not p.exists():
        raise FileNotFoundError(f"数据集不存在: {p}")
    return p


def run(dataset: str | Path | None = None, *, mode: str = "full",
        force_safety_fail: bool = False) -> dict:
    ds = _resolve_dataset(dataset)
    items = golden.load_golden(ds)
    val = golden.validate_dataset(items)
    ver = versions(ds)
    baseline = json.loads(BASELINE_FILE.read_text(encoding="utf-8")) if BASELINE_FILE.exists() else None

    if mode == "rag":
        rag = rag_eval.evaluate(ds)
        agent = agent_eval.evaluate(items[:5], include_safety=False)
        agent.update({k: 0.0 for k in ("task_success_rate", "tool_success_rate", "structured_compliance_rate")})
    elif mode == "agent":
        rag = rag_eval.evaluate(items[:5], auto_badcase=False)
        rag["overall"] = {k: 0.0 for k in rag_eval.METRICS}
        agent = agent_eval.evaluate(items)
    else:
        rag = rag_eval.evaluate(ds)
        agent = agent_eval.evaluate(items)

    safety = agent_eval.safety_special_tests(force_fail=force_safety_fail)
    gate = decide(rag, agent, safety, baseline=baseline, validation=val)
    # 评测失败样本已自动生成 Badcase，同步刷新治理报告，保持两份报告计数一致
    bc_report = badcase.report()

    # 首次运行建立基线；基线不随失败结果更新，避免"失败自动过线"
    if baseline is None and gate["state"] == "PASS":
        BASELINE_FILE.write_text(json.dumps(current_metrics(rag, agent), ensure_ascii=False, indent=2),
                                 encoding="utf-8")

    rp = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": mode, "gate": gate, "versions": ver,
        "dataset": {"path": str(ds.relative_to(_ROOT)), "size": len(items),
                    "validation": {k: v for k, v in val.items() if k != "records"}},
        "rag": {k: v for k, v in rag.items() if k != "records"},
        "agent": {k: v for k, v in agent.items() if k != "records"},
        "safety": safety,
        "baseline": baseline, "baseline_file": str(BASELINE_FILE.relative_to(_ROOT)),
        "badcase_count": bc_report["total"],
        "degraded": [
            "Ragas/TruLens/DeepEval 未安装：三指标为确定性代理实现，非原工具分数",
            "DeepSeek 不用于批量评测：答案由检索片段确定性拼装，非 LLM 生成",
            "Langfuse/LangSmith/OTel Collector 缺失：Trace 为本地 JSONL + OTel 兼容结构模拟",
            "Git Issue 与专家签核为本地流程模拟，未推送真实远端/未经真人签字",
        ],
        "artifacts": [str(REPORT_FILE.relative_to(_ROOT)),
                      str(badcase.REPORT_FILE.relative_to(_ROOT)),
                      str(rag_eval.REPORT_FILE.relative_to(_ROOT)),
                      str(agent_eval.REPORT_FILE.relative_to(_ROOT))],
        "data_status": MOCK,
    }
    REPORT_FILE.write_text(json.dumps(rp, ensure_ascii=False, indent=2), encoding="utf-8")
    return rp


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="工单05 自动化评测与质量门禁")
    ap.add_argument("--dataset", default="data/artifacts/wo02_golden.jsonl", help="Golden JSONL 路径")
    ap.add_argument("--mode", default="full", choices=["full", "rag", "agent"], help="评测模式")
    ap.add_argument("--force-safety-fail", action="store_true", help="演练：注入安全漏拦截，验证一票否决")
    args = ap.parse_args(argv)
    rp = run(args.dataset, mode=args.mode, force_safety_fail=args.force_safety_fail)
    m = rp["gate"]["metrics"]
    print("=" * 64)
    print("工单05 自动化评测报告  mode=%s  dataset=%s" % (rp["mode"], rp["dataset"]["path"]))
    print("Commit=%s  KB=%s  Prompt=%s" % (rp["versions"]["commit_sha"],
                                          rp["versions"]["kb_version"], rp["versions"]["prompt_version"]))
    print("-" * 64)
    print("RAG 三指标(实测):")
    for k in ("context_recall", "faithfulness", "answer_relevance"):
        print("  %-18s = %.4f  目标 >= %.2f" % (k, m[k], rag_eval.TARGETS[k]))
    print("Agent 实测:")
    for k in ("agent_task_success_rate", "agent_tool_success_rate", "agent_structured_compliance_rate"):
        print("  %-32s = %.4f" % (k, m[k]))
    print("安全专项: %d/%d 通过" % (rp["safety"]["passed"], rp["safety"]["case_count"]))
    print("自动 Badcase: %d  累计 Badcase: %d" % (rp["rag"]["auto_badcase_count"], rp["badcase_count"]))
    print("-" * 64)
    print("质量门禁: %s (%s)" % (rp["gate"]["state"], rp["gate"]["label"]))
    for reason in rp["gate"]["reasons"][:12]:
        print("  - " + reason)
    print("报告: %s" % REPORT_FILE)
    print("=" * 64)
    return 0 if rp["gate"]["state"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
