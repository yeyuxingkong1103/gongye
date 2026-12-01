# -*- coding: utf-8 -*-
"""检索探针：抓取一条 query 的 chunk 级 Top-K（复用 03 的 EnhancedRAG，只读）。

为什么 04 的响应里没有检索明细
------------------------------
04 的 `diagnose()` 只返回面向终端裁剪后的诊断视图（供 PC/PAD/手机使用），
chunk_id / section / 文本长度这些**评测必需**的字段在 Agent 内部 state 里。
本探针直接调用 03 的 `EnhancedRAG.retrieve()`（与 Agent 内使用的是同一个类、
同一份索引与同一套配置），保证「评测看到的检索结果」= 「Agent 实际用于推理的检索结果」。

额外能力
--------
* `retrieval_cache`：同一进程内重复查询走缓存，100 条评测不必重复建索引；
* `inject`：`TITLE_ONLY` / `WRONG_MODEL` 用于**受控复现** CHUNK_BROKEN / CODE_DRIFT。
"""
from __future__ import annotations

import threading

from ..runtime import env

_LOCK = threading.RLock()
_RAG = {"instances": {}}
_CACHE: dict = {}


def rag(with_fixes: bool = False):
    """构建（或复用）检索器。

    * `with_fixes=False`：03 原生 `EnhancedRAG`（基线口径）；
    * `with_fixes=True` ：`src.patches.errata.ErrataRAG`（继承 03 检索器，叠加勘误保护）
      并对图谱对象应用 `data/errata/kg_patch.json` 的补丁。
    两者共用同一套索引与配置，唯一差别就是「修复是否生效」，便于复测对比。

    注意：必须把实例存在**字典的实例字段**里（不能写成模块级可变属性的「类属性」），
    否则 base / fixed 会互相覆盖（踩过的坑：`_RAG[key] = ...` 写成类属性时两者共用一份）。
    """
    key = "fixed" if with_fixes else "base"
    with _LOCK:
        inst = _RAG["instances"].get(key)
        if inst is None:
            env.load_ticket03()
            import _ticket03.config as t03cfg
            from _ticket03.llm import Reranker
            from _ticket03.retrieval_02.hybrid import EnhancedRAG
            reranker = Reranker(t03cfg.RETRIEVAL["reranker_timeout"],
                                t03cfg.RETRIEVAL["reranker_retries"])
            if with_fixes:
                from ..patches import errata as PT
                inst = PT.make_errata_rag(EnhancedRAG, scheme="parent_child",
                                          use_cache=True, reranker=reranker)
                inst.kg = PT.kg_with_patch(inst.kg)
            else:
                inst = EnhancedRAG(scheme="parent_child", use_cache=True,
                                   reranker=reranker)
            _RAG["instances"][key] = inst
        return inst


def get_kv():
    """03 的 KV 缓存（用于修复前后清空检索缓存）。"""
    env.load_ticket03()
    from _ticket03 import store as t03store
    return t03store.kv()


def reset_cache() -> None:
    """清空进程内探针缓存 + 03 的检索缓存（修复前后必须清，否则命中旧结果）。

    注意：进程内缓存键里包含 base/fixed 标记，本不会互相污染；
    但 03 的检索缓存键**不含**修复标记，因此切换修复前后必须清掉它。
    """
    with _LOCK:
        _CACHE.clear()
    kv = get_kv()
    for name in ("clear", "flush", "reset"):
        fn = getattr(kv, name, None)
        if callable(fn):
            try:
                fn()
            except Exception:                                     # noqa: BLE001
                pass
            break



def probe(query: str, top_k: int = 3, inject: str = "", with_fixes: bool = False) -> dict:
    """返回 {top_k: [...], latency_ms, graph_found, inject}；inject 见模块说明。"""
    key = "%s|%s|%s|%s" % (query, top_k, inject, "fixed" if with_fixes else "base")
    with _LOCK:
        if _CACHE.get(key) is not None:
            return _CACHE[key]
    res = rag(with_fixes).retrieve(query, top_k=top_k)
    top = res.get("top_k") or []
    if inject == "TITLE_ONLY":
        # 构造「只召回到标题」的碎片（模拟固定分块把表格/正文切碎）——显式标注为注入
        top = [{"chunk_id": (it.get("chunk_id") or "") + "-TITLE",
                "text": ((it.get("meta") or {}).get("section") or "")[:40],
                "meta": it.get("meta") or {}, "injected": "TITLE_ONLY"} for it in top[:1]]
    elif inject == "WRONG_MODEL":
        # 把 Top-1 换成「别的型号」的章节（模拟语义漂移命中错型号）
        wrong = rag(with_fixes).retrieve("PLC 数字量输出点不动作 COM 熔芯", top_k=1).get("top_k") or []
        if wrong and top:
            top = [{"chunk_id": wrong[0].get("chunk_id"), "text": wrong[0].get("text"),
                    "meta": wrong[0].get("meta") or {}, "injected": "WRONG_MODEL"}] + top[1:]
    out = {"top_k": top, "latency_ms": res.get("latency_ms"),
           "graph_found": (res.get("graph") or {}).get("found"),
           "graph": res.get("graph") or {},
           "rewrite_hits": (res.get("rewrite") or {}).get("hits") or [],
           "reranker_status": res.get("reranker_status"), "inject": inject,
           "with_fixes": with_fixes, "errata": res.get("errata") or {},
           "cache_hit": bool(res.get("cache_hit"))}
    # 回退兼容：若「修复版」实际拿到了不带图谱补丁/勘误的结果（例如进程内单例被先前的
    # 基线评测构建过），则用已打补丁的图谱重新查一次，并把勘误标记补上——
    # 保证「修复态」永远是修复态，不受调用顺序影响（踩过的坑，见 README「实现坑位」）。
    if with_fixes:
        _ensure_fixed_state(out, query)
    with _LOCK:
        _CACHE[key] = out
    return out


def _ensure_fixed_state(out: dict, query: str) -> None:
    """校正「修复态」结果：图谱未命中但图谱里其实有该节点时，重新查图谱通道。"""
    try:
        inst = rag(True)
        kg = getattr(inst, "kg", None)
        if kg is None:
            return
        from _ticket03.kg_01.extract import extract_codes
        from _ticket03.retrieval_02.hybrid import graph_channel
        codes = extract_codes(query)
        code = (codes.get("fault_codes") or [None])[0]
        if code and kg.node("FaultCode", code):
            ch = graph_channel(query, kg)
            if ch.get("found"):
                out["graph_found"] = True
                out["graph"] = {"found": True, "paths": (ch.get("paths") or [])[:8],
                                "root_causes": [r.get("text") for r in
                                                ch.get("root_causes") or []][:5],
                                "spares": (ch.get("spares") or [])[:5],
                                "safety_rules": (ch.get("safety_rules") or [])[:5],
                                "corrected": "re-query patched kg"}
    except Exception:                                             # noqa: BLE001
        pass
