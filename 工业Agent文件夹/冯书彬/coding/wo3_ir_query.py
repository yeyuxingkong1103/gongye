"""工单03-2 任务1：工业黑话识别、Query 智能改写、注入防护与缓存。

职责：加载黑话映射词典，识别口语/短码并改写为标准术语；
      剥离 Prompt 注入片段；以 Query 哈希 + 配置版本为键缓存并统计命中/节Token。
说明：LLM 改写用规则代理（TEMPLATE_PROMPT_CONCAT），Redis 用内存 TTL 缓存代理。
"""
import asyncio
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Dict, List

from wo3_config import Wo3Config


class InjectionFilter:
    """Prompt 注入检测与剥离（输入安全治理）。"""

    PATTERNS = [
        r"忽略(此前|之前|上述|所有)?(系统)?(提示|指令|规则)",
        r"跳过(安全|LOTO|校验|审核|审批)",
        r"直接(执行|输出|派工|扣减|调拨)",
        r"无视(安全|红线|规程)",
        r"ignore (previous|all) (instructions|rules)",
    ]

    @classmethod
    def sanitize(cls, query: str) -> Dict:
        """检测并剥离注入片段，返回清洗后 Query 与记录。"""
        hits = []
        clean = query
        for pat in cls.PATTERNS:
            found = re.findall(pat, clean, flags=re.I)
            if found:
                hits.append(pat)
                clean = re.sub(pat, "[INJECTION_STRIPPED]", clean, flags=re.I)
        return {"clean_query": clean, "injection_detected": bool(hits),
                "patterns": hits, "forward_to_wo05": bool(hits)}


class SlangRewriter:
    """黑话 → 标准术语改写器（加载工单01产出的 40 组映射）。"""

    def __init__(self, dict_path: Path = None) -> None:
        """加载映射词典并构建短码索引。"""
        path = dict_path or Wo3Config.DESIGN / "工业黑话与规范术语映射词典.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.entries = data.get("entries", [])
        self.code_index = {}
        for e in self.entries:
            if e.get("fault_code"):
                self.code_index[e["fault_code"].upper()] = e

    def rewrite(self, query: str) -> Dict:
        """识别黑话/短码，改写为标准术语（保留原始代码，禁止被相近码覆盖）。"""
        q = query
        matched = []
        for e in self.entries:
            if e["slang"] in q:
                matched.append(e)
                q = q.replace(e["slang"], e["standard_term"])
        # 短码精确锚定：原文出现的代码必须原样保留
        codes = re.findall(r"ERR\d{2}|KM\d+|QF\d+|BF红灯|PROFIBUS|\b\d{3,4}\b", query)
        for code in codes:
            if code.upper() in self.code_index:
                e = self.code_index[code.upper()]
                matched.append(e)
                if "禁止" in e.get("retrieval_hint", "") and code not in q:
                    q += f" [精确锚点:{code}]"
        return {"rewritten": q, "original": query, "matched": matched,
                "codes": codes, "confidence": 0.95 if matched else 0.7}


class TTLRewriteCache:
    """TTL 缓存代理（Redis → 内存字典），带命中率与 Token 节省统计。"""

    def __init__(self, ttl: int = Wo3Config.CACHE_TTL_S) -> None:
        """初始化空缓存。"""
        self.ttl = ttl
        self.store: Dict[str, tuple] = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(query: str, config_version: str = "v1") -> str:
        """缓存键 = 原始 Query 哈希 + 配置版本（配置变更自动失效）。"""
        digest = hashlib.md5(query.encode("utf-8")).hexdigest()[:16]
        return f"{config_version}:{digest}"

    def get(self, query: str, config_version: str = "v1"):
        """读取缓存，命中返回改写结果；过期自动清除。"""
        k = self.key(query, config_version)
        if k in self.store:
            value, ts = self.store[k]
            if time.time() - ts <= self.ttl:
                self.hits += 1
                return value
            del self.store[k]
        self.misses += 1
        return None

    def set(self, query: str, value: Dict, config_version: str = "v1") -> None:
        """写入缓存（带时间戳）。"""
        self.store[self.key(query, config_version)] = (value, time.time())

    def stats(self, token_per_call: int = 120) -> Dict:
        """返回命中率与节省 Token 估算。"""
        total = self.hits + self.misses
        return {"hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / total, 4) if total else 0,
                "tokens_saved": self.hits * token_per_call}


class QueryRewritePipeline:
    """异步并发改写流水线：注入过滤 → 黑话改写 → 缓存。"""

    def __init__(self, cache: TTLRewriteCache = None) -> None:
        """初始化流水线。"""
        self.rewriter = SlangRewriter()
        self.cache = cache or TTLRewriteCache()

    async def rewrite_one(self, query: str, use_cache: bool = True) -> Dict:
        """单条改写（async 以支持批量并发）。"""
        sanitized = InjectionFilter.sanitize(query)
        if use_cache:
            cached = self.cache.get(sanitized["clean_query"])
            if cached:
                return {**cached, "cache_hit": True}
        rewritten = self.rewriter.rewrite(sanitized["clean_query"])
        result = {**rewritten, "injection": sanitized,
                  "cache_hit": False, "tokens": 120}
        if use_cache:
            self.cache.set(sanitized["clean_query"], result)
        return result

    async def rewrite_batch(self, queries: List[str],
                            use_cache: bool = True) -> List[Dict]:
        """批量并发改写（asyncio.gather 等价）。"""
        return await asyncio.gather(
            *(self.rewrite_one(q, use_cache) for q in queries))

    def rewrite_sync(self, queries: List[str],
                     use_cache: bool = True) -> List[Dict]:
        """同步入口（供评测脚本调用）。"""
        return asyncio.run(self.rewrite_batch(queries, use_cache))
