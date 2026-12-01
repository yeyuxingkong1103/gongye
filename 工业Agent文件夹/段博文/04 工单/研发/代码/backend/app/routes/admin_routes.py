"""管理接口：审计、备份恢复、运行总览。"""
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException

from app import database
from app.llm.cache import ResultCache
from app.llm.router import ModelRouter
from app.observability.audit import AuditService
from app.security.auth import authenticate, require
from app.services.backup import BackupService

router = APIRouter(prefix="/api/v1/admin", tags=["管理"])


@router.get("/audit")
def audit_logs(limit: int = 100, username: str = "", action: str = "",
               user: Dict = Depends(require("audit"))) -> Dict:
    """操作审计查询：谁、何时、调用了什么、结果如何（已脱敏）。"""
    rows = AuditService.query(min(limit, 500), username, action)
    if user["role"] != "admin":
        rows = [r for r in rows if r["base"] == user["base"]]
    return {"code": 200, "message": "success", "data": rows}


@router.get("/tokens")
def token_state(user: Dict = Depends(require("admin"))) -> Dict:
    """令牌吊销记录（生命周期审计）。"""
    rows = database.query("SELECT jti,username,revoked_at,expires_at,reason FROM token_blacklist "
                          "ORDER BY revoked_at DESC LIMIT 100")
    return {"code": 200, "message": "success", "data": rows}


@router.post("/backup")
def create_backup(note: str = "", user: Dict = Depends(require("backup"))) -> Dict:
    """立即执行备份。"""
    result = BackupService.create(note)
    AuditService.log(user["sub"], user["role"], user["base"], "BACKUP", "POST",
                     "/api/v1/admin/backup", 200, {"file": result["file"]})
    return {"code": 200, "message": "success", "data": result}


@router.get("/backups")
def list_backups(user: Dict = Depends(require("backup"))) -> Dict:
    """备份列表。"""
    return {"code": 200, "message": "success", "data": BackupService.list()}


@router.post("/restore")
def restore(filename: str, user: Dict = Depends(require("backup"))) -> Dict:
    """从备份恢复（恢复后自动重建表结构）。"""
    result = BackupService.restore(filename)
    if result.get("status") != "OK":
        raise HTTPException(status_code=400, detail=result.get("reason", "恢复失败"))
    AuditService.log(user["sub"], user["role"], user["base"], "RESTORE", "POST",
                     "/api/v1/admin/restore", 200, {"file": filename})
    return {"code": 200, "message": "success", "data": result}


@router.get("/overview")
def admin_overview(user: Dict = Depends(require("admin"))) -> Dict:
    """运行总览：数据量、成本、缓存、工单、审计。"""
    counts = database.table_counts()
    orders = database.query("SELECT status, COUNT(1) AS c FROM work_orders GROUP BY status")
    routes = database.query("SELECT route, COUNT(1) AS c FROM diagnoses GROUP BY route")
    return {"code": 200, "message": "success", "data": {
        "counts": counts, "cost": ModelRouter.summary(), "cache": ResultCache().stats(),
        "workorders": orders, "diagnosis_routes": routes, "audit": AuditService.summary(),
        "bases": database.query("SELECT base, COUNT(1) AS devices FROM devices GROUP BY base"),
    }}
