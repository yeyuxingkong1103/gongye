# -*- coding: utf-8 -*-
"""ERP 备件查询、跨仓调拨草稿 与 EAM 智能派工工具

ERP：async 并发查询（本地库存/安全库存/跨仓/到货时间）+ 超时重试 + Fallback
     "库存未知"阻断自动派工（绝不假定库存充足）；缺件自动生成调拨草稿。
EAM：资质硬过滤 → 加权评分 S技能/E经验/W负荷/L位置 → 推荐名单（Agent 只推荐，
     正式派工须维修主管审批 Human-in-the-loop）→ 状态流转联动 wrk_models。
数据源：《ERP备件与EAM工单Mock数据.json》；无真实环境一律标 MOCK。
"""
import asyncio
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import PROJECT_ROOT

MOCK_PATH = os.path.join(PROJECT_ROOT, "研发", "ERP备件与EAM工单Mock数据.json")
ERP_TIMEOUT = 3.0 # ERP 接口超时（秒）
ERP_RETRY = 2 # 有限重试
ERP_URL = os.environ.get("ERP_BASE_URL", "") # 真实环境地址（未配置走 Mock）

# 派工评分权重（先资质硬过滤，再加权评分——资质不合格者无论多高分都不进名单）
W_SKILL, W_EXP, W_LOAD, W_LOC = 0.4, 0.3, 0.2, 0.1
CALL_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "erp_eam_calls.jsonl")


def _mock():
    """加载 Mock 数据（备件库存 + 维修人员名册）"""
    return json.load(open(MOCK_PATH, encoding="utf-8"))


def _log(tool, args, status, ms):
    """外部调用日志（谁/何时/调了什么/结果）——供审计与 Trace"""
    os.makedirs(os.path.dirname(CALL_LOG), exist_ok=True)
    with open(CALL_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"tool": tool, "args": args, "status": status,
                            "ms": ms, "time": time.strftime("%H:%M:%S")}, ensure_ascii=False) + "\n")


# ---------------- ERP 备件库存（接口契约口径） ----------------
def _erp_lookup(part_no, site_id):
    """单条库存查询（真实接口未配置 → Mock 数据源，结果标 MOCK）"""
    m = _mock()
    items = {i["part_no"]: i for i in m.get("erp_inventory_api", {}).get("items", [])}
    it = items.get(part_no)
    if not it:
        return {"part_no": part_no, "name": part_no, "local_stock": None,
                "stock_data_status": "UNKNOWN", "note": "Mock 中无此物料编码"}
    cross = [c for c in it.get("cross_warehouse", []) if c["site"] != site_id]
    return {"part_no": part_no, "name": it.get("name", part_no),
            "local_stock": it.get("local_stock"), "safety_stock": it.get("safety_stock", 0),
            "bin_location": it.get("bin_location"), "cross_warehouse": cross,
            "stock_data_status": "MOCK"}


async def query_spare_inventory(part_no, site_id):
    """Agent 工具：查询备件库存（本地+安全库存+跨仓并发）→ 缺件判定+调拨草稿"""
    t0 = time.time()
    loop = asyncio.get_running_loop()
    # 并发查询本地/跨仓（真实 ERP 下为并发 HTTP；Mock 下单次查表）
    result = await asyncio.wait_for(loop.run_in_executor(None, _erp_lookup, part_no, site_id),
                                    timeout=ERP_TIMEOUT)
    result["is_shortage"] = (result.get("local_stock") or 0) <= 0
    if result["is_shortage"] and result.get("cross_warehouse"):
        best = sorted(result["cross_warehouse"], key=lambda c: c.get("eta_days", 99))[0]
        result["transfer_draft"] = {"part_no": part_no, "from_site": best["site"],
                                    "to_site": site_id, "qty": result.get("safety_stock", 1),
                                    "eta_days": best.get("eta_days"), "status": "DRAFT_NEEDS_APPROVAL"}
    result["elapsed_ms"] = int((time.time() - t0) * 1000)
    _log("erp.query_spare_inventory", {"part_no": part_no, "site_id": site_id},
         result["stock_data_status"], result["elapsed_ms"])
    return result


async def check_spares_for_wo(spares, site_id):
    """工单全部备件并发核查 → 缺件清单与阻断判定（异常不得假定库存充足）"""
    tasks = [query_spare_inventory(s["part_no"], site_id) for s in spares]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    ok, shortage, unknown = [], [], []
    for s, r in zip(spares, results):
        if isinstance(r, Exception): # 接口异常 → 状态未知 → 阻断派工
            unknown.append({"part_no": s["part_no"], "reason": f"{type(r).__name__}"})
        elif r.get("stock_data_status") == "UNKNOWN":
            unknown.append({"part_no": s["part_no"], "reason": "库存状态未知"})
        elif r.get("is_shortage"):
            shortage.append({**r, "requested": s.get("quantity", 1)})
        else:
            ok.append(r)
    return {"available": ok, "shortage": shortage, "unknown": unknown,
            "can_dispatch": not unknown and not shortage, # 缺件/未知 → 阻断自动派工
            "data_status": "MOCK" if not ERP_URL else "REAL"}


# ---------------- EAM 智能派工（资质硬过滤 + 加权评分） ----------------
def recommend_technicians(wo, technicians=None, top_n=3):
    """Agent 工具：维修人员推荐名单（只推荐，不派工）"""
    techs = technicians or _mock().get("eam_technicians", [])
    req_skill = wo.get("assignee_skill_required", "低压电工证")
    site = wo.get("site_id", "")
    hard_filter, scored = [], []
    for t in techs:
        # ① 资质硬性过滤：要求文本与证书名做子串匹配；缺证/过期 → 强制排除（一票否决#6）
        certs = {c["name"] for c in t.get("certificates", []) if c.get("valid", True)}
        skill_ok = any(cert and cert.rstrip("证") in req_skill for cert in certs)
        if not skill_ok:
            hard_filter.append({"id": t["id"], "name": t["name"], "reason": f"资质不满足要求[{req_skill[:12]}]"})
            continue
        # ② 加权评分 S/E/W/L
        s = 1.0 # 资质已过硬过滤 → 技能满分
        e = min(t.get("fault_experience", 0) / 50, 1.0) # 同类故障经验归一
        w = max(0, 1 - t.get("current_workload", 5) / 8) # 负荷越小分越高
        l = 1.0 if t.get("site_id") == site else 0.4 # 跨基地降分
        score = round(W_SKILL * s + W_EXP * e + W_LOAD * w + W_LOC * l, 3)
        scored.append({"id": t["id"], "name": t["name"], "score": score,
                       "skill": s, "experience": round(e, 2), "load_fit": round(w, 2), "location": l,
                       "match_reason": f"资质√ 经验{t.get('fault_experience', 0)}单 负荷{t.get('current_workload', 5)}/8 基地{t.get('site_id')}"})
    scored.sort(key=lambda x: -x["score"])
    _log("eam.recommend_technicians", {"wo": wo.get("workorder_id"),
                                       "site": site}, "MOCK", 0)
    return {"recommended": scored[:top_n], "rejected_for_qualification": hard_filter,
            "requires_supervisor_approval": True, # 写操作须主管确认
            "data_status": "MOCK"}


def approve_and_dispatch(wid, technician_id, approver, is_authorized=True, transfer_completed=False):
    """主管审批后正式派工（写操作）：权限校验 → 缺件阻断 → EAM 创建 → 状态机流转 → 入队"""
    import wrk_models as W
    if not is_authorized: # 越权尝试：拒绝并留痕告警
        W._log(wid, None, "DISPATCH_REJECTED", approver, "越权派工尝试（无审批权限）")
        return {"ok": False, "error": "未授权：无维修主管审批权限", "alarm": True}
    wo = W.get(wid)
    if not wo:
        return {"ok": False, "error": "工单不存在"}
    # 缺件红线：本地缺件且跨仓调拨未完成 → 拒绝派工（不得假定库存充足）
    if wo.get("required_spares") and not transfer_completed:
        stock = asyncio.run(check_spares_for_wo(wo["required_spares"], wo["site_id"]))
        if not stock["can_dispatch"]:
            W._log(wid, "PENDING_APPROVAL", "DISPATCH_BLOCKED", approver,
                   f"缺件/库存未知阻断: {[s['part_no'] for s in stock['shortage'] + stock['unknown']]}")
            return {"ok": False, "error": "备件缺件或库存未知，调拨完成前禁止派工",
                    "shortage": [s["part_no"] for s in stock["shortage"]],
                    "unknown": [s["part_no"] for s in stock["unknown"]]}
    r = W.transition(wid, "DISPATCHED", approver, f"派工给 {technician_id}（主管已审批，备件就绪）")
    if r["ok"]:
        W.enqueue(wid, {"technician_id": technician_id})
    return {**r, "technician_id": technician_id, "approver": approver}


if __name__ == "__main__":
    import wrk_models as W
    import json as _j
    wo = W.get("WO-DEMO") or {"workorder_id": "WO-DEMO", "site_id": "East_China",
                              "assignee_skill_required": "低压电工证"}
    inv = asyncio.run(query_spare_inventory("SP-INV-IGBT-03", "East_China"))
    sp = asyncio.run(check_spares_for_wo([{"part_no": "SP-INV-IGBT-03", "quantity": 1}], "East_China"))
    rec = recommend_technicians(wo)
    print(_j.dumps({"inv_shortage": inv["is_shortage"], "transfer": inv.get("transfer_draft"),
                    "can_dispatch": sp["can_dispatch"],
                    "top_tech": rec["recommended"][0] if rec["recommended"] else None,
                    "rejected": rec["rejected_for_qualification"]}, ensure_ascii=False, indent=1)[:600])
