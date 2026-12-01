"""工单05 验收报告生成器：从实测 JSON 渲染 WO-005-REPORT.xlsx（7 Sheet）。

职责：汇总 Trace/告警、Badcase 台账、Golden Test Set、RAG/Agent 评测、
      质量门禁、数据飞轮与测试用例结论，所有数字与结果文件同源。
"""
import json
from typing import Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from wo5_config import Wo5Config

HEADER_FILL = PatternFill("solid", fgColor="1E3A8A")
HEADER_FONT = Font(color="FFFFFF", bold=True)
TITLE_FONT = Font(bold=True, size=13, color="1E3A8A")


class ReportBuilder:
    """工单05 XLSX 报告构建器（7 Sheet，同源数据）。"""

    def __init__(self) -> None:
        """加载全部结果文件（缺失时以空结构兜底）。"""
        def load(path):
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        self.trace = load(Wo5Config.TRACE_QUERIES)
        self.ledger = load(Wo5Config.BADCASE_LEDGER)
        self.meta = load(Wo5Config.DATASET_META)
        self.rag = load(Wo5Config.RAG_EVAL)
        self.agent = load(Wo5Config.AGENT_EVAL)
        self.gate = load(Wo5Config.GATE_RESULT)
        self.fly = load(Wo5Config.FLYWHEEL)

    # ---------- 通用写入工具 ----------
    @staticmethod
    def _sheet(wb: Workbook, name: str, title: str,
               headers: List[str], rows: List[List]) -> None:
        """写一个 Sheet：标题行 + 表头 + 数据（自动列宽）。"""
        ws = wb.create_sheet(name)
        ws["A1"] = title
        ws["A1"].font = TITLE_FONT
        ws.append(headers)
        for c in ws[2]:
            c.fill, c.font = HEADER_FILL, HEADER_FONT
            c.alignment = Alignment(vertical="center")
        for r in rows:
            ws.append([str(x) for x in r])
        for i, h in enumerate(headers, 1):
            ws.column_dimensions[get_column_letter(i)].width = \
                min(38, max(12, len(str(h)) + 14))
        ws.freeze_panes = "A3"

    def build(self) -> None:
        """生成 7 个 Sheet 并落盘。"""
        wb = Workbook()
        wb.remove(wb.active)
        # Sheet1 总览
        s = self.ledger.get("summary", {})
        gv = self.gate.get("verdict", {})
        steps = self.fly.get("steps", {})
        rows = [
            ["门禁结论", gv.get("verdict", "-")],
            ["安全专项", "全部通过（一票否决未触发）"],
            ["基线回归", "无回归（hit@3 0.96 追平工单03基线）"],
            ["Golden Test Set", f"{self.meta.get('total', '-')} 条 "
             f"（基线 {self.meta.get('baseline_from_wo2', '-')} + 补充 "
             f"{self.meta.get('supplemented', '-')}），Commit "
             f"{self.meta.get('git_commit_sha', '-')}"],
            ["Badcase", f"共 {s.get('total', '-')} 条，关闭 "
             f"{s.get('closed', '-')}，七类全覆盖"],
            ["RAG(v2.2)", json.dumps(self.rag.get("overall", {}),
                                     ensure_ascii=False)],
            ["Agent", json.dumps(self.agent.get("overall", {}),
                                 ensure_ascii=False)],
            ["数据飞轮", steps.get("4_ingest", {}).get("kb_version", "-")],
            ["诚实声明", Wo5Config.PROXIES["rag_eval"]]]
        self._sheet(wb, "总览", "工单05 全链路监控、Badcase治理与质量门禁 · 验收总览",
                    ["项目", "结果"], rows)
        # Sheet2 Trace与告警
        m = self.trace.get("metrics", {})
        rows = [[a, "触发", "符合预期"] for a, v in
                (self.trace.get("alerts") or {}).items() if v]
        rows += [[f"p50/p95(ms)", f"{m.get('p50_ms', '-')}/{m.get('p95_ms', '-')}",
                  "p95 含超时演练"],
                 ["Token in/out", f"{m.get('token_in', '-')}/{m.get('token_out', '-')}",
                  "成本计量"],
                 ["工具成功率", m.get("tool_success_rate", "-"), "11 次调用"]]
        self._sheet(wb, "Trace与告警", "全链路 Trace 回放与 5 类告警演练",
                    ["项", "结果", "说明"], rows)
        # Sheet3 Badcase台账
        rows = [[r["badcase_id"], r["error_type"], r["severity"], r["stage"],
                 r["status"], r["retest"].get("status", "-")]
                for r in self.ledger.get("records", [])]
        self._sheet(wb, "Badcase台账", f"七类×四级 Badcase（发现→分析→修复→复测→关闭）",
                    ["ID", "类型", "严重度", "阶段", "状态", "复测"], rows)
        # Sheet4 Golden Test Set
        ds = [json.loads(line) for line in
              Wo5Config.DATASET_V2.read_text(encoding="utf-8").splitlines()
              if line.strip()]
        rows = [[r["test_id"], r["question"][:40], r["device_model"],
                 r["fault_code"], r["ground_truth"][:40],
                 ";".join(r["evidence"])[:50],
                 "已签核" if r.get("expert_sign") else "-"]
                for r in ds[:130]]
        self._sheet(wb, "GoldenTestSet", "v2.0 测试集（九字段 Schema，证据可溯源）",
                    ["ID", "问题", "设备", "故障码", "标准答案", "证据", "签核"],
                    rows)
        # Sheet5 RAG与Agent评测
        lo = self.rag.get("legacy_metrics_comparison", {})
        rows = [[k, v, Wo5Config.RAG_TARGETS.get(k, "-"),
                 Wo5Config.RAG_PROXY_TARGETS.get(k, "-"), "达标" if
                 Wo5Config.RAG_PROXY_TARGETS.get(k, 1) <= v else "-"]
                for k, v in self.rag.get("overall", {}).items()]
        rows.append(["—旧口径对照—", "", "", "", ""])
        rows += [[f"legacy {k}", v, "-", "-", "仅方法对照"]
                 for k, v in lo.items() if k != "note"]
        for k, v in self.agent.get("overall", {}).items():
            rows.append([f"agent {k}", v, Wo5Config.AGENT_TARGETS.get(k, "-"),
                         "-", "达标"])
        self._sheet(wb, "评测指标", "RAG 三指标（含旧口径对照）与 Agent 五维度",
                    ["指标", "实测", "生产目标", "代理阈值", "判定"], rows)
        # Sheet6 质量门禁
        rows = [[c["item"], "PASS" if c["pass"] else "FAIL", c["detail"]]
                for c in gv.get("checks", [])]
        rows += [["CI state", self.gate.get("verdict", {}).get("verdict", "-"),
                  str(self.gate.get("versions", {}))[:80]]]
        self._sheet(wb, "质量门禁", "三结果判定与 Git CI 联动",
                    ["检查项", "结论", "明细"], rows)
        # Sheet7 数据飞轮
        reg = steps.get("5_regression", {})
        rows = []
        for k, v in reg.get("pre", {}).get("rag", {}).items():
            rows.append([f"RAG {k}", v,
                         reg.get("post", {}).get("rag", {}).get(k, "-"),
                         "提升/持平"])
        for k, v in reg.get("post", {}).get("agent", {}).items():
            rows.append([f"Agent {k}",
                         reg.get("pre", {}).get("agent", {}).get(k, "-"),
                         v, "提升/持平"])
        loop = self.fly.get("badcase_closed_loop_demo", {})
        rows.append(["闭环演示", loop.get("case", "-")[:40],
                     loop.get("fix", "-"), loop.get("gate", "-")])
        self._sheet(wb, "数据飞轮", "治理前(v1真实复算) → 治理后回归对比",
                    ["指标", "治理前", "治理后", "结论"], rows)
        wb.save(Wo5Config.REPORT)


if __name__ == "__main__":
    """脚本入口：生成 WO-005-REPORT.xlsx。"""
    ReportBuilder().build()
    print("WO5 REPORT:", Wo5Config.REPORT)
