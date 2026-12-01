# -*- coding: utf-8 -*-
'''本地健康检查：数据、索引、输出目录、演示页面。'''
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKS = []

def add(name, ok, detail=""):
    CHECKS.append({"name": name, "ok": bool(ok), "detail": detail})

def main():
    kb = ROOT / "data" / "knowledge_base"
    docs = list(kb.rglob("*.md")) if kb.exists() else []
    add("knowledge_base", len(docs) >= 10, f"{len(docs)} docs")
    add("golden_set", (ROOT / "data" / "golden" / "golden_test_set.jsonl").exists())
    out = ROOT / "output"
    add("output_dir", out.exists())
    add("demo_pages", len(list((ROOT / "web" / "demo").glob("*.html"))) >= 1)
    report = {"checks": CHECKS, "pass": all(c["ok"] for c in CHECKS)}
    (out / "healthcheck.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for c in CHECKS:
        print(("OK  " if c["ok"] else "FAIL"), c["name"], c["detail"])
    sys.exit(0 if report["pass"] else 1)

if __name__ == "__main__":
    main()
