# -*- coding: utf-8 -*-
"""架构规格与容量估算。"""
from math import ceil

LAYERS = {
    "用户与场景层": ["维修工移动作业", "工程师诊断台", "班组看板", "安全员审核", "管理员后台"],
    "接入与集成层": ["SCADA/MQTT", "ERP REST", "EAM REST", "MES Kafka", "统一网关与审计"],
    "知识资产层": ["制度与红线", "50 个故障案例", "点检标准", "备件台账", "应急演练"],
    "智能诊断层": ["意图路由", "混合检索", "知识图谱", "证据融合", "置信度评估"],
    "业务闭环层": ["诊断会话", "工单生成", "派工回执", "专家审核", "知识沉淀"],
    "安全与运维层": ["LOTO 红线", "RBAC 权限", "全链路 Trace", "质量门禁", "灰度回滚"],
}


def capacity_plan(assets=312, daily_sessions=214, growth=0.35, years=3):
    peak = ceil(daily_sessions * (1 + growth) ** years / 86400 * 6)
    return {
        "assets_now": assets,
        "assets_3y": ceil(assets * (1 + growth)),
        "daily_sessions_now": daily_sessions,
        "daily_sessions_3y": ceil(daily_sessions * (1 + growth) ** years),
        "peak_qps": round(peak, 2),
        "storage_gb_3y": round((assets * 8640 * 4 * 365 * 3) / 1e9, 1),
        "gpu": "单卡 24GB（AWQ-INT4 7.2GB，留 3 倍余量）",
        "deploy_modes": ["单机 Docker Compose（试点）", "双机主备（产线）", "K8s 多副本（集团）"],
    }
