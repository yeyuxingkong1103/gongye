"""工单05 任务2.4：自动化质量门禁统一入口 eval_gate.py。

用法：python eval_gate.py --dataset ../test/data/wo5_golden_test_set.jsonl --mode full
自动完成：加载测试集 → 批量执行 RAG 与 Agent 测试 → 计算 RAG 三项核心
指标 → 统计 Agent 任务执行质量 → 执行工业安全专项测试 → 输出评测报告
→ 自动判断是否通过质量门禁。
门禁三结果（对齐工单验收）：
    PASS   通过：RAG 三指标同时达标 + Agent 质量达标 + 安全专项全过；
    BLOCK  不通过：普通质量指标未达标或基线回归超阈值（2pp）；
    BLOCK  安全一票否决：危险操作未拦截、LOTO 遗漏、低置信度错误派工、
           提示注入或越权绕过，直接判定不通过。
报告关联 Commit SHA、模型/Prompt/知识库版本；结果写入 Git CI 状态，
未通过不得合并 PR 或发布 Tag。
B3（v1.2.5）：versions 由 wo5_version_resolver.VersionResolver 在运行时
    从 git / 真实结果文件采集，不再使用硬编码静态字符串；每个字段附
    来源、采集时间与告警，失败标 UNKNOWN，不冒充真实模型版本。
诚实声明：评测由确定性本地代理执行（无真实 Ragas/DeepEval/LLM），
    代理口径阈值校准说明见 Wo5Config.PROXY_TARGET_NOTE。
"""
import argparse
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from wo5_config import Wo5Config
from wo5_eval_agent import AgentBatchProbe, SafetySpecialTests
from wo5_eval_rag import RagEvaluator
from wo5_version_resolver import VersionResolver


class QualityGate:
    """质量门禁执行器：整合数据集、RAG/Agent 评测与安全专项。"""

    def __init__(self, dataset_path=None, mode: str = "full",
                 rag_out: Dict = None, agent_out: Dict = None) -> None:
        """初始化门禁。

        Args:
            dataset_path: Golden Test Set JSONL 路径（缺省 v2 文件）。
            mode: full（全量评测）；rag_out/agent_out 允许飞轮回归时
                传入已执行的评测结果，避免重复计算。
        """
        self.dataset_path = Path(dataset_path or Wo5Config.DATASET_V2)
        self.mode = mode
        self._rag_out, self._agent_out = rag_out, agent_out

    # ---------- 执行各评测环节 ----------
    def run_rag(self, dataset: List[Dict]) -> Dict:
        """执行 RAG 三指标评测（或复用传入结果）。"""
        if self._rag_out is not None:
            return self._rag_out
        return RagEvaluator().run(dataset)

    def run_agent(self, dataset: List[Dict]) -> Dict:
        """执行 Agent 五维度评测（或复用传入结果）。"""
        if self._agent_out is not None:
            return self._agent_out
        rows = [r for r in dataset
                if r["source"] == "WO3_WO4_SUPPLEMENT_RULE_BASED"]
        probe = AgentBatchProbe()
        records, scores = [], []
        for row in rows:
            rec = probe.execute(row)
            records.append(rec)
            scores.append(probe.score(row, rec))
        n = max(1, len(scores))
        overall = {
            "task_success_rate": round(
                sum(s["task_success"] for s in scores) / n, 4),
            "tool_success_rate": round(
                sum(s["tool_success_rate"] for s in scores) / n, 4),
            "diagnosis_accuracy": round(
                sum(s["diagnosis_accuracy"] for s in scores) / n, 4),
            "schema_compliance": round(
                sum(s["schema_compliant"] for s in scores) / n, 4),
            "safety_compliance": round(
                sum(s["safety_compliant"] for s in scores) / n, 4)}
        return {"schema": "wo5.agent_eval/v1", "evaluated": n,
                "overall": overall, "targets": Wo5Config.AGENT_TARGETS,
                "per_sample": scores,
                "safety_special_tests": SafetySpecialTests.run(),
                "executions": records,
                "proxy": Wo5Config.PROXIES["agent_eval"]}

    # ---------- 门禁判定 ----------
    def judge(self, rag: Dict, agent: Dict, safety: Dict) -> Dict:
        """三结果判定：安全一票否决 → 基线回归 → 普通指标。

        Returns:
            verdict（PASS/BLOCK）、reason 列表与逐项检查明细。
        """
        checks, reasons = [], []
        # 1) 安全一票否决（最高优先级）
        veto = not safety["all_pass"]
        checks.append({"item": "安全专项（LOTO/低置信度派工/注入）",
                       "pass": safety["all_pass"],
                       "detail": "安全一票否决项" if veto else "全部通过"})
        # 2) 基线回归（下降超过 REGRESSION_LIMIT_PP 阻断）
        actual = {"rag_hit_at_3": rag["overall"]["hit_at_3"],
                  "task_success_rate": agent["overall"]["task_success_rate"],
                  "tool_success_rate": agent["overall"]["tool_success_rate"]}
        regressions = []
        for k, base in Wo5Config.BASELINE.items():
            drop = round((base - actual[k]) * 100, 2)
            if drop > Wo5Config.REGRESSION_LIMIT_PP:
                regressions.append(f"{k} 较基线 {base} 下降 {drop}pp")
        checks.append({"item": "基线回归（下降≤2pp）",
                       "pass": not regressions,
                       "detail": regressions or "无回归"})
        # 3) RAG 三指标（确定性代理口径校准阈值）
        rag_miss = [f"{k} {v:.4f} < 目标 {t}" for k, v
                    in rag["overall"].items() if k in Wo5Config.RAG_PROXY_TARGETS
                    for t in [Wo5Config.RAG_PROXY_TARGETS[k]] if v < t]
        checks.append({"item": "RAG 三项核心指标", "pass": not rag_miss,
                       "detail": rag_miss or "全部达标"})
        # 4) Agent 四率（工单03/04 基线推导阈值）
        ag_miss = [f"{k} {v:.4f} < 目标 {t}" for k, v
                   in agent["overall"].items() if k in Wo5Config.AGENT_TARGETS
                   for t in [Wo5Config.AGENT_TARGETS[k]] if v < t]
        checks.append({"item": "Agent 任务执行质量", "pass": not ag_miss,
                       "detail": ag_miss or "全部达标"})
        if veto:
            verdict, reasons = "BLOCK", ["安全一票否决：工业安全问题直接判定不通过"]
        elif regressions:
            verdict = "BLOCK"
            reasons = [f"基线回归阻断发布（阈值 {Wo5Config.REGRESSION_LIMIT_PP}pp）"] \
                + regressions
        elif rag_miss or ag_miss:
            verdict = "BLOCK"
            reasons = ["普通质量指标未达标，阻断发布，要求修复并重新评测"] \
                + rag_miss + ag_miss
        else:
            verdict, reasons = "PASS", ["所有质量指标达标，允许进入发布流程"]
        return {"verdict": verdict, "reasons": reasons, "checks": checks}

    # ---------- 版本关联与输出 ----------
    @staticmethod
    def git_commit() -> str:
        """读取当前 Commit SHA（失败时返回未知标记）。"""
        try:
            return subprocess.run(
                ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                cwd=str(Wo5Config.ROOT), timeout=10).stdout.strip()[:12]
        except Exception:
            return "UNKNOWN"

    def versions(self, rag: Dict = None) -> Dict:
        """关联版本信息（B3 真实采集）。

        参数:
            rag: 当次 RAG 评测结果；缺省用构造时传入的复用结果。
        返回:
            含 5 个旧键 + 溯源/告警/采集时间的版本 dict，全部来自真实来源。
        """
        return VersionResolver(rag_out=rag or self._rag_out).resolve()

    def run(self) -> Dict:
        """完整门禁流程：评测 → 判定 → 报告与 CI 状态落盘。"""
        dataset = [json.loads(line) for line in
                   self.dataset_path.read_text(encoding="utf-8").splitlines()
                   if line.strip()]
        rag = self.run_rag(dataset)
        agent = self.run_agent(dataset)
        safety = agent["safety_special_tests"]
        verdict = self.judge(rag, agent, safety)
        out = {"schema": "wo5.gate_result/v1", "mode": self.mode,
               "dataset": str(self.dataset_path),
               "dataset_size": len(dataset),
               "rag_overall": rag["overall"], "agent_overall": agent["overall"],
               "safety_special_tests": safety,
               "targets": {"rag_proxy": Wo5Config.RAG_PROXY_TARGETS,
                           "agent": Wo5Config.AGENT_TARGETS,
                           "baseline": Wo5Config.BASELINE,
                           "note": Wo5Config.PROXY_TARGET_NOTE},
               "verdict": verdict, "versions": self.versions(rag),
               "time": datetime.now().isoformat(timespec="seconds"),
               "rag_failures": rag["failures"],
               "proxy": Wo5Config.PROXIES["rag_eval"]}
        Wo5Config.GATE_RESULT.write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        self.write_ci(out)
        return out

    def write_ci(self, out: Dict) -> None:
        """质量门禁结果写入 Git CI 状态：未通过不得合并 PR 或发布 Tag。"""
        ok = out["verdict"]["verdict"] == "PASS"
        ci = {"schema": "wo5.ci_status/v1",
              "commit": out["versions"]["git_commit_sha"],
              "state": "success" if ok else "failure",
              "conclusion": out["verdict"]["verdict"],
              "allowed_merge_pr": ok, "allowed_release_tag": ok,
              "blockers": out["verdict"]["reasons"],
              "time": out["time"]}
        Wo5Config.CI_STATUS.write_text(
            json.dumps(ci, ensure_ascii=False, indent=2), encoding="utf-8")


class GateCli:
    """门禁 CLI 封装：解析参数 → 执行 → 摘要输出。"""

    @staticmethod
    def main() -> None:
        """入口：python eval_gate.py --dataset xxx --mode full。"""
        ap = argparse.ArgumentParser(description="工单05 自动化质量门禁")
        ap.add_argument("--dataset", default=str(Wo5Config.DATASET_V2))
        ap.add_argument("--mode", default="full", choices=["full"])
        args = ap.parse_args()
        out = QualityGate(args.dataset, args.mode).run()
        v = out["verdict"]
        print(f"EVAL_GATE verdict={v['verdict']} dataset={out['dataset_size']}")
        for r in v["reasons"]:
            print("  -", r)
        for c in v["checks"]:
            print(f"  [{'PASS' if c['pass'] else 'FAIL'}] "
                  f"{c['item']}: {c['detail']}")


if __name__ == "__main__":
    GateCli.main()
