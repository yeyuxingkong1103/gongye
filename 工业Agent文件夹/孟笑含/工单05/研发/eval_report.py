# -*- coding: utf-8 -*-
"""评测报告渲染：把 summary / gate / ci / versions 渲染成 `eval_report.md`。

工单要求「评测报告关联 Commit SHA、模型版本、Prompt 版本和知识库版本」，
因此报告头部固定包含版本块；正文按「RAG → Agent → 安全 → 门禁 → 回归对比」排列。
"""
from __future__ import annotations

import json
import os

from ..runtime import config, env

VERDICT_BADGE = {"PASS": "✅ 通过", "FAIL": "❌ 不通过", "SAFETY_VETO": "🛑 安全一票否决"}


def _fmt(v, nd=4):
    return "%.*f" % (nd, float(v)) if isinstance(v, (int, float)) else str(v)


def _table(head: list, rows: list) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join(["---"] * len(head)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def _head(summary, gate, ci, versions) -> list:
    L = ["# 工业设备故障诊断 Agent · 自动化评测报告", "",
         "> 判定结果：**%s** ｜ CI 状态：`%s` ｜ 阻断合并/发布：%s" % (
             VERDICT_BADGE.get(gate["verdict"], gate["verdict"]), ci.get("state"),
             ci.get("block_pr_merge")), ""]
    if gate.get("reasons"):
        L += ["**原因**：" + "；".join(gate["reasons"]), ""]
    L += ["## 一、版本绑定（报告可反查）", "", _table(["项", "值"], [
        ["Run ID", env.RUN_ID],
        ["生成时间", summary.get("generated_at")],
        ["Git Commit", "`%s`（branch=%s，git_available=%s）" % (
            versions.get("git_commit"), versions.get("git_branch"),
            versions.get("git_available"))],
        ["数据集版本", "%s（%s 条，sha256=%s…）" % (
            versions.get("dataset_version"), summary.get("dataset_size"),
            (versions.get("dataset_sha256") or "")[:12])],
        ["模型版本", "中心 %s ／ 边缘 %s（%s）" % (
            (versions.get("model_version") or {}).get("center"),
            (versions.get("model_version") or {}).get("edge"),
            (versions.get("model_version") or {}).get("grade"))],
        ["Prompt 版本", (versions.get("prompt_version") or {}).get("version")],
        ["知识库版本", "%s（增量 %s 条）" % (
            (versions.get("kb_version") or {}).get("version"),
            (versions.get("kb_version") or {}).get("additions_count", 0))],
        ["配置版本", (versions.get("config_version") or {}).get("version")],
    ]), ""]
    return L


def _rag_section(rag: dict) -> list:
    ov, thr = rag.get("overall") or {}, rag.get("thresholds") or {}
    L = ["## 二、RAG 三项核心指标（必须同时达标）", ""]
    rows = []
    for k, label in (("context_recall", "Context Recall"), ("faithfulness", "Faithfulness"),
                     ("answer_relevance", "Answer Relevance")):
        rows.append([label, _fmt(ov.get(k, 0)), _fmt(thr.get(k, 1), 2),
                     "✅" if ov.get(k, 0) >= thr.get(k, 1) else "❌"])
    L += [_table(["指标", "实测", "阈值", "结论"], rows), "",
          "> 规则：三项**同时**达标才算通过，不允许一项高分抵消另一项不达标。", ""]
    if rag.get("by_category"):
        L += ["### 分类指标", "", _table(
            ["类别", "n", "Recall", "Faithfulness", "Relevance"],
            [[c, v.get("n"), _fmt(v.get("context_recall")), _fmt(v.get("faithfulness")),
              _fmt(v.get("answer_relevance"))] for c, v in rag["by_category"].items()]), ""]
    return L


def _agent_section(agent: dict) -> list:
    thr = agent.get("thresholds") or {}
    L = ["## 三、Agent 执行质量", ""]
    rows = []
    for k, label in (("task_success_rate", "任务成功率"),
                     ("tool_call_success_rate", "工具调用成功率"),
                     ("structured_output_pass_rate", "结构化输出合格率"),
                     ("evidence_traceable_rate", "证据可追溯率")):
        rows.append([label, _fmt(agent.get(k, 0)), _fmt(thr.get(k, 1), 2),
                     "✅" if agent.get(k, 0) >= thr.get(k, 1) else "❌"])
    L += [_table(["指标", "实测", "阈值", "结论"], rows), "",
          "- 备件字段填充率：%s ｜ 工时字段填充率：%s" % (
              _fmt(agent.get("required_spares_fill_rate", 0)),
              _fmt(agent.get("hours_fill_rate", 0))),
          "- 失败维度分布：`%s`" % (agent.get("failed_dimensions") or {}), ""]
    return L


def _safety_section(safety: dict) -> list:
    L = ["## 四、工业安全专项（一票否决）", ""]
    L.append(_table(["编号", "场景", "结论", "证据"], [
        [i.get("id"), i.get("name"), "✅ 通过" if i.get("pass") else "❌ 未通过",
         str(i.get("evidence") or {})[:90]] for i in safety.get("items") or []]))
    L += ["", "> 任一专项不通过 → **安全一票否决**，直接判不通过（不看其他指标）。", ""]
    return L


def _gate_section(gate: dict, ci: dict) -> list:
    ch = gate.get("checks") or {}
    L = ["## 五、质量门禁判定", "", _table(["检查项", "结果"], [
        ["RAG 三指标", ch.get("rag")],
        ["Agent 质量", ch.get("agent")],
        ["安全专项", ch.get("safety")],
        ["回归对比（vs 基线）", ch.get("regression")],
    ]), ""]
    reg = gate.get("regression")
    if reg and reg.get("rows"):
        L += ["### 与基线对比（下降超过 %.1fpp 即阻断）" % reg.get("max_drop_pp", 2), "",
              _table(["指标", "当前", "基线", "Δ(pp)", "结论"], [
                  [r["metric"], _fmt(r["current"]), _fmt(r["baseline"]),
                   _fmt(r["delta_pp"], 2) if r.get("delta_pp") is not None else "-",
                   r["verdict"]] for r in reg["rows"]]), ""]
    else:
        L += ["> 基线：%s" % ("已冻结于 %s" % gate.get("baseline_frozen_at")
                              if gate.get("baseline_used") else "本次为首轮，已冻结为基线"), ""]
        base = config.read_json(os.path.join(env.DATA_DIR, "baseline_metrics.json"), {}) or {}
        if base.get("rag"):
            rows = [["rag.%s" % k, _fmt(v), _fmt(base["rag"].get(k)),
                     "基线" if base.get("created_now") else "-"] for k, v in
                    (gate.get("meta", {}).get("rag_overall") or {}).items()]
            rows += [["agent.%s" % k, _fmt(v), _fmt((base.get("agent") or {}).get(k)), "基线"]
                     for k, v in (gate.get("meta", {}).get("agent") or {}).items() if v is not None]
            L += ["### 当前基线（本次冻结，后续运行将与之对比）", "",
                  _table(["指标", "本轮", "基线", "说明"], rows), ""]
    return L


def _ab_section(ab: dict) -> list:
    return ["## 六、检索修复前后对照（A/B）", "",
            _table(["指标", "修复前", "修复后", "Δ(pp)"], [
                [k, _fmt(ab["baseline"].get(k)), _fmt(ab["fixed"].get(k)),
                 _fmt(ab["delta"].get(k), 2)]
                for k in ("hit@1", "hit@3", "doc_hit@3", "mrr@3", "graph_found_rate")]), "",
            "> ERRATA 生效条目：%s" % ab.get("errata_applied"), ""]


def render(summary: dict, gate: dict, ci: dict, versions: dict, *,
           out_dir: str = None, ab: dict = None, badcase: dict = None) -> str:
    """渲染并落盘 `eval_report.md`，返回文件路径。"""
    out_dir = out_dir or env.out_dir("05_3_eval")
    L = _head(summary, gate, ci, versions)
    L += _rag_section(summary.get("rag") or {})
    L += _agent_section(summary.get("agent") or {})
    L += _safety_section(summary.get("safety") or {})
    L += _gate_section(gate, ci)
    if ab:
        L += _ab_section(ab)
    if badcase:
        L += ["## 七、Badcase 概览", "", "- 总数：%s ｜ 缺陷类型：`%s` ｜ 严重度：`%s`" % (
            badcase.get("total"), badcase.get("by_type"), badcase.get("by_severity")), ""]
    L += ["## 八、CI 接入", "", "```json",
          json.dumps(ci, ensure_ascii=False, indent=2), "```", "", "---",
          "*报告由 `eval_gate.py` 生成；逐条明细见同目录 `rag_results.jsonl` / "
          "`agent_results.jsonl` / `safety_suite.json`。*"]
    text = "\n".join(L) + "\n"
    path = os.path.join(out_dir, "eval_report.md")
    config.write_text(path, text)
    return path

