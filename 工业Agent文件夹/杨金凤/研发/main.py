#!/usr/bin/env python3
"""工业设备故障智能诊断与工单管理 Agent —— 端到端演示入口。

用法：
  python main.py build            # 构建知识库（解析→分块→向量→图谱）
  python main.py diagnose         # 端到端 ERR04 综合诊断演示
  python main.py workorder        # 演示工单生成→审批→派工→状态流转→飞轮
  python main.py mcp              # 列出 MCP 工具定义并验证权限分级
  python main.py all              # 全流程一键演示
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from industrial_agent.knowledge import (build_all_chunks, extract_fault_cases,
                                         build_kg, inventory, save_assets)
from industrial_agent.retrieval import HybridRetriever
from industrial_agent.agent import DiagnosisAgent
from industrial_agent.workorder import WorkOrderManager
from industrial_agent.tools import mcp_router
from industrial_agent.config import INDEX_DIR, PROVIDERS


DEMO_QUERY = "主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，需要换什么备件，并安排维修人员"


def hr(title: str):
    print("\n" + "=" * 78)
    print(f"  {title}")
    print("=" * 78)


def build():
    hr("STEP 1  知识工程：资产盘点 → 语义锚点分块 → 知识五元组抽取")
    assets = inventory()
    save_assets(assets)
    print(f"资产盘点：{len(assets)} 份文档，覆盖 8 大目录")
    from industrial_agent.config import KNOWLEDGE_DIR
    for cat in ["制度文件", "故障库", "点检标准", "备件管理", "台账与票样", "应急演练", "保养计划", "培训材料"]:
        n = len(list((KNOWLEDGE_DIR / cat).glob("*.md")))
        print(f"  - {cat}: {n} 份")
    chunks = build_all_chunks()
    stats = json.loads((INDEX_DIR / "build_stats.json").read_text(encoding="utf-8"))
    print(f"分块结果：固定={stats['chunks']['fixed']} 锚点={stats['chunks']['anchor']} "
          f"Parent-Child={stats['chunks']['parent_child']}，耗时={stats['elapsed_ms']}ms")
    cases = extract_fault_cases()
    triples = build_kg(cases)
    print(f"知识抽取：{len(cases)} 个故障案例（五段式），图谱五元组 {len(triples)} 条")
    print(f"异常治理：parse_errors {stats['parse_errors']} 条（无静默跳过）")


async def diagnose():
    hr("STEP 2  工业增强检索（黑话改写 → Dense+BM25 并发 → RRF → Reranker → 图谱）")
    ret = HybridRetriever()
    hits, detail = await ret.retrieve(DEMO_QUERY)
    print(f"原始 Query: {detail['rewrite']['original']}")
    print(f"标准化 Query: {detail['rewrite']['normalized']}")
    print(f"识别实体/故障码: {detail['rewrite']['entities']} / {detail['rewrite']['codes']}")
    print(f"注入剥离: {detail['rewrite']['injections_removed'] or '无'}")
    print(f"双路召回耗时: dense={detail['stats']['dense_ms']}ms, bm25={detail['stats']['bm25_ms']}ms "
          f"(并发执行，低于串行)")
    print(f"Reranker 状态: {detail['reranker_status']} | 图谱命中路径: {len(detail['graph_paths'])}")
    for i, h in enumerate(hits, 1):
        print(f"  Top-{i}: [{h.source}#{h.section}] score={h.score:.4f} "
              f"(dense={h.dense_score:.3f}, bm25={h.bm25_score:.3f})")
        print(f"       {h.text[:110].replace(chr(10), ' ')}...")

    hr("STEP 3  诊断 Agent 状态机（多源证据融合 → 安全校验 → 置信度 → 人工审核 → JSON）")
    agent = DiagnosisAgent(ret)
    state = await agent.run(DEMO_QUERY, device_id="EQ-PORT-CRANE-03")
    print(f"执行节点数: {state.steps} / 上限 {__import__('industrial_agent.config', fromlist=['AGENT']).AGENT.max_steps}")
    print(f"置信度: {state.confidence}  ({state.confidence_detail})")
    print(f"安全校验: {state.safety_check['verdict']}")
    print(f"人工审核: required={state.human_review.get('required')} "
          f"reason={state.human_review.get('reason')}")
    print("多源证据事实：")
    for f in state.facts[:8]:
        print(f"  • {f}")
    print("候选根因（区分历史案例/现场数据/待验证）：")
    for c in state.candidates:
        print(f"  • [{c['source_type']}] {c['candidate']} —— {c['status']}")
    print(f"Trace: trace_id={state.trace.trace_id}, spans={len(state.trace.spans)}, "
          f"total_ms={state.trace.total_ms}, tokens={state.trace.total_tokens}")
    if state.human_review.get("required"):
        print("\n[Human-in-the-loop] 模拟专家确认后恢复执行：")
        await agent.finalize(state, reviewer="expert-zhang", decision="APPROVED")
    out = state.output
    print("\n结构化诊断 JSON（6 大要素）：")
    print(json.dumps(out, ensure_ascii=False, indent=2)[:3200])
    (INDEX_DIR / "demo_diagnosis.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已保存：{INDEX_DIR / 'demo_diagnosis.json'}")
    return out


async def workorder():
    hr("STEP 4  工单闭环（生成 → 审批拦截 → 派工 → 状态流转 → 数据飞轮）")
    wom = WorkOrderManager()
    diag = json.loads((INDEX_DIR / "demo_diagnosis.json").read_text(encoding="utf-8"))
    r = wom.generate(diag)
    wo = r["workorder"]
    print(f"工单号: {wo['workorder_id']} | 幂等命中: {r['idempotent_hit']} | 状态: {wo['status']}")
    print(f"备件缺失预警: {wo['shortage_alerts']}")
    print(f"跨仓调拨草稿: {wo['transfer_drafts']}")
    print(f"推荐技师: {wom.recommend(wo['workorder_id'])}")
    print("\n[权限校验] 低权限用户尝试派工（仅校验，不改变状态）：")
    from industrial_agent.tools import MCPRouter
    denied = await MCPRouter().call("eam_create_and_dispatch", {"workorder": wo}, "technician")
    print(f"  → blocked={denied.get('blocked')}: {denied.get('reason')}")
    print("\n[主管审批] 授权后派工：")
    ok = await wom.approve_and_dispatch(wo["workorder_id"], "supervisor-li", "repair_supervisor")
    print(f"  → created={ok.get('created')}, status={ok.get('workorder', {}).get('status')}, "
          f"assignee={ok.get('workorder', {}).get('assignee', {}).get('name') if ok.get('workorder', {}).get('assignee') else None}")
    wid = wo["workorder_id"]
    for st, op in [("IN_PROGRESS", "tech-zhang"), ("PENDING_REVIEW", "tech-zhang"), ("CLOSED", "expert-zhang")]:
        res = wom.advance(wid, st, op)
        print(f"  状态流转 → {res.get('status', res.get('error'))}")
    print("\n[数据飞轮] 专家复核：")
    print(wom.flywheel_review(wid, "expert-zhang", "APPROVED"))
    print("未审核数据不得入库：expert_review=PENDING 的工单留在待复核队列")


def mcp():
    hr("STEP 5  MCP 工具动态发现与权限分级")
    tools = mcp_router.discover()
    for t in tools:
        print(f"  • {t['name']:32} requiresApproval={str(t['requiresApproval']):5} "
              f"| {t['description'][:52]}...")
    print(f"工具描述防注入检查: {mcp_router.check_injection_in_description()}")


async def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode in ("build", "all"):
        build()
    if mode == "build":
        return
    if mode in ("diagnose", "all"):
        await diagnose()
    if mode in ("workorder", "all"):
        await workorder()
    if mode in ("mcp", "all"):
        mcp()
    hr("演示完成")
    print(f"外部 Provider: SCADA={PROVIDERS.scada} ERP={PROVIDERS.erp} "
          f"EAM={PROVIDERS.eam} LLM={PROVIDERS.llm}（mock=仿真，生产须配置真实端点）")


if __name__ == "__main__":
    asyncio.run(main())
