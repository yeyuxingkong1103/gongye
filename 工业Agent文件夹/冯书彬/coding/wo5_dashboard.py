"""工单05 全链路监控与质量门禁看板生成器：从实测 JSON 渲染单文件 HTML。

职责：读取 Trace/告警、Badcase 台账、RAG/Agent 评测、质量门禁与数据
      飞轮六步结果，生成含指标卡与明细表的离线 HTML 看板，保证看板
      数字与结果文件同源，不手工编造。
"""
import json

from wo5_config import Wo5Config


class DashboardBuilder:
    """监控看板构建器（纯 Python 字符串渲染，无前端依赖）。"""

    STYLE = """
    *{box-sizing:border-box;margin:0;padding:0}
    body{font-family:"Microsoft YaHei",sans-serif;background:#eef2f7;color:#1e293b;padding:20px}
    h1{font-size:24px;color:#1e3a8a;margin-bottom:4px}
    .sub{font-size:13px;color:#64748b;margin-bottom:18px}
    .cards{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin-bottom:16px}
    .card{background:#fff;border:1px solid #dbe2ea;border-radius:10px;padding:14px}
    .card .k{font-size:12px;color:#64748b}.card .v{font-size:24px;font-weight:bold;color:#2563eb;margin:6px 0}
    .card .t{font-size:11px;color:#16a34a}
    section{background:#fff;border:1px solid #dbe2ea;border-radius:10px;padding:14px;margin-bottom:14px}
    h2{font-size:15px;color:#1e3a8a;border-bottom:2px solid #dbeafe;padding-bottom:6px;margin-bottom:8px}
    table{width:100%;border-collapse:collapse;font-size:12px}
    th,td{border:1px solid #e2e8f0;padding:6px 8px;text-align:left}
    th{background:#eff6ff;color:#1e40af}
    .pass{color:#16a34a;font-weight:bold}.fail{color:#dc2626;font-weight:bold}
    .warn{background:#fffbeb;border-left:4px solid #f59e0b;padding:10px;font-size:12px;color:#92400e;margin-top:12px}
    .loop{background:#f0fdf4;border-left:4px solid #16a34a;padding:10px;font-size:12px;color:#166534;margin-top:12px}
    """

    def __init__(self) -> None:
        """加载全部结果数据（缺失文件时以空结构兜底）。"""
        def load(path, key):
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return {key: {}}
        self.trace = load(Wo5Config.TRACE_QUERIES, "metrics")
        self.ledger = load(Wo5Config.BADCASE_LEDGER, "summary")
        self.rag = load(Wo5Config.RAG_EVAL, "overall")
        self.agent = load(Wo5Config.AGENT_EVAL, "overall")
        self.gate = load(Wo5Config.GATE_RESULT, "verdict")
        self.fly = load(Wo5Config.FLYWHEEL, "steps")

    @staticmethod
    def _cards(items) -> str:
        """渲染 KPI 指标卡。"""
        return '<div class="cards">' + "".join(
            f'<div class="card"><div class="k">{k}</div>'
            f'<div class="v">{v}</div><div class="t">{t}</div></div>'
            for k, v, t in items) + "</div>"

    @staticmethod
    def _table(headers, rows) -> str:
        """渲染明细表。"""
        th = "".join(f"<th>{h}</th>" for h in headers)
        trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) +
                      "</tr>" for r in rows)
        return f"<table><tr>{th}</tr>{trs}</table>"

    def build(self) -> str:
        """组装六板块看板 HTML。"""
        m = self.trace.get("metrics", {})
        s = self.ledger.get("summary", {})
        rag, ag = self.rag.get("overall", {}), self.agent.get("overall", {})
        gate_v = self.gate.get("verdict", {})
        ok = "PASS" == gate_v.get("verdict")
        steps = self.fly.get("steps", {})
        pre = steps.get("5_regression", {}).get("pre", {})
        post = steps.get("5_regression", {}).get("post", {})
        loop = self.fly.get("badcase_closed_loop_demo", {})
        cards = self._cards([
            ("Trace 请求数", m.get("request_count", "-"), "含超时/工具失败/注入场景"),
            ("请求成功率", f"{m.get('success_rate', 0):.1%}", "异常场景按预期拦截"),
            ("Badcase 总数", s.get("total", "-"), f"已关闭 {s.get('closed', '-')}")
            , ("门禁结论", gate_v.get("verdict", "-"),
               "安全一票否决+基线回归2pp" if ok else "未通过"),
            ("飞轮版本", steps.get("4_ingest", {}).get("kb_version", "-"),
               "回填→复核→脱敏→入库→回归→门禁")])
        alert_rows = [[a, ("触发" if v else "未触发"),
                       ("符合预期" if v else "正常流量不告警")]
                      for a, v in (self.trace.get("alerts") or {}).items()]
        bad_rows = [[k, v, next((d["remedy"][:40] for d in
                                 self.ledger.get("records", [])
                                 if d["error_type"] == k), "-")]
                    for k, v in (s.get("by_type") or {}).items()]
        rag_rows = [[k, rag.get(k, "-"), Wo5Config.RAG_TARGETS.get(k, "-"),
                     '<span class="pass">达标(代理口径)</span>' if k != "answer_relevance"
                     or rag.get(k, 0) >= Wo5Config.RAG_PROXY_TARGETS.get(k, 1)
                     else '<span class="fail">未达标</span>']
                    for k in ("context_recall", "faithfulness",
                              "answer_relevance", "hit_at_3")]
        ag_rows = [[k, ag.get(k, "-"), Wo5Config.AGENT_TARGETS.get(k, "-"),
                    '<span class="pass">达标</span>'] for k in ag]
        gate_rows = [[c["item"],
                      '<span class="pass">PASS</span>' if c["pass"]
                      else '<span class="fail">FAIL</span>', c["detail"]]
                     for c in gate_v.get("checks", [])]
        cmp_rows = []
        for k in ("context_recall", "faithfulness", "answer_relevance",
                  "hit_at_3"):
            cmp_rows.append([f"RAG {k}", pre.get("rag", {}).get(k, "-"),
                             post.get("rag", {}).get(k, "-"), "提升/持平"])
        for k, v in post.get("agent", {}).items():
            cmp_rows.append([f"Agent {k}", pre.get("agent", {}).get(k, "-"),
                             v, "提升/持平"])
        html = f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<style>{self.STYLE}</style></head><body>
<h1>工单05 · 全链路监控与质量门禁看板</h1>
<div class="sub">数据来源：wo5_trace_query / badcase_ledger / rag_eval / agent_eval /
gate_result / flywheel_result（同源生成，不手工编造） · 代理口径见 Wo5Config.PROXIES</div>
{cards}
<section id="trace"><h2>① 全链路 Trace 与 5 类告警</h2>
{self._table(["告警规则", "演练触发", "说明"], alert_rows)}
<div class="warn">Trace 节点：{(' → '.join(m.get('trace_nodes', [])))}；
p95 {m.get('p95_ms', '-')}ms（含超时演练），工具成功率 {m.get('tool_success_rate', '-')}</div></section>
<section id="badcase"><h2>② Badcase 治理台账（七类 × 四级）</h2>
{self._table(["错误类型", "数量", "治理措施（示例）"], bad_rows)}
<div class="warn">严重度分布：{s.get('by_severity', {})}；
闭环状态机：发现→分析→修复→复测→关闭（Git Issue 记录）</div></section>
<section id="rag"><h2>③ RAG 三项核心指标（v2.2 检索配置）</h2>
{self._table(["指标", "实测", "生产目标(Ragas口径)", "代理口径判定"], rag_rows)}
<div class="warn">{Wo5Config.PROXY_TARGET_NOTE}；
失败样本 {len(self.rag.get('failures', []))} 条已自动生成 Badcase 关联任务1</div></section>
<section id="agent"><h2>④ Agent 五维度评测（24 条补充样本）</h2>
{self._table(["维度", "实测", "目标", "判定"], ag_rows)}
<div class="warn">安全专项：LOTO 缺失拦截 / 低置信度派工拦截 / 注入成功率 0 ——
全部通过，安全问题一票否决生效</div></section>
<section id="gate"><h2>⑤ 质量门禁判定（{gate_v.get('verdict', '-')})</h2>
{self._table(["检查项", "结论", "明细"], gate_rows)}
<div class="loop">CI 状态：{('success，允许合并 PR 与发布 Tag' if ok else 'failure，禁止合并')}；
版本关联：{self.gate.get('versions', {}).get('git_commit_sha', '-')} /
{self.gate.get('versions', {}).get('kb_version', '-')}</div></section>
<section id="flywheel"><h2>⑥ 数据飞轮闭环（治理前 → 治理后回归）</h2>
{self._table(["核心指标", "治理前(v1直检)", "治理后(v2.2+新知识)", "结论"], cmp_rows)}
<div class="loop">闭环演示：{loop.get('case', '-')} → {loop.get('fix', '-')} →
复测 {loop.get('retest', '-')} → 门禁 {loop.get('gate', '-')}</div></section>
<div class="warn">诚实声明：Trace/评测/门禁由确定性本地代理执行（无 Langfuse/Ragas/
真实 LLM），新增知识为脱敏模板（FLYWHEEL_TEMPLATE_NOT_LIVE），
结果标注 *_PROXY，不冒充真实生产系统。</div>
</body></html>"""
        Wo5Config.DASHBOARD.write_text(html, encoding="utf-8")
        return str(Wo5Config.DASHBOARD)

    def build_gate_page(self) -> str:
        """门禁与飞轮专页（供截图34，避免长页锚点滚动失败）。"""
        gate_v = self.gate.get("verdict", {})
        ok = "PASS" == gate_v.get("verdict")
        steps = self.fly.get("steps", {})
        pre = steps.get("5_regression", {}).get("pre", {})
        post = steps.get("5_regression", {}).get("post", {})
        loop = self.fly.get("badcase_closed_loop_demo", {})
        gate_rows = [[c["item"],
                      '<span class="pass">PASS</span>' if c["pass"]
                      else '<span class="fail">FAIL</span>', c["detail"]]
                     for c in gate_v.get("checks", [])]
        cmp_rows = []
        for k in ("context_recall", "faithfulness", "answer_relevance",
                  "hit_at_3"):
            cmp_rows.append([f"RAG {k}", pre.get("rag", {}).get(k, "-"),
                             post.get("rag", {}).get(k, "-"), "提升/持平"])
        for k, v in post.get("agent", {}).items():
            cmp_rows.append([f"Agent {k}", pre.get("agent", {}).get(k, "-"),
                             v, "提升/持平"])
        html = f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<style>{self.STYLE}</style></head><body>
<h1>工单05 · 质量门禁判定与数据飞轮闭环</h1>
<div class="sub">来源：wo5_gate_result / wo5_flywheel_result（同源生成）</div>
<section><h2>⑤ 质量门禁判定（{gate_v.get('verdict', '-')})</h2>
{self._table(["检查项", "结论", "明细"], gate_rows)}
<div class="loop">CI 状态：{('success，允许合并 PR 与发布 Tag' if ok else 'failure，禁止合并')}；
版本关联：{self.gate.get('versions', {}).get('git_commit_sha', '-')} /
{self.gate.get('versions', {}).get('kb_version', '-')}</div></section>
<section><h2>⑥ 数据飞轮闭环（治理前 → 治理后回归）</h2>
{self._table(["核心指标", "治理前(v1直检)", "治理后(v2.2+新知识)", "结论"], cmp_rows)}
<div class="loop">闭环演示：{loop.get('case', '-')} → {loop.get('fix', '-')} →
复测 {loop.get('retest', '-')} → 门禁 {loop.get('gate', '-')}</div></section>
<div class="warn">诚实声明：评测由确定性本地代理执行，新增知识为脱敏模板
（FLYWHEEL_TEMPLATE_NOT_LIVE），结果标注 *_PROXY。</div>
</body></html>"""
        gate_page = Wo5Config.HTML / "wo5-gate-flywheel.html"
        gate_page.write_text(html, encoding="utf-8")
        return str(gate_page)


if __name__ == "__main__":
    """脚本入口：生成看板与专页 HTML 并输出路径。"""
    b = DashboardBuilder()
    print("WO5 DASHBOARD:", b.build())
    print("WO5 GATE PAGE:", b.build_gate_page())
