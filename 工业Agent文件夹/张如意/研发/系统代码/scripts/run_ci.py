"""本地 CI 执行器：等价于 .github/workflows/quality-gate.yml 的 quality-gate Job。

步骤：语法编译 → 全量回归（9 个工单目录）→ 质量门禁（eval_gate full）。
产物：docs/过程证据/ci-local.log 与 data/artifacts/ci_local_run.json。
返回码：0 全部通过；非 0 有步骤失败（CI 应阻断合并/发布）。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs" / "过程证据"
ART = ROOT / "data" / "artifacts"
EVIDENCE.mkdir(parents=True, exist_ok=True)
ART.mkdir(parents=True, exist_ok=True)
PY = sys.executable

STEPS = [
    ("compileall", [PY, "-m", "compileall", "-q", "common", "server", "scripts",
                    "wo01", "wo02", "wo03-1", "wo03-2", "wo03-3", "wo03-4",
                    "wo03-0", "wo04", "wo05"]),
    ("regression", [PY, "run_all_tests.py"]),
    ("quality_gate", [PY, "wo05/src/eval_gate.py",
                      "--dataset", "data/artifacts/wo02_golden.jsonl", "--mode", "full"]),
]


def main() -> int:
    log_lines = [f"# 本地 CI 执行记录 {time.strftime('%Y-%m-%dT%H:%M:%S+08:00')}",
                 f"# python={PY}", ""]
    results = []
    for name, cmd in STEPS:
        t0 = time.perf_counter()
        print(f"[CI] running {name} ...")
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        elapsed = round(time.perf_counter() - t0, 2)
        out = (proc.stdout or "") + (proc.stderr or "")
        ok = proc.returncode == 0
        results.append({"step": name, "command": " ".join(cmd), "returncode": proc.returncode,
                        "ok": ok, "elapsed_s": elapsed, "tail": out.strip().splitlines()[-8:]})
        log_lines += [f"## {name}  rc={proc.returncode}  {elapsed}s  {'PASS' if ok else 'FAIL'}",
                      out.strip(), ""]
        print(f"[CI] {name}: {'PASS' if ok else 'FAIL'} ({elapsed}s)")
        if not ok:
            break
    passed = all(r["ok"] for r in results) and len(results) == len(STEPS)
    summary = {
        "mode": "local", "passed": passed,
        "executed_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "python": PY, "steps": results,
        "note": "等价于 .github/workflows/quality-gate.yml 的 quality-gate Job；"
                "GitHub Actions 未在云端真实执行，本记录为本地同步骤实测。",
    }
    (ART / "ci_local_run.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (EVIDENCE / "ci-local.log").write_text("\n".join(log_lines), encoding="utf-8")
    print(f"[CI] {'PASS' if passed else 'FAIL'} -> {ART / 'ci_local_run.json'}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
