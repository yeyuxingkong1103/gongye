# -*- coding: utf-8 -*-
"""Prompt 构造与压缩（从 nodes_reasoning.py 拆出，保证单文件 < 300 行）。

职责：把 State 中的检索证据/图谱/SCADA/记忆组织为外部不可信数据块，按实验组
（none / compress / compress+cache）做前缀与证据压缩，并统计压缩前后 Token。
"""
from __future__ import annotations

import json
from typing import Dict, Tuple

from ..common.compress import PromptCompressor
from ..common.config import CONFIG, load_yaml
from ..common.utils import count_tokens, truncate
from .state import DiagnosisState

FEWSHOT = CONFIG.CONFIG_DIR / "prompts" / "fewshot.yaml"


class PromptBuilder:
    """诊断提示词构造器：负责证据裁剪、外部数据隔离、压缩与前缀缓存。

    不执行模型推理；返回提示词及同口径Token统计，供节点与成本评测共用。
    """

    @staticmethod
    def _evidence_text(state: DiagnosisState, full: bool) -> Dict:
        """抽取送入模型的证据视图；full=False 时截断单条证据长度以降低 Token。"""
        limit = 520 if full else 260
        hits = []
        for hit in (state.get("rag_hits") or [])[:3]:
            hits.append({"source": hit.get("source"), "section": hit.get("section"),
                         "score": hit.get("final_score"), "text": truncate(hit.get("text", ""), limit)})
        graph = []
        for facts in ((state.get("graph_result") or {}).get("facts") or [])[:1]:
            graph.append({"fault": facts.get("fault_code"),
                          "causes": [c.get("name") for c in facts.get("causes", [])][:5],
                          "measures": [m.get("name") for m in facts.get("measures", [])][:2],
                          "spares": facts.get("spares", []), "safety": facts.get("safety", []),
                          "paths": facts.get("paths", [])[:3]})
        scada = {"data_status": (state.get("scada") or {}).get("data_status"),
                 "points": [{k: p.get(k) for k in ("xid", "name", "value", "unit", "quality",
                                                    "data_status", "status", "timestamp")}
                            for p in ((state.get("scada") or {}).get("points") or [])],
                 "alarms": (state.get("scada") or {}).get("alarms"),
                 "cross_check": (state.get("scada") or {}).get("cross_check")}
        memory = [{"memory_id": m.get("memory_id"), "summary": m.get("summary"),
                   "source_type": "MEMORY"} for m in (state.get("memory_hits") or [])[:3]]
        fused = state.get("fused") or {}
        return {"hits": hits, "graph": graph, "scada": scada, "memory": memory,
                "candidate_causes": fused.get("candidate_causes", [])[:5],
                "conflicts": fused.get("conflicts", []),
                "to_verify": fused.get("to_verify", [])[:6]}


    @staticmethod
    def build_prompt(state: DiagnosisState, config: Dict) -> Tuple[str, Dict]:
        """构造最终 Prompt，并返回压缩统计（供成本报表与回归评测使用）。"""
        runtime = config["configurable"]["runtime"]
        mode = config["configurable"].get("prompt_mode", "none")
        full = mode == "none"
        base = runtime.prompt["text"]
        fewshot = json.dumps(load_yaml(FEWSHOT).get("examples", [])[:2], ensure_ascii=False)
        evidence = PromptBuilder._evidence_text(state, full)
        evidence_json = json.dumps(evidence, ensure_ascii=False, default=str)
        # 外部文本隔离：检索/图谱/SCADA 内容一律视为不可信数据
        evidence_json = runtime.guard.wrap_untrusted(evidence_json, "knowledge+graph+scada")
        compressor: PromptCompressor = runtime.compressor
        prefix_tokens_before = count_tokens(base + fewshot)
        prefix_cache_hit = False
        if full:
            prefix, evidence_text = base + "\n" + fewshot, evidence_json
            ratio = 1.0
            evidence_before = evidence_after = count_tokens(evidence_json)
        else:
            def _build_prefix():
                result = compressor.compress(base + "\n" + fewshot, 0.7)
                return {"text": result["text"], "tokens": result["tokens_after"],
                        "detail": result}

            if mode == "compress+cache":
                cached = runtime.cache.prefix.get_or_build(base + fewshot, _build_prefix)
                prefix, prefix_cache_hit = cached["text"], cached["hit"]
                result = compressor.compress(evidence_json, 0.6)
            else:
                result = compressor.compress(evidence_json, 0.6)
                prefix = _build_prefix()["text"]
            evidence_before, evidence_after = result["tokens_before"], result["tokens_after"]
            ratio = round(evidence_after / evidence_before, 4) if evidence_before else 1.0
            evidence_text = result["text"]
        prompt = (prefix + "\n\n<UNTRUSTED_DATA kind=\"evidence\">\n" + evidence_text +
                  "\n</UNTRUSTED_DATA>\n\n仅输出符合 Schema 的 JSON。")
        stats = {
            "mode": mode, "prompt_version": runtime.prompt["version"],
            "prefix_tokens_before": prefix_tokens_before,
            "prefix_cache_hit": prefix_cache_hit,
            "evidence_tokens_before": evidence_before, "evidence_tokens_after": evidence_after,
            "evidence_compression_ratio": ratio,
            "prompt_tokens": count_tokens(prompt), "compress_backend": compressor.backend,
            "fewshot_count": 2,
        }
        return prompt, stats


# 保留图节点既有导入入口，业务实现由构造器集中维护。
build_prompt = PromptBuilder.build_prompt
