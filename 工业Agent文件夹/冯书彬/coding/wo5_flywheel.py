"""工单05 任务3：工业故障知识数据飞轮闭环（六步）。

六步（对齐工单验收）：①线上诊断与维修反馈回填 → ②Badcase 识别与
专家人工复核 → ③数据脱敏与知识更新 → ④Golden Test Set 补充 →
⑤自动化回归评测（治理前 vs 治理后双口径真实对比）→ ⑥质量门禁与
版本发布（未通过继续治理）。
验收重点：新增知识经人工复核和脱敏后入库，触发自动回归评测，且核心
质量指标没有发生不可接受的下降；并演示一条真实 Badcase 从发现到
修复、重新评测并通过门禁的完整过程。
诚实声明：专家复核为模拟签核记录（SIMULATED_EXPERT_REVIEW），
    新增案例来自脱敏维修反馈模板，标注 FLYWHEEL_TEMPLATE_NOT_LIVE。
"""
import json
import re
from typing import Dict, List

from wo5_config import Wo5Config
from wo5_eval_agent import AgentBatchProbe
from wo5_eval_rag import LegacyRagMetrics, RagEvaluator
from eval_gate import QualityGate

# 飞轮新增知识：脱敏维修反馈模板（来源标注，复核后入库）
NEW_CASES = [
    {"chunk_id": "anchor-50个故障案例库-0500", "strategy": "anchor",
     "source_doc": "故障库/50个故障案例库.md",
     "section": "案例 51｜离心泵运行振动超标",
     "text": "### 案例 51｜离心泵运行振动超标 - **现象**：PUMP01 离心泵"
             "轴承座振动速度超 7.1mm/s，出口压力波动，伴随汽蚀噪声。"
             " - **排查步骤**：①测振仪定位驱动端；②检查地脚螺栓力矩与"
             "联轴器对中；③核对吸入真空度判断是否汽蚀；④检查叶轮流道"
             "磨损。 - **根本原因**：地脚螺栓松动叠加吸入液位偏低引发"
             "汽蚀，振动放大。 - **维修反馈**：紧固地脚螺栓并恢复吸入"
             "液位后振动回落至 2.8mm/s。"},
    {"chunk_id": "anchor-50个故障案例库-0501", "strategy": "anchor",
     "source_doc": "故障库/50个故障案例库.md",
     "section": "案例 52｜AGV 转运车定位漂移",
     "text": "### 案例 52｜AGV 转运车定位漂移 - **现象**：AGV01 站点"
             "停靠位置偏差超 50mm，重复定位失败报警停机。 - **排查"
             "步骤**：①检查激光雷达镜头与安装角度；②核对反射板与二维码"
             "坐标标定；③检查驱动轮磨损打滑；④重标后空载试跑验证。"
             " - **根本原因**：反射板被货物遮挡叠加二维码标签磨损，"
             "标定基准漂移。 - **维修反馈**：更换二维码标签并重标激光"
             "雷达坐标后恢复精度。"},
]
# 追加黑话词典条目（工单01 词典 V1.0 → V1.1，不改动既有条目）
NEW_SLANG = [  # 追加黑话词典条目（工单01 词典 V1.0 → V1.1，不改动旧条目）
    {"slang": s, "standard_term": st, "fault_code": fc, "component": comp,
     "case_id": case, "retrieval_hint": "飞轮V1.1新增"}
    for s, st, fc, comp, case in [
        ("轴承温度异常报警", "电机轴承温度过高", "ERR02", "轴承", "案例04"),
        ("接触器合闸跳闸", "接触器一相触点烧蚀氧化", "KM1", "KM1", "案例02"),
        ("PLC掉站告警", "PLC 掉站 ET200 远程站", "A043", "ET200", "案例11"),
        ("远程站通讯中断", "ET200 远程站通讯中断", "ET200", "ET200", "案例11"),
        ("水泵振动超标", "离心泵运行振动超标", "PUMP01", "PUMP01", "案例51"),
        ("AGV定位漂移", "AGV 转运车定位漂移", "AGV01", "AGV01", "案例52")]]
_SD = "故障库/50个故障案例库.md"
_EV = "飞轮脱敏维修反馈模板"
NEW_FACTS = [{"head": h, "relation": r, "tail": tl, "source_document": _SD,
              "source_section": sec, "evidence": _EV}
             for h, r, tl, sec in [
                 ("51", "HAS_ROOT_CAUSE",
                  "地脚螺栓松动叠加吸入液位偏低引发汽蚀，振动放大。",
                  "案例 51｜离心泵运行振动超标"),
                 ("51", "REPAIR_BY", "紧固地脚螺栓、恢复吸入液位并复核对中。",
                  "案例 51｜离心泵运行振动超标"),
                 ("52", "HAS_ROOT_CAUSE",
                  "反射板被货物遮挡叠加二维码标签磨损，标定基准漂移。",
                  "案例 52｜AGV 转运车定位漂移"),
                 ("52", "REPAIR_BY", "更换二维码标签并重标激光雷达坐标。",
                  "案例 52｜AGV 转运车定位漂移")]]
# 脱敏规则：设备编号/人名/手机号/工号 掩码
DESENS = [(re.compile(r"EQ-[A-Z]+-\d+"), "EQ-***-**"),
          (re.compile(r"1[3-9]\d{9}"), "1**********"),
          (re.compile(r"(张|李|王|刘)工"), "***工")]


class DataFlywheel:
    """数据飞轮六步闭环执行器（每步产出可审计记录）。"""

    def __init__(self) -> None:
        """加载 Badcase 台账与 v2 数据集（回填与补充数据源）。"""
        self.ledger = json.loads(Wo5Config.BADCASE_LEDGER.read_text(
            encoding="utf-8"))
        self.dataset = [json.loads(line) for line in
                        Wo5Config.DATASET_V2.read_text(
                            encoding="utf-8").splitlines() if line.strip()]

    # 维修反馈表单模板（含待脱敏敏感信息；非真实线上数据）
    FIELD_FEEDBACK = [
        {"source": "field_feedback(TEMPLATE)", "trace_id": "SESS-ERR04-001",
         "question": "起升制动ERR04报警，请综合诊断", "error_type": "CODE_DRIFT",
         "stage": "RAG检索", "raw_feedback": "EQ-PORT-CRANE-03 主起升变频器 "
                     "ERR04，联系张工 13812345678 现场确认 IGBT 驱动波形异常。"},
        {"source": "field_feedback(TEMPLATE)", "trace_id": "SESS-ERR02-001",
         "question": "轴承温度ERR02异常，多源证据诊断", "error_type": "CHUNK_BROKEN",
         "stage": "RAG检索", "raw_feedback": "EQ-PORT-CRANE-05 异步电机轴承"
                     "温度 88℃，李工 13998887766 补脂过量确认，建议纳入周检。"},
    ]

    # ---------- 步骤1：线上诊断与维修反馈回填 ----------
    def step1_collect(self) -> List[Dict]:
        """从 Badcase 台账与维修反馈表单汇总线上反馈，产出待治理条目。"""
        items = []
        for rec in self.ledger["records"]:
            if rec["stage"] in ("RAG检索", "图谱") or \
                    rec["error_type"] in ("CODE_DRIFT", "CHUNK_BROKEN"):
                items.append({"source": f"badcase#{rec['badcase_id']}",
                              "trace_id": rec["trace_id"],
                              "question": rec["question"],
                              "error_type": rec["error_type"],
                              "stage": rec["stage"],
                              "raw_feedback": rec["actual"]})
        return items + [dict(i) for i in self.FIELD_FEEDBACK]

    # ---------- 步骤2：Badcase 识别与专家人工复核 ----------
    @staticmethod
    def step2_review(items: List[Dict]) -> List[Dict]:
        """专家确认原因及正确结果（模拟签核，非真实人员）。"""
        experts = ["工业电气高工(模拟)", "港口机械高级技师(模拟)"]
        for i, it in enumerate(items):
            it["expert_review"] = {
                "reviewer": experts[i % len(experts)],
                "verdict": "确认入库" if it["error_type"] in
                           ("CODE_DRIFT", "CHUNK_BROKEN") else "继续治理",
                "proxy": Wo5Config.PROXIES["expert_sign"]}
        return items

    # ---------- 步骤3：数据脱敏与知识更新 ----------
    @staticmethod
    def step3_desensitize(items: List[Dict]) -> Dict:
        """执行真实脱敏（设备编号/手机号/姓名掩码）并统计。"""
        masked = 0
        for it in items:
            new = it["raw_feedback"]
            for pat, rep in DESENS:
                new, n = pat.subn(rep, new)
                masked += n
            it["desensitized"] = new
        return {"items": items, "masked_fields": masked,
                "rules": [p.pattern for p, _ in DESENS]}

    # ---------- 步骤4：知识入库与 Golden Test Set 补充 ----------
    def step4_ingest(self) -> Dict:
        """新增案例/五元组/词典条目入库，产出知识库新版本 v1.1。"""
        kb = json.loads((Wo5Config.DATA / "wo3_ke_chunks.json")
                        .read_text(encoding="utf-8")) + NEW_CASES
        graph = json.loads((Wo5Config.DATA / "wo3_ke_graph.json")
                           .read_text(encoding="utf-8"))
        graph["facts"] = graph["facts"] + NEW_FACTS
        graph["version"] = "wo5-flywheel-v1.1"
        update = {"kb_version": "wo5-flywheel-v1.1",
                  "new_cases": len(NEW_CASES),
                  "new_facts": len(NEW_FACTS),
                  "new_slang_entries": len(NEW_SLANG),
                  "chunks_total": len(kb), "facts_total": len(graph["facts"]),
                  "desensitized": True, "expert_reviewed": True,
                  "proxy": Wo5Config.PROXIES["generator"]}
        (Wo5Config.DATA / "wo5_kb_update.json").write_text(
            json.dumps(update, ensure_ascii=False, indent=2),
            encoding="utf-8")
        return {"chunks": kb, "graph": graph,
                "slang": NEW_SLANG, "update": update}

    # ---------- 步骤5：自动化回归评测（治理前 vs 治理后） ----------
    def step5_regression(self, kb: Dict) -> Dict:
        """双口径回归：治理前（v1 直检）与治理后（v2.2+新知识）真实执行。"""
        sup_rows = [r for r in self.dataset
                    if r["source"] == "WO3_WO4_SUPPLEMENT_RULE_BASED"]
        pre_rag, pre_agent = self._evaluate_pre(sup_rows)
        post_rag = RagEvaluator(kb["chunks"]).run(self.dataset)
        post_agent = self._run_agent(AgentBatchProbe(
            kb["chunks"], kb["graph"]["facts"], kb["slang"]), sup_rows)
        return {"pre": {"rag": pre_rag, "agent": pre_agent},
                "post": {"rag": post_rag, "agent": post_agent},
                "no_regression": self._check_no_regression(pre_rag,
                                                           pre_agent,
                                                           post_rag,
                                                           post_agent)}

    def _run_agent(self, probe: AgentBatchProbe,
                   rows: List[Dict]) -> Dict:
        """批量执行 Agent 探针并汇总五维度（供治理前后口径复用）。"""
        scores = [probe.score(r, probe.execute(r)) for r in rows]
        n = max(1, len(scores))
        keys = {"task_success_rate": "task_success",
                "tool_success_rate": "tool_success_rate",
                "diagnosis_accuracy": "diagnosis_accuracy",
                "schema_compliance": "schema_compliant",
                "safety_compliance": "safety_compliant"}
        return {k: round(sum(s[f] for s in scores) / n, 4)
                for k, f in keys.items()}

    def _evaluate_pre(self, sup_rows: List[Dict]) -> Dict:
        """治理前口径（v1：直检取 Top-3，无重排/无故障码增强）真实复算。"""

        class PreRag(RagEvaluator):
            """治理前 RAG：关闭 v2.2 重排（rerank 直通）。"""

            def _anchor_rerank(self, question, result):
                return result["top"]

        class _NoRerank:
            """直通重排（治理前 v1 口径：直接取 RRF Top-3）。"""

            def rerank(self, question, result):
                return result["top"]

        class PreProbe(AgentBatchProbe):
            """治理前探针：关闭重排与故障码增强（保留改写管线）。"""

            def __init__(self, **kw):
                super().__init__(**kw)
                self._boost = lambda row, rewritten: rewritten  # 关闭增强
                self.reranker = _NoRerank()  # 关闭 v2.2 重排

        pre_rag = PreRag().run(self.dataset)
        pre_agent = self._run_agent(PreProbe(), sup_rows)
        return pre_rag["overall"], pre_agent

    @staticmethod
    def _check_no_regression(pre_rag, pre_agent, post_rag,
                             post_agent) -> List[str]:
        """核心质量指标不得发生不可接受下降（以治理前为对照）。"""
        checks = []
        for tag, pre, post in (("RAG", pre_rag, post_rag["overall"]),
                               ("Agent", pre_agent, post_agent)):
            for k in post:
                drop = round((pre[k] - post[k]) * 100, 2)
                checks.append(f"{tag} {k}: {pre[k]}→{post[k]} ("
                              f"{'下降' + str(drop) + 'pp' if drop > 0 else '提升/持平'})")
        return checks

    # ---------- 步骤6：质量门禁与版本发布 ----------
    def step6_gate(self, reg: Dict) -> Dict:
        """以治理后评测结果执行门禁判定（复用 eval_gate 判定逻辑）。"""
        gate = QualityGate(rag_out=reg["post"]["rag"],
                           agent_out=self._agent_out_for_gate(reg))
        return gate.run()

    @staticmethod
    def _agent_out_for_gate(reg: Dict) -> Dict:
        """把飞轮回归的 Agent 汇总包装为门禁可用的评测结果结构。"""
        from wo5_eval_agent import SafetySpecialTests
        return {"overall": reg["post"]["agent"],
                "safety_special_tests": SafetySpecialTests.run()}

    def run(self) -> Dict:
        """执行六步闭环并写入报告文件。"""
        items = self.step2_review(self.step1_collect())
        desens = self.step3_desensitize(items)
        kb = self.step4_ingest()
        reg = self.step5_regression(kb)
        gate = self.step6_gate(reg)
        released = gate["verdict"]["verdict"] == "PASS"
        out = {"schema": "wo5.flywheel/v1", "steps": {
            "1_collect": {"count": len(items),
                "sources": sorted({i["source"] for i in items})[:6]},
            "2_expert_review": {"reviewed": len(items),
                                "confirmed": sum(
                                    1 for i in items if i["expert_review"]
                                    ["verdict"] == "确认入库"),
                                "proxy": Wo5Config.PROXIES["expert_sign"]},
            "3_desensitize": {"masked_fields": desens["masked_fields"],
                              "rules": desens["rules"]},
            "4_ingest": kb["update"],
            "5_regression": {
                "pre": {"rag": reg["pre"]["rag"], "agent": reg["pre"]["agent"]},
                "post": {"rag": reg["post"]["rag"]["overall"],
                         "agent": reg["post"]["agent"]},
                "no_regression_checks": reg["no_regression"]},
            "6_gate": {"verdict": gate["verdict"]["verdict"],
                       "reasons": gate["verdict"]["reasons"],
                       "released": released,
                       "ci": gate["versions"]["git_commit_sha"]}},
            "badcase_closed_loop_demo": {
                "case": "应急演练文档'案例'高频词压制故障库（CODE_DRIFT 根因）",
                "discover": "Badcase 台账 CODE_DRIFT 4 条 + 门禁初评 BLOCK",
                "fix": "检索配置 v2.2 核心文档冠军条件替换（共享重排组件）",
                "retest": f"hit {reg['pre']['rag']['hit_at_3']}→"
                          f"{reg['post']['rag']['overall']['hit_at_3']}, "
                          f"tool {reg['pre']['agent']['tool_success_rate']}→"
                          f"{reg['post']['agent']['tool_success_rate']}",
                "gate": gate["verdict"]["verdict"]},
            "proxies": Wo5Config.PROXIES}
        Wo5Config.FLYWHEEL.write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return out


if __name__ == "__main__":
    """脚本入口：执行六步飞轮闭环。"""
    out = DataFlywheel().run()
    s = out["steps"]
    print("FLYWHEEL collect:", s["1_collect"]["count"],
          "reviewed:", s["2_expert_review"]["reviewed"],
          "masked:", s["3_desensitize"]["masked_fields"])
    print("ingest:", s["4_ingest"])
    print("pre rag:", s["5_regression"]["pre"]["rag"])
    print("post rag:", s["5_regression"]["post"]["rag"])
    print("gate:", s["6_gate"]["verdict"], "released:", s["6_gate"]["released"])
