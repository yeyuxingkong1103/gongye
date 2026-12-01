"""LLM 封装：DeepSeek Chat，含重试、token 统计、离线降级。真调用走 env DEEPSEEK_API_KEY。"""
from __future__ import annotations
import json
import time
import requests
from .config import DEEPSEEK_KEY, DEEPSEEK_URL, LLM_MODEL, LLM_TIMEOUT

LAST_CALL: dict = {}


class LLMResult(dict):
    pass


def chat(messages: list[dict], *, temperature: float = 0.2,
         max_tokens: int = 1024, retries: int = 2, **kw) -> LLMResult:
    """真实调用 DeepSeek。失败抛 RuntimeError（禁止静默编造）。"""
    if not DEEPSEEK_KEY:
        raise RuntimeError("DEEPSEEK_API_KEY 未设置，无法调用 LLM")
    payload = {
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        **kw,
    }
    last_err = None
    for attempt in range(retries + 1):
        try:
            t0 = time.time()
            r = requests.post(DEEPSEEK_URL,
                              headers={"Authorization": f"Bearer {DEEPSEEK_KEY}",
                                       "Content-Type": "application/json"},
                              json=payload, timeout=LLM_TIMEOUT)
            r.raise_for_status()
            data = r.json()
            choice = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
            res = LLMResult(content=choice,
                            prompt_tokens=usage.get("prompt_tokens", 0),
                            completion_tokens=usage.get("completion_tokens", 0),
                            latency_ms=int((time.time() - t0) * 1000),
                            model=data.get("model", LLM_MODEL),
                            attempts=attempt + 1)
            LAST_CALL.update(res)
            return res
        except Exception as e:  # noqa: BLE001
            last_err = e
            if attempt < retries:
                time.sleep(0.8 * (2 ** attempt))
    raise RuntimeError(f"LLM 调用失败（{retries+1} 次）: {last_err}")


def chat_json(messages: list[dict], **kw) -> dict:
    """要求 LLM 返回 JSON，做容错解析。"""
    res = chat(messages, **kw)
    txt = res["content"].strip()
    if txt.startswith("```"):
        txt = txt.split("```", 2)[1]
        if txt.startswith("json"):
            txt = txt[4:]
    return json.loads(txt)


def estimate_cost(res: LLMResult) -> float:
    """粗略成本估算（元），仅用于成本对比，非真实账单。"""
    return round(res.get("prompt_tokens", 0) * 0.001 / 1000 +
                 res.get("completion_tokens", 0) * 0.002 / 1000, 6)
