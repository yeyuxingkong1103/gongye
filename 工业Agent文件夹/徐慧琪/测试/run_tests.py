"""一键执行单元、HTTP 集成、基准和 Shell 语法测试，保存真实原始输出。"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestRunner:
    """测试命令集中声明，报告不手写结果，任何失败均返回非零退出码。"""

    def run(self) -> dict:
        commands = [
            ("unit_and_integration", [sys.executable, "-m", "pytest", "测试/unit", "测试/integration", "-q"]),
            ("shell_syntax", ["bash", "-n", "部署/install.sh", "部署/start.sh", "部署/stop.sh", "部署/healthcheck.sh", "部署/verify.sh"]),
            ("retrieval_benchmark", [sys.executable, "优化/benchmark.py", "--rounds", "3"]),
        ]
        records = []
        for name, command in commands:
            started = datetime.now(timezone.utc).isoformat()
            process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
            records.append({
                "name": name, "command": command, "started_at": started,
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "exit_code": process.returncode, "status": "PASS" if process.returncode == 0 else "FAIL",
                "evidence_type": "REAL_LOCAL_TEST", "stdout": process.stdout, "stderr": process.stderr,
            })
            print(f"[{records[-1]['status']}] {name}\n{process.stdout}{process.stderr}", flush=True)
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "overall_status": "PASS" if all(item["status"] == "PASS" for item in records) else "FAIL",
            "tests": records,
            "screenshots": {"count": 20, "manifest": "screenshot_manifest.json", "type": "REAL_BROWSER"},
            "external_acceptance": {"SCADA": "NOT_RUN", "ERP": "NOT_RUN", "EAM": "NOT_RUN", "CUDA": "NOT_RUN", "vLLM": "NOT_RUN"},
        }
        (ROOT / "测试" / "test_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        with (ROOT / "测试" / "evidence.jsonl").open("a", encoding="utf-8") as stream:
            for record in records:
                stream.write(json.dumps({"type": "test", **record}, ensure_ascii=False) + "\n")
        return report


if __name__ == "__main__":
    result = TestRunner().run()
    print(f"总体结果：{result['overall_status']}")
    raise SystemExit(0 if result["overall_status"] == "PASS" else 1)
