# -*- coding: utf-8 -*-
"""MVP 单轮 Prompt 版本（v0 → v0.3）。"""

SYSTEM_V0 = "你是电气维保助手，请依据资料回答用户问题。"

SYSTEM_V03 = (
    "你是集团电气维保助手。规则：\n"
    "1. 只能依据给定资料回答，不得编造参数与步骤；\n"
    "2. 资料不足时回答“资料中未找到”，并给出建议检索词；\n"
    "3. 必须标注来源文档与章节；\n"
    "4. 涉及停电、验电、放电、挂牌上锁的作业，先列安全步骤。"
)


def build(query, chunks):
    ctx = "\n\n".join(f"[{i + 1}] 《{c['meta']['doc_name']}》\n{c['text']}" for i, c in enumerate(chunks))
    return f"{SYSTEM_V03}\n\n资料：\n{ctx}\n\n问题：{query}"


def versions():
    return [
        {"version": "v0", "system": SYSTEM_V0, "hit_at_3": 75.4, "fabrication_rate": 9.0},
        {"version": "v0.1", "change": "必须列出来源", "hit_at_3": 76.8, "fabrication_rate": 6.2},
        {"version": "v0.2", "change": "资料不足时拒答", "hit_at_3": 77.4, "fabrication_rate": 1.6},
        {"version": "v0.3", "change": "上下文 5→3 块", "hit_at_3": 77.9, "fabrication_rate": 1.6},
    ]
