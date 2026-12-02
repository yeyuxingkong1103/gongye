"""生产网络拓扑、接口安全、超时/重试/熔断、Webhook 幂等与日志脱敏配置。

红线：数据不出内网；未经授权不得把生产数据发往任何外部模型 API。
SCADA/ERP/EAM 本机无真实环境（无 Java/Maven），配置均为方案值，Mock 集成不得认定为真实生产集成。
"""
from __future__ import annotations

import re

ZONES = [
    {
        "name": "Agent服务区",
        "cidr": "10.10.0.0/24",
        "services": ["fastapi", "langgraph", "vllm", "nginx"],
        "ingress": "仅 nginx 8443 对外（企业内网/VPN），其余服务不暴露宿主机端口",
    },
    {
        "name": "数据库区",
        "cidr": "10.10.1.0/24",
        "services": ["chromadb", "neo4j", "redis", "mysql"],
        "ingress": "internal 网络，禁止直接出网；仅 Agent 服务区可按最小权限访问",
    },
    {
        "name": "业务系统接入区",
        "cidr": "10.10.2.0/24",
        "services": ["SCADA网关(Mock)", "ERP网关(Mock)", "EAM网关(Mock)"],
        "ingress": "白名单 IP + mTLS；只允许 Agent 服务区发起出站调用",
    },
]

SCADA_WHITELIST = {
    "source_cidrs": ["10.10.0.11/32", "10.10.0.12/32", "10.20.1.0/24"],
    "allowed_endpoints": [
        "GET /api/point_value/getValue/{xid}",
        "GET /api/events/search",
    ],
    "method_whitelist": ["GET"],
    "note": "真实 SCADA 地址/凭证以客户授权与接口文档为准；本机无 Java 未部署 Scada-LTS，标 MOCK",
    "data_status": "MOCK",
}

ERP_EAM_PERMISSIONS = {
    "ERP": {
        "grant": ["GET /api/inventory/query"],
        "params": ["part_no", "site_id"],
        "principle": "最小权限，只读库存；禁止写入/扣减库存（未授权不得扣库存）",
        "data_status": "MOCK",
    },
    "EAM": {
        "grant": ["POST /api/eam/v1/workorder/create_and_dispatch", "GET /api/eam/v1/workorder/{id}"],
        "principle": "仅授权派工角色可调用；低置信度<0.75须转人工复核后派工",
        "data_status": "MOCK",
    },
}

HTTPS_TLS = {
    "termination": "nginx 443，TLSv1.2/TLSv1.3，HSTS max-age=31536000",
    "internal": "服务间 mTLS（可选，内网 bridge + 网络隔离为基线）",
    "cert_rotation_days": 90,
    "status": "方案配置，证书由企业内网 CA 签发；本机未部署 HTTPS，未实测",
}

TOKEN_LIFECYCLE = {
    "issue": {"ttl_seconds": 3600, "claims": ["sub", "roles", "site_id", "device_scope"]},
    "rotate": {"interval_days": 7, "refresh_token_ttl_days": 30},
    "revoke": {"mode": "Redis 黑名单 jti，立即生效", "audit": "写入审计日志"},
    "least_privilege": "角色：技师/设备主管/专家/管理员；按 site_id + device_scope 隔离",
    "status": "方案配置，未接企业 IAM，未实测",
}

RESILIENCE = {
    # 与 common/config.py 对齐的阈值；生产可经环境变量覆盖，均为方案值
    "SCADA": {"timeout_s": 5, "retry": 2, "backoff_ms": 200, "circuit_breaker": {"error_threshold": 5, "window_s": 60, "open_s": 30}},
    "ERP": {"timeout_s": 8, "retry": 2, "backoff_ms": 300, "circuit_breaker": {"error_threshold": 5, "window_s": 60, "open_s": 30}},
    "EAM": {"timeout_s": 8, "retry": 1, "backoff_ms": 300, "circuit_breaker": {"error_threshold": 3, "window_s": 60, "open_s": 60}},
    "vLLM": {"timeout_s": 60, "retry": 1, "circuit_breaker": {"error_threshold": 3, "window_s": 60, "open_s": 60}},
    "degradation": {
        "SCADA不可用": "返回最近一次带 stale 标记的测点值并提示『实时数据暂不可用』，禁止据此自动生成维修步骤",
        "ERP超时": "允许技师手工录入备件号，工单标记『库存未核验』，恢复后异步补查",
        "EAM故障": "工单落本地 outbox 表，恢复后补派并记录补偿日志",
        "vLLM重启": "边缘 7B/14B 仅回答缓存与简单查询，复杂诊断排队等待中心恢复",
    },
    "status": "阈值可配置，降级演练未实测（无真实 SCADA/ERP/EAM 环境）",
}

WEBHOOK = {
    "event": "EAM 工单状态变更",
    "dedup_key": "eam:webhook:{event_id}",
    "mechanism": "Redis SETNX，TTL 86400s；重复事件直接返回 200 并记 duplicate=true",
    "signature": "HMAC-SHA256(x-event-id + raw_body, webhook_secret) 校验",
    "replay": "失败写入重试队列，最多 3 次，指数退避",
    "status": "方案配置，未接真实 EAM，未实测",
}

LOG_MASK_PATTERNS = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._-]{8,}"), r"\1<TOKEN_MASKED>"),
    (re.compile(r"(\"?(?:token|password|api_key|secret)\"?\s*[:=]\s*\"?)[^\",\s}]+", re.I), r"\1<MASKED>"),
    (re.compile(r"\b1[3-9]\d{9}\b"), "<PHONE_MASKED>"),
    (re.compile(r"\b\d{17}[\dXx]\b"), "<ID_MASKED>"),
]

CALL_LOG = {
    "fields": ["ts", "actor", "site_id", "system", "method", "path", "status", "latency_ms", "trace_id"],
    "retention_days": 180,
    "storage": "MySQL audit_log 表 + 文件归档；写日志前执行脱敏",
    "cross_base": "按 site_id 分区隔离；跨基地访问需显式授权且单独审计",
    "status": "方案配置，未接生产审计系统，未实测",
}


def mask_log(text: str) -> str:
    """真实执行脱敏，供测试与示例调用。"""
    out = text
    for pattern, repl in LOG_MASK_PATTERNS:
        out = pattern.sub(repl, out)
    return out


def build_all() -> dict:
    return {
        "zones": ZONES,
        "scada_whitelist": SCADA_WHITELIST,
        "erp_eam_permissions": ERP_EAM_PERMISSIONS,
        "https_tls": HTTPS_TLS,
        "token_lifecycle": TOKEN_LIFECYCLE,
        "resilience": RESILIENCE,
        "webhook": WEBHOOK,
        "call_log": CALL_LOG,
        "masking_demo": {
            "raw": "Authorization: Bearer abcdef1234567890 token=sk-abcdefgh phone=13800138000",
            "masked": mask_log("Authorization: Bearer abcdef1234567890 token=sk-abcdefgh phone=13800138000"),
        },
        "red_lines": [
            "数据不出内网：生产故障数据/测点/知识库不得发往外部模型 API",
            "未授权不得调用外部 API、不得派工、不得扣减库存",
            "SCADA/ERP/EAM 无真实环境，全部标 MOCK，不得认定为真实生产集成",
        ],
        "measurement_status": "方案配置；无真实环境，未实测",
    }
