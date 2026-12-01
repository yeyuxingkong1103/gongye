#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 run_acceptance 的报告渲染方法抽到 acceptance_report.py（满足单文件 ≤300 行）。"""
from pathlib import Path

p = Path(__file__).resolve().parents[2] / "测试" / "scripts" / "run_acceptance.py"
lines = p.read_text(encoding="utf-8").splitlines()
start = next(i for i, l in enumerate(lines) if l.strip().startswith("def write_markdown"))
end = next(i for i, l in enumerate(lines) if l.strip() == 'if __name__ == "__main__":')
lines = lines[:start] + ["    def render_reports(self, result: dict) -> None:",
                         "        write_markdown(result, ROOT)",
                         "        write_html(result, ROOT)", ""] + lines[end:]
text = "\n".join(lines) + "\n"
text = text.replace("        self.write_markdown(result)", "        self.render_reports(result)")
text = text.replace("from indus_agent.diagnosis.safety import safety_testcases",
                    "from indus_agent.diagnosis.safety import safety_testcases\nfrom acceptance_report import write_html, write_markdown")
p.write_text(text, encoding="utf-8")
print("lines:", len(lines))
