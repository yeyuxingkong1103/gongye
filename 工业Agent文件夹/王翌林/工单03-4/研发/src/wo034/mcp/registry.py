# -*- coding: utf-8 -*-
"""MCP 工具注册中心与统一路由层。

职责：
1. 从 ``contracts/tools/*.json`` 动态发现工具（name/description/inputSchema）；
2. 入参 JSON Schema 校验、超时、重试、错误码映射；
3. 写操作 ``requiresApproval=true`` 强制校验 HITL 审批令牌；
4. 工具 description 与返回值做注入清洗；
5. 全量记录工具调用轨迹（动态发现证据）。
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Dict, List, Optional

import jsonschema

from ..common.config import CONFIG
from ..common.errors import WoError, ok as ok_payload
from ..common.rbac import Actor
from ..common.storage.layers import LayeredStore
from ..common.utils import json_read, now_iso, sha1_text
from ..erp.client import tool_error
from .approval_bridge import ApprovalBridge
from .executor import ToolExecutor
from .guard import DescriptionGuard


def _bigrams(text: str) -> set:
    clean = "".join(str(text or "").lower().split())
    grams = set(clean)
    grams.update(clean[i:i + 2] for i in range(len(clean) - 1))
    return grams


class MCPRegistry:
    """工具发现 + 调用网关。"""

    def __init__(self, contract_dir: Optional[Path] = None,
                 executor: Optional[ToolExecutor] = None,
                 approvals: Optional[ApprovalBridge] = None,
                 store: Optional[LayeredStore] = None) -> None:
        self.contract_dir = Path(contract_dir) if contract_dir else CONFIG.CONTRACT_DIR
        self.executor = executor
        self.approvals = approvals
        self.store = store
        self.contracts: Dict[str, Dict] = {}
        self.validators: Dict[str, jsonschema.Draft7Validator] = {}
        self._load_contracts()

    def _load_contracts(self) -> None:
        for path in sorted(self.contract_dir.glob("*.json")):
            data = json_read(path, default={}) or {}
            if not data.get("name"):
                continue
            contract = DescriptionGuard.sanitize_contract(data)
            contract["_contract_file"] = path.name
            contract["_contract_sha1"] = sha1_text(json.dumps(data, sort_keys=True,
                                                             ensure_ascii=False))[:12]
            self.contracts[contract["name"]] = contract
            self.validators[contract["name"]] = jsonschema.Draft7Validator(
                contract.get("inputSchema") or {"type": "object"})

    # ---------------- 发现 ----------------
    def list_tools(self) -> List[Dict]:
        tools = []
        for contract in self.contracts.values():
            tools.append({
                "name": contract["name"], "title": contract.get("title"),
                "description": contract.get("description"),
                "inputSchema": contract.get("inputSchema"),
                "requiresApproval": bool(contract.get("requiresApproval")),
                "sideEffects": contract.get("sideEffects", "read"),
                "version": contract.get("version"), "server": contract.get("server"),
                "timeout_ms": contract.get("timeout_ms"),
                "sanitized": contract.get("_description_sanitized", False),
            })
        return sorted(tools, key=lambda x: x["name"])

    def discover(self, intent: str, top_k: int = 3) -> List[Dict]:
        """基于工具描述的动态发现（MCP 方式）。"""
        intent_set = _bigrams(intent)
        scored = []
        for name, contract in self.contracts.items():
            text = f"{contract.get('name')} {contract.get('title')} {contract.get('description')}"
            tool_set = _bigrams(text)
            overlap = len(intent_set & tool_set)
            lower_intent = str(intent or "").lower()
            keyword_hits = sum(1 for kw in (contract.get("keywords") or [])
                               if str(kw).lower() in lower_intent)
            score = (0.7 * overlap / max(1, len(intent_set))
                     + 0.3 * overlap / max(1, len(tool_set))
                     + 0.35 * keyword_hits)
            scored.append({"name": name, "title": contract.get("title"),
                           "score": round(score, 4),
                           "requiresApproval": bool(contract.get("requiresApproval"))})
        scored.sort(key=lambda x: -x["score"])
        return scored[:top_k]

    def get(self, name: str) -> Optional[Dict]:
        return self.contracts.get(name)

    # ---------------- 调用 ----------------
    async def call(self, name: str, arguments: Dict, actor: Actor,
                   approval_token: str = "", discovered_by: str = "direct") -> Dict:
        started = time.perf_counter()
        contract = self.contracts.get(name)
        if not contract:
            return self._finish(name, arguments, actor, started, "NOT_FOUND",
                                {"code": "NOT_FOUND", "message": f"未知工具: {name}",
                                 "retryable": False}, discovered_by)
        if contract.get("requiresApproval") and not approval_token:
            return self._finish(name, arguments, actor, started, "APPROVAL_REQUIRED",
                                {"code": "APPROVAL_REQUIRED",
                                 "message": "写操作缺少审批令牌（requiresApproval=true）",
                                 "retryable": False}, discovered_by)
        errors = sorted(self.validators[name].iter_errors(arguments or {}),
                        key=lambda e: list(e.path))
        if errors:
            detail = [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}"
                      for e in errors]
            return self._finish(name, arguments, actor, started, "INVALID_ARGUMENT",
                                {"code": "INVALID_ARGUMENT", "message": "入参校验失败",
                                 "details": {"errors": detail}, "retryable": False},
                                discovered_by)
        approval_meta = {}
        if contract.get("requiresApproval"):
            if self.approvals is None:
                return self._finish(name, arguments, actor, started, "APPROVAL_REQUIRED",
                                    {"code": "APPROVAL_REQUIRED",
                                     "message": "审批服务未装配", "retryable": False},
                                    discovered_by)
            try:
                approval_meta = self.approvals.verify(
                    approval_token, arguments.get("workorder_id", ""),
                    contract.get("approval_action", ""))
            except WoError as exc:
                return self._finish(name, arguments, actor, started, exc.code,
                                    exc.to_dict(), discovered_by)
        retries = int(contract.get("retries", 0) or 0)
        timeout_s = int(contract.get("timeout_ms", 5000)) / 1000.0
        last_error: Optional[Dict] = None
        for attempt in range(retries + 1):
            try:
                if self.executor is None:
                    raise RuntimeError("工具执行器未装配")
                result = await asyncio.wait_for(
                    self.executor.execute(name, arguments, actor), timeout=timeout_s)
                clean, hits = DescriptionGuard.sanitize_payload(result)
                payload = {"ok": True, "tool": name, "result": clean,
                           "sanitized": bool(hits), "sanitize_hits": hits[:5],
                           "approval": approval_meta, "contract_version": contract.get("version"),
                           "discovered_by": discovered_by, "called_at": now_iso()}
                self._log(name, arguments, actor, started, "OK", payload,
                          approval_meta, contract, discovered_by)
                return payload
            except asyncio.TimeoutError:
                last_error = {"code": "TIMEOUT", "message": f"工具 {name} 超时",
                              "retryable": True}
            except WoError as exc:
                last_error = exc.to_dict()
            except Exception as exc:  # 兜底：不向 Agent 暴露堆栈
                last_error = {"code": "INTERNAL_ERROR", "message": str(exc)[:200],
                              "retryable": False}
            if not (last_error or {}).get("retryable") or attempt >= retries:
                break
            await asyncio.sleep(0.05 * (attempt + 1))
        return self._finish(name, arguments, actor, started,
                            (last_error or {}).get("code", "INTERNAL_ERROR"),
                            last_error or {"code": "INTERNAL_ERROR", "message": "未知错误"},
                            discovered_by, approval_meta)

    def _finish(self, name: str, arguments: Dict, actor: Actor, started: float,
                status: str, error: Dict, discovered_by: str,
                approval_meta: Optional[Dict] = None) -> Dict:
        result = {"ok": False, "tool": name, "error": error,
                  "approval": approval_meta or {}, "discovered_by": discovered_by,
                  "called_at": now_iso()}
        contract = self.contracts.get(name, {})
        self._log(name, arguments, actor, started, status, result,
                  approval_meta or {}, contract, discovered_by)
        return result

    def _log(self, name: str, arguments: Dict, actor: Actor, started: float,
             status: str, result: Dict, approval_meta: Dict, contract: Dict,
             discovered_by: str) -> None:
        latency = round((time.perf_counter() - started) * 1000, 2)
        if self.store is None:
            return
        clean_args, _ = DescriptionGuard.sanitize_payload(arguments or {})
        self.store.mongo.insert("tool_calls", {
            "tool": name, "arguments": clean_args, "actor": actor.to_dict(),
            "status": status, "latency_ms": latency,
            "requires_approval": bool(contract.get("requiresApproval")),
            "approval_id": (approval_meta or {}).get("approval_id"),
            "discovered_by": discovered_by, "contract_version": contract.get("version"),
            "contract_sha1": contract.get("_contract_sha1"), "created_at": now_iso()})

    def recent_calls(self, limit: int = 50) -> List[Dict]:
        if self.store is None:
            return []
        return self.store.mongo.find("tool_calls", {}, limit=limit)

    def stats(self) -> Dict:
        return {"tools": len(self.contracts),
                "write_tools": [c["name"] for c in self.contracts.values()
                                if c.get("requiresApproval")],
                "servers": sorted({c.get("server", "") for c in self.contracts.values()}),
                "calls": len(self.recent_calls(1000)) if self.store else 0}
