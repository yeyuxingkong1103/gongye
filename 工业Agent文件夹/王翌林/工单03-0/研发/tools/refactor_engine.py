#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一次性重构：把 engine._assemble 移到 diagnosis/output.py（满足单文件 ≤300 行）。"""
from pathlib import Path

p = Path(__file__).resolve().parents[2] / "研发" / "src" / "indus_agent" / "diagnosis" / "engine.py"
lines = p.read_text(encoding="utf-8").splitlines()
start = next(i for i, l in enumerate(lines) if l.strip().startswith("def _assemble"))
end = next(i for i, l in enumerate(lines) if "状态与恢复" in l)
replacement = [
    "    def _assemble(self, state: Dict) -> Dict:",
    "        \"\"\"装配六要素 JSON（实现见 output.py）。\"\"\"",
    "        return assemble_payload(state, self.doc_paths)",
    "",
]
lines = lines[:start] + replacement + lines[end:]
text = "\n".join(lines) + "\n"
text = text.replace("from .safety import SafetyRuleEngine",
                    "from .output import assemble_payload\nfrom .safety import SafetyRuleEngine")
p.write_text(text, encoding="utf-8")
print("lines:", len(lines))
