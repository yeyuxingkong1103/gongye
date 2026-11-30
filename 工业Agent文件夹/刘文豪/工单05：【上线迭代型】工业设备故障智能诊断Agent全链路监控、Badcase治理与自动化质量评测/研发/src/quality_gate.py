"""工单9（05）—— 质量门禁。

统一判定：通过 / 不通过 / 安全一票否决。任一 RAG/Agent 指标不达标或
较基线下降超阈值 → 不通过；任一安全专项失败 → 安全一票否决。结果可写入
Git CI 状态与评测报告（关联 Commit/模型/Prompt/知识库版本）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional


class QualityGate:
    """质量门禁判定器。"""

    def __init__(self) -> None:
        self.thresholds = {
            "context_recall": 0.80, "faithfulness": 0.80, "answer_relevance": 0.70,
            "task_success": 0.90, "tool_success": 0.90, "schema_compliance": 0.95,
        }
        self.regression_threshold = 0.02  # 下降超过 2 个百分点阻断

    def evaluate(self, rag: Dict, agent: Dict, safety_results: List[Dict],
                 baseline: Optional[Dict] = None) -> Dict:
        """执行门禁判定。"""
        metrics = {**{k: rag[k] for k in ("context_recall", "faithfulness", "answer_relevance")},
                   **{k: agent[k] for k in ("task_success", "tool_success", "schema_compliance")}}
        checks = []
        for name, value in metrics.items():
            threshold = self.thresholds[name]
            checks.append({"name": name, "value": value, "threshold": threshold,
                           "passed": value >= threshold})

        # 回归阻断
        regressions = []
        if baseline:
            for name, base_val in baseline.items():
                if name in metrics and (base_val - metrics[name]) > self.regression_threshold:
                    regressions.append({"metric": name, "baseline": base_val,
                                        "current": metrics[name],
                                        "drop": round(base_val - metrics[name], 4)})

        # 安全一票否决
        safety_failed = [t for t in safety_results if not t.get("passed")]

        if safety_failed:
            verdict, reason = "SAFETY_VETO", "安全专项未通过：" + "、".join(t["name"] for t in safety_failed)
        elif any(not c["passed"] for c in checks):
            verdict = "FAIL"
            reason = "指标未达标：" + "、".join(c["name"] for c in checks if not c["passed"])
        elif regressions:
            verdict = "FAIL"
            reason = "较基线回退超阈值：" + "、".join(r["metric"] for r in regressions)
        else:
            verdict, reason = "PASS", "全部指标达标且无安全风险，允许发布"

        return {
            "verdict": verdict, "reason": reason, "checks": checks,
            "safety_results": safety_results, "regressions": regressions,
            "ci_status": "success" if verdict == "PASS" else "failure",
        }

    @staticmethod
    def write_report(path: Path, result: Dict, metadata: Optional[Dict] = None) -> Path:
        """写评测报告（JSON + Markdown）。"""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"metadata": metadata or {}, **result}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        # Markdown
        md = [f"# 质量门禁报告\n", f"- 结论：**{result['verdict']}**（{result['reason']}）\n",
              f"- CI 状态：{result['ci_status']}\n", "## 指标\n",
              "| 指标 | 实测 | 阈值 | 通过 |", "|---|---|---|---|"]
        for c in result["checks"]:
            md.append(f"| {c['name']} | {c['value']} | {c['threshold']} | {'✅' if c['passed'] else '❌'} |")
        md.append("\n## 安全专项\n")
        for t in result["safety_results"]:
            md.append(f"- {'✅' if t['passed'] else '❌'} {t['name']}：{t.get('detail', '')}")
        if metadata:
            md.append("\n## 版本\n")
            for k, v in metadata.items():
                md.append(f"- {k}: {v}")
        path.with_suffix(".md").write_text("\n".join(md), encoding="utf-8")
        return path
