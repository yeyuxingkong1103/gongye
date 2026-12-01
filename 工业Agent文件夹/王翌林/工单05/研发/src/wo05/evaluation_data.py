"""黄金集、专家审核及真实执行证据验证。"""
import hashlib
import json
import math
from pathlib import Path


def sha(path):
    """读取文件内容计算SHA256。"""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class EvaluationData:
    """以工单根为上下文，核验数据、原文与执行来源。"""
    def __init__(self, root):
        """记录证据路径的可信根目录。"""
        self.root = Path(root)

    def read_jsonl(self, path):
        """读取非空且ID唯一的JSONL。"""
        rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
        if any(not isinstance(r, dict) for r in rows):
            raise ValueError("JSONL records must be objects")
        ids = [r.get("test_id") for r in rows]
        if not rows or any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
            raise ValueError("Missing or duplicate test IDs")
        return rows


    def verify_dataset(self, rows):
        """核验原题、知识原文及引用哈希。"""
        errors = []
        original_path = self.root.parent / "工单02/测试/data/golden_qa_v1.jsonl"
        original = {r["test_id"]: r for r in self.read_jsonl(original_path)}
        source_sha = sha(original_path)
        if len(rows) != 105 or {r["test_id"] for r in rows} != set(original):
            errors.append("dataset: expected all 105 original IDs")
        for row in rows:
            prefix = str(row.get("test_id"))
            source = original.get(row.get("test_id"))
            if not source or row.get("query") != source["query"] or row.get("source_sha256") != source_sha:
                errors.append(prefix + ": original question or source SHA mismatch")
            if not all(isinstance(row.get(k), str) and row[k].strip() for k in ("query", "reference", "category_group")):
                errors.append(prefix + ": missing dataset fields")
            evidence = row.get("evidence")
            if not isinstance(evidence, list) or not evidence:
                errors.append(prefix + ": missing evidence")
                continue
            excerpts = []
            for ev in evidence:
                try:
                    path = (self.root.parent / ev["path"]).resolve()
                    kb = (self.root.parent / "工单02/研发/data/knowledge_base").resolve()
                    if not path.is_relative_to(kb):
                        raise ValueError("Evidence path outside knowledge base")
                    text = path.read_text(encoding="utf-8")
                    excerpt = ev["excerpt"]
                    if not excerpt or excerpt not in text or sha(path) != ev["sha256"] or hashlib.sha256(excerpt.encode()).hexdigest() != ev["excerpt_sha256"]:
                        raise ValueError("Evidence hash or excerpt mismatch")
                    if not any(line.lstrip("# ").strip() == ev["section"] for line in excerpt.splitlines() if line.startswith("#")):
                        raise ValueError("Evidence section mismatch")
                    excerpts.append(excerpt)
                except (OSError, KeyError, TypeError, ValueError) as exc:
                    errors.append(prefix + ": " + str(exc))
            if row.get("reference") != "\n\n".join(excerpts):
                errors.append(prefix + ": reference not extracted from evidence")
            meta = row.get("query_metadata", {})
            if meta.get("component_id") and meta.get("device_model") == meta["component_id"]:
                errors.append(prefix + ": component is not device model")
        return errors


    def verify_reviews(self, path, dataset, rows):
        """核验真实专家身份字段与数据签核绑定。"""
        review = json.loads(Path(path).read_text(encoding="utf-8"))
        if review.get("dataset_sha256") != sha(dataset):
            return ["Expert review dataset SHA mismatch"]
        by_id = {r["test_id"]: r for r in rows}
        approved = set()
        for item in review.get("reviews", []):
            row = by_id.get(item.get("test_id"))
            identity = ("expert_id", "expert_name", "qualification", "signed_at", "signature")
            if row and item.get("approved") is True and all(isinstance(item.get(k), str) and item[k].strip() for k in identity) and item.get("reference_sha256") == hashlib.sha256(row["reference"].encode()).hexdigest():
                approved.add(row["test_id"])
        return [] if len(approved) >= math.ceil(len(rows) * .2) else ["At least 20% identity-backed expert approvals required"]


    def verify_results(self, rows, results):
        """要求逐题真实执行来源与工具参数。"""
        if {r["test_id"] for r in rows} != {r["test_id"] for r in results}:
            raise ValueError("Results must cover exactly every dataset ID")
        by_id = {r["test_id"]: r for r in results}
        for row in rows:
            result = by_id[row["test_id"]]
            run = result.get("run", {})
            if not isinstance(run, dict) or run.get("mode") != "real" or not all(isinstance(run.get(k), str) and run[k].strip() for k in ("id", "agent_version", "started_at")) or result.get("mock") is True:
                raise ValueError(row["test_id"] + ": real Agent run provenance required")
            if result.get("query") != row["query"] or not isinstance(result.get("answer"), str) or not result["answer"].strip():
                raise ValueError(row["test_id"] + ": actual question and answer required")
            if not isinstance(result.get("output"), dict) or not isinstance(result.get("contexts"), list) or not result["contexts"] or not all(isinstance(c, str) and c.strip() for c in result["contexts"]):
                raise ValueError(row["test_id"] + ": actual output and retrieved contexts required")
            if type(result.get("task_success")) is not bool or not isinstance(result.get("tool_calls"), list) or not result["tool_calls"]:
                raise ValueError(row["test_id"] + ": task and tool execution outcomes required")
            for call in result["tool_calls"]:
                if not isinstance(call, dict) or not isinstance(call.get("name"), str) or not call["name"].strip() or not isinstance(call.get("arguments"), dict) or type(call.get("success")) is not bool:
                    raise ValueError(row["test_id"] + ": tool requires nonempty name, arguments object and boolean success")
                name = call["name"].strip().lower()
                if name in ("scada", "read", "fetch_for_device", "scada_points") or "scada" in name:
                    device_id = call["arguments"].get("device_id")
                    if not isinstance(device_id, str) or not device_id.strip():
                        raise ValueError(row["test_id"] + ": " + call["name"] + " requires arguments.device_id")
        return by_id


_DATA = EvaluationData(Path(__file__).resolve().parents[3])


def read_jsonl(path):
    """兼容原有数据验证公开入口。"""
    return _DATA.read_jsonl(path)


def verify_dataset(rows):
    """兼容原有数据验证公开入口。"""
    return _DATA.verify_dataset(rows)


def verify_reviews(path, dataset, rows):
    """兼容原有数据验证公开入口。"""
    return _DATA.verify_reviews(path, dataset, rows)


def verify_results(rows, results):
    """兼容原有数据验证公开入口。"""
    return _DATA.verify_results(rows, results)
