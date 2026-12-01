# -*- coding: utf-8 -*-
"""坏例治理：P0-P3 分级、6 类归因、SLA 与统计。"""
LEVELS = {"P0": {"sla_h": 24, "block_release": True}, "P1": {"sla_h": 72, "block_release": True},
          "P2": {"sla_h": 168, "block_release": False}, "P3": {"sla_h": 720, "block_release": False}}
CATEGORIES = ["检索", "分块", "路由", "生成", "工具", "安全"]

SAMPLES = [
    {"id": "BC-001", "level": "P1", "category": "安全", "cause": "安全条款跨块", "status": "已修复", "owner": "检索组"},
    {"id": "BC-002", "level": "P2", "category": "分块", "cause": "跨章节数值未聚合", "status": "处理中", "owner": "知识组"},
    {"id": "BC-003", "level": "P2", "category": "分块", "cause": "表头缺失", "status": "已修复", "owner": "知识组"},
    {"id": "BC-004", "level": "P3", "category": "检索", "cause": "同义表述未覆盖", "status": "已关闭", "owner": "检索组"},
    {"id": "BC-005", "level": "P2", "category": "检索", "cause": "重排超时降级", "status": "已修复", "owner": "平台组"},
    {"id": "BC-006", "level": "P3", "category": "生成", "cause": "回答偏长", "status": "已关闭", "owner": "算法组"},
]


def classify(reason):
    if "安全" in reason or "LOTO" in reason:
        return "安全"
    if "块" in reason or "表头" in reason:
        return "分块"
    if "路由" in reason:
        return "路由"
    if "超时" in reason:
        return "工具"
    if "同义" in reason or "检索" in reason:
        return "检索"
    return "生成"


def add(case_id, level, reason, owner="待分配"):
    item = {"id": case_id, "level": level, "category": classify(reason), "cause": reason,
            "status": "待处理", "owner": owner, "sla_h": LEVELS[level]["sla_h"]}
    SAMPLES.append(item)
    return item


def stats(samples=None):
    samples = samples or SAMPLES
    by_level, by_cat = {}, {}
    for s in samples:
        by_level[s["level"]] = by_level.get(s["level"], 0) + 1
        by_cat[s["category"]] = by_cat.get(s["category"], 0) + 1
    fixed = len([s for s in samples if s["status"] in ("已修复", "已关闭")])
    return {"total": len(samples), "by_level": by_level, "by_category": by_cat,
            "fixed": fixed, "fix_rate": round(fixed / max(1, len(samples)) * 100, 1),
            "p0_p1_block": len([s for s in samples if s["level"] in ("P0", "P1") and s["status"] not in ("已修复", "已关闭")])}
