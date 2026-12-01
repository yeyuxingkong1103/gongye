"""T12（A6）本地 CI 门禁：只读校验，不覆盖任何历史结果文件。

职责：在本机可闭环范围内真实执行 CI 门禁检查：
    1) coding/ 全量语法编译；2) 单文件 ≤300 行规范；
    3) 既有基线 JSON 运行前后 sha256 不变（历史不重写守门）；
    4) 产品默认路径零回归（GraphQueryEvaluator records + HybridRetriever hit@3）；
    5) 只读既有质量门禁 verdict。
诚实边界：本机 git remote 为空、无 .github/workflows、无分支保护与平台 CI，
          GitHub Actions 侧无法真实触发；本脚本只做本地门禁，不冒充平台 CI。
用法: python t12_local_ci_gate.py   输出: test/data/t12_local_ci_gate.json
"""
import hashlib
import json
import py_compile
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "coding"))

from p0_eval_common import JsonIO                              # noqa: E402
from p0_graph_query_eval import GraphQueryEvaluator           # noqa: E402
from wo3_config import Wo3Config                              # noqa: E402
from wo3_ir_retrieve import HybridRetriever, DenseIndex       # noqa: E402
from wo3_ir_eval import HitJudge                              # noqa: E402
from wo3_ir_query import QueryRewritePipeline, TTLRewriteCache  # noqa: E402
from mvp_config import MvpConfig                              # noqa: E402

DATA = ROOT / "test/data"
OUT = DATA / "t12_local_ci_gate.json"
BASELINES = ("p0_graph_query_eval_result.json", "wo3_ir_result.json",
             "wo5_gate_result.json", "s1_milvus_retest.json",
             "s2_neo4j_retest.json")
LINE_LIMIT = 300


class BaselineGuard:
    """记录并在结束后复核基线文件 sha256，证明本轮零改写历史。"""

    def __init__(self) -> None:
        self.files = [DATA / n for n in BASELINES]
        self.before = self._snapshot()

    def _snapshot(self) -> dict:
        """返回 {文件名: sha256}（文件缺失记 MISSING）。"""
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                if p.exists() else "MISSING" for p in self.files}

    def verify(self) -> dict:
        """复核前后摘要完全一致；返回逐文件 unchanged 与整体布尔值。"""
        after = self._snapshot()
        flags = {k: self.before[k] == after[k] for k in self.before}
        return {"unchanged": all(flags.values()), "files": flags,
                "count": len(flags)}


class CodeChecks:
    """源码规范检查：全量编译 + 单文件行数上限。"""

    def compile_all(self) -> dict:
        """逐文件 py_compile，返回通过数与失败列表。"""
        files = sorted((ROOT / "coding").glob("*.py"))
        failed = []
        for f in files:
            try:
                py_compile.compile(str(f), doraise=True)
            except py_compile.PyCompileError as e:
                failed.append({"file": f.name, "error": str(e)[:120]})
        return {"total": len(files), "passed": len(files) - len(failed),
                "failed": failed, "ok": not failed}

    def line_limit(self) -> dict:
        """检查 coding/*.py 与本脚本 ≤300 行，返回超限清单。"""
        files = sorted((ROOT / "coding").glob("*.py")) + [Path(__file__)]
        over = []
        rows = []
        for f in files:
            n = len(f.read_text(encoding="utf-8").splitlines())
            rows.append({"file": f.name, "lines": n})
            if n > LINE_LIMIT:
                over.append({"file": f.name, "lines": n})
        return {"limit": LINE_LIMIT, "checked": len(files), "over_limit": over,
                "max_lines": max(r["lines"] for r in rows), "ok": not over}


class DefaultRegression:
    """产品默认路径零回归：不落盘，逐条比对既有基线。"""

    def run(self) -> dict:
        """返回图谱 records 与检索 hit@3 的基线一致性。"""
        graph = JsonIO.load(DATA / "wo3_ke_graph.json")
        report = GraphQueryEvaluator(graph=graph).run(persist=False)
        base = JsonIO.load(DATA / "p0_graph_query_eval_result.json")
        chunks = [c for c in json.loads(
            Wo3Config.KE_CHUNKS.read_text(encoding="utf-8"))
            if c["strategy"] == "anchor"]
        ret = HybridRetriever(chunks)
        golden = [json.loads(l) for l in
                  MvpConfig.GOLDEN_SET.read_text(encoding="utf-8").splitlines()
                  if l.strip()]
        pipeline = QueryRewritePipeline(cache=TTLRewriteCache())
        hits = 0
        for case in golden:
            rw = pipeline.rewrite_sync([case["query"]], use_cache=True)[0]
            hits += HitJudge.judge(case["ground_truth"],
                                   ret.retrieve(rw["rewritten"])["top"])
        hit3 = round(hits / len(golden), 4)
        ir_base = JsonIO.load(DATA / "wo3_ir_result.json")
        return {"engine": report["engine"], "records_equal":
                report["records"] == base["records"],
                "main_accuracy": report["metrics"]["main_accuracy"],
                "dense_is_proxy": isinstance(ret.dense, DenseIndex),
                "hit_at_3": hit3, "ir_baseline": ir_base["hybrid_hit_at_3"],
                "ir_equal": hit3 == ir_base["hybrid_hit_at_3"],
                "ok": report["records"] == base["records"]
                and hit3 == ir_base["hybrid_hit_at_3"]
                and isinstance(ret.dense, DenseIndex)}


class PlatformProbe:
    """只读探测平台侧 CI 能力，如实标注未闭环项。"""

    def run(self) -> dict:
        """返回 remote / workflows / 分支保护的真实存在性。"""
        import subprocess
        rem = subprocess.run(["git", "-C", str(ROOT), "remote", "-v"],
                             capture_output=True, text=True).stdout.strip()
        wf = ROOT / ".github" / "workflows"
        return {"git_remote_configured": bool(rem),
                "github_workflows_dir": wf.exists(),
                "workflow_files": sorted(p.name for p in wf.glob("*.yml"))
                if wf.exists() else [],
                "quality_gate_definition_exists":
                    (ROOT / "deploy" / "quality-gate.yml").exists(),
                "platform_ci_executed_here": False,
                "note": "本地门禁可真实运行；GitHub Actions / 分支保护 / PR 检查"
                        " 需远程仓库与平台授权，本机无法真实触发"}


class CiGate:
    """编排全部只读检查，落盘状态 JSON 并给出 PASS/BLOCK 结论。"""

    def run(self) -> dict:
        """真实执行并返回汇总（verdict=PASS 仅表示本地检查全过）。"""
        guard = BaselineGuard()
        code = CodeChecks()
        compiled = code.compile_all()
        lines = code.line_limit()
        regression = DefaultRegression().run()
        platform = PlatformProbe().run()
        guard_result = guard.verify()
        gate = JsonIO.load(DATA / "wo5_gate_result.json")
        checks = {
            "compile_all": compiled["ok"], "line_limit": lines["ok"],
            "baseline_unchanged": guard_result["unchanged"],
            "default_zero_regression": regression["ok"],
            "quality_gate_verdict_pass": gate["verdict"]["verdict"] == "PASS"}
        report = {
            "schema": "t12.local_ci_gate/v1",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "scope": "A6 本地可闭环部分：CI 门禁只读校验（非平台 CI）",
            "checks": checks,
            "verdict": "PASS" if all(checks.values()) else "BLOCK",
            "compile": compiled, "line_limit": lines,
            "baseline_guard": guard_result, "default_regression": regression,
            "platform": platform,
            "existing_gate": {"verdict": gate["verdict"]["verdict"],
                              "reasons": gate["verdict"]["reasons"]},
            "boundaries": [
                "全部检查只读或写自身状态文件，不覆盖任何既有基线 JSON",
                "本地门禁真实运行；平台 CI / 分支保护 / PR 门禁未闭环，如实标注",
                "门禁阈值仍为既有代理口径（answer_relevance 等），重校准待真实 Ragas 资源",
            ]}
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        return report


class Cli:
    """命令行入口：执行门禁并打印结论。"""

    @staticmethod
    def main(argv: list) -> int:
        r = CiGate().run()
        print("LOCAL_CI_GATE verdict=", r["verdict"], "checks=", r["checks"])
        print("compile=", r["compile"]["passed"], "/", r["compile"]["total"],
              "max_lines=", r["line_limit"]["max_lines"],
              "baseline_unchanged=", r["baseline_guard"]["unchanged"])
        print("default_zero_regression=", r["default_regression"]["ok"],
              "platform_ci=", r["platform"]["platform_ci_executed_here"])
        return 0 if r["verdict"] == "PASS" else 2


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
