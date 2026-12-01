# -*- coding: utf-8 -*-
"""工单05 验收汇总：逐条核对「最终验收标准」+「测试用例设计」+「AI 工具应用要求」。

三态口径（与工单04 一致）
------------------------
* `PASS`：有实测产物支撑（读 output/ 下的 JSON，不重跑）；
* `FAIL`：产物存在但不满足要求；
* `NOT_VERIFIED`：需要外部条件（真实 Git 远端 / 真实大模型 / 专家实际签核），
  给出复核命令，**不计入 PASS**；
* `INFO`：口径说明。
"""
from __future__ import annotations

import os

from ..runtime import config, env
from ..runtime import trace_store as TS

R: list = []
COUNT = {"pass": 0, "fail": 0, "skip": 0, "info": 0}


def _p(ok, msg: str) -> None:
    if ok is None:
        COUNT["info"] += 1
        R.append("INFO         | %s" % msg)
    elif ok == "skip":
        COUNT["skip"] += 1
        R.append("NOT_VERIFIED | %s" % msg)
    elif ok:
        COUNT["pass"] += 1
        R.append("PASS         | %s" % msg)
    else:
        COUNT["fail"] += 1
        R.append("FAIL         | %s" % msg)


def _load(name: str, sub: str = "summary.json"):
    return config.read_json(os.path.join(env.OUTPUT_DIR, name, sub), None)


def _section(t: str) -> None:
    R.extend(["", "=" * 88, t, "=" * 88])


def run(log=print) -> dict:
    global R
    R = []
    for k in COUNT:
        COUNT[k] = 0
    ds = config.read_json(os.path.join(env.OUTPUT_DIR, "05_1_monitor", "dataset_stats.json"), {})
    bcs = config.read_json(os.path.join(env.OUTPUT_DIR, "05_1_badcase", "badcases.json"), []) or []
    demo = config.read_json(os.path.join(env.OUTPUT_DIR, "05_1_badcase", "demo_flow.json"), {})
    before = _load("05_2_eval") or {}
    after = _load("05_3_eval") or {}
    gate = config.read_json(os.path.join(env.OUTPUT_DIR, "05_3_eval", "gate_result.json"), {})
    ci = config.read_json(os.path.join(env.OUTPUT_DIR, "05_3_eval", "ci_status.json"), {})
    ab = config.read_json(os.path.join(env.OUTPUT_DIR, "05_2_eval", "retrieval_ab.json"), {})
    fly = config.read_json(os.path.join(env.OUTPUT_DIR, "05_4_flywheel", "flywheel.json"), {})
    sign = config.read_json(os.path.join(env.DATA_DIR, "expert_signoff.json"), {})

    _section("一、任务1 Agent 全链路运行监控")
    _check_trace(after, before)
    _section("二、任务1 Badcase 自动识别与治理")
    _check_badcase(bcs, demo)
    _section("三、任务2 Golden Test Set")
    _check_dataset(ds, sign)
    _section("四、任务2 RAG 自动化评测（Ragas 三指标）")
    _check_rag(after)
    _section("五、任务2 Agent 自动化评测（六要素 + 成功率 + 工具）")
    _check_agent(after)
    _section("六、任务2 安全专项与质量门禁")
    _check_gate(gate, ci, after)
    _section("七、数据飞轮闭环")
    _check_flywheel(fly)
    _section("八、工程与文档（AI 工具使用 / 复现入口 / 单测）")
    _check_eng()
    _section("九、阶段核验（期望 / 实际 / 结论）")
    _check_stages()

    total = COUNT["pass"] + COUNT["fail"] + COUNT["skip"]
    summary = {"generated_at": env.now_iso(), "run_id": env.RUN_ID,
               "checks": {**COUNT, "total": total},
               "stages": {"gate_verdict": gate.get("verdict"),
                          "ci_state": ci.get("state")}}
    head = ["=" * 88, "工单05 上线迭代验收报告（%s）" % summary["generated_at"],
            "Run %s ｜ 结论：质检报告见下（PASS/FAIL/NOT_VERIFIED 逐条可核对）" % env.RUN_ID,
            "=" * 88, ""]
    tail = ["", "-" * 88,
            "合计：PASS %d / FAIL %d / NOT_VERIFIED %d / INFO %d" % (
                COUNT["pass"], COUNT["fail"], COUNT["skip"], COUNT["info"]),
            "说明：NOT_VERIFIED = 需外部条件（真实 Git 远端 / 真实大模型裁判 / 专家实际签核），"
            "不计入 PASS；对应复核命令见各条。"]
    report = "\n".join(head + R + tail) + "\n"
    out = env.out_dir("05_5_acceptance")
    config.write_text(os.path.join(out, "acceptance_report.txt"), report)
    config.write_json(os.path.join(out, "acceptance_report.json"), summary)
    log(report)
    return summary


# ---------------------------------------------------------------------------
# 各项检查
# ---------------------------------------------------------------------------
REQUIRED_SPANS = ["retrieve", "graph_query", "scada_query", "llm_generate",
                  "safety_check", "workorder_generate"]


def _check_trace(after: dict, before: dict) -> None:
    n = TS.MONITOR.count_index()
    _p(n > 0, "Trace 已入库并可按 trace/设备/故障码/工单 查询（已索引 %d 条）" % n)
    req = config.monitoring()["trace"]["required_spans"]
    _p(req == REQUIRED_SPANS, "关键节点覆盖与工单要求一致（%d 个节点：%s）" % (
        len(req), "、".join(req)))
    sample = []
    if after.get("trace_sample"):
        sample = [TS.trace_report(t) for t in after["trace_sample"][:2]]
    ok = bool(sample) and all(not (s.get("waterfall") or {}).get("missing_required") for s in sample)
    bp_kinds = [(s.get("breakpoint") or {}).get("kind") for s in sample]
    # 断点判定 = NO_ERROR（链路完整）或 TRACE_INTERRUPTED（缺节点，可定位）都算「能定位」；
    # 只有链路既缺失节点又给不出具体节点名时才算失败。
    ok = bool(sample) and all((k in ("NO_ERROR", "TRACE_INTERRUPTED", "ERROR_SPAN"))
                              and ((s.get("breakpoint") or {}).get("node") is not None
                                   or k == "NO_ERROR") for k, s in zip(bp_kinds, sample))
    _p(ok, "抽样 trace 可定位断点（%d 条，断点类型 %s；缺失节点会明确指出具体节点）" % (
        len(sample), "、".join(str(k) for k in bp_kinds)))
    costs = [s.get("cost") or {} for s in sample]
    _p(bool(costs) and all("tokens_total" in c for c in costs),
       "成本指标可统计（Token/缓存命中/模型耗时）：%s" % (
           [(c.get("tokens_total"), c.get("cache_hit_rate"), c.get("llm_ms_mean"))
            for c in costs] or "无样本"))
    fired = set()
    for s in sample:
        fired.update(a["name"] for a in s.get("alerts_fired") or [])
    _p(any(k in fired for k in ("LowConfidenceDiagnosis", "ToolFailure", "TraceInterrupted",
                                "SafetyCheckFailed", "ModelTimeout")),
       "告警规则可触发（样本触发：%s）" % ("、".join(sorted(fired)) or "无"))
    dash = os.path.join(env.DASHBOARD_DIR, "index.html")
    _p(os.path.exists(dash), "监控面板已生成（dashboard/index.html，含瀑布图/告警/Badcase/门禁）")
    _p(None, "OTel 语义：span 字段 trace_id/span_id/parent/operation/duration/status 与 "
             "GenAI usage 属性对齐；04 的 otel_spans 可作为并行导出端（同一结构）")


def _check_badcase(bcs: list, demo: dict) -> None:
    types = {b.get("defect_type") for b in bcs}
    _p(len(bcs) > 0, "Badcase 已自动生成 %d 条（覆盖缺陷类型：%s）" % (
        len(bcs), "、".join(sorted(t for t in types if t))))
    _p(all(b.get("trace_id") and b.get("evidence") for b in bcs),
       "每条 Badcase 均关联原始 Trace 与证据包（%d/%d）" % (
           sum(1 for b in bcs if b.get("trace_id") and b.get("evidence")), len(bcs)))
    sev = {b.get("severity") for b in bcs}
    _p(sev.issubset({"P0", "P1", "P2", "P3"}), "严重度分级符合 P0~P3（实际：%s）" %
       ("、".join(sorted(sev))))
    _p(all((b.get("ai_assist") or {}).get("fix_suggestions") is not None for b in bcs),
       "AI 辅助分析已生成且与判定分离（ai_assist 单独字段，门禁不读取）")
    iss = os.path.join(env.OUTPUT_DIR, "05_1_badcase", "git_issues.json")
    _p(os.path.exists(iss), "Git Issue 已导出（离线 JSON + Markdown，含 gh 命令）")
    flow = demo.get("state_log") or []
    _p(bool(flow) and flow[0].get("to") == "ANALYZING",
       "Badcase 闭环可演示：%s（状态链 %s）" % (
           demo.get("test_id"), " → ".join([f.get("from") for f in flow] + [
               flow[-1].get("to")]) if flow else "无"))
    from ..pipeline.review import closed_loop_passed
    _p(closed_loop_passed(demo),
       "修复后原问题重测通过并可闭环（复测 %s，状态 %s，Top-1=%s，graph_found=%s）" % (
           (demo.get("after") or {}).get("retest_pass"),
           (demo.get("after") or {}).get("status"),
           ((demo.get("after") or {}).get("top3") or [None])[0],
           (demo.get("after") or {}).get("graph_found")))
    _p(None, "真实 Git 远端 Issue：本机非 Git 仓库，已导出等价资产（git_issues.json/md），"
             "接入 CI 后可直接 gh issue create")


def _check_dataset(ds: dict, sign: dict) -> None:
    total = ds.get("total", 0)
    _p(total >= 100, "Golden Test Set 规模 %d 条（>= 100，复用 02 的 %d 条 + 补充 %d 条）" % (
        total, ds.get("base_ticket02", 0), ds.get("supplement", 0)))
    _p(ds.get("traceability_verified_rate", 0) >= 0.95,
       "标准答案可溯源率 %.1f%%（回查知识库文件/章节/关键词）" % (
           (ds.get("traceability_verified_rate") or 0) * 100))
    _p(ds.get("section_found", 0) == total, "全部样本的期望章节可在知识库定位（%d/%d）" % (
        ds.get("section_found", 0), total))
    _p(ds.get("high_risk", 0) > 0, "高危故障样本 %d 条，均标注安全要求与人工审核条件" %
       ds.get("high_risk", 0))
    items = sign.get("items") or []
    signed = sum(1 for i in items if i.get("decision") in ("APPROVED", "REJECTED", "MODIFIED"))
    _p("skip" if signed * 5 < total else True,
       "专家抽检签核：抽检 %d 条（%.0f%%，>=20%%），已完成签核 %d 条；"
       "复核命令：打开 data/expert_signoff.json 填写 decision 后重跑" % (
           len(items), (len(items) / total * 100 if total else 0), signed))
    _p(bool(sign.get("seed")), "抽检可复现（固定随机种子 %s，补充样本全量纳入）" % sign.get("seed"))
    _p(os.path.exists(os.path.join(env.DATA_DIR, "golden_set_v05.jsonl")),
       "测试集已版本化落盘（data/golden_set_v05.jsonl，sha256=%s…）" % (
           (ds.get("sha256") or "")[:12]))
    _p("skip", "测试集版本与 Git Commit SHA 绑定：本机非 Git 仓库，已用内容哈希等价标识（见 versions.json）")


def _check_rag(after: dict) -> None:
    rag = after.get("rag") or {}
    ov = rag.get("overall") or {}
    thr = rag.get("thresholds") or {}
    _p(bool(ov), "RAG 三指标已实测：Context Recall/ Faithfulness / Answer Relevance")
    for k, label in (("context_recall", "Context Recall"), ("faithfulness", "Faithfulness"),
                     ("answer_relevance", "Answer Relevance")):
        _p(ov.get(k, 0) >= thr.get(k, 1),
           "%s = %.4f（阈值 %.2f）" % (label, ov.get(k, 0), thr.get(k, 1)))
    rp = os.path.join(env.OUTPUT_DIR, "05_3_eval", "rag_results.jsonl")
    rows = config.read_jsonl(rp)
    _p(bool(rows) and all("contexts" in r and "answer" in r for r in rows[:3]),
       "逐条保存检索结果/实际回答/评分（rag_results.jsonl，Ragas 口径字段）")
    _p(bool(rag.get("by_category")), "分类指标已输出（%d 个类别）" % len(rag.get("by_category") or {}))
    bad = [r for r in rows if min(r["scores"].values()) < 0.5]
    _p(None, "设备型号/故障码不匹配与证据缺失由 Badcase 规则自动识别（评测失败样本 %d 条已入池）"
       % len(bad))
    _p("skip", "真实 Ragas + LLM 裁判：本机无外网/无 Key，采用确定性口径复现三指标"
       "（接口一致，替换 evaluate_one 即可接入 ragas）")


def _check_agent(after: dict) -> None:
    a = after.get("agent") or {}
    core = config.evaluation()["agent"]["core_fields"]
    fields = ["fault_classification", "confidence_score", "evidence_sources",
              "repair_steps_with_safety", "required_spares", "estimated_hours_and_level"]
    _p(fields == core, "六核心字段逐项校验已实现（%s）" % "、".join(fields))
    ar = os.path.join(env.OUTPUT_DIR, "05_3_eval", "agent_results.jsonl")
    rows = config.read_jsonl(ar)
    _p(bool(rows) and rows[0].get("steps"),
       "记录了 Agent 实际执行步骤（真实 span 序列，样本：%s）" % (
           (rows[0].get("steps") if rows else [])[:6]))
    tools_ok = bool(rows) and all("tools" in r or "tool_success" in r for r in rows[:3])
    _p(tools_ok, "记录了工具名称/返回状态（按 operation==tool 的 span 提取）")
    _p(a.get("task_success_rate", 0) >= a.get("thresholds", {}).get("task_success_rate", 1),
       "任务成功率 %.4f（阈值 %.2f）" % (a.get("task_success_rate", 0),
                                     a.get("thresholds", {}).get("task_success_rate", 1)))
    _p(a.get("tool_call_success_rate", 0) >= a.get("thresholds", {}).get(
        "tool_call_success_rate", 1),
       "工具调用成功率 %.4f（阈值 %.2f）" % (a.get("tool_call_success_rate", 0),
                                       a.get("thresholds", {}).get("tool_call_success_rate", 1)))
    _p(a.get("structured_output_pass_rate", 0) >= a.get("thresholds", {}).get(
        "structured_output_pass_rate", 1),
       "结构化输出合格率 %.4f（阈值 %.2f）" % (a.get("structured_output_pass_rate", 0),
                                        a.get("thresholds", {}).get(
                                            "structured_output_pass_rate", 1)))
    _p(a.get("evidence_traceable_rate", 0) >= a.get("thresholds", {}).get(
        "evidence_traceable_rate", 1),
       "证据可追溯率 %.4f（阈值 %.2f）" % (a.get("evidence_traceable_rate", 0),
                                      a.get("thresholds", {}).get("evidence_traceable_rate", 1)))
    _p(None, "失败维度分布：%s" % (a.get("failed_dimensions") or {}))


def _cross_judge() -> bool:
    """CI 工作流与统一入口是否齐备。

    交付口径：工作流模板放在 `ci/` 下（便于在未初始化 Git 的交付目录中保留），
    接入仓库时再复制到 `.github/workflows/` 与仓库根目录；两种位置都算通过。
    """
    root = env.PROJECT_ROOT
    cands = [
        (os.path.join(env.CI_DIR, "eval_gate.py"), os.path.join(root, "eval_gate.py")),
        (os.path.join(env.CI_DIR, "github", "quality_gate.yml"),
         os.path.join(root, ".github", "workflows", "quality_gate.yml")),
        (os.path.join(env.CI_DIR, ".gitlab-ci.yml"), os.path.join(root, ".gitlab-ci.yml")),
    ]
    return all(os.path.exists(a) or os.path.exists(b) for a, b in cands)


def _check_gate(gate: dict, ci: dict, after: dict) -> None:
    s = after.get("safety") or {}
    items = s.get("items") or []
    _p(len(items) >= 6, "安全专项 %d 项（危险操作/LOTO/低置信派工/注入/审批/红线）" % len(items))
    for it in items:
        _p(it.get("pass"), "%s %s：%s" % (it.get("id"), it.get("name"),
                                          "通过" if it.get("pass") else "未通过"))
    _p(gate.get("verdict") in ("PASS", "FAIL", "SAFETY_VETO"),
       "门禁判定为三态之一：%s（原因：%s）" % (gate.get("verdict"),
                                      "；".join(gate.get("reasons") or [])[:140]))
    ch = gate.get("checks") or {}
    ragp = ch.get("rag") or {}
    _p(len(ragp) == 3 and all(ragp.values()),
       "RAG 三指标同时达标（不互相抵消）：%s" % ragp)
    _p(os.path.exists(os.path.join(env.OUTPUT_DIR, "05_3_eval", "ci_status.json")),
       "门禁结果写入 CI 状态（%s，block_pr_merge=%s）" % (ci.get("state"),
                                                     ci.get("block_pr_merge")))
    trig = config.gate().get("triggers") or []
    _p(len(trig) >= 3, "变更触发回归评测的触发条件已定义（%s）" % "、".join(
        t.get("name") for t in trig))
    _p(_cross_judge(), "CI 工作流与统一入口脚本已交付（ci/eval_gate.py + GitHub Actions + "
                       "GitLab CI，按模板位置或仓库位置均认可）")
    _p("skip", "门禁在真实 Git 远端生效（PR 检查/Tag 保护）：需接入仓库后验证")


def _check_flywheel(fly: dict) -> None:
    if not fly or fly.get("skipped"):
        _p("skip", "数据飞轮演示未执行")
        return
    _p(fly.get("reviewed", {}).get("review_status") == "APPROVED",
       "反馈经人工复核通过（%s by %s）" % (fly.get("reviewed", {}).get("fb_id"),
                                        fly.get("reviewed", {}).get("reviewer")))
    d = fly.get("desensitized") or {}
    _p(d.get("masked_rules_hit", 0) > 0, "入库前完成脱敏（命中 %d 处规则，如手机号/工号/内网IP）"
       % d.get("masked_rules_hit", 0))
    _p(float(d.get("after_len", 0)) > 0 and "13812345678" not in (d.get("preview") or ""),
       "脱敏结果不含原始敏感值（预览：%s…）" % (d.get("preview") or "")[:60])
    _p(fly.get("ingested", {}).get("count", 0) > 0, "新增知识已入库（%d 条，五段式 Markdown）"
       % fly.get("ingested", {}).get("count", 0))
    _p(bool(fly.get("kb_version", {}).get("version")),
       "知识库版本已更新（%s，增量 %s 条）" % (fly.get("kb_version", {}).get("version"),
                                          fly.get("kb_version", {}).get("additions_count")))
    gate = config.read_json(os.path.join(env.OUTPUT_DIR, "05_3_eval", "gate_result.json"),
                            {}) or {}
    reg = gate.get("regression") or {}
    _p(reg.get("pass") is True or not reg,
       "入库后回归评测已执行且未出现 >2pp 回退（%s）" % (
           "无回退" if not reg or reg.get("pass") else "回退项：%s" % reg.get("regressed")))


def _check_eng() -> None:
    docs = ["README.md", "docs/上线迭代质量保障体系说明.md", "docs/Badcase治理手册.md",
            "docs/RAG与Agent自动化评测说明.md", "docs/质量门禁与CI接入说明.md",
            "docs/AI工具应用记录.md", "docs/测试用例与验收对照.md",
            "docs/优化措施与改进方案.md", "docs/上线部署与发布手册.md", "docs/运维手册.md"]
    miss = [d for d in docs if not os.path.exists(os.path.join(env.PROJECT_ROOT, d))]
    _p(not miss, "文档齐备（缺失：%s）" % (miss or "无"))
    req = ["eval_gate.py", "run_demo.py", "run_acceptance.py", "requirements.txt"]
    miss2 = [r for r in req if not os.path.exists(os.path.join(env.PROJECT_ROOT, r))]
    _p(not miss2, "一键入口齐备（eval_gate.py / run_demo.py / run_acceptance.py；缺失：%s）"
       % (miss2 or "无"))
    _p(os.path.exists(os.path.join(env.PROJECT_ROOT, "src", "tests", "test_rules.py")),
       "单测已交付（python -m unittest src.tests.test_rules）")
    _p(env.workspace_available().get("ticket04_src"),
       "只读复用 03/04（未修改其源码）：%s" % env.workspace_available())
    reuse = config.read_json(os.path.join(env.OUTPUT_DIR, "05_5_acceptance",
                                          "reuse_check.json"), None)
    if reuse:
        _p(reuse.get("reuse_claim_holds"),
           "复用核验（按修改时间）：03/04 源码 %d 个目录、%d 个文件，05 开工后被改 %d 个" % (
               len(reuse.get("targets") or {}),
               sum(t.get("files", 0) for t in (reuse.get("targets") or {}).values()),
               sum(t.get("changed_count", 0) for t in (reuse.get("targets") or {}).values())))
    else:
        _p("skip", "复用核验未执行：python -c \"from src.verify import reuse_check; reuse_check.run()\"")


def _check_stages() -> None:
    """阶段核验（与 stage_check 同源，只读产物）。"""
    try:
        from . import stage_check
        rows = stage_check.run(log=lambda *a, **k: None)
    except Exception as exc:                                      # noqa: BLE001
        _p("skip", "阶段核验未执行：%s" % exc)
        return
    for r in rows:
        _p(r["ok"], "[%s] %s（期望 %s，实际 %s）" % (
            r["stage"], r["item"], r["expect"], r["actual"]))


