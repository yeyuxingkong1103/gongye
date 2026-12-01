"""日志与审计脱敏：手机号、身份证、令牌、密码、密钥统一打码后留存。"""
import re
from typing import Any, Dict

PATTERNS = [
    (re.compile(r"(1[3-9]\d)\d{4}(\d{4})"), r"\1****\2"),                       # 手机号
    (re.compile(r"(\d{6})\d{8}(\d{3}[0-9Xx])"), r"\1********\2"),               # 身份证
    (re.compile(r"(?i)(password|passwd|pwd)\s*[=:]\s*[^\s,;&\"']+"), r"\1=***"),
    (re.compile(r"(?i)(api[_-]?key|token|secret)\s*[=:]\s*[^\s,;&\"']+"), r"\1=***"),
    (re.compile(r"Bearer\s+[A-Za-z0-9\-_.]+"), "Bearer ***"),
    (re.compile(r"(?i)(sk-[A-Za-z0-9]{6})[A-Za-z0-9]+"), r"\1***"),
]


def mask(text: str) -> str:
    """对字符串执行脱敏。"""
    if not text:
        return text
    out = str(text)
    for pattern, repl in PATTERNS:
        out = pattern.sub(repl, out)
    return out


def mask_obj(data: Any) -> Any:
    """递归脱敏字典/列表，用于审计 detail 字段。"""
    if isinstance(data, dict):
        return {k: ("***" if k.lower() in ("password", "token", "secret", "api_key") else mask_obj(v))
                for k, v in data.items()}
    if isinstance(data, list):
        return [mask_obj(x) for x in data]
    if isinstance(data, str):
        return mask(data)
    return data


def safe_detail(detail: Dict) -> str:
    """把 detail 序列化为脱敏后的短文本，限制长度避免审计表膨胀。"""
    import json
    text = json.dumps(mask_obj(detail), ensure_ascii=False)
    return text[:800]
