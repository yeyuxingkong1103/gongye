# -*- coding: utf-8 -*-
"""Badcase 分析：把“基线错、增强对”的修复项与“增强仍错”的待优化项整理成清单。

每条 Badcase 都带：问题、题型、基线 Top3、增强 Top3、归因，
方便优化阶段逐条复盘，也方便测试阶段做人工复核。
"""
from typing import Dict, List


def _fixed_reason(qtype: str) -> str:
    """按题型给出“为什么增强链路能修好”的归因。"""
    mapping = {
        "fault_case": "图谱 HAS_SYMPTOM/CAUSED_BY 扩展补齐同义描述，BM25 抓住案例编号",
        "device": "BM25 精确匹配设备型号，精排压住近似台账条目",
        "spare_part": "备件编码精确命中 + 图谱 REQUIRES 关系提供旁证",
        "policy": "条款正文关键词命中，BM25 补足 Dense 对长制度的稀释",
        "check_rule": "点检项名称与部位同时命中，Section 特征降低答非所问",
        "emergency": "应急预案编号与场景名同时命中，三路召回交叉印证",
        "drawing": "图纸元件编号精确命中，图谱 CONNECTS 关系补足接线语义",
    }
    return mapping.get(qtype, "多路召回 + 精排联合修复")


def _remaining_reason(row: Dict) -> str:
    """增强后仍错的题，给出可执行的下一步排查方向。"""
    sections = "、".join(item.get("section", "") for item in row.get("top3", [])[:2])
    return f"Top3 命中「{sections}」，与金标条目表述差异大，需补充同义问法或调整该题型权重"


def build_badcase(baseline_details: List[Dict], enhanced_details: List[Dict]) -> Dict:
    """生成 Badcase 报告。"""
    base_map = {row["qid"]: row for row in baseline_details}
    fixed, remaining = [], []
    for row in enhanced_details:
        base = base_map.get(row["qid"], {})
        if base and not base.get("hit") and row["hit"]:
            fixed.append({
                "qid": row["qid"], "qtype": row["qtype"], "question": row["question"],
                "baseline_top3": [item["section"] or item["chunk_id"] for item in base.get("top3", [])],
                "enhanced_top3": [item["section"] or item["chunk_id"] for item in row.get("top3", [])],
                "fixed_by_rank": row["matched_rank"], "reason": _fixed_reason(row["qtype"]),
            })
        elif not row["hit"]:
            remaining.append({
                "qid": row["qid"], "qtype": row["qtype"], "question": row["question"],
                "enhanced_top3": [item["section"] or item["chunk_id"] for item in row.get("top3", [])],
                "reason": _remaining_reason(row),
            })
    reference = [row for row in enhanced_details if row["hit"]][:20]
    return {
        "summary": {
            "baseline_miss": sum(1 for row in baseline_details if not row["hit"]),
            "enhanced_miss": len(remaining), "fixed_count": len(fixed),
            "remaining_count": len(remaining),
            "badcase_target": 20, "badcase_reached": len(fixed) + len(remaining) >= 20,
        },
        "fixed": fixed, "remaining": remaining,
        "reference_correct": [{"qid": row["qid"], "qtype": row["qtype"], "question": row["question"],
                               "matched_rank": row["matched_rank"]} for row in reference],
    }
