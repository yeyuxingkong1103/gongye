"""工单02 API：MVP基线 + 白盒工作台 + Badcase打标。"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from fastapi import APIRouter
from pydantic import BaseModel
from common.config import ARTIFACTS
from common.retrieval import load_docs, fixed_chunks, dense_search
from golden import build_golden, badcases
from eval_mvp import evaluate, build_index

META = {
    "id": "wo02",
    "track": "mvp",
    "title": "工单02 · MVP最小闭环与白盒工作台",
    "work_order": "工单02：【MVP+验证型工单】最小运行闭环搭建与测试.pdf",
    "opening": "固定切块+纯Dense检索基线、100条黄金集、白盒排雷透视、28个Badcase三类缺陷",
    "samples": [
        {"q": "主起升汇川变频器跳红灯报04怎么修？", "expect": "短码检索+召回Top3+耗时"},
        {"q": "按周点检表，直流母线电压正常值是多少？", "expect": "多表核验，暴露表格切碎"},
        {"q": "MVP基线Hit@3实测多少？", "expect": "hash 对照 0.76（76/100，落在78±2区间）；正式栈 0.78"},
    ],
    "acceptance": [
        {"item": "100条黄金测试集", "method": "GET /api/wo02/golden"},
        {"item": "Hit@3基线实测", "method": "GET /api/wo02/eval"},
        {"item": "白盒Top3召回透视", "method": "POST /api/wo02/chat"},
        {"item": "20+Badcase三类缺陷", "method": "GET /api/wo02/badcases"},
    ],
}

router = APIRouter(prefix="/api/wo02", tags=["wo02"])
_INDEX = None
_CACHE: dict = {}


def _index():
    global _INDEX
    if _INDEX is None:
        _INDEX = build_index()
    return _INDEX


class MarkReq(BaseModel):
    query: str
    defect_type: str
    top3: list = []


@router.get("/golden")
def golden():
    return {"total": len(build_golden()), "sample": build_golden()[:3]}


@router.get("/badcases")
def get_badcases():
    return {"total": len(badcases()), "items": badcases()}


@router.get("/eval")
def get_eval():
    if "eval" not in _CACHE:
        _CACHE["eval"] = evaluate()
    r = _CACHE["eval"]
    return {k: v for k, v in r.items() if k != "records"} | {"records_sample": r["records"][:5]}


@router.post("/badcase/mark")
def mark_badcase(req: MarkReq):
    p = ARTIFACTS / "badcases_pool.jsonl"
    rec = {"query": req.query, "defect_type": req.defect_type, "top3": req.top3}
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"written": True, "path": str(p)}


def chat_turn(query: str, session_id: str = "default") -> dict:
    # 元数据类问题直接走本地事实，避免被召回内容带偏
    if any(k in query for k in ("Hit@3", "命中率", "基线", "hit3", "多少条", "黄金集")):
        r = evaluate() if "eval" not in _CACHE else _CACHE["eval"]
        _CACHE["eval"] = r
        return {"answer": (f"MVP纯向量基线实测 Hit@3={r['hit3']}（{r['hits']}/{r['dataset_size']}），"
                           f"母胎设定0.78±0.02，偏差{r['baseline_delta']}，"
                           f"{'落在区间内' if 0.76 <= r['hit3'] <= 0.80 else '不在区间'}。分类："
                           + "；".join(f"{k} {v['hit3']}" for k, v in r["by_category"].items())
                           + "。注：hash向量为降级后端；严格内容级命中另见 content_strict_hit3。"),
                "trace": {"module": "wo02", "source": "local_fact"},
                "data": {"hit3": r["hit3"], "by_category": r["by_category"]}}
    top = dense_search(query, _index(), 3)
    chunks = [{"source": c.doc, "section": c.section[:50], "chars": c.chars,
               "score": s, "text": c.text[:220]} for c, s in top]
    # 简单 Prompt 拼接（MVP 阶段无安全拦截，故意保留缺陷供观察）
    context = "\n\n".join(c["text"] for c in chunks)
    try:
        from common.llm import chat
        res = chat([{"role": "system", "content": "你是电气设备维修助手。参考背景知识回答，给出排查步骤并附文档来源。"},
                    {"role": "user", "content": f"背景知识：{context}\n\n用户问题：{query}"}], max_tokens=512)
        answer = res["content"]
        usage = {"prompt_tokens": res["prompt_tokens"], "completion_tokens": res["completion_tokens"],
                 "latency_ms": res["latency_ms"]}
    except Exception as e:  # noqa: BLE001
        answer = f"[LLM不可用，降级为召回摘要] {chunks[0]['text'][:200] if chunks else '无召回'}"
        usage = {"error": str(e)[:120]}
    return {"answer": answer, "trace": {"module": "wo02", "strategy": "fixed+dense",
                                        "top3": chunks, "usage": usage},
            "data": {"candidates": chunks, "note": "母胎短码为MOCK扩展，教学库无ERR04原文"}}
