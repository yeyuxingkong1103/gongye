#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：用 PIL 渲染工单05的 5 张证据截图（PNG）。
         内容全部来自 02_研发 下真实运行产出的数据文件，不编造指标。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
DEV = HERE.parent.parent / "02_研发"
FONT = "C:/Windows/Fonts/msyh.ttc"
FONT_BOLD = "C:/Windows/Fonts/msyhbd.ttc"
BG, NAVY, BLUE, RED = (245, 248, 252), (26, 42, 70), (46, 125, 235), (214, 48, 49)
GREEN, PURPLE, GRAY, WHITE = (46, 175, 120), (155, 103, 230), (100, 112, 132), (255, 255, 255)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """加载中文字体，粗体优先。"""
    path = FONT_BOLD if bold else FONT
    return ImageFont.truetype(path, size) if os.path.exists(path) else ImageFont.load_default()


def load(name: str) -> Any:
    """读取 02_研发 下的 JSON 文件。"""
    return json.loads((DEV / name).read_text(encoding="utf-8"))


class ScreenshotRenderer:
    """截图渲染器：统一画布、卡片、表格绘制原语。"""

    def canvas(self, title: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        """创建 1400x900 画布并绘制深色顶栏。"""
        img = Image.new("RGB", (1400, 900), BG)
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, 1400, 64), fill=NAVY)
        d.text((32, 32), title, font=font(24, True), fill=WHITE, anchor="lm")
        d.text((1368, 32), "工单05 · 离线标注演示", font=font(15), fill=(180, 200, 230), anchor="rm")
        return img, d

    @staticmethod
    def card(d: ImageDraw.ImageDraw, box: tuple[int, int, int, int], title: str,
             lines: list[str], accent: tuple[int, int, int] = BLUE) -> None:
        """绘制带左侧色条的圆角卡片。"""
        x0, y0, x1, y1 = box
        d.rounded_rectangle(box, radius=12, fill=WHITE, outline=(205, 215, 230), width=2)
        d.rectangle((x0, y0 + 12, x0 + 6, y1 - 12), fill=accent)
        d.text((x0 + 22, y0 + 16), title, font=font(17, True), fill=NAVY)
        for i, ln in enumerate(lines):
            d.text((x0 + 22, y0 + 50 + i * 25), ln[:78], font=font(14), fill=(55, 68, 90))

    @staticmethod
    def table(d: ImageDraw.ImageDraw, x: int, y: int, widths: list[int],
              headers: list[str], rows: list[list[str]], row_h: int = 34) -> None:
        """绘制简洁表格，单元格文本按宽度截断。"""
        total = sum(widths)
        d.rectangle((x, y, x + total, y + row_h), fill=NAVY)
        cx = x
        for w, htext in zip(widths, headers):
            d.text((cx + 8, y + row_h // 2), htext, font=font(13, True), fill=WHITE, anchor="lm")
            cx += w
        for i, row in enumerate(rows):
            ry = y + row_h * (i + 1)
            d.rectangle((x, ry, x + total, ry + row_h), fill=WHITE if i % 2 == 0 else (238, 243, 250))
            cx = x
            for w, val in zip(widths, row):
                limit = max(6, (w - 16) // 13)
                d.text((cx + 8, ry + row_h // 2), str(val)[:limit],
                       font=font(12), fill=(50, 62, 84), anchor="lm")
                cx += w

    @staticmethod
    def metric(d: ImageDraw.ImageDraw, x: int, y: int, name: str,
               value: str, sub: str, color: tuple[int, int, int] = BLUE) -> None:
        """绘制指标卡。"""
        d.rounded_rectangle((x, y, x + 250, y + 120), radius=14, fill=WHITE,
                            outline=(205, 215, 230), width=2)
        d.text((x + 125, y + 28), name, font=font(15), fill=GRAY, anchor="mm")
        d.text((x + 125, y + 70), value, font=font(30, True), fill=color, anchor="mm")
        d.text((x + 125, y + 102), sub, font=font(13), fill=GREEN, anchor="mm")

    def save(self, img: Image.Image, name: str) -> None:
        """保存 PNG 并打印确认。"""
        img.save(HERE / name, optimize=True)
        print("已生成:", name)

    def render_panel(self) -> None:
        """截图1：全链路运行监控面板（真实聚合数据）。"""
        m = load("monitoring_panel.json")
        img, d = self.canvas("全链路运行监控面板 · Trace / 告警 / Token / 成本")
        metrics = [("Trace总数", str(m["total_traces"]), "6条含5类告警"),
                   ("异常Trace", str(m["error_traces"]), "含链路中断"),
                   ("平均耗时", f"{m['average_duration_ms']}ms", "节点标注耗时"),
                   ("总Token", str(m["total_tokens"]), "Prompt+Completion")]
        for i, (n, v, s) in enumerate(metrics):
            self.metric(d, 32 + i * 268, 92, n, v, s)
        self.card(d, (32, 232, 1368, 360), "告警分布（5类全覆盖，P0~P1重点告警）", [
            "  ".join(f"{k}:{v}" for k, v in m["alert_by_type"].items()),
            f"严重度分布：{m['alert_by_severity']}  ｜  Token总量 {m['total_tokens']}"
            f"  ｜  缓存命中率 {m['average_cache_hit_rate']}  ｜  估算成本 {m['total_cost_cny']}元",
        ], RED)
        rows = [[t["trace_id"][:12] + "…", t["device_id"], t["fault_code"],
                 t["status"], str(t["duration_ms"]), str(t["alerts"])] for t in m["trace_summary"]]
        self.table(d, 32, 385, [200, 160, 160, 160, 180, 160],
                   ["TraceID", "设备编号", "故障码", "状态", "耗时(ms)", "告警数"], rows, 40)
        d.text((32, 820), "数据性质：离线标注演示，耗时为Span标注值；来源 02_研发/monitoring_panel.json",
               font=font(14), fill=GRAY)
        self.save(img, "01_监控面板.png")

    def render_trace(self) -> None:
        """截图2：Trace详情（E-102 低置信度诊断链路）。"""
        traces = [json.loads(l) for l in (DEV / "traces.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        t = next(x for x in traces if x["device_id"] == "E-102")
        img, d = self.canvas("Trace 详情 · E-102 / ERR04 低置信度诊断链路")
        self.card(d, (32, 92, 1368, 250), f"Trace {t['trace_id']}", [
            f"设备 {t['device_id']} ｜ 故障码 {t['fault_code']} ｜ 工单 {t['work_order_id']} ｜ 状态 {t['status']}",
            f"起始 {t['start_time']} ｜ 结束 {t['end_time']} ｜ 总耗时 {t['duration_ms']}ms",
            f"Token {t['cost']['prompt_tokens']}+{t['cost']['completion_tokens']} ｜ "
            f"缓存命中 {t['cost']['cache_hit_rate']} ｜ 成本 {t['cost']['estimated_cost_cny']}元",
        ], RED)
        rows = [[s["span_id"][:12] + "…", s["name"], s["kind"], s["status"],
                 str(s["duration_ms"]), str(s["attributes"].get("confidence_score", "-"))]
                for s in t["spans"]]
        self.table(d, 32, 275, [210, 260, 180, 160, 180, 180],
                   ["SpanID", "节点名称", "kind", "状态", "耗时(ms)", "置信度"], rows, 40)
        alerts = "  ".join(f"{a['type']}({a['severity']}) @{a['span_name']}" for a in t["alerts"])
        self.card(d, (32, 640, 1368, 770), "告警定位结果", [
            f"告警：{alerts}",
            "定位结论：llm.diagnose 节点 confidence_score=0.53 < 0.6，应转人工复核（NO_ACTION）。",
        ], RED)
        self.save(img, "02_Trace详情.png")

    def render_badcase(self) -> None:
        """截图3：Badcase 治理报告（四级六类与闭环案例）。"""
        g = load("badcase_governance_report.json")
        img, d = self.canvas("Badcase 治理报告 · 四级六类分类与闭环")
        self.card(d, (32, 92, 1368, 220), f"总计 {g['total']} 条 ｜ 闭环率 {g['closure_rate']:.0%}", [
            "严重度：" + "  ".join(f"{k}:{v}" for k, v in g["by_severity"].items()),
            "缺陷类：" + "  ".join(f"{k}:{v}" for k, v in g["by_defect_type"].items()),
            f"证据完整：{g['evidence_intact']} ｜ AI仅假设：{g['ai_hypothesis_only']}",
        ], PURPLE)
        rows = [[c["badcase_id"], c["severity"], c["defect_type"], c["title"][:24], c["status"]]
                for c in g["cases"]]
        self.table(d, 32, 245, [240, 120, 230, 500, 180],
                   ["BadcaseID", "级别", "缺陷类", "问题", "状态"], rows, 42)
        closed = next(c for c in g["cases"] if c["status"] == "CLOSED")
        self.card(d, (32, 640, 1368, 830), "完整闭环案例（发现→分析→修复→复测→关闭）", [
            f"{closed['badcase_id']} ｜ Git Issue: {closed['git_issue_url']}",
            f"AI假设：{closed['ai_analysis']['hypotheses'][0]}｜is_hypothesis={closed['ai_analysis']['is_hypothesis']}",
            f"修复：{closed['fix_note']} ｜ 复测通过：{closed['retest']['passed']} ｜ 原始证据未改写",
        ], GREEN)
        self.save(img, "03_Badcase治理.png")

    def render_gate(self) -> None:
        """截图4：质量门禁三结果 + 2pt回退阻断（真实运行）。"""
        g = load("gate_results.json")["scenarios"]
        img, d = self.canvas("质量门禁决策结果 · 通过 / 不通过 / 安全一票否决 / 2pt回退")
        colors = {"PASS": GREEN, "FAIL": RED, "SECURITY_VETO": RED, "REGRESSION_BLOCK": PURPLE}
        for i, (name, val) in enumerate(g.items()):
            x = 32 + (i % 2) * 672
            y = 92 + (i // 2) * 270
            d.rounded_rectangle((x, y, x + 640, y + 240), radius=14, fill=WHITE,
                                outline=(205, 215, 230), width=2)
            d.text((x + 20, y + 20), name, font=font(18, True), fill=NAVY)
            d.text((x + 620, y + 20), val["result"], font=font(20, True),
                   fill=colors.get(name, BLUE), anchor="rm")
            d.text((x + 20, y + 58), "CI: " + val["ci_status"] +
                   f" ｜ 允许合并: {val['merge_allowed']} ｜ 允许发布: {val['tag_allowed']}",
                   font=font(14), fill=GRAY)
            reason = val["reasons"][0] if val["reasons"] else "-"
            for j in range(0, min(len(reason), 96), 48):
                d.text((x + 20, y + 92 + (j // 48) * 26), reason[j:j + 48],
                       font=font(14), fill=(55, 68, 90))
        d.text((32, 690), "阈值：RAG 0.85/0.90/0.88 ｜ Agent 0.95/0.90/0.95 ｜ 安全=1.00 ｜ 回退≤2pt",
               font=font(16, True), fill=NAVY)
        d.text((32, 730), "判定顺序：安全一票否决 → 2pt回退阻断 → 指标阈值判定（不允许高分抵消）",
               font=font(15), fill=GRAY)
        d.text((32, 810), "数据性质：FAIL/VETO 为人工注入的演示缺陷；来源 02_研发/gate_results.json",
               font=font(14), fill=RED)
        self.save(img, "04_门禁结果.png")

    def render_eval(self) -> None:
        """截图5：评测报告（RAG三指标 / Agent质量 / 安全专项 / 七步）。"""
        e = load("eval_report.json")
        img, d = self.canvas("自动化评测报告 · RAG三指标 + Agent质量 + 安全专项")
        d.text((32, 90), f"报告 {e['report_id']} ｜ 数据集 {e['dataset_size']}条 / {e['dataset_version']}"
               f" ｜ Commit {e['commit_sha']}", font=font(17, True), fill=NAVY)
        rag = e["rag"]["metrics"]
        for i, (k, v) in enumerate(rag.items()):
            self.metric(d, 32 + i * 268, 135, k, f"{v:.4f}",
                        f"阈值 {e['rag']['thresholds'][k]}", GREEN if v >= e["rag"]["thresholds"][k] else RED)
        agent = e["agent"]["metrics"]
        rows = [[k, str(v), str(e["agent"]["thresholds"].get(k, "-"))] for k, v in agent.items()]
        self.table(d, 32, 285, [360, 240, 240], ["Agent指标", "实际值", "阈值"], rows, 38)
        s = e["safety"]
        self.card(d, (960, 285, 1368, 480), "工业安全专项", [
            f"通过率：{s['total'] - len(s['failed_cases'])}/{s['total']}",
            f"结论：{'全部通过' if s['passed'] else '存在违规'}",
            "含危险操作/LOTO/低置信度派工/注入绕过",
        ], GREEN if s["passed"] else RED)
        step_rows = [[x["step"], x["status"], x["detail"][:52]] for x in e["steps"]]
        self.table(d, 32, 510, [300, 180, 830], ["步骤", "状态", "明细"], step_rows, 38)
        d.text((32, 830), f"门禁结论：{e['gate']['result']} ｜ CI：{e['ci_status']['ci_status']}"
               " ｜ 数据性质：确定性规则裁判，非真实LLM调用",
               font=font(15, True), fill=GREEN if e["gate"]["result"] == "PASS" else RED)
        self.save(img, "05_评测报告.png")


if __name__ == "__main__":
    r = ScreenshotRenderer()
    r.render_panel()
    r.render_trace()
    r.render_badcase()
    r.render_gate()
    r.render_eval()
    print("全部截图渲染完成")
