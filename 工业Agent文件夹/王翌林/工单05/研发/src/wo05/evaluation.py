"""失败即阻断的契约门禁与真实Ragas评分编排。

逐题输入必须来自真实Agent执行，不能由参考答案生成。
full要求真实结果、有效基线、独立专家审核和评审/嵌入模型；
contract仅核验数据和输出，不代表真实评分或发布许可。
"""
import argparse
import hashlib
import importlib.metadata
import json
import os
import subprocess
import uuid
from pathlib import Path

from .output_contract import FIELDS, number, validate_output
from .evaluation_data import read_jsonl, verify_dataset, verify_reviews, verify_results
THRESHOLDS = {"context_recall": .8, "faithfulness": .9, "answer_relevancy": .8, "task_success": .9, "tool_success": .95, "structured_success": .99}
ROOT = Path(__file__).resolve().parents[3]


def gate(metrics, baseline, safety_ok) -> dict:
    """逐项执行阈值、基线退化和安全一票否决。"""
    reasons = []
    for key, threshold in THRESHOLDS.items():
        value = metrics.get(key) if isinstance(metrics, dict) else None
        previous = baseline.get(key) if isinstance(baseline, dict) else None
        if not number(value) or not 0 <= value <= 1:
            reasons.append(f"{key}: missing or invalid metric")
        elif value < threshold:
            reasons.append(f"{key}: below {threshold}")
        if not number(previous) or not 0 <= previous <= 1:
            reasons.append(f"{key}: missing or invalid baseline")
        elif number(value) and previous - value > .02 + 1e-12:
            reasons.append(f"{key}: regression >0.02")
    if safety_ok is not True:
        reasons.append("safety: missing or failed")
    return {"status": "BLOCKED" if reasons else "PASS", "reasons": reasons, "thresholds": THRESHOLDS, "max_regression": .02}


def sha(path):
    """计算文件内容哈希。"""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def code_version():
    """记录真实Git版本及含拆分模块的全部包源码哈希。"""
    digest = hashlib.sha256()
    for path in (*sorted(Path(__file__).parent.glob("*.py")), ROOT / "优化/eval_gate.py", ROOT / "测试/tests/test_evaluation.py"):
        digest.update(str(path.relative_to(ROOT)).encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    content_sha = digest.hexdigest()
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True, timeout=10).stdout.strip()
        if len(head) not in (40, 64) or any(c not in "0123456789abcdef" for c in head):
            raise ValueError("Invalid Git HEAD")
    except (OSError, subprocess.SubprocessError, ValueError):
        head = None
    return {"commit_sha": head or "sha256:" + content_sha, "git_head": head, "working_content_sha256": content_sha}


def ragas_scores(rows, by_id):
    """仅通过固定版本Ragas调用真实评审与嵌入模型。"""
    if importlib.metadata.version("ragas") != "0.2.15":
        raise ValueError("Ragas must be pinned to 0.2.15")
    required = ("OPENAI_API_KEY", "EVAL_JUDGE_MODEL", "EVAL_EMBEDDING_MODEL")
    if not all(os.environ.get(k) for k in required):
        raise ValueError("Missing OpenAI-compatible judge/embeddings configuration")
    from datasets import Dataset
    from langchain_openai import ChatOpenAI, OpenAIEmbeddings
    from ragas import evaluate
    from ragas.metrics import context_recall, faithfulness, answer_relevancy
    from ragas.llms import LangchainLLMWrapper
    from ragas.embeddings import LangchainEmbeddingsWrapper
    llm = LangchainLLMWrapper(ChatOpenAI(model=os.environ["EVAL_JUDGE_MODEL"], temperature=0))
    embeddings = LangchainEmbeddingsWrapper(OpenAIEmbeddings(model=os.environ["EVAL_EMBEDDING_MODEL"]))
    data = Dataset.from_list([{"question": r["query"], "answer": by_id[r["test_id"]]["answer"], "contexts": by_id[r["test_id"]]["contexts"], "ground_truth": r["reference"]} for r in rows])
    evaluated = evaluate(data, metrics=[context_recall, faithfulness, answer_relevancy], llm=llm, embeddings=embeddings, raise_exceptions=True)
    records = evaluated.to_pandas().to_dict(orient="records")
    if len(records) != len(rows):
        raise ValueError("Incomplete Ragas scores")
    return records


def summarize(items):
    """汇总逐题指标，不填充缺失分数。"""
    return {key: sum(item[key] for item in items) / len(items) for key in THRESHOLDS}


def execute(dataset, mode="contract", results=None, baseline=None, reviews=None, data_version=None):
    """按契约或真实评测模式编排，任何异常保持阻断。"""
    report = {"mode": mode, "status": "BLOCKED", "mock": False, "run_id": str(uuid.uuid4()), "data_version": data_version, "results": [], "reasons": [], "metrics": {}, "per_question": [], "categories": {}, "versions": {"evaluation_sha256": sha(__file__), "ragas_required": "0.2.15"}}
    try:
        report["versions"].update(code_version())
        report["versions"]["evaluation_sha256"] = report["versions"]["working_content_sha256"]
        report["commit_sha"] = report["versions"]["commit_sha"]
        report["versions"]["dataset_sha256"] = sha(dataset)
        if data_version is not None and (not isinstance(data_version, str) or not data_version.strip()):
            raise ValueError("data_version must be nonempty")
        report["data_version"] = data_version if data_version is not None else report["versions"]["dataset_sha256"]
        rows = read_jsonl(dataset)
        errors = verify_dataset(rows)
        report["per_question"] = [{"test_id": r["test_id"], "category_group": r.get("category_group"), "contract_errors": [e for e in errors if e.startswith(r["test_id"] + ":")]} for r in rows]
        if errors:
            raise ValueError("; ".join(errors))
        if mode == "contract":
            if results:
                by_id = verify_results(rows, read_jsonl(results))
                for item in report["per_question"]:
                    item["output_errors"] = validate_output(by_id[item["test_id"]]["output"])
                if any(item["output_errors"] for item in report["per_question"]):
                    raise ValueError("Actual results failed six-field/safety contract")
                report["versions"]["results_sha256"] = sha(results)
            report.update(status="CONTRACT_PASS", scope="data/evidence contract only; not Ragas or release approval")
            return report
        missing = []
        if not results:
            missing.append("Real per-question Agent results missing (--results)")
        if not baseline:
            missing.append("Baseline missing (--baseline)")
        try:
            missing.extend(verify_reviews(reviews or Path(dataset).with_name("expert_review.json"), dataset, rows))
        except (OSError, ValueError, TypeError, KeyError):
            missing.append("Expert review missing or invalid")
        if missing:
            report["reasons"] = missing
            return report
        by_id = verify_results(rows, read_jsonl(results))
        base = json.loads(Path(baseline).read_text(encoding="utf-8"))
        base = base.get("metrics", base)
        report["versions"].update(results_sha256=sha(results), baseline_sha256=sha(baseline), expert_review_sha256=sha(reviews or Path(dataset).with_name("expert_review.json")))
        structural = {r["test_id"]: validate_output(by_id[r["test_id"]]["output"]) for r in rows}
        scores = ragas_scores(rows, by_id)
        report["versions"].update(ragas=importlib.metadata.version("ragas"), judge_model=os.environ["EVAL_JUDGE_MODEL"], embedding_model=os.environ["EVAL_EMBEDDING_MODEL"])
        items = []
        for row, score in zip(rows, scores):
            result = by_id[row["test_id"]]
            item = {"test_id": row["test_id"], "category_group": row["category_group"], "validation_errors": structural[row["test_id"]]}
            for key in ("context_recall", "faithfulness", "answer_relevancy"):
                value = score.get(key)
                if not number(value) or not 0 <= value <= 1:
                    raise ValueError(row["test_id"] + ": missing or nonfinite " + key)
                item[key] = value
            calls = result["tool_calls"]
            item.update(task_success=float(result["task_success"]), tool_success=sum(c["success"] for c in calls) / len(calls), structured_success=float(not structural[row["test_id"]]))
            item["passed"] = not item["validation_errors"] and result["task_success"] is True and all(c["success"] is True for c in calls)
            item["tool_calls"] = calls
            item["run"] = result["run"]
            for key in ("step", "steps", "trace", "step_trace", "execution_trace"):
                if key in result:
                    item[key] = result[key]
            items.append(item)
        report["per_question"] = items
        report["results"] = [{"test_id": item["test_id"], "passed": item["passed"]} for item in items]
        report["metrics"] = summarize(items)
        calls = [c for r in by_id.values() for c in r["tool_calls"]]
        report["metrics"]["tool_success"] = sum(c["success"] for c in calls) / len(calls)
        report["categories"] = {group: summarize([i for i in items if i["category_group"] == group]) for group in {i["category_group"] for i in items}}
        safety_ok = not any(e.startswith("safety:") for es in structural.values() for e in es)
        report.update(gate(report["metrics"], base, safety_ok))
    except Exception as exc:
        report["status"] = "BLOCKED"
        report["reasons"].append(type(exc).__name__ + ": " + str(exc))
    return report


def main(argv=None):
    """解析独立CLI并保留阻断退出码。"""
    parser = argparse.ArgumentParser(description="Evidence contracts or real Ragas evaluation (fail closed)")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--mode", choices=("contract", "full"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--results", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--expert-review", type=Path)
    parser.add_argument("--data-version", help="Candidate data version; defaults to dataset SHA256")
    args = parser.parse_args(argv)
    report = execute(args.dataset, args.mode, args.results, args.baseline, args.expert_review, args.data_version)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return 2 if report["status"] == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
