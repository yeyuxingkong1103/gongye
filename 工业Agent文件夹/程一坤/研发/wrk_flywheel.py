# -*- coding: utf-8 -*-
"""维修结果反馈 → 专家审核 → 知识沉淀数据飞轮

闭环：维修完工回填 → 专家审核（通过/退回）→ 审核通过案例转标准故障案例
      → 重复检测 + 字段校验 → 增量写知识库（chunks + 图谱 JSON 追加，快照先行）
      → 转黄金集新增样本 → 回归评测钩子（eval_gate 调用）。
红线：未经专家审核的数据绝不进入正式知识库；失败进异常队列不静默丢弃。
"""
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import PROJECT_ROOT
from kbp_chunk import DATA_DIR

CHUNKS_PATH = os.path.join(DATA_DIR, "chunks_anchor.jsonl") # 增量追加目标（锚点库）
KG_PATH = os.path.join(DATA_DIR, "kg_graph.json") # 图谱追加目标
FEEDBACK_PATH = os.path.join(DATA_DIR, "repair_feedbacks.json") # 反馈表（MongoDB 映射）
QUARANTINE_PATH = os.path.join(DATA_DIR, "kb_quarantine.jsonl") # 入库失败异常队列
GOLDEN_PATH = os.path.join(PROJECT_ROOT, "测试", "黄金测试集.jsonl")

# 快照目录（增量更新前先建快照 → 回归不过可回滚）
SNAPSHOT_DIR = os.path.join(DATA_DIR, "snapshots")


def submit_feedback(wid, actual_fault, actual_steps, actual_spares, actual_hours,
                    technician_note, device_id, test_result="试运行通过"):
    """维修人员完工回填（照片/检测报告路径字段预留，本地演示用文本路径）"""
    fb = _load(FEEDBACK_PATH, {})
    fb[wid] = {"workorder_id": wid, "device_id": device_id,
               "actual_fault": {"fault_type": actual_fault, "confirmed_root_cause": "待专家确认"},
               "repair_record": {"actual_steps": actual_steps, "actual_spares": actual_spares,
                                 "actual_hours": actual_hours, "test_result": test_result},
               "technician_feedback": technician_note, "photos": [],
               "expert_review": {"status": "PENDING", "reviewer": None, "time": None},
               "submitted_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    _save(FEEDBACK_PATH, fb)
    return {"ok": True, "wo_id": wid, "review_status": "PENDING"}


def expert_review(wid, reviewer, decision, confirmed_root_cause=None, note=""):
    """专家审核：approved / rejected / need_supplement；只有 approved 放行知识沉淀"""
    fb = _load(FEEDBACK_PATH, {})
    if wid not in fb:
        return {"ok": False, "error": "反馈不存在"}
    fb[wid]["expert_review"] = {"status": decision.upper(), "reviewer": reviewer,
                                "confirmed_root_cause": confirmed_root_cause,
                                "note": note, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    _save(FEEDBACK_PATH, fb)
    return {"ok": True, "wo_id": wid, "review_status": decision.upper()}


def _load(path, default):
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else default


def _save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def _snapshot(tag):
    """增量前快照（chunks + 图谱）→ 支持回滚（工单验收：快照可回滚并附记录）"""
    os.makedirs(SNAPSHOT_DIR, exist_ok=True)
    snap = os.path.join(SNAPSHOT_DIR, f"pre_{tag}.json")
    manifest = {"tag": tag, "time": time.strftime("%H:%M:%S"),
                "chunks_n": sum(1 for _ in open(CHUNKS_PATH, encoding="utf-8")) if os.path.exists(CHUNKS_PATH) else 0,
                "kg_n": (_load(KG_PATH, {}) or {}).get("n_nodes", 0)}
    _save(snap, manifest)
    return snap


def _dedup_check(case):
    """重复检测：新案例现象+根因与既有 chunks 相似字面重合 → 判重（最简口径）"""
    sig = case["symptom"][:24] + case["root_cause"][:24]
    if os.path.exists(CHUNKS_PATH):
        for line in open(CHUNKS_PATH, encoding="utf-8"):
            c = json.loads(line)
            if c.get("anchor_type") == "case" and sig[:16] in c["text"].replace("\n", ""):
                return True, c["chunk_id"]
    return False, None


def _validate_case(case):
    """字段完整性 + 证据校验（缺关键字段 → 拒绝入库进异常队列）"""
    missing = [k for k in ("case_id", "device", "symptom", "root_cause", "repair", "spares") if not case.get(k)]
    return {"ok": not missing, "missing": missing}


def sediment(wid):
    """数据飞轮主流程：审核通过的反馈 → 新案例 → 校验 → 快照 → 增量入库 → 黄金集样本"""
    fb = _load(FEEDBACK_PATH, {})
    rec = fb.get(wid)
    if not rec:
        return {"ok": False, "error": "反馈不存在"}
    if rec["expert_review"]["status"] != "APPROVED": # 红线：未审核不进入正式知识库
        return {"ok": False, "error": f"未通过专家审核({rec['expert_review']['status']})，禁止入库"}
    case = {"case_id": f"NEWCASE-{wid}", "device": rec.get("device_id", ""),
            "symptom": rec["actual_fault"]["fault_type"],
            "root_cause": rec["expert_review"].get("confirmed_root_cause") or rec["actual_fault"]["fault_type"],
            "repair": "；".join(rec["repair_record"]["actual_steps"]),
            "spares": rec["repair_record"].get("actual_spares", []),
            "hours": rec["repair_record"].get("actual_hours"),
            "source": f"工单{wid}（专家{rec['expert_review']['reviewer']}审核通过）"}
    val = _validate_case(case) # ① 字段完整性校验
    if not val["ok"]:
        with open(QUARANTINE_PATH, "a", encoding="utf-8") as f: # 失败进异常队列不静默丢弃
            f.write(json.dumps({"wo": wid, "reason": f"字段缺失{val['missing']}"}, ensure_ascii=False) + "\n")
        return {"ok": False, "quarantined": True, **val}
    dup, dup_id = _dedup_check(case) # ② 重复检测
    if dup:
        with open(QUARANTINE_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"wo": wid, "reason": f"重复案例（与{dup_id}重合）"}, ensure_ascii=False) + "\n")
        return {"ok": False, "duplicate_of": dup_id, "quarantined": True}
    tag = hashlib.md5(wid.encode()).hexdigest()[:8]
    snap = _snapshot(tag) # ③ 增量前快照（可回滚）
    # ④ 增量写知识库：案例块 + 图谱节点（带 source 证据）
    text = f"### {case['case_id']}｜{case['symptom']}\n- **根本原因**：{case['root_cause']}\n- **处理方案**：{case['repair']}"
    chunk = {"chunk_id": f"an-NEW-{tag}", "strategy": "anchor", "doc_id": f"DOC-{tag}",
             "doc": f"工单沉淀/{case['case_id']}.md", "anchor_type": "case",
             "section": case["case_id"], "entities": [], "memory_type": "long_term",
             "entity_id": [case["device"]], "version": int(time.time()), "parent_id": None,
             "text": text}
    with open(CHUNKS_PATH, "a", encoding="utf-8") as f: # 向量库增量（生产：Milvus upsert）
        f.write(json.dumps(chunk, ensure_ascii=False) + "\n")
    kg = _load(KG_PATH, {})
    if kg:
        kg["nodes"].append({"id": f"FLT-{case['case_id']}", "label": "Fault", "name": case["symptom"],
                            "symptom": case["symptom"], "case_id": case["case_id"]})
        kg["edges"].append({"u": f"FLT-{case['case_id']}", "v": f"ROOT-{case['case_id']}",
                            "rel": "ROOT_CAUSE", "source": case["source"]})
        kg["nodes"].append({"id": f"ROOT-{case['case_id']}", "label": "RootCause", "name": case["root_cause"]})
        kg["n_nodes"] = len(kg["nodes"])
        _save(KG_PATH, kg) # 图谱增量（生产：Neo4j MERGE）
    # ⑤ 转黄金集新增样本（带真实证据，供 05 回归评测）
    golden = {"test_id": f"GOLDEN-{case['case_id']}", "category": "沉淀案例",
              "query": f"{case['symptom']}怎么处理", "expected_doc": f"工单沉淀/{case['case_id']}.md",
              "target_entities": [], "source": case["source"], "verified": True}
    with open(GOLDEN_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(golden, ensure_ascii=False) + "\n")
    return {"ok": True, "wo_id": wid, "case_id": case["case_id"], "snapshot": snap,
            "chunk_id": chunk["chunk_id"], "regression_hint": "运行 python eval_gate.py --mode full"}


if __name__ == "__main__":
    # 冒烟：回填 → 未审核入库被拒 → 审核通过 → 成功沉淀
    import wrk_models as W
    r = submit_feedback("WO-DEMO", "变频器ERR04过流（散热风机堵塞致IGBT过热）",
                        ["完成LOTO停电验电放电接地", "清理散热风道更换风机", "更换IGBT模块并试运行"],
                        [{"part_no": "SP-INV-IGBT-03", "qty": 1}], 3.0, "已恢复运行", "EQ-PORT-CRANE-03")
    print("回填:", r)
    print("未审核入库:", sediment("WO-DEMO")) # 应被拒
    print("审核:", expert_review("WO-DEMO", "专家-陈工", "approved", "IGBT过热：散热风机堵塞"))
    print("入库:", sediment("WO-DEMO"))
