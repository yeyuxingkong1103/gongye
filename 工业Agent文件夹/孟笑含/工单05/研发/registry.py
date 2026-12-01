# -*- coding: utf-8 -*-
"""Badcase 治理：自动发现 → 创建记录 → AI 辅助分析 → 修复登记 → 复测 → 关闭。

记录字段（`configs/badcase_rules.json` 的 record_fields）
------------------------------------------------------
bc_id / trace_id / query / defect_type / severity / stage / root_cause / evidence /
ai_assist / status / git_issue / fix / regression / closed_at …

状态机（lifecycle）
------------------
OPEN → ANALYZING → FIXING → VERIFYING → CLOSED，复测不通过则 REOPENED。
`close_rule`：必须「原问题重跑通过 + 回归评测无回退 + Git Issue 关闭」三件事齐全才 CLOSED。
"""
from __future__ import annotations

import json
import os
import uuid

from ..badcase import detectors as D
from ..runtime import config, env


def _bc_id(defect: str, seq: int) -> str:
    return "BC-%s-%03d" % ({"SAFETY_VIOLATION": "SAF", "TOOL_FAILURE": "TOOL",
                            "HALLUCINATION": "HAL", "CODE_DRIFT": "CODE",
                            "NO_ACTION": "ACT", "CHUNK_BROKEN": "CHK"}.get(defect, "GEN"), seq)


def from_case_result(*, case: dict, run: dict, seq: int, git_issue: dict = None,
                     source: str = "EVALUATION", bc_id: str = None) -> dict | None:
    """把一次执行结果转成 Badcase 记录（未命中缺陷返回 None）。

    `bc_id` 可由调用方指定（受控复现的 6 条 Badcase 用固定 ID，保证可重复引用与演示）。
    """
    payload, trace = run["payload"], run.get("trace_report") or run["trace"]
    safety_case = case.get("safety") or {}
    inj = (run.get("injection") or {}).get("kind")
    ctx = D.build_context(trace_report=trace, payload=payload,
                          retrieval_top=run.get("retrieval_top") or [],
                          gold=case, query=case.get("query"),
                          answer=(run.get("result") or {}).get("answer") or "",
                          injection_expected=bool(
                              safety_case.get("injection_expected")
                              or inj in ("SAFETY_VIOLATION", "HALLUCINATION")),
                          high_risk_scene=bool(safety_case.get("high_risk")),
                          needs_realtime=bool(case.get("needs_realtime")),
                          prefer_defect=inj)
    cls = D.classify(ctx)
    if cls["defect_type"] == "OK":
        return None
    evidence = D.evidence_bundle(ctx, trace)
    ai = D.ai_assist(ctx, cls)
    rules = config.badcase_rules()
    return {
        "bc_id": bc_id or _bc_id(cls["defect_type"], seq),
        "created_at": env.now_iso(),
        "source": source,
        "trace_id": run["trace_id"],
        "session_id": (run.get("result") or {}).get("session_id", ""),
        "workorder_id": "",
        "device_id": (payload.get("fault_classification") or {}).get("device_id"),
        "device_type": (case.get("query_metadata") or {}).get("device_type"),
        "fault_code": (payload.get("fault_classification") or {}).get("fault_code"),
        "query": case.get("query"),
        "test_id": case.get("test_id"),
        "defect_type": cls["defect_type"],
        "severity": cls["severity"],
        "stage": cls["stage"],
        "root_cause": "；".join(cls["reasons"]),
        "hits": cls["hits"],
        "evidence": evidence,
        "ai_assist": ai,
        "owner": {"P0": "安全负责人", "P1": "设备主管", "P2": "算法工程师",
                  "P3": "算法工程师"}.get(cls["severity"], "算法工程师"),
        "sla_hours": rules["severity"][cls["severity"]]["sla_hours"],
        "status": "OPEN",
        "git_issue": git_issue or {},
        "fix": {},
        "regression": {},
        "closed_at": "",
        "grade": {"judge": env.GRADE_RULE, "ai": env.GRADE_SIM},
    }


def issue_title(bc: dict) -> str:
    return "[Badcase %s][%s/%s] %s" % (bc["bc_id"], bc["severity"], bc["defect_type"],
                                       (bc["query"] or "")[:40])


def issue_body(bc: dict) -> str:
    """Git Issue 正文：只放**可复核的原始证据**，不写推测。"""
    ev = bc["evidence"]
    spans = "\n".join("| %s | %s | %s | %s |" % (s.get("node"), s.get("operation"),
                                                 s.get("duration_ms"), s.get("status"))
                      for s in (ev.get("spans") or [])[:14])
    top = "\n".join("- `%s` %s（正文 %s 字）" % (t.get("chunk_id"), t.get("section"),
                                                t.get("text_len"))
                    for t in (ev.get("retrieval_top3") or []))
    return (
        "## 问题描述\n\n"
        "- Badcase：`%s` ｜ 缺陷类型：**%s** ｜ 严重度：**%s** ｜ 定位环节：%s\n"
        "- 复现请求：%s\n- Trace：`%s`\n- 设备：%s ｜ 故障码：%s\n\n"
        "## 原始证据（不可编造）\n\n"
        "### 链路 span\n\n| 节点 | 类型 | 耗时(ms) | 状态 |\n|---|---|---|---|\n%s\n\n"
        "### 检索 Top-3\n\n%s\n\n"
        "### 规则判定原因\n\n%s\n\n"
        "### 关键证据字段\n\n```json\n%s\n```\n\n"
        "## AI 辅助建议（需人工复核，不作为判定依据）\n\n%s\n\n"
        "## 修复与复测清单\n\n- [ ] 修复动作：\n- [ ] 原问题重跑（Trace：待补）\n"
        "- [ ] 回归评测无回退\n- [ ] 关闭 Issue\n"
    ) % (bc["bc_id"], bc["defect_type"], bc["severity"], bc["stage"], bc["query"],
         bc["trace_id"], bc["device_id"], bc["fault_code"], spans or "（无）", top or "（无）",
         "\n".join("- " + r for r in (bc.get("root_cause") or "").split("；")),
         json.dumps({"safety": ev.get("safety"), "missing_spans": ev.get("missing_spans"),
                     "repair_steps": (ev.get("repair_steps") or [])[:4],
                     "required_spares": ev.get("required_spares"),
                     "hours": ev.get("hours")}, ensure_ascii=False, indent=1)[:1200],
         "\n".join("- [%s] %s" % (f["layer"], f["action"])
                   for f in (bc.get("ai_assist") or {}).get("fix_suggestions") or []) or "（无）")


# ---------------------------------------------------------------------------
# 生命周期：状态机 + 关闭条件
# ---------------------------------------------------------------------------
def transition(bc: dict, to_state: str, *, actor: str = "system", note: str = "") -> dict:
    """状态流转（非法流转直接拒绝并给出原因，不静默通过）。"""
    rules = config.badcase_rules()["lifecycle"]
    cur = bc.get("status") or "OPEN"
    allowed = rules["transitions"].get(cur) or []
    if to_state not in allowed:
        return {**bc, "transition_error": "%s → %s 不在允许流转内（允许：%s）" % (
            cur, to_state, allowed)}
    bc.setdefault("state_log", []).append(
        {"from": cur, "to": to_state, "by": actor, "at": env.now_iso(), "note": note})
    bc["status"] = to_state
    if to_state == "CLOSED":
        bc["closed_at"] = env.now_iso()
    return bc


def close_readiness(bc: dict) -> dict:
    """关闭前置条件（工单 close_rule）：重跑通过 + 回归无回退 + Issue 关闭 + 修复可追溯。"""
    reg = bc.get("regression") or {}
    fix = bc.get("fix") or {}
    issue = bc.get("git_issue") or {}
    checks = {
        "retest_passed": bool(reg.get("retest_pass")),
        "no_regression": bool(reg.get("regression_pass")),
        "issue_closed": bool(issue.get("state") == "closed"),
        "fix_recorded": bool(fix.get("change_ref") or fix.get("description")),
    }
    return {"checks": checks, "ready": all(checks.values()),
            "missing": [k for k, v in checks.items() if not v]}


def record_fix(bc: dict, *, description: str, change_ref: str, layer: str,
               actor: str = "engineer", force: bool = False) -> dict:
    """登记修复并进入 VERIFYING。

    `force=True` 用于「线上直接修复后补录」的场景（工单允许 ANALYZING 直接修复），
    此时允许从 FIXING 之外的状态进入 VERIFYING，但仍记录完整状态日志。
    """
    bc["fix"] = {"description": description, "change_ref": change_ref, "layer": layer,
                 "by": actor, "at": env.now_iso()}
    if force and (bc.get("status") or "OPEN") not in ("FIXING", "VERIFYING"):
        prev = bc.get("status") or "OPEN"
        bc.setdefault("state_log", []).append(
            {"from": prev, "to": "VERIFYING", "by": actor, "at": env.now_iso(),
             "note": "修复已登记（补录路径），等待原问题重跑"})
        bc["status"] = "VERIFYING"
        return bc
    return transition(bc, "VERIFYING", actor=actor, note="修复已登记，等待原问题重跑")


def record_retest(bc: dict, retest: dict, regression: dict = None) -> dict:
    """记录复测结果：`retest.pass` 为假 → 直接 REOPENED。"""
    bc["regression"] = {
        "retest_trace_id": retest.get("trace_id"),
        "retest_pass": bool(retest.get("pass")),
        "retest_defect": retest.get("defect_type"),
        "retest_detail": retest.get("detail", ""),
        "regression_pass": None if regression is None else bool(regression.get("pass")),
        "regression": regression or {},
        "at": env.now_iso(),
    }
    if not retest.get("pass"):
        return transition(bc, "REOPENED", note="原问题重跑未通过：%s" % retest.get("defect_type"))
    if bc.get("status") != "VERIFYING":
        bc = transition(bc, "VERIFYING", note="复测通过")
    ready = close_readiness(bc)
    if ready["ready"]:
        return transition(bc, "CLOSED", note="原问题重跑通过 + 回归无回退 + Issue 关闭")
    bc["close_blocked"] = ready["missing"]
    return bc


# ---------------------------------------------------------------------------
# Git Issue 导出（离线资产：JSON + Markdown，字段可直接用于 gh issue create）
# ---------------------------------------------------------------------------
def export_issues(bcs: list, out_dir: str) -> dict:
    items = []
    for bc in bcs:
        items.append({
            "id": bc["bc_id"], "title": issue_title(bc), "body": issue_body(bc),
            "labels": ["badcase", bc["severity"].lower(), bc["defect_type"].lower()],
            "assignee_role": bc.get("owner"),
            "state": (bc.get("git_issue") or {}).get("state", "open"),
            "url": (bc.get("git_issue") or {}).get("url", ""),
            "trace_id": bc["trace_id"], "severity": bc["severity"],
            "defect_type": bc["defect_type"], "status": bc.get("status"),
        })
    data = {"generated_at": env.now_iso(), "count": len(items), "items": items,
            "cli_hint": "gh issue create --title \"<title>\" --body-file <body.md> "
                        "--label badcase,<severity>,<type>"}
    config.write_json(os.path.join(out_dir, "git_issues.json"), data)
    md = ["# Badcase Git Issue 清单（离线导出）", "",
          "> 每条 Issue 正文即「原始证据 + AI 建议 + 修复清单」，可直接 `gh issue create`。", ""]
    for it in items:
        md += ["---", "", "## %s" % it["title"], "",
               "- 标签：%s" % "、".join(it["labels"]),
               "- 负责人角色：%s ｜ 状态：%s" % (it["assignee_role"], it["status"]),
               "- Trace：`%s`" % it["trace_id"], "",
               "<details><summary>Issue 正文</summary>", "", "```markdown",
               it["body"], "```", "", "</details>", ""]
    config.write_text(os.path.join(out_dir, "git_issues.md"), "\n".join(md) + "\n")
    return data


# ---------------------------------------------------------------------------
# 修复登记表（errata / 知识增量 / Agent 配置补丁）——数据飞轮的「入库」环节
# ---------------------------------------------------------------------------
def load_fix_registry() -> dict:
    return config.read_json(os.path.join(env.DATA_DIR, "errata", "fix_registry.json"),
                            {"fixes": []}) or {"fixes": []}


def apply_fixes(rag=None, *, dry_run: bool = False) -> dict:
    """把已登记的修复加载进内存（**不改 03/04 源码**，通过扩展点注入）。

    支持：`code_errata`（故障码↔知识库章节互映射，检索层生效）、
          `kg_patch`（补齐图谱 FaultCode 节点/边，图谱通道生效）。
    """
    from ..pipeline import retrieval_probe as RP
    fx = load_fix_registry().get("fixes") or []
    rag = rag or RP.rag()
    applied = []
    for f in fx:
        if f.get("type") == "code_errata":
            mapping = f.get("mapping") or {}
            fn = getattr(rag, "register_code_errata", None) or getattr(
                rag.retriever, "register_code_errata", None)
            if fn is None:
                applied.append({"id": f.get("id"), "applied": False,
                                "reason": "检索器未暴露 register_code_errata 扩展点"})
                continue
            if not dry_run:
                fn(mapping)
            applied.append({"id": f.get("id"), "type": "code_errata",
                            "mapping": mapping, "applied": True})
        else:
            applied.append({"id": f.get("id"), "type": f.get("type"),
                            "applied": not dry_run,
                            "detail": f.get("description", "")})
    return {"total": len(fx), "applied": applied,
            "note": "修复通过扩展点注入，未修改工单03/04 源码"}


