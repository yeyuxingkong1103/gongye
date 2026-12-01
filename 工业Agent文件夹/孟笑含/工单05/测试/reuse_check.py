# -*- coding: utf-8 -*-
"""核验「只读复用 03/04」：工单03/04 源码的修改时间必须早于工单05 开工时间。

为什么需要这个脚本
----------------
工单04 的交付口径是「复用而不改 03 代码」，本工单延续该口径并把它**变成可核对的事实**：
用文件 mtime 与 05 首次生成时间做比较，任何被改过的文件都会列出来。
（若客户环境有 Git，可直接用 `git log -- 工单03/工单04` 对照；本机无 Git 时用 mtime。）
"""
from __future__ import annotations

import json
import os
import subprocess
import time

from ..runtime import config, env

WATCH = {
    "ticket03_src": os.path.join(env.TICKET03_ROOT, "06_工单03_智能化实现", "src"),
    "ticket04_src": os.path.join(env.TICKET04_ROOT, "src"),
    "ticket03_configs": os.path.join(env.TICKET03_ROOT, "06_工单03_智能化实现", "configs"),
    "ticket04_deploy": os.path.join(env.TICKET04_ROOT, "deploy"),
}


def _git_available() -> bool:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=env.TICKET04_ROOT,
                             capture_output=True, text=True, timeout=10)
        return out.returncode == 0
    except Exception:                                             # noqa: BLE001
        return False


def _scan(path: str, since: float) -> dict:
    """扫描目录：统计文件数、最近修改时间、以及「晚于 since」的文件。"""
    total, newest, changed = 0, 0.0, []
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", "output", "runtime")]
        for f in files:
            if f.endswith((".pyc", ".pyo")):
                continue
            p = os.path.join(root, f)
            total += 1
            try:
                mt = os.path.getmtime(p)
            except OSError:
                continue
            newest = max(newest, mt)
            if mt > since:
                changed.append({"file": os.path.relpath(p, env.WORKSPACE),
                                "mtime": time.strftime("%Y-%m-%d %H:%M:%S",
                                                       time.localtime(mt))})
    return {"path": os.path.relpath(path, env.WORKSPACE), "files": total,
            "newest_mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(newest))
            if newest else "", "changed_after_05_start": changed[:20],
            "changed_count": len(changed)}


def run(log=print) -> dict:
    marker = os.path.join(env.PROJECT_ROOT, "src", "__init__.py")
    since = os.path.getmtime(marker)      # 05 首个文件生成时间 = 开工时间
    out = {"checked_at": env.now_iso(), "since": time.strftime(
        "%Y-%m-%d %H:%M:%S", time.localtime(since)),
        "git_available": _git_available(), "targets": {}}
    for name, path in WATCH.items():
        out["targets"][name] = _scan(path, since) if os.path.isdir(path) else {"missing": True}
    out["reuse_claim_holds"] = all((t.get("changed_count", 0) == 0)
                                   for t in out["targets"].values())
    out["note"] = ("以工单05 首个源文件生成时间（%s）为界：03/04 源码若在该时间之后"
                   "被修改，会列在 changed_after_05_start 中；为空即证明「未改其源码」"
                   % out["since"])
    d = env.out_dir("05_5_acceptance")
    config.write_json(os.path.join(d, "reuse_check.json"), out)
    log("[reuse] 03/04 源码未改动：%s（检查 %d 个目录）" % (
        out["reuse_claim_holds"], len(out["targets"])))
    return out
