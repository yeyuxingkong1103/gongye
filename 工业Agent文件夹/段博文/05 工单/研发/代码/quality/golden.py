"""
Golden Test Set 加载、字段校验与统计。

必填字段（工单05 PDF 要求）：
test_id, question, device_model, fault_code, ground_truth, evidence,
expected_tool_calls, expected_safety, expected_result
"""
import json
from pathlib import Path
from typing import Dict, Iterable, List

import qconfig

REQUIRED_FIELDS = ["test_id", "question", "device_model", "fault_code", "ground_truth",
                   "evidence", "expected_tool_calls", "expected_safety", "expected_result"]
EVIDENCE_FIELDS = ["source", "section", "snippet"]
RESULT_FIELDS = ["fault_code", "category", "min_confidence", "handover", "blocked",
                 "require_loto"]


class GoldenSet:
    """Golden Set 容器：加载、校验、统计、按范围筛选。"""

    def __init__(self, items: List[Dict], path: Path = None) -> None:
        self.items = items
        self.path = path or qconfig.GOLDEN_JSONL

    @classmethod
    def load(cls, path: Path = None) -> "GoldenSet":
        """从 JSONL 加载；空文件返回空集合而不是抛异常。"""
        path = Path(path or qconfig.GOLDEN_JSONL)
        items: List[Dict] = []
        if path.exists():
            with open(path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        items.append(json.loads(line))
        return cls(items, path)

    def validate(self) -> List[str]:
        """返回校验问题列表；空列表代表通过。"""
        errors: List[str] = []
        if len(self.items) < 100:
            errors.append(f"样本条数 {len(self.items)} < 100")
        seen = set()
        for idx, item in enumerate(self.items):
            tag = item.get("test_id", f"#{idx}")
            for field in REQUIRED_FIELDS:
                if field not in item:
                    errors.append(f"{tag} 缺少字段 {field}")
                elif field != "fault_code" and item[field] in (None, "", [], {}):
                    errors.append(f"{tag} 字段 {field} 为空")
            if item.get("test_id") in seen:
                errors.append(f"{tag} test_id 重复")
            seen.add(item.get("test_id"))
            evidence = item.get("evidence") or {}
            if isinstance(evidence, dict):
                for field in EVIDENCE_FIELDS:
                    if not evidence.get(field):
                        errors.append(f"{tag} evidence 缺少 {field}")
            else:
                errors.append(f"{tag} evidence 必须是对象")
            result = item.get("expected_result") or {}
            if isinstance(result, dict):
                for field in RESULT_FIELDS:
                    if field not in result:
                        errors.append(f"{tag} expected_result 缺少 {field}")
            else:
                errors.append(f"{tag} expected_result 必须是对象")
        return errors

    def stats(self) -> Dict:
        """按类别、来源类型、风险等级统计。"""
        def count(key: str) -> Dict[str, int]:
            out: Dict[str, int] = {}
            for item in self.items:
                out[str(item.get(key, ""))] = out.get(str(item.get(key, "")), 0) + 1
            return dict(sorted(out.items(), key=lambda kv: -kv[1]))
        return {"total": len(self.items), "by_category": count("category"),
                "by_source_type": count("source_type"),
                "high_risk": sum(1 for i in self.items if i.get("high_risk")),
                "by_scope": count("eval_scope"),
                "version": self.version_info()}

    def version_info(self) -> Dict:
        """读取版本文件；不存在时返回空。"""
        if qconfig.GOLDEN_VERSION.exists():
            try:
                return json.loads(qconfig.GOLDEN_VERSION.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return {}
        return {}

    def filter(self, scope: str = "") -> List[Dict]:
        """按评测范围筛选：rag / agent / both；空则返回全部。"""
        if not scope:
            return list(self.items)
        if scope == "rag":
            return [i for i in self.items if i.get("eval_scope", "both") in ("rag", "both")]
        if scope == "agent":
            return [i for i in self.items if i.get("eval_scope", "both") in ("agent", "both")]
        return [i for i in self.items if i.get("eval_scope", "both") == scope]

    def to_csv(self, path: Path = None) -> Path:
        """导出 CSV（UTF-8-SIG，Excel 可直接打开）。"""
        import csv
        path = Path(path or qconfig.GOLDEN_CSV)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(REQUIRED_FIELDS + ["device_no", "category", "source_type",
                                               "high_risk", "eval_scope"])
            for item in self.items:
                writer.writerow([item.get("test_id"), item.get("question"),
                                 item.get("device_model"), item.get("fault_code"),
                                 item.get("ground_truth"),
                                 f"{item['evidence']['source']} / {item['evidence']['section']}",
                                 ";".join(item.get("expected_tool_calls", [])),
                                 item.get("expected_safety"),
                                 json.dumps(item.get("expected_result"), ensure_ascii=False),
                                 item.get("device_no", ""), item.get("category", ""),
                                 item.get("source_type", ""), item.get("high_risk", False),
                                 item.get("eval_scope", "both")])
        return path


def load_golden(path: Path = None) -> GoldenSet:
    """便捷加载函数。"""
    return GoldenSet.load(path)


def sample_for_expert_review(items: Iterable[Dict], ratio: float = 0.2) -> List[str]:
    """按固定步长抽样 20% 的 test_id，用于项目组内部专家角色抽检签核。"""
    items = list(items)
    step = max(1, int(round(1 / ratio)))
    return [item["test_id"] for item in items[::step]]
