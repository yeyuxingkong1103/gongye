# -*- coding: utf-8 -*-
"""FastAPI 服务：把知识工程产物以只读 API 暴露给演示控制台。"""
import json
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .. import config
from ..graph import LocalGraph
from ..models import GraphEdge, GraphNode
from ..utils import read_json, read_jsonl

app = FastAPI(title="工业多模态知识工程平台", version="0.1.0")
WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def _load_items() -> List[Dict]:
    """读取知识条目。"""
    return read_jsonl(config.QUALITY_DIR / "knowledge_items.jsonl")


def _load_graph() -> LocalGraph:
    """从导出文件恢复本地图谱。"""
    data = read_json(config.GRAPH_DIR / "graph.json", {"nodes": [], "edges": []})
    return LocalGraph([GraphNode(**n) for n in data["nodes"]],
                      [GraphEdge(**e) for e in data["edges"]])


@app.get("/api/health")
def health() -> Dict[str, str]:
    """健康检查。"""
    return {"status": "ok", "service": "kb-engine-03-1"}


@app.get("/api/overview")
def overview() -> Dict[str, Any]:
    """总览指标：资产、条目、切块、命中率、图谱、质量。"""
    inv = read_json(config.QUALITY_DIR / "asset_inventory.json", {})
    run = read_json(config.QUALITY_DIR / "run_summary.json", {})
    hit3 = read_json(config.QUALITY_DIR / "hit3_compare.json", {})
    quality = read_json(config.QUALITY_DIR / "quality_report.json", {})
    return {
        "inventory": inv.get("statistics", {}),
        "run": run,
        "hit3": {k: v.get("hit_rate") for k, v in hit3.get("results", {}).items()},
        "embedding": hit3.get("embedding", {}),
        "quality": {c["check"]: c["passed"] for c in quality.get("checks", [])},
        "quality_passed": quality.get("passed", False),
    }


@app.get("/api/assets")
def assets() -> List[Dict]:
    """资产台账（可按分类/格式过滤由前端完成）。"""
    return read_json(config.QUALITY_DIR / "asset_inventory.json", {}).get("assets", [])


@app.get("/api/items")
def items(item_type: str = Query(default=""), limit: int = 50) -> List[Dict]:
    """知识条目列表。"""
    rows = _load_items()
    if item_type:
        rows = [r for r in rows if r["item_type"] == item_type]
    return rows[:limit]


@app.get("/api/items/{item_id}")
def item_detail(item_id: str) -> Dict:
    """单条知识条目详情（含证据）。"""
    for row in _load_items():
        if row["item_id"] == item_id:
            return row
    raise HTTPException(status_code=404, detail="条目不存在")


@app.get("/api/drawings")
def drawings() -> List[Dict]:
    """图纸识别结果：元件、连线与置信度。"""
    return read_json(config.PARSED_DIR / "drawings.json", [])


@app.get("/api/chunks")
def chunks(strategy: str = "parent_child", limit: int = 20) -> Dict:
    """切块样例与统计，用于三方案对比展示。"""
    path = config.INDEX_DIR / strategy / "chunks.jsonl"
    if not path.exists():
        raise HTTPException(status_code=404, detail="切块快照不存在")
    rows = read_jsonl(path)
    manifest = read_json(config.INDEX_DIR / strategy / "manifest.json", {})
    return {"manifest": manifest, "samples": rows[:limit]}


@app.get("/api/hit3")
def hit3() -> Dict:
    """三方案 Hit@3 对比与逐题明细。"""
    return read_json(config.QUALITY_DIR / "hit3_compare.json", {})


@app.get("/api/graph")
def graph(entity: str = Query(default=""), hops: int = 2) -> Dict:
    """图谱邻域查询；不传实体时返回整体统计。"""
    builder = _load_graph()
    stats = read_json(config.GRAPH_DIR / "graph_stats.json", {})
    if not entity:
        return {"stats": stats, "paths": []}
    result = builder.fault_paths([entity], max_hops=hops)
    return {"stats": stats, "seed_count": result["seed_count"], "paths": result["paths"]}


@app.get("/api/review")
def review() -> Dict:
    """复核队列与处理结论。"""
    return {"queue": read_json(config.QUALITY_DIR / "review_queue.json", []),
            "decisions": read_json(config.QUALITY_DIR / "review_decisions.json", [])}


@app.get("/api/quality")
def quality() -> Dict:
    """质量报告与版本清单。"""
    return {"report": read_json(config.QUALITY_DIR / "quality_report.json", {}),
            "manifest": read_json(config.QUALITY_DIR / "manifest.json", {})}


@app.get("/api/golden")
def golden(limit: int = 20) -> List[Dict]:
    """Golden Test Set 示例。"""
    return read_json(config.QUALITY_DIR / "golden_set.json", [])[:limit]


@app.post("/api/run")
def rerun() -> Dict:
    """重新执行全量流水线（演示用，同步执行约 10 秒）。"""
    from ..pipeline import KnowledgePipeline
    return KnowledgePipeline().run()


@app.get("/")
def index():
    """返回演示控制台首页。"""
    return FileResponse(WEB_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
