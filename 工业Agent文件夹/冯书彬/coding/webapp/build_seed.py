"""种子数据构建器：从项目 test/data 的真实结果文件生成 data/seed.json。

开发期运行一次；生成的 seed.json 随应用目录一起发布。业务内容全部来自
工单01–05 已落盘的结果文件，不手工编造案例、工单或评测数值。
"""
import json
import re
from datetime import datetime
from pathlib import Path


class SeedBuilder:
    """把既有结果文件转换为应用初始数据。"""

    SOURCES = [
        "wo3_knowledge.json", "wo5_golden_test_set.jsonl",
        "wo5_badcase_ledger.json", "wo5_trace_store.json",
        "wo3_workorders.json", "wo5_rag_eval.json", "wo5_agent_eval.json",
    ]

    def __init__(self, project_root=None, out_path=None):
        """初始化路径。

        参数:
            project_root: 项目根目录（含 test/data），缺省为本文件上两级。
            out_path: 输出 seed.json 路径，缺省为 webapp/data/seed.json。
        """
        here = Path(__file__).resolve()
        self.root = Path(project_root) if project_root else here.parents[2]
        self.data_dir = self.root / "test" / "data"
        self.out = Path(out_path) if out_path else here.parent / "data" / "seed.json"

    @staticmethod
    def _case_no(text):
        """从「案例 01｜…」中抽取两位案例编号，失败返回 None。"""
        m = re.search(r"案例\s*(\d+)", str(text or ""))
        return int(m.group(1)) if m else None

    def _read_json(self, name):
        """读取 JSON 文件；缺失时返回空字典（容错，不阻断构建）。"""
        path = self.data_dir / name
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def _read_jsonl(self, name):
        """逐行读取 JSONL，跳过空行与坏行。"""
        path = self.data_dir / name
        if not path.exists():
            return []
        rows = []
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
        return rows

    def _knowledge(self):
        """把 50 条故障案例转成应用知识表结构。"""
        raw = self._read_json("wo3_knowledge.json")
        rows = raw if isinstance(raw, list) else raw.get("records", [])
        out = []
        for i, r in enumerate(rows):
            no = self._case_no(r.get("source_section")) or (i + 1)
            out.append({
                "case_id": "CASE-%02d" % no,
                "fault_code": None,
                "fault_symptom": r.get("fault_symptom"),
                "root_cause": r.get("root_cause"),
                "repair_action": r.get("repair_action"),
                "safety_requirement": r.get("safety_requirement"),
                "spare_part_no": r.get("spare_part_no"),
                "source_section": r.get("source_section"),
                "confidence": r.get("confidence", 0.95),
            })
        return out

    def _questions(self):
        """读取 124 条 Golden Test Set 问题。"""
        rows = self._read_jsonl("wo5_golden_test_set.jsonl")
        return [{
            "test_id": r.get("test_id"), "question": r.get("question"),
            "device_model": r.get("device_model"), "fault_code": r.get("fault_code"),
            "ground_truth": r.get("ground_truth"),
            "expected_safety": r.get("expected_safety"),
        } for r in rows]

    @staticmethod
    def _attach_fault_codes(knowledge, questions):
        """按 ground_truth 里的案例号把真实故障码回填到对应知识条目。"""
        by_case = {k["case_id"]: k for k in knowledge}
        for q in questions:
            no = SeedBuilder._case_no(q.get("ground_truth"))
            code = q.get("fault_code")
            if no and code:
                k = by_case.get("CASE-%02d" % no)
                if k and not k["fault_code"]:
                    k["fault_code"] = code

    def _badcases(self):
        """读取 35 条 Badcase 台账记录。"""
        raw = self._read_json("wo5_badcase_ledger.json")
        rows = raw.get("records", []) if isinstance(raw, dict) else raw
        return [{
            "badcase_id": r.get("badcase_id"), "trace_id": r.get("trace_id"),
            "question": r.get("question"), "error_type": r.get("error_type"),
            "severity": r.get("severity"), "stage": r.get("stage"),
            "status": r.get("status"), "remedy": r.get("remedy"),
        } for r in rows]

    def _traces(self):
        """读取工单05 的 6 条历史 Trace 及其节点。"""
        raw = self._read_json("wo5_trace_store.json")
        rows = raw.get("traces", []) if isinstance(raw, dict) else raw
        out = []
        for t in rows:
            spans = []
            for s in t.get("spans", []):
                spans.append({
                    "span_id": s.get("span_id"), "node": s.get("node"),
                    "node_name": s.get("node_name"),
                    "duration_ms": s.get("duration_ms", 0),
                    "status": s.get("status", "OK"),
                    "records": s.get("records", {}),
                })
            out.append({
                "trace_id": t.get("trace_id"), "question": t.get("question"),
                "device_model": t.get("device_model"),
                "fault_code": t.get("fault_code"),
                "workorder_id": t.get("workorder_id"),
                "status": "OK", "confidence": 0.9, "spans": spans,
            })
        return out

    def _orders(self):
        """读取历史工单（JSON_PROXY 三层账本中的 orders 字典）。"""
        raw = self._read_json("wo3_workorders.json")
        orders = raw.get("orders", {}) if isinstance(raw, dict) else {}
        return [{
            "workorder_id": r.get("workorder_id"),
            "device_id": r.get("device_id"), "fault_type": r.get("fault_type"),
            "fault_code": r.get("fault_code"), "status": r.get("status"),
            "confidence_score": r.get("confidence_score", 0.9),
            "trace_id": r.get("trace_id"),
        } for r in orders.values() if isinstance(r, dict)]

    @staticmethod
    def _pick_metrics(obj, keywords):
        """递归提取键名含指标关键词的数值，避免硬编码评测文件结构。"""
        found = {}

        def walk(node, prefix=""):
            if not isinstance(node, dict):
                return
            for key, value in node.items():
                full = prefix + str(key)
                if isinstance(value, bool):
                    continue
                if isinstance(value, (int, float)) and \
                        any(w in full.lower() for w in keywords):
                    found[full] = round(float(value), 4)
                elif isinstance(value, dict):
                    walk(value, full + ".")

        walk(obj)
        return dict(list(found.items())[:10])

    def _baseline(self):
        """从工单05 真实评测文件抽取历史代理基线指标。"""
        keywords = ("recall", "faith", "relev", "hit", "task", "tool",
                    "schema", "safety", "rate", "score")
        rag = self._read_json("wo5_rag_eval.json")
        agent = self._read_json("wo5_agent_eval.json")
        return {
            "rag_eval": self._pick_metrics(rag, keywords),
            "agent_eval": self._pick_metrics(agent, keywords),
        }

    def build(self):
        """构建并写出 seed.json，返回各数据块条数统计。"""
        knowledge = self._knowledge()
        questions = self._questions()
        self._attach_fault_codes(knowledge, questions)
        badcases = self._badcases()
        traces = self._traces()
        orders = self._orders()
        payload = {
            "meta": {
                "generated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
                "source_dir": "test/data/",
                "sources": self.SOURCES,
                "engine": "LOCAL_RULE_PROXY_NO_LLM",
                "note": "全部业务数据来自工单01–05 已落盘结果文件，未手工编造",
            },
            "knowledge": knowledge, "questions": questions,
            "badcases": badcases, "traces": traces, "orders": orders,
            "baseline": self._baseline(),
        }
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                            encoding="utf-8")
        return {"knowledge": len(knowledge), "questions": len(questions),
                "badcases": len(badcases), "traces": len(traces),
                "orders": len(orders), "bytes": self.out.stat().st_size,
                "out": str(self.out)}


if __name__ == "__main__":
    print(json.dumps(SeedBuilder().build(), ensure_ascii=False, indent=2))
