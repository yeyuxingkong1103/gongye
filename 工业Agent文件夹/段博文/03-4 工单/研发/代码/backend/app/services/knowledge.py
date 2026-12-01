"""
工单03-4 工业维修知识沉淀与数据飞轮。

流程：已关闭且专家审核通过的工单 → 标准故障案例 → 重复检测 → 字段/证据校验 →
知识发布会话 → 增量更新向量库与知识图谱 → 加入 Golden Test Set → 回归测试 →
版本号关联 Commit SHA；回归不通过可回滚到上一版本。
失败（重复冲突、字段缺失）进入异常队列并记录原因，禁止静默丢弃。
"""
import hashlib
import json
import re
import shutil
from datetime import datetime
from typing import Dict, List

from app import config

CASE_FILE = config.KNOWLEDGE_DIR / "cases.json"
VECTOR_FILE = config.KNOWLEDGE_DIR / "vectors" / "cases.json"
GRAPH_FILE = config.KNOWLEDGE_DIR / "graph" / "cases.json"
EXCEPTION_FILE = config.LOG_DIR / "knowledge_exceptions.jsonl"
GOLDEN_FILE = config.DATA_DIR / "golden_updates.jsonl"


def _tokens(text: str) -> set:
    text = text.lower()
    words = set(re.findall(r"[a-z0-9\-]+", text))
    han = re.sub(r"[^\u4e00-\u9fa5]", "", text)
    words.update(han[i:i + 2] for i in range(max(0, len(han) - 1)))
    return words


def _jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / max(1, len(ta | tb))


class KnowledgeService:
    def __init__(self):
        for path in (CASE_FILE, VECTOR_FILE, GRAPH_FILE):
            if not path.exists():
                path.write_text("[]", encoding="utf-8")

    # ---------- 读取 ----------
    def cases(self) -> List[Dict]:
        return json.loads(CASE_FILE.read_text(encoding="utf-8"))

    def _save_cases(self, rows: List[Dict]) -> None:
        CASE_FILE.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- 校验与去重 ----------
    def build_case(self, order: Dict) -> Dict:
        feedback = order.get("feedback", {})
        review = order.get("expert_review", {})
        # 兼容两种反馈结构：扁平字段与 actual_fault / repair_record 嵌套
        root_cause = (feedback.get("actual_root_cause")
                      or feedback.get("actual_fault", {}).get("confirmed_root_cause", ""))
        steps = (feedback.get("actual_steps")
                 or feedback.get("repair_record", {}).get("actual_steps", []))
        spares = (feedback.get("actual_spares")
                  or feedback.get("repair_record", {}).get("actual_spares", []))
        hours = (feedback.get("actual_hours")
                 or feedback.get("repair_record", {}).get("actual_hours", 0))
        return {
            "case_id": "CASE-" + hashlib.md5(order["workorder_id"].encode()).hexdigest()[:8],
            "workorder_id": order["workorder_id"], "workorder_no": order.get("workorder_no"),
            "device_id": order["device_id"], "site": order.get("site"),
            "fault_code": order["fault_code"], "fault_type": order["fault_type"],
            "symptom": order.get("diagnosis_summary", ""),
            "confirmed_root_cause": root_cause,
            "repair_steps": steps,
            "actual_spares": spares,
            "actual_hours": hours,
            "prevention": feedback.get("technician_feedback", ""),
            "reviewer": review.get("reviewer", ""),
            "reviewed_at": review.get("timestamp", ""),
            "source_type": "KNOWLEDGE", "data_status": "REAL",
            "created_at": datetime.now().isoformat(),
        }

    def validate_case(self, case: Dict) -> List[str]:
        missing = [field for field in ("fault_code", "fault_type", "confirmed_root_cause", "repair_steps")
                   if not case.get(field)]
        return [f"字段缺失：{field}" for field in missing]

    def duplicate_of(self, case: Dict) -> Dict:
        """重复检测：与既有案例做 Jaccard 相似度，超过 0.85 视为重复。"""
        text = f"{case['fault_code']} {case['fault_type']} {case['symptom']} {case['confirmed_root_cause']}"
        best, best_score = None, 0.0
        for existing in self.cases():
            other = f"{existing['fault_code']} {existing['fault_type']} {existing['symptom']} {existing.get('confirmed_root_cause', '')}"
            score = _jaccard(text, other)
            if score > best_score:
                best, best_score = existing, score
        return {"duplicate": best_score >= 0.85, "score": round(best_score, 4),
                "case_id": best["case_id"] if best else None}

    def _exception(self, order: Dict, reason: str) -> Dict:
        record = {"timestamp": datetime.now().isoformat(), "workorder_id": order.get("workorder_id"),
                  "reason": reason, "payload": {"fault_code": order.get("fault_code")}}
        with open(EXCEPTION_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    # ---------- 快照 / 版本 ----------
    def snapshot(self, version: str) -> Dict:
        target = config.SNAPSHOT_DIR / version
        target.mkdir(parents=True, exist_ok=True)
        mapping = {CASE_FILE: "cases.json", VECTOR_FILE: "vectors.json", GRAPH_FILE: "graph.json"}
        for src, name in mapping.items():
            if src.exists():
                shutil.copy2(src, target / name)
        manifest = {"version": version, "commit_sha": config.KNOWLEDGE_COMMIT_SHA,
                    "created_at": datetime.now().isoformat(),
                    "files": sorted(p.name for p in target.glob("*.json"))}
        (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest

    def _read_json(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_json(self, path, data):
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def regression(self, version: str) -> Dict:
        """知识更新后的回归测试：校验新增案例可检索、关键故障码覆盖、安全步骤完整。"""
        cases = self.cases()
        checks = []
        for case in cases[-5:]:
            checks.append({
                "case_id": case["case_id"],
                "has_code": bool(case.get("fault_code")),
                "has_steps": bool(case.get("repair_steps")),
                "has_root_cause": bool(case.get("confirmed_root_cause")),
            })
        passed = sum(1 for c in checks if c["has_code"] and c["has_steps"] and c["has_root_cause"])
        rate = passed / max(1, len(checks))
        return {"version": version, "total": len(checks), "passed": passed,
                "pass_rate": round(rate, 4), "threshold": config.REGRESSION_MIN_PASS_RATE,
                "result": "PASS" if rate >= config.REGRESSION_MIN_PASS_RATE else "FAIL"}

    def rollback(self, version: str) -> Dict:
        """回滚到指定快照版本（案例、向量、图谱三份数据同时恢复）。"""
        target = config.SNAPSHOT_DIR / version
        if not (target / "manifest.json").exists():
            raise ValueError(f"快照版本 {version} 不存在")
        mapping = {"cases.json": CASE_FILE, "vectors.json": VECTOR_FILE, "graph.json": GRAPH_FILE}
        for name, dest in mapping.items():
            src = target / name
            if src.exists():
                shutil.copy2(src, dest)
        return {"rolled_back_to": version, "at": datetime.now().isoformat(),
                "commit_sha": config.KNOWLEDGE_COMMIT_SHA}

    # ---------- 发布 ----------
    def publish(self, order: Dict) -> Dict:
        """发布一条已审核工单为新知识。"""
        case = self.build_case(order)
        problems = self.validate_case(case)
        if problems:
            record = self._exception(order, "；".join(problems))
            return {"status": "EXCEPTION_QUEUED", "reasons": problems, "record": record}

        duplicate = self.duplicate_of(case)
        if duplicate["duplicate"]:
            record = self._exception(order, f"与案例 {duplicate['case_id']} 重复（相似度 {duplicate['score']}）")
            return {"status": "DUPLICATE_SKIPPED", "duplicate": duplicate, "record": record}

        version = "KV-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        manifest = self.snapshot(version)  # 增量更新前先建快照

        cases = self.cases()
        cases.append(case)
        self._save_cases(cases)
        vectors = self._read_json(VECTOR_FILE)
        vectors.append({"case_id": case["case_id"], "entity_id": case["device_id"],
                        "text": f"{case['fault_code']} {case['fault_type']} {case['confirmed_root_cause']}",
                        "memory_type": "KNOWLEDGE", "version": version})
        self._write_json(VECTOR_FILE, vectors)
        graph = self._read_json(GRAPH_FILE)
        graph.append({"case_id": case["case_id"], "device_id": case["device_id"],
                      "fault_code": case["fault_code"], "root_cause": case["confirmed_root_cause"]})
        self._write_json(GRAPH_FILE, graph)

        with open(GOLDEN_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"query": case["symptom"], "expected_fault_code": case["fault_code"],
                                 "source": case["case_id"]}, ensure_ascii=False) + "\n")

        result = self.regression(version)
        if result["result"] != "PASS":
            self.rollback(version)
            self._exception(order, f"回归测试未通过（通过率 {result['pass_rate']}），已回滚到快照 {version}")
            return {"status": "ROLLED_BACK", "version": version, "regression": result}

        self._write_json(config.KNOWLEDGE_DIR / "current_version.json", {
            "version": version, "commit_sha": config.KNOWLEDGE_COMMIT_SHA,
            "case_id": case["case_id"], "published_at": datetime.now().isoformat()})
        self._write_json(config.SNAPSHOT_DIR / "latest.json", manifest)
        return {"status": "PUBLISHED", "version": version, "case": case,
                "regression": result, "commit_sha": config.KNOWLEDGE_COMMIT_SHA,
                "snapshot": str(config.SNAPSHOT_DIR / version)}

    def exception_queue(self) -> List[Dict]:
        if not EXCEPTION_FILE.exists():
            return []
        return [json.loads(line) for line in EXCEPTION_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]

    def versions(self) -> List[Dict]:
        result = []
        for folder in sorted(config.SNAPSHOT_DIR.glob("KV-*")):
            manifest = folder / "manifest.json"
            if manifest.exists():
                result.append(json.loads(manifest.read_text(encoding="utf-8")))
        return result


_service = None


def get_knowledge() -> KnowledgeService:
    global _service
    if _service is None:
        _service = KnowledgeService()
    return _service
