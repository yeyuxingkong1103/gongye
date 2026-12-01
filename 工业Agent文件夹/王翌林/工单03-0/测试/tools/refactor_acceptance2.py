#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把飞轮批量验收抽到 acceptance_flywheel.py（满足单文件 ≤300 行）。"""
from pathlib import Path

p = Path(__file__).resolve().parents[2] / "测试" / "scripts" / "run_acceptance.py"
lines = p.read_text(encoding="utf-8").splitlines()
start = next(i for i, l in enumerate(lines) if l.strip().startswith("def flywheel_metric"))
end = next(i for i, l in enumerate(lines) if l.strip().startswith("def mcp_metric"))
replacement = [
    "    def flywheel_metric(self):",
    "        promoted, rows = run_flywheel_batch(self, total=20)",
    "        self.flywheel_rows = rows",
    "        rate = promoted / 20",
    "        self.metric(\"M14\", \"知识飞轮更新成功率\", f\"{rate:.2%}（{promoted}/20）\", \">=95%\",",
    "                    rate >= 0.95, \"快照+回归+版本记录\")",
    "",
]
lines = lines[:start] + replacement + lines[end:]
text = "\n".join(lines) + "\n"
text = text.replace("from acceptance_report import write_html, write_markdown",
                    "from acceptance_flywheel import run_flywheel_batch\nfrom acceptance_report import write_html, write_markdown")
p.write_text(text, encoding="utf-8")
print("lines:", len(lines))
