"""全量回归：逐工单独立子进程跑 pytest，失败自动重跑一次，汇总到 data/artifacts/test_results.json。
用法：python run_all_tests.py [wo01 wo02 ...]"""
from __future__ import annotations
import json
import subprocess
import sys
import time
from pathlib import Path

# Windows 默认 GBK 控制台在打印失败详情里的替换字符时会 UnicodeEncodeError，
# 直接导致 runner 崩溃、后续工单不执行。统一改为 UTF-8 + replace。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 非文本流时忽略
        pass

ROOT = Path(__file__).resolve().parent
PY = sys.executable
TMP = ROOT / "pytest_tmp"
TMP.mkdir(exist_ok=True)

# 依赖顺序：知识库 -> 检索 -> 诊断 -> 工单闭环 -> 端到端验收；其余工单无依赖。
ORDER = ["wo01", "wo02", "wo03-1", "wo03-2", "wo03-3", "wo03-4", "wo03-0", "wo04", "wo05"]


def _order_key(name: str) -> tuple[int, str]:
    return (ORDER.index(name) if name in ORDER else len(ORDER), name)


def main():
    only = set(sys.argv[1:])
    dirs = sorted((d for d in ROOT.glob("wo*")
                   if d.is_dir() and (d / "tests").exists()
                   and (not only or d.name in only)),
                  key=lambda d: _order_key(d.name))
    results = []
    for d in dirs:
        cmd = [PY, "-m", "pytest", str(d / "tests"), "-q",
               f"--basetemp={TMP / d.name}"]
        runs = []
        for attempt in (1, 2):
            t0 = time.time()
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            out = (p.stdout or "") + (p.stderr or "")
            runs.append({"attempt": attempt, "rc": p.returncode,
                         "seconds": round(time.time() - t0, 1),
                         "tail": out[-2500:]})
            if p.returncode == 0:
                break
        ok = runs[-1]["rc"] == 0
        results.append({"dir": d.name, "ok": ok, "runs": runs})
        print(f"[{'PASS' if ok else 'FAIL'}] {d.name:10s} "
              f"attempts={len(runs)} last_rc={runs[-1]['rc']} ({runs[-1]['seconds']}s)")
        if not ok:
            print(runs[-1]["tail"][-800:])

    out = ROOT / "data" / "artifacts" / "test_results.json"
    out.write_text(json.dumps({"generated": time.strftime("%Y-%m-%d %H:%M:%S"),
                               "total": len(results),
                               "passed": sum(r["ok"] for r in results),
                               "results": results}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\n汇总 {sum(r['ok'] for r in results)}/{len(results)} 通过 -> {out}")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
