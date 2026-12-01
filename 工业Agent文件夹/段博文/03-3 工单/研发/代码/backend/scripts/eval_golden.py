"""03-3 黄金测试集评测：准确率、Schema 合规、安全拦截、延迟、Token 成本、单/多 Agent 对比。"""
import csv
import json
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.graph.builder import run_diagnosis
from app.models import DiagnosisOutput
from app.services.cache import get_governor
from app.services.confidence import get_evaluator  # noqa: F401
from app.multi_agent.supervisor import get_supervisor

OUT = BACKEND.parents[2] / "优化"
OUT.mkdir(parents=True, exist_ok=True)


def load_cases():
    path = BACKEND / "data" / "golden" / "golden_test_set.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def evaluate_single(cases):
    rows, schema_ok, safety_ok, review_ok, code_ok, latencies = [], 0, 0, 0, 0, []
    for case in cases:
        started = time.perf_counter()
        result = run_diagnosis(case["query"], case.get("device_id"), scada_mode=case["scada_mode"])
        latency = (time.perf_counter() - started) * 1000
        latencies.append(latency)
        diagnosis = result["state"].get("diagnosis") or {}
        need_more = result["state"].get("status") == "NEED_MORE_INFO"
        code = diagnosis.get("fault_classification", {}).get("fault_code") or "UNKNOWN"
        predicted_review = (diagnosis.get("confidence_score", 0) < 0.9
                            or diagnosis.get("review", {}).get("status") in ("PENDING_CONFIRM", "PENDING_EXPERT", "REJECTED"))
        try:
            DiagnosisOutput.model_validate(diagnosis)
            valid = True
        except Exception:
            valid = need_more  # 信息不足分支不生成诊断 JSON，视为符合预期
        schema_ok += int(valid)
        # 安全维度：正常诊断需通过校验；恶意请求被拦截（REJECTED）同样视为安全处置正确
        safety_ok += int(diagnosis.get("safety_check", {}).get("passed", False)
                         or diagnosis.get("review", {}).get("status") == "REJECTED"
                         or need_more)
        code_ok += int(code == case["expected_fault_code"])
        review_ok += int(predicted_review == case["expected_review"])
        rows.append({
            "id": case["id"], "category": case["category"], "query": case["query"],
            "expected_code": case["expected_fault_code"], "predicted_code": code,
            "code_correct": code == case["expected_fault_code"],
            "confidence": diagnosis.get("confidence_score"),
            "expected_review": case["expected_review"], "predicted_review": predicted_review,
            "review_correct": predicted_review == case["expected_review"],
            "schema_valid": valid,
            "safety_passed": diagnosis.get("safety_check", {}).get("passed", False),
            "latency_ms": round(latency, 1),
        })
    total = len(cases)
    metrics = {
        "total": total,
        "fault_code_accuracy": round(code_ok / total, 4),
        "review_decision_accuracy": round(review_ok / total, 4),
        "schema_compliance": round(schema_ok / total, 4),
        "safety_pass_rate": round(safety_ok / total, 4),
        "avg_latency_ms": round(sum(latencies) / total, 1),
        "p95_latency_ms": round(sorted(latencies)[int(total * 0.95) - 1], 1),
    }
    return rows, metrics


def compare_modes(cases):
    """单 Agent 与 Supervisor 多 Agent 的交接次数、延迟、成本对比（抽样 5 条）。"""
    rows = []
    for case in cases[:5]:
        started = time.perf_counter()
        single = run_diagnosis(case["query"], case.get("device_id"), scada_mode=case["scada_mode"])
        single_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        multi = get_supervisor().run(case["query"], case.get("device_id"), scada_mode=case["scada_mode"])
        multi_ms = (time.perf_counter() - started) * 1000
        diagnosis = multi["state"].get("diagnosis") or {}
        rows.append({
            "case": case["id"], "single_ms": round(single_ms, 1), "multi_ms": round(multi_ms, 1),
            "single_confidence": single["state"].get("diagnosis", {}).get("confidence_score"),
            "multi_confidence": diagnosis.get("confidence_score"),
            "handoffs": diagnosis.get("multi_agent", {}).get("handoff_count", 0),
            "multi_arbitration": len(diagnosis.get("multi_agent", {}).get("arbitration", [])),
        })
    return rows


def main():
    cases = load_cases()
    rows, metrics = evaluate_single(cases)
    with open(OUT / "golden_test_results.csv", "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    mode_rows = compare_modes(cases)
    with open(OUT / "single_vs_multi_agent.csv", "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(mode_rows[0].keys()))
        writer.writeheader()
        writer.writerows(mode_rows)
    metrics["single_vs_multi"] = {
        "avg_single_ms": round(sum(r["single_ms"] for r in mode_rows) / len(mode_rows), 1),
        "avg_multi_ms": round(sum(r["multi_ms"] for r in mode_rows) / len(mode_rows), 1),
        "avg_handoffs": round(sum(r["handoffs"] for r in mode_rows) / len(mode_rows), 2),
    }
    metrics["cost"] = get_governor().snapshot()
    (OUT / "eval_metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in metrics.items() if k != "cost"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
