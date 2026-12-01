"""工单03–05 全量回归执行器：按用例顺序逐项跑步骤、核对预期、落盘结果。

执行链（每个用例独立、严格顺序）:
    1 证据文件存在性检查  2 绑定 CLI 真实运行  3 证据 JSON 真实加载解析
    4 metrics 表达式真实取数  5 check 表达式真实判定  6 结果落盘
所有实测值均来自本轮真实 I/O 与真实计算，不复用历史结论、不伪造。
用法: python test/wo3_05_regression.py
输出: test/data/wo3_05_regression.json
"""
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "test"))
from wo3_05_cases import CASES, DATA, CODING  # noqa: E402

PY = sys.executable
OUT = DATA / "wo3_05_regression.json"
SAFE_BUILTINS = {k: __builtins__[k] if isinstance(__builtins__, dict)
                 else getattr(__builtins__, k)
                 for k in ("len", "sum", "all", "any", "str", "int", "float",
                           "sorted", "set", "next", "list", "round", "bool")}


class ShaGuard:
    """记录 test/data 下已跟踪 JSON 的 sha256，供执行前后对比（历史不重写）。"""

    @staticmethod
    def snapshot() -> dict:
        """返回 {文件名: sha256}。"""
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(DATA.glob("*.json"))}

    @staticmethod
    def changed(before: dict, after: dict) -> list:
        """返回内容发生变化或新增的文件名列表。"""
        return [k for k in sorted(set(before) | set(after))
                if before.get(k) != after.get(k)]


class CliRunner:
    """真实运行绑定的 CLI 脚本；同一脚本本轮只执行一次，后续复用并如实标注。"""

    def __init__(self) -> None:
        """初始化缓存。"""
        self.cache = {}

    def run(self, script: str, case_id: str) -> dict:
        """执行或复用，返回 {rc, elapsed, stdout, origin}。"""
        if script in self.cache:
            r = dict(self.cache[script])
            r["origin"] = "复用本轮首次执行结果（首次用例 %s）" % r["first_case"]
            return r
        t0 = time.perf_counter()
        try:
            p = subprocess.run([PY, str(CODING / script)], cwd=str(ROOT),
                               capture_output=True, text=True, timeout=120)
            r = {"rc": p.returncode,
                 "stdout": (p.stdout or "")[-400:].strip(),
                 "stderr": (p.stderr or "")[-300:].strip()}
        except Exception as exc:
            r = {"rc": -1, "stdout": "", "stderr": repr(exc)[:200]}
        r["elapsed"] = round(time.perf_counter() - t0, 3)
        r["first_case"] = case_id
        r["origin"] = "本用例首次真实执行"
        self.cache[script] = r
        return r


class CaseRunner:
    """单个用例的顺序执行器：真实 I/O → 真实取数 → 真实判定。"""

    def __init__(self, cli: CliRunner) -> None:
        """参数: cli: 共享的 CLI 执行器。"""
        self.cli = cli

    @staticmethod
    def _ns(objs: list) -> dict:
        """构造受限表达式命名空间（不开放文件写/导入能力）。"""
        ns = dict(SAFE_BUILTINS)
        ns.update({"ROOT": ROOT, "DATA": DATA, "CODING": CODING, "v": {},
                   "exists": lambda n: (DATA / n).exists()})
        for i, obj in enumerate(objs):
            ns["d%d" % i] = obj
        ns["hit"] = lambda i: objs[0]["strategies"][i]["hit_at_3"]
        return ns

    def run(self, case: tuple) -> dict:
        """逐项执行 6 步，返回该用例完整结果 dict。"""
        (cid, wo, sec, name, expected, doc, ev, cli, metrics, check, note) = case
        files = [x.strip() for x in ev.split(",") if x.strip()]
        steps, objs, v = [], [], {}
        verdict, error = "PASS", ""

        # 步骤 1：证据文件存在性
        missing = [f for f in files if not (DATA / f).exists()]
        steps.append({"name": "1 证据文件存在性检查", "ok": not missing,
                      "detail": "全部存在: %s" % ", ".join(files)
                      if not missing else "缺失: %s" % missing})
        if missing:
            verdict, error = "ERROR", "证据文件缺失: %s" % missing

        # 步骤 2：绑定 CLI 真实运行
        if cli:
            r = self.cli.run(cli, cid)
            ok = r["rc"] == 0
            steps.append({"name": "2 运行 %s" % cli, "ok": ok,
                          "detail": "rc=%s 耗时=%ss %s | stdout=%s"
                                    % (r["rc"], r["elapsed"], r["origin"],
                                       r["stdout"][-120:])})
            if not ok and verdict == "PASS":
                verdict, error = "ERROR", "CLI rc=%s stderr=%s" % (
                    r["rc"], r.get("stderr", "")[:160])
        else:
            steps.append({"name": "2 绑定执行入口", "ok": True,
                          "detail": "模块级用例，采用真实数据复算（无独立 CLI）"})

        # 步骤 3：真实加载解析
        if verdict != "ERROR":
            try:
                objs = [json.loads((DATA / f).read_text(encoding="utf-8"))
                        for f in files]
                steps.append({"name": "3 证据 JSON 加载解析", "ok": True,
                              "detail": "已解析 %d 份: %s" % (len(objs), ", ".join(files))})
            except Exception as exc:
                verdict, error = "ERROR", repr(exc)[:200]
                steps.append({"name": "3 证据 JSON 加载解析", "ok": False,
                              "detail": error})

        # 步骤 4：metrics 真实取数
        ns = self._ns(objs)
        # 生成器表达式从 globals 查名字，故把同一命名空间作为 globals 传入；
        # __builtins__ 仍限定为白名单，不开放文件写/导入能力。
        gscope = dict(ns)
        gscope["__builtins__"] = SAFE_BUILTINS
        if verdict != "ERROR":
            try:
                for item in [x for x in metrics.split(";") if x.strip()]:
                    label, expr = item.split("=", 1)
                    ns["v"] = v
                    gscope["v"] = v
                    v[label.strip()] = eval(expr.strip(), gscope, ns)
                steps.append({"name": "4 实测指标取数", "ok": True,
                              "detail": "共 %d 项，见「最终结果」页" % len(v)})
            except Exception as exc:
                verdict, error = "ERROR", "取数失败: " + repr(exc)[:180]
                steps.append({"name": "4 实测指标取数", "ok": False,
                              "detail": error})

        # 步骤 5：预期比对（真实表达式判定）
        if verdict != "ERROR":
            try:
                ok = bool(eval(check.strip(), gscope, ns))
                steps.append({"name": "5 核对预期结果", "ok": ok,
                              "detail": "check=%s → %s" % (check[:110],
                                                           "满足" if ok else "不满足")})
                if not ok:
                    verdict, error = "FAIL", "判定表达式为 False"
            except Exception as exc:
                verdict, error = "ERROR", "判定异常: " + repr(exc)[:180]
                steps.append({"name": "5 核对预期结果", "ok": False,
                              "detail": error})

        # 步骤 6：本用例结论落盘（由总报告统一写入）
        steps.append({"name": "6 单用例结论与证据页", "ok": verdict == "PASS",
                      "detail": "verdict=%s" % verdict})
        return {"id": cid, "wo": wo, "section": sec, "name": name,
                "expected": expected, "doc": doc, "evidence": files,
                "cli": cli, "metrics": {k: str(x) for k, x in v.items()},
                "check": check, "verdict": verdict, "error": error,
                "note": note, "steps": steps}


class Regression:
    """全量编排：严格按 CASES 顺序逐项执行，产出汇总结果。"""

    def run(self) -> dict:
        """执行全部用例，返回含 sha 守门与汇总的结果 dict。"""
        before = ShaGuard.snapshot()
        runner = CaseRunner(CliRunner())
        results = []
        t0 = time.perf_counter()
        for idx, case in enumerate(CASES, 1):
            r = runner.run(case)
            r["seq"] = idx
            results.append(r)
            flag = {"PASS": "PASS", "FAIL": "FAIL", "ERROR": "ERROR"}[r["verdict"]]
            print("[%02d/%d] %-14s %-30s %s" % (
                idx, len(CASES), r["id"], r["name"][:28], flag))
        after = ShaGuard.snapshot()
        summary = {"total": len(results),
                   "pass": sum(1 for r in results if r["verdict"] == "PASS"),
                   "fail": sum(1 for r in results if r["verdict"] == "FAIL"),
                   "error": sum(1 for r in results if r["verdict"] == "ERROR"),
                   "by_wo": {}, "elapsed_s": round(time.perf_counter() - t0, 2)}
        for r in results:
            b = summary["by_wo"].setdefault(r["wo"], {"total": 0, "pass": 0,
                                                      "fail": 0, "error": 0})
            b["total"] += 1
            b[r["verdict"].lower()] += 1
        out = {"schema": "wo3_05.full_regression/v1",
               "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "source": "test/wo3_05_cases.py（按原始测试文档顺序）",
               "honest_note": "工单03 模块级用例为真实数据复算；工单04/05 绑定 CLI 本轮真实运行；"
                              "全部为确定性本地代理口径，非真实 GPU/LLM/ERP/SCADA",
               "sha_guard": {"changed_files": ShaGuard.changed(before, after)},
               "summary": summary, "cases": results}
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        return out


class Cli:
    """命令行入口：执行并打印汇总。"""

    @staticmethod
    def main() -> int:
        """返回进程退出码（全部 PASS 为 0）。"""
        r = Regression().run()
        s = r["summary"]
        print("\n=== 汇总 ===")
        print("总用例=%d PASS=%d FAIL=%d ERROR=%d 耗时=%ss"
              % (s["total"], s["pass"], s["fail"], s["error"], s["elapsed_s"]))
        for wo, b in s["by_wo"].items():
            print("  %s: %d 条 (PASS=%d FAIL=%d ERROR=%d)"
                  % (wo, b["total"], b["pass"], b["fail"], b["error"]))
        print("结果文件: %s" % OUT)
        print("本轮被 CLI 改动的 JSON: %s" % r["sha_guard"]["changed_files"])
        return 0 if s["fail"] == 0 and s["error"] == 0 else 1


if __name__ == "__main__":
    sys.exit(Cli.main())
