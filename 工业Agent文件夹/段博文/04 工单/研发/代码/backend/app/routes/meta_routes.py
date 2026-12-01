"""元数据、健康检查、监控总览与 Prometheus 指标。"""
from typing import Dict

from fastapi import APIRouter, Depends, Response

from app import config, database
from app.knowledge.kb_loader import KnowledgeService
from app.llm.cache import ResultCache
from app.llm.client import LocalLLMClient
from app.llm.router import ModelRouter
from app.observability import metrics, tracer
from app.security.auth import authenticate
from app.security.guard import SafetyGuard
from app.tools.eam import EamClient
from app.tools.erp import ErpClient
from app.tools.scada import ScadaClient

router = APIRouter(tags=["元数据"])

DEMO_ACCOUNTS = [
    {"username": "admin", "password": "admin123", "role": "管理员", "base": "华东基地"},
    {"username": "engineer01", "password": "eng123", "role": "设备工程师", "base": "华东基地"},
    {"username": "expert01", "password": "exp123", "role": "专家", "base": "华东基地"},
    {"username": "tech01", "password": "tech123", "role": "维修技师", "base": "华东基地"},
    {"username": "tech02", "password": "tech123", "role": "维修技师", "base": "华南基地"},
    {"username": "tech03", "password": "tech123", "role": "维修技师", "base": "西南基地"},
]


@router.get("/health")
def health() -> Dict:
    """存活与依赖健康检查（启动脚本、K8s/Docker healthcheck、压测探活）。"""
    checks = {
        "database": {"ok": True, "path": str(config.DB_PATH)},
        "knowledge": {"ok": True, **KnowledgeService.get().vector_store.stats()},
        "llm": LocalLLMClient().health(),
        "scada": ScadaClient().health(),
        "erp": {"mode": config.ERP_MODE, "reachable": True},
        "eam": EamClient().health(),
        "cache": ResultCache().stats(),
    }
    ok = all(v.get("ok", True) and v.get("reachable", True) for v in checks.values())
    return {"status": "UP" if ok else "DEGRADED", "version": config.APP_VERSION,
            "deploy_mode": config.DEPLOY_MODE, "checks": checks,
            "mock_flags": {"scada": config.SCADA_MODE, "erp": config.ERP_MODE, "eam": config.EAM_MODE,
                           "llm": config.LLM_MODE}}


@router.get("/api/v1/meta")
def meta() -> Dict:
    """前端初始化：基地、能力、演示账号、红线、模型与检索配置。"""
    return {"code": 200, "message": "success", "data": {
        "app": {"name": config.APP_NAME, "version": config.APP_VERSION, "deploy_mode": config.DEPLOY_MODE},
        "bases": config.BASES, "demo_accounts": DEMO_ACCOUNTS,
        "redlines": SafetyGuard.redline_summary(),
        "models": {"center": config.CENTER_MODEL, "edge": config.EDGE_MODEL,
                   "center_quant": config.CENTER_QUANT, "edge_quant": config.EDGE_QUANT,
                   "context_window": config.LLM_CONTEXT_WINDOW, "max_tokens": config.LLM_MAX_TOKENS,
                   "mode": config.LLM_MODE},
        "retrieval": {"profile": config.RETRIEVAL_PROFILE, "top_k": config.TOP_K,
                      "backend": KnowledgeService.get().vector_store.backend},
        "knowledge": KnowledgeService.get().stats(),
        "mock_flags": {"scada": "MOCK" if config.SCADA_MODE != "live" else "LIVE",
                       "erp": "ERP-MOCK" if config.ERP_MODE != "live" else "ERP-LIVE",
                       "eam": "EAM-MOCK" if config.EAM_MODE != "live" else "EAM-LIVE"},
        "capabilities": ["语音提报", "拍照上传", "设备编号识别", "工单追踪", "备件查询",
                         "安全警告", "专家审核", "离线缓存", "多基地权限隔离", "全链路Trace"],
    }}


@router.get("/metrics")
def prometheus_metrics() -> Response:
    """Prometheus 抓取端点。"""
    return Response(content=metrics.render(), media_type=metrics.content_type())


@router.get("/api/v1/model/health")
def model_health(user: Dict = Depends(authenticate)) -> Dict:
    """中心/边缘模型服务健康与配置。"""
    return {"code": 200, "message": "success", "data": {
        "center": {"model": config.CENTER_MODEL, "quant": config.CENTER_QUANT,
                   "url": config.VLLM_BASE_URL, "health": LocalLLMClient().health()},
        "edge": {"model": config.EDGE_MODEL, "quant": config.EDGE_QUANT,
                 "strategy": "短问题/常识问答走边缘，复杂故障走中心；边缘不可用回退中心"},
    }}


@router.get("/api/v1/monitor/overview")
def monitor_overview(user: Dict = Depends(authenticate)) -> Dict:
    """监控面板数据：请求、诊断、工单、成本、缓存、安全拦截、最近 Trace。"""
    diagnoses = database.query_one(
        "SELECT COUNT(1) AS total, COALESCE(AVG(confidence),0) AS avg_conf FROM diagnoses")
    by_route = database.query("SELECT route, COUNT(1) AS c FROM diagnoses GROUP BY route")
    orders = database.query("SELECT status, COUNT(1) AS c FROM work_orders GROUP BY status")
    safety = database.query_one("SELECT COUNT(1) AS c FROM audit_logs WHERE action='DIAGNOSE'")
    recent = tracer.search_traces(limit=8)
    return {"code": 200, "message": "success", "data": {
        "diagnoses": diagnoses, "routes": by_route, "workorders": orders,
        "cost": ModelRouter.summary(), "cache": ResultCache().stats(),
        "audit_diagnose": int(safety["c"]) if safety else 0,
        "recent_traces": recent,
        "redlines": SafetyGuard.redline_summary(),
        "mock_flags": {"scada": config.SCADA_MODE, "eam": config.EAM_MODE, "llm": config.LLM_MODE},
    }}
