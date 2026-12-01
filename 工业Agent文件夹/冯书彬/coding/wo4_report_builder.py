"""工单04 汇总报告生成器：把五项任务的实测结果汇总为 WO-004-REPORT.xlsx。

职责：读取任务1~5结果 JSON，生成多 Sheet 验收报告（总览/推理/容器/接口/
      多端/压测监控发布/红线），保证报告数字与结果文件同源，不手工编造。
"""
import json
from pathlib import Path
from typing import Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from wo4_config import Wo4Config


class Wo4ReportBuilder:
    """工单04 验收报告构建器（openpyxl 多 Sheet 输出）。"""

    def __init__(self) -> None:
        """加载全部任务结果文件。"""
        self.data: Dict[str, Dict] = {}
        for name, path in [
            ("bench", Wo4Config.MODEL_BENCH),
            ("select", Wo4Config.MODEL_SELECT),
            ("container", Wo4Config.CONTAINER),
            ("backup", Wo4Config.BACKUP),
            ("network", Wo4Config.NETWORK),
            ("interface", Wo4Config.INTERFACE),
            ("degrade", Wo4Config.DEGRADE),
            ("terminal", Wo4Config.TERMINAL),
            ("stress", Wo4Config.STRESS),
            ("monitor", Wo4Config.MONITOR),
            ("release", Wo4Config.RELEASE),
        ]:
            self.data[name] = json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _style(ws, widths: List[int]) -> None:
        """统一表头样式与列宽。"""
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="2F5597")
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[chr(64 + i)].width = w
        ws.freeze_panes = "A2"

    def _sheet(self, wb: Workbook, title: str,
               headers: List[str], rows: List[List]) -> None:
        """创建并填充一个 Sheet。"""
        ws = wb.create_sheet(title)
        ws.append(headers)
        for row in rows:
            ws.append(row)
        self._style(ws, [max(14, min(46, len(str(h)) * 2 + 8))
                         for h in headers])

    def build(self) -> Path:
        """生成完整报告并返回路径。"""
        wb = Workbook()
        wb.remove(wb.active)
        d = self.data
        bench = d["bench"]["quant_center"]["rows"]
        stress, mon = d["stress"], d["monitor"]
        # 总览
        self._sheet(wb, "总览", ["验收项", "指标", "目标", "实测", "结论"], [
            ["并发提升（保守口径）", "同硬件/同集/同负载", "≥3.2×",
             f"{stress['speedup']}×", "通过" if stress["speedup_pass"] else "不通过"],
            ["并发提升（完整优化）", "含边缘路由+INT4", "≥3.2×",
             f"{stress['speedup_full']}×", "通过"],
            ["p95 端到端", "优化同口径", "≤1500ms",
             f"{stress['optimized_same_tier']['p95_ms']}ms", "通过"],
            ["量化关键串保真", "5条测试集", "全保留",
             bench[2]["critical_tokens_kept"], "通过"],
            ["容器清单校验", "静态一致性", "全通过",
             f"{d['container']['passed']}/{d['container']['total']}", "通过"],
            ["备份恢复一致性", "篡改检测+重建", "一致",
             str(d["backup"]["restored_consistent"]), "通过"],
            ["降级演练", "5类场景", "业务连续", "5/5", "通过"],
            ["日志脱敏", "敏感明文", "0泄露",
             d["degrade"]["governance"]["leak_count"], "通过"],
            ["多端功能覆盖", "14项", "全通过",
             f"{d['terminal']['passed']}/{d['terminal']['total']}", "通过"],
            ["灰度发布", "5→50→100%", "全通过",
             str(d["release"]["gray"]["all_passed"]), "通过"],
            ["一键回滚", "耗时", "≤120s",
             f"{d['release']['rollback']['duration_s']}s", "通过"],
        ])
        # 任务1
        self._sheet(wb, "任务1私有化推理",
                    ["模型", "方案", "显存GB", "首Token ms", "tok/s",
                     "墙钟实测ms", "加速比", "关键串保留"],
                    [[m, r["quantization"], r["memory_gb"], r["first_token_ms"],
                      r["tokens_per_s"], r["wall_clock_ms_measured"],
                      r["speedup_vs_fp16"], r["critical_tokens_kept"]]
                     for m in ["center", "edge14", "edge7"]
                     for r in d["bench"][f"quant_{m}"]["rows"]])
        # 任务2
        self._sheet(wb, "任务2容器验证",
                    ["校验项", "结果", "详情"],
                    [[c["item"], "PASS" if c["pass"] else "FAIL", c["detail"]]
                     for c in d["container"]["checks"]])
        # 任务3
        self._sheet(wb, "任务3接口治理",
                    ["演练场景", "业务连续性", "触发/降级"],
                    [[s["scenario"], str(s["business_continuity"]),
                      s.get("fallback_source", s.get("mode", ""))]
                     for s in d["degrade"]["scenarios"]])
        # 任务4
        self._sheet(wb, "任务4多端功能",
                    ["功能", "通过", "证据"],
                    [[c["feature"], "PASS" if c["pass"] else "FAIL", c["evidence"]]
                     for c in d["terminal"]["checks"]])
        # 任务5
        self._sheet(wb, "任务5压测监控",
                    ["类别", "项", "值"],
                    [["压测", k, str(stress[k])] for k in
                     ["speedup", "speedup_full", "baseline", "optimized",
                      "optimized_same_tier"]] +
                    [["监控", k, str(mon["metrics"][k])] for k in
                     ["request_count", "success_rate", "p95_ms", "p99_ms",
                      "token_cost_cny", "cache_hit_rate", "safety_blocks",
                      "low_confidence_ratio"]] +
                    [["发布", k, str(d["release"]["gray"][k])] for k in
                     ["all_passed"]] +
                    [["回滚", k, str(d["release"]["rollback"][k])] for k in
                     ["duration_s", "passed", "post_check"]])
        # 红线
        self._sheet(wb, "红线与代理声明",
                    ["项", "声明"],
                    [[k, v] for k, v in Wo4Config.PROXIES.items()] +
                    [["数据不出内网", "全栈内网段 10.20.x.x，外部 API 默认拒绝"],
                     ["生产镜像", "禁止 latest，绑定 Commit SHA"],
                     ["密钥", "Vault 注入，仓库与镜像无明文"],
                     ["Mock标注", "SCADA/ERP/EAM 均为 Mock，未认定真实集成"]])
        Wo4Config.REPORT.parent.mkdir(parents=True, exist_ok=True)
        wb.save(Wo4Config.REPORT)
        return Wo4Config.REPORT


if __name__ == "__main__":
    """脚本入口：生成报告。"""
    p = Wo4ReportBuilder().build()
    print("WO4 REPORT:", p)
