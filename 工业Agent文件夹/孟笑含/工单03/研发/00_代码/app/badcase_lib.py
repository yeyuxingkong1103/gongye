# -*- coding: utf-8 -*-
"""现场排雷池（badcases_pool.jsonl）读写：留痕、可复现、可被工单03 直接消费。

每条记录（一行一个 JSON）字段：
  ts                 打标时间
  stage              固定 "MVP-02"（工单03 用它做"修复前"基线切片）
  defect_type        CODE_DRIFT / CHUNK_BROKEN / NO_ACTION
  defect_label       中文标签（与页面按钮一致）
  expected_defect    若来自预设按钮，记录该按钮"应当暴露"的缺陷（用于自检复现性）
  query              用户原始提问
  answer             本次模型回复全文
  marked_chunk_id    被标红的那一片
  marked_chunk       该片的结构化元数据（源文档/相似度/长度/内容）
  retrieved_chunks   本次全部 Top-3 召回（完整留痕，便于复现而非只留结论）
  metrics            时延与 Token
  llm_backend / retriever_backend   环境声明
  kb_fingerprint     向量库构建时间 + 分块参数，保证"同一份库同一份结论"
"""
import hashlib
import io
import json
import os
import time

from . import config

MAX_SNIPPET = 4000


def _fingerprint():
    meta = {}
    try:
        from .ingest import load_collection_meta
        meta = load_collection_meta()
    except Exception:  # noqa: BLE001
        return {}
    return {
        "built_at": meta.get("built_at"),
        "num_entities": meta.get("num_entities"),
        "chunk_size": meta.get("chunk_size"),
        "chunk_overlap": meta.get("chunk_overlap"),
        "embedding": (meta.get("embedding") or {}).get("backend"),
        "index_type": meta.get("index_type"),
        "metric_type": meta.get("metric_type"),
    }


def _content_hash(text):
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:12]


def load_badcases(path=None):
    return config.read_jsonl(path or config.BADCASES_POOL)


def count_badcases(path=None):
    return len(load_badcases(path))


def count_by_defect(path=None):
    out = {}
    for r in load_badcases(path):
        k = r.get("defect_type") or "UNKNOWN"
        out[k] = out.get(k, 0) + 1
    return out


def append_badcase(query, chunk, chunks, answer, defect_type, defect_label,
                   metrics=None, llm_backend="", expect_defect="", path=None):
    """把一次"排雷"完整落盘，返回文件路径。"""
    path = path or config.BADCASES_POOL
    config.ensure_dirs()
    rec = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "stage": "MVP-02",
        "defect_type": defect_type,
        "defect_label": defect_label,
        "expected_defect": expect_defect,
        "reproducible": (not expect_defect) or (expect_defect == defect_label),
        "query": query,
        "answer": (answer or "")[:MAX_SNIPPET],
        "answer_hash": _content_hash(answer),
        "marked_chunk_id": chunk.get("chunk_id"),
        "marked_chunk": {
            "chunk_id": chunk.get("chunk_id"),
            "source_doc": chunk.get("source_doc"),
            "source_dir": chunk.get("source_dir"),
            "seq_in_doc": chunk.get("seq_in_doc"),
            "nearby_heading": chunk.get("nearby_heading"),
            "char_len": chunk.get("char_len"),
            "cosine_similarity": chunk.get("cosine_similarity"),
            "content": (chunk.get("content") or "")[:MAX_SNIPPET],
        },
        "retrieved_chunks": [{
            "rank": c.get("rank"),
            "chunk_id": c.get("chunk_id"),
            "source_doc": c.get("source_doc"),
            "seq_in_doc": c.get("seq_in_doc"),
            "nearby_heading": c.get("nearby_heading"),
            "char_len": c.get("char_len"),
            "cosine_similarity": c.get("cosine_similarity"),
            "content": (c.get("content") or "")[:MAX_SNIPPET],
        } for c in (chunks or [])],
        "metrics": metrics or {},
        "llm_backend": llm_backend,
        "kb_fingerprint": _fingerprint(),
    }
    config.append_jsonl(path, rec)
    return path


def export_markdown(path=None, out_path=None):
    """把排雷池导出为答辩用 Markdown（按缺陷类型分组，含日志截图位）。"""
    path = path or config.BADCASES_POOL
    rows = load_badcases(path)
    out_path = out_path or os.path.join(config.BUSINESS_DIR, "badcases_pool.md")
    label = {"CODE_DRIFT": "缺陷一：纯向量语义漂移", "CHUNK_BROKEN": "缺陷二：固定分块结构破碎",
             "NO_ACTION": "缺陷三：无动态数据与业务孤岛"}
    lines = ["# MVP 现场排雷池（Badcase Pool）", "",
             "> 由 `app_mvp_debugger.py` 一键打标自动追加；本文件为导出视图，原始数据见 `badcases_pool.jsonl`。", ""]
    lines.append("| 缺陷类型 | 条数 |")
    lines.append("|---|---|")
    cnt = count_by_defect(path)
    for k in ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"):
        lines.append("| %s | %d |" % (label[k], cnt.get(k, 0)))
    lines.append("| **合计** | **%d** |" % len(rows))
    lines.append("")
    for k in ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"):
        group = [r for r in rows if r.get("defect_type") == k]
        if not group:
            continue
        lines.append("## %s（%d 条）" % (label[k], len(group)))
        lines.append("")
        for i, r in enumerate(group, 1):
            mc = r.get("marked_chunk") or {}
            lines.append("### %s-%02d ｜ %s" % (k[:4], i, r.get("query", "")[:60]))
            lines.append("")
            lines.append("- 打标时间：%s（阶段 %s）" % (r.get("ts"), r.get("stage")))
            lines.append("- 命中片段：`%s` ← 《%s》第 %s 片（cos=%.4f，%s 字）"
                         % (mc.get("chunk_id"), mc.get("source_doc"), mc.get("seq_in_doc"),
                            mc.get("cosine_similarity") or 0, mc.get("char_len")))
            lines.append("- 预设缺陷 / 实际打标：%s / %s（可复现：%s）"
                         % (r.get("expected_defect") or "-", r.get("defect_label"),
                            "是" if r.get("reproducible") else "否"))
            lines.append("- 环境：%s" % (r.get("kb_fingerprint") or {}).get("embedding", "-"))
            lines.append("")
            lines.append("<details><summary>召回片段原文（点击展开）</summary>")
            lines.append("")
            lines.append("```text")
            lines.append((mc.get("content") or "").strip()[:1200])
            lines.append("```")
            lines.append("")
            lines.append("</details>")
            lines.append("")
    with io.open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return out_path
