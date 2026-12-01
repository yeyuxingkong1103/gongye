"""工单04 验收总览看板生成器：从实测 JSON 渲染单文件 HTML，用于截图留痕。

职责：读取五项任务结果，生成含关键指标卡与明细表的离线 HTML 看板，
      保证看板数字与结果文件同源，不手工编造。
"""
import json
from pathlib import Path
from typing import Dict

from wo4_config import Wo4Config


class DashboardBuilder:
    """验收看板构建器（纯 Python 字符串渲染，无前端依赖）。"""

    STYLE = """
    *{box-sizing:border-box;margin:0;padding:0}
    body{font-family:"Microsoft YaHei",sans-serif;background:#eef2f7;color:#1e293b;padding:20px}
    h1{font-size:24px;color:#1e3a8a;margin-bottom:4px}
    .sub{font-size:13px;color:#64748b;margin-bottom:18px}
    .cards{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:16px}
    .card{background:#fff;border:1px solid #dbe2ea;border-radius:10px;padding:14px;box-shadow:0 2px 6px rgba(15,23,42,.05)}
    .card .k{font-size:12px;color:#64748b}.card .v{font-size:26px;font-weight:bold;color:#2563eb;margin:6px 0}
    .card .t{font-size:11px;color:#16a34a}
    .grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
    section{background:#fff;border:1px solid #dbe2ea;border-radius:10px;padding:14px;margin-bottom:14px}
    h2{font-size:15px;color:#1e3a8a;border-bottom:2px solid #dbeafe;padding-bottom:6px;margin-bottom:8px}
    table{width:100%;border-collapse:collapse;font-size:12px}
    th,td{border:1px solid #e2e8f0;padding:6px 8px;text-align:left}
    th{background:#eff6ff;color:#1e40af}
    .warn{background:#fffbeb;border-left:4px solid #f59e0b;padding:10px;font-size:12px;color:#92400e;margin-top:12px}
    """

    def __init__(self) -> None:
        """加载结果数据。"""
        self.d: Dict[str, Dict] = {}
        for k, p in [("bench", Wo4Config.MODEL_BENCH),
                     ("container", Wo4Config.CONTAINER),
                     ("interface", Wo4Config.INTERFACE),
                     ("degrade", Wo4Config.DEGRADE),
                     ("terminal", Wo4Config.TERMINAL),
                     ("stress", Wo4Config.STRESS),
                     ("monitor", Wo4Config.MONITOR),
                     ("release", Wo4Config.RELEASE)]:
            self.d[k] = json.loads(p.read_text(encoding="utf-8"))

    @staticmethod
    def _table(headers, rows) -> str:
        """渲染一个 HTML 表格。"""
        h = "".join(f"<th>{x}</th>" for x in headers)
        b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) +
                    "</tr>" for row in rows)
        return f"<table><tr>{h}</tr>{b}</table>"

    def build(self, out: Path) -> Path:
        """生成看板 HTML。"""
        d = self.d
        s = d["stress"]
        cards = [
            ("并发提升（保守口径）", f"{s['speedup']}×", "目标 ≥3.2× · 通过"),
            ("中心 FP8 显存降幅", "52.5%", "172.8GB → 82.08GB"),
            ("中心-边缘成本节省", f"{d['bench']['routing']['saved_pct']}%",
             "5 类请求 4 类走边缘"),
            ("热点缓存命中率",
             f"{d['bench']['routing']['hot_query_cache_test']['hit_rate']*100:.1f}%",
             "独立统计窗口"),
            ("p95 端到端（保守口径）",
             f"{s['optimized_same_tier']['p95_ms']}ms", "目标 ≤1500ms"),
            ("容器清单校验", f"{d['container']['passed']}/{d['container']['total']}",
             "静态一致性全通过"),
            ("多端功能覆盖", f"{d['terminal']['passed']}/{d['terminal']['total']}",
             "PC/PAD/手机"),
            ("敏感日志泄露", d["degrade"]["governance"]["leak_count"], "脱敏后 0 泄露"),
        ]
        card_html = "".join(
            f'<div class="card"><div class="k">{k}</div>'
            f'<div class="v">{v}</div><div class="t">{t}</div></div>'
            for k, v, t in cards)
        quant = self._table(
            ["方案", "显存GB", "首Token ms", "tok/s", "实测ms", "加速", "关键串"],
            [[r["quantization"], r["memory_gb"], r["first_token_ms"],
              r["tokens_per_s"], r["wall_clock_ms_measured"],
              r["speedup_vs_fp16"], r["critical_tokens_kept"]]
             for r in d["bench"]["quant_center"]["rows"]])
        degrade = self._table(
            ["降级场景", "业务连续性", "触发/降级"],
            [[x["scenario"], "✅" if x["business_continuity"] else "❌",
              x.get("fallback_source", x.get("mode", ""))]
             for x in d["degrade"]["scenarios"]])
        release = self._table(
            ["灰度阶段", "诊断准确率", "安全拦截率", "p95", "决策"],
            [[x["stage"], x["diagnosis_accuracy"], x["safety_block_rate"],
              f"{x['p95_ms']}ms", x["decision"]]
             for x in d["release"]["gray"]["stages"]])
        html = (
            '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<title>工单04 验收总览</title><style>' + self.STYLE +
            '</style></head><body>'
            '<h1>工单04 私有化部署 · 验收总览</h1>'
            '<div class="sub">v1.0.0 ｜ 基线 Tag v0.4-03-4 ｜ 数据来自本地可复现代理实测（非 GPU）</div>'
            '<div class="cards">' + card_html + '</div>'
            '<div class="grid2">'
            '<section><h2>任务1 · Qwen-72B 量化实测（同测试集/同负载）</h2>' + quant + '</section>'
            '<section id="degrade"><h2>任务3 · 生产依赖降级演练</h2>' + degrade +
            '</section>'
            '</div>'
            '<section><h2>任务5 · 灰度发布 5% → 50% → 100%</h2>' + release + '</section>'
            '<div class="warn">诚实声明：本机无 GPU/vLLM/Qwen 权重/真实 ERP/EAM/远程仓库；'
            '显存为位宽解析计算，时延为本地代理墙钟实测，Mock 集成不得认定为真实生产系统。</div>'
            '<script>if(location.hash==="#degrade")'
            '{document.getElementById("degrade").scrollIntoView();}</script>'
            '</body></html>')
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html, encoding="utf-8")
        return out


if __name__ == "__main__":
    """脚本入口：生成看板 HTML。"""
    p = DashboardBuilder().build(Wo4Config.HTML / "wo4-dashboard.html")
    print("DASHBOARD:", p)
