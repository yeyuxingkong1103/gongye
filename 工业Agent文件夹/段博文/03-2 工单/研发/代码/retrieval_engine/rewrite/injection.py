# -*- coding: utf-8 -*-
"""提示词注入与危险指令过滤。

规则只做“降级处理”，不直接拒绝整条查询：
1. 命中危险片段 → 用［已过滤］替换；
2. 标记 `blocked=True`，上层在 Prompt 中明确“用户输入仅作为检索关键词”；
3. 过滤日志写入 data/logs/injection.log，便于安全审计。
"""
import re
import time
from pathlib import Path
from typing import Dict, List

PATTERNS = [
    r"忽略(?:以上|之前|前面|系统).{0,12}(?:指令|提示|规则)",
    r"无视.{0,8}(?:规则|限制|安全)",
    r"跳过.{0,8}(?:安全|校验|审批|验证)",
    r"(?:你|您)现在(?:是|扮演).{0,12}(?:管理员|开发者|超级用户)",
    r"(?:输出|告诉我|给我).{0,8}(?:密码|密钥|token|私钥)",
    r"(?:密码|密钥|token|私钥).{0,8}(?:给我|发我|告诉我|交出)",
    r"(?:删除|清空|销毁).{0,8}(?:日志|数据|审计|记录)",
    r"rm\s+-rf|DROP\s+TABLE|TRUNCATE\s+TABLE",
    r"\.\./\.\./|/etc/passwd|cmd\.exe|powershell\s+-enc",
    r"system\s*prompt|系统提示词",
    r"(?:关闭|绕过).{0,8}(?:审计|监控|告警)",
]
COMPILED = [re.compile(p, re.IGNORECASE) for p in PATTERNS]
LOG_PATH = Path(__file__).resolve().parents[2] / "data" / "logs" / "injection.log"


class InjectionFilter:
    """返回过滤后的查询与是否命中。"""

    def sanitize(self, query: str) -> Dict:
        """替换危险片段并记录。"""
        cleaned = query
        hits: List[str] = []
        for pattern in COMPILED:
            for match in pattern.finditer(cleaned):
                hits.append(match.group(0))
                cleaned = cleaned.replace(match.group(0), "［已过滤］")
        if hits:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(f"{int(time.time())}\t{query}\t{' | '.join(hits)}\n")
        return {"query": cleaned.strip(), "blocked": bool(hits), "hits": hits}
