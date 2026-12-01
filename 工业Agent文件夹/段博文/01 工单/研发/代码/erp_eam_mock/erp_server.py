"""ERP 备件服务（FastAPI Mock）。

契约：
- GET  /api/erp/v1/spare/stock?part_no=&site_id=   备件库存与跨仓查询
- POST /api/erp/v1/spare/transfer_draft           跨仓调拨申请草稿
- GET  /api/erp/v1/spare/list                     备件列表页（JSON）
- GET  /                                          中文库存看板（截图用）

红线：local_stock <= safety_stock → is_shortage=true，上层据此写 spare_shortage_warning。
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from scada_connector.config import ErpConfig

app = FastAPI(title="ERP 备件服务", version="1.0.0")

# 进程内数据：启动时一次性载入 JSON，调拨草稿号自增
_SPARES: Dict[str, Dict[str, Any]] = {}
_DRAFTS: List[Dict[str, Any]] = []
_DRAFT_SEQ = 0


def _load() -> None:
    """加载备件表（进程启动后只读一次）。"""
    if _SPARES:
        return
    raw = json.loads(ErpConfig.STOCK_PATH.read_text(encoding="utf-8"))
    for item in raw["spares"]:
        _SPARES[item["part_no"]] = item


def _decorate(item: Dict[str, Any], site_id: str) -> Dict[str, Any]:
    """按契约字段组装返回体，并追加 is_shortage 判定结果。"""
    shortage = item["local_stock"] <= item["safety_stock"]
    return {
        "part_no": item["part_no"],
        "name": item["part_name"],
        "part_name": item["part_name"],
        "model": item["model"],
        "brand": item["brand"],
        "unit": item["unit"],
        "local_stock": item["local_stock"],
        "safety_stock": item["safety_stock"],
        "is_shortage": shortage,
        "stock_status": "SHORTAGE" if shortage else "INSTOCK",
        "bin_location": item["bin_location"],
        "abc": item["abc"],
        "purchase_days": item["purchase_days"],
        "site_id": site_id or ErpConfig.SITE_ID,
        "cross_warehouse": item.get("cross_warehouse", []),
    }


class TransferDraftBody(BaseModel):
    """调拨草稿请求体。"""

    part_no: str
    from_site: str
    to_site: str
    quantity: int = 1


@app.get("/api/erp/v1/spare/stock")
def spare_stock(part_no: Optional[str] = Query(None), site_id: Optional[str] = Query(None)) -> Any:
    """备件库存查询：给 part_no 返回单条，否则返回全部（供批量核验）。"""
    _load()
    if part_no:
        item = _SPARES.get(part_no)
        if item is None:
            raise HTTPException(status_code=404, detail="Part not found")
        return _decorate(item, site_id or ErpConfig.SITE_ID)
    items = [_decorate(i, site_id or ErpConfig.SITE_ID) for i in _SPARES.values()]
    return {"site_id": site_id or ErpConfig.SITE_ID, "count": len(items), "items": items}


@app.post("/api/erp/v1/spare/transfer_draft")
def transfer_draft(body: TransferDraftBody) -> Dict[str, Any]:
    """生成跨仓调拨草稿：号段 TR-YYYY-MMDD-NNN，状态 DRAFT。"""
    global _DRAFT_SEQ
    _load()
    item = _SPARES.get(body.part_no)
    if item is None:
        raise HTTPException(status_code=404, detail="Part not found")
    # 从跨仓信息中匹配源仓库存与 ETA；未配置则给保守估期
    eta = 3.0
    for wh in item.get("cross_warehouse", []):
        if wh["site"] == body.from_site:
            eta = wh["eta_days"]
            break
    _DRAFT_SEQ += 1
    draft = {
        # 草稿号段按工单设计基准日固定，便于与 EAM 工单号逐条比对
        "draft_no": f"TR-2025-1127-{_DRAFT_SEQ:03d}",
        "status": "DRAFT",
        "part_no": body.part_no,
        "part_name": item["part_name"],
        "from_site": body.from_site,
        "to_site": body.to_site,
        "quantity": body.quantity,
        "eta_days": eta,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
    }
    _DRAFTS.append(draft)
    return draft


@app.get("/api/erp/v1/spare/list")
def spare_list() -> Dict[str, Any]:
    """备件列表：含缺件统计，供调度台快速定位风险件。"""
    _load()
    rows = [_decorate(i, ErpConfig.SITE_ID) for i in _SPARES.values()]
    shortage = [r["part_no"] for r in rows if r["is_shortage"]]
    return {
        "total": len(rows),
        "shortage_count": len(shortage),
        "shortage_parts": shortage,
        "drafts": _DRAFTS,
        "items": rows,
    }


@app.get("/health")
def health() -> JSONResponse:
    """健康检查。"""
    return JSONResponse({"status": "UP", "service": "erp", "spares": len(_SPARES)})


def _render_table() -> str:
    """服务端渲染备件表格行，缺件行红色标记。"""
    _load()
    rows = []
    for item in _SPARES.values():
        d = _decorate(item, ErpConfig.SITE_ID)
        cls = "bad" if d["is_shortage"] else "ok"
        status = "缺件预警" if d["is_shortage"] else "正常"
        wh = "、".join(f"{w['site']}:{w['stock']}件/{w['eta_days']}天" for w in d["cross_warehouse"]) or "—"
        rows.append(
            "<tr><td class='mono'>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td class='num'>%s %s</td><td class='num'>%s</td><td class='%s'>%s</td>"
            "<td class='mono'>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (
                d["part_no"], d["part_name"], d["model"], d["brand"],
                d["local_stock"], d["unit"], d["safety_stock"], cls, status,
                d["bin_location"], d["abc"], d["purchase_days"], wh,
            )
        )
    return "\n".join(rows)


ERP_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>ERP 备件库存看板</title>
<style>
 body{margin:0;background:#f5f7fa;color:#1f2933;font-family:"Microsoft YaHei",Arial,sans-serif}
 header{background:linear-gradient(90deg,#123a5e,#1f6feb);color:#fff;padding:20px 30px}
 h1{margin:0;font-size:21px} .sub{font-size:12px;opacity:.85;margin-top:6px}
 .cards{display:flex;gap:14px;padding:18px 30px 4px}
 .card{flex:1;background:#fff;border-radius:8px;padding:14px 18px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
 .card .k{font-size:12px;color:#7b8794} .card .v{font-size:24px;font-weight:bold;margin-top:4px}
 .card.warn .v{color:#d7263d}
 main{padding:10px 30px 30px}
 table{border-collapse:collapse;width:100%;background:#fff;font-size:12.5px;box-shadow:0 1px 3px rgba(0,0,0,.06)}
 th{background:#eef2f7;padding:9px 8px;text-align:left;color:#52606d}
 td{padding:8px;border-top:1px solid #eef2f7}
 .mono{font-family:Consolas,monospace;color:#1f6feb}
 .num{text-align:right;font-variant-numeric:tabular-nums}
 .bad{color:#d7263d;font-weight:bold} .ok{color:#1a7f37}
 footer{padding:8px 30px 20px;color:#7b8794;font-size:12px}
</style></head><body>
<header><h1>ERP 备件库存看板 · East_China</h1>
<div class="sub">数据源：备件安全库存表（27 项）+ 工单示例物料 2 项 · 判定规则 local_stock ≤ safety_stock 即缺件预警</div></header>
<div class="cards">__CARDS__</div>
<main><table><thead><tr><th>备件编码</th><th>名称</th><th>型号规格</th><th>品牌</th>
<th>当前库存</th><th>安全线</th><th>状态</th><th>库位</th><th>ABC</th><th>采购周期(天)</th><th>跨仓</th></tr></thead>
<tbody>__ROWS__</tbody></table></main>
<footer>跨仓站点：South_China（华南）、Southwest_China（西南）· 调拨草稿接口 POST /api/erp/v1/spare/transfer_draft</footer>
</body></html>"""


@app.get("/", response_class=HTMLResponse)
def dashboard() -> str:
    """中文备件看板：库存总量、缺件数、调拨草稿数 + 明细表。"""
    _load()
    total = len(_SPARES)
    short = sum(1 for i in _SPARES.values() if i["local_stock"] <= i["safety_stock"])
    cards = (
        f"<div class='card'><div class='k'>备件种类</div><div class='v'>{total}</div></div>"
        f"<div class='card warn'><div class='k'>缺件预警（≤安全线）</div><div class='v'>{short}</div></div>"
        f"<div class='card'><div class='k'>调拨草稿</div><div class='v'>{len(_DRAFTS)}</div></div>"
        f"<div class='card'><div class='k'>在库总量（件）</div>"
        f"<div class='v'>{sum(i['local_stock'] for i in _SPARES.values())}</div></div>"
    )
    return ERP_HTML.replace("__CARDS__", cards).replace("__ROWS__", _render_table())


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=ErpConfig.HOST, port=ErpConfig.PORT, log_level="info")
