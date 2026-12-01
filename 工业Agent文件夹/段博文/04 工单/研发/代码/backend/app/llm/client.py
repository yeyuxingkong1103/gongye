"""
本地大模型客户端（OpenAI 兼容协议）。

生产环境：工厂内网 vLLM 推理服务，暴露 /v1/chat/completions，兼容 OpenAI 协议，
          数据不出内网；模型权重与量化方案由部署配置决定。
离线模式：未启动 vLLM 或压测禁用模型时，使用确定性模板生成中文说明，
          保证断网、弱网与 CI 环境下系统仍可完整演示，响应中明确标注 OFFLINE。
"""
import hashlib
import json
import logging
import math
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

import requests

from app import config

logger = logging.getLogger(__name__)


def estimate_tokens(text: str) -> int:
    """Token 估算：中文按 1 字≈1 token，英文/数字按 4 字符≈1 token。"""
    han = len(re.findall(r"[\u4e00-\u9fa5]", text))
    other = len(re.sub(r"[\u4e00-\u9fa5]", "", text))
    return int(han + math.ceil(other / 4))


@dataclass
class LLMResult:
    """一次模型调用的结果与计量。"""
    text: str
    model: str
    tokens_in: int
    tokens_out: int
    mode: str          # remote | offline
    latency_ms: float


class LocalLLMClient:
    """模型客户端：remote 走 vLLM，offline 走确定性模板。"""

    def __init__(self) -> None:
        self.mode = config.LLM_MODE
        self.base_url = config.VLLM_BASE_URL.rstrip("/")
        self.session = requests.Session()

    def chat(self, system: str, user: str, model: str,
             max_tokens: Optional[int] = None) -> LLMResult:
        """带超时与异常兜底的对话调用。"""
        import time
        started = time.time()
        tokens_in = estimate_tokens(system + user)
        if self.mode != "remote":
            text = self._offline_reply(user)
            return LLMResult(text=text, model=f"{model}(OFFLINE)",
                             tokens_in=tokens_in, tokens_out=estimate_tokens(text),
                             mode="offline", latency_ms=(time.time() - started) * 1000)
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": config.LLM_TEMPERATURE,
            "max_tokens": max_tokens or config.LLM_MAX_TOKENS,
        }
        headers = {"Authorization": f"Bearer {config.VLLM_API_KEY}"}
        try:
            resp = self.session.post(f"{self.base_url}/chat/completions", json=payload,
                                     headers=headers, timeout=config.LLM_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            text = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
            return LLMResult(
                text=text, model=model,
                tokens_in=int(usage.get("prompt_tokens", tokens_in)),
                tokens_out=int(usage.get("completion_tokens", estimate_tokens(text))),
                mode="remote", latency_ms=(time.time() - started) * 1000,
            )
        except Exception as exc:
            logger.warning("vLLM 调用失败，降级离线模板：%s", exc)
            text = self._offline_reply(user)
            return LLMResult(text=text, model=f"{model}(FALLBACK)",
                             tokens_in=tokens_in, tokens_out=estimate_tokens(text),
                             mode="offline", latency_ms=(time.time() - started) * 1000)

    def narrate(self, structured: Dict, evidence: List[Dict]) -> LLMResult:
        """把结构化诊断转成维修人员可读的说明，六字段仍以 structured 为准。"""
        system = ("你是工厂电气设备维修专家，只能依据给定证据回答，"
                  "不得编造故障原因；涉及电气作业必须先说明停电验电挂牌上锁。")
        sources = "；".join(f"{e['source']}·{e['section']}" for e in evidence[:4])
        user = (
            f"故障码：{structured.get('fault_code')}\n"
            f"故障分类：{structured.get('fault_classification', {}).get('category')}\n"
            f"置信度：{structured.get('confidence_score')}\n"
            f"证据来源：{sources}\n"
            f"请用 120 字以内说明诊断依据和首要排查动作，不要输出 Markdown 表格。"
        )
        return self.chat(system, user, model=structured.get("_model", config.CENTER_MODEL), max_tokens=220)

    @staticmethod
    def _offline_reply(user: str) -> str:
        """离线确定性说明：从提示中抽取关键行，避免编造。"""
        lines = [ln.strip() for ln in user.splitlines() if ln.strip()]
        code = next((ln for ln in lines if ln.startswith("故障码")), "故障码：未识别")
        category = next((ln for ln in lines if ln.startswith("故障分类")), "故障分类：待确认")
        return (f"【OFFLINE 确定性说明】{code}；{category}。"
                "请先按知识库案例执行停电、验电、放电、挂接地线、挂牌上锁，"
                "再核对 SCADA 实时值与现场检测结果；证据不足时不建议直接更换功率模块。")

    def health(self) -> Dict:
        """模型服务健康检查：remote 模式探测 /models。"""
        if self.mode != "remote":
            return {"mode": "offline", "reachable": True, "detail": "离线确定性推理器"}
        try:
            resp = self.session.get(f"{self.base_url}/models",
                                    headers={"Authorization": f"Bearer {config.VLLM_API_KEY}"},
                                    timeout=2)
            return {"mode": "remote", "reachable": resp.status_code == 200,
                    "detail": f"HTTP {resp.status_code}"}
        except Exception as exc:
            return {"mode": "remote", "reachable": False, "detail": str(exc)}


class LocalEmbedder:
    """Milvus 生产路径使用的确定性向量（256 维哈希嵌入）。

    说明：真正生产可替换为 bge-m3 等 embedding 服务；此处保证在没有额外模型时，
    Milvus 代码路径仍可工作且结果可复现，不引入随机性。
    """

    DIM = 256

    def embed(self, text: str) -> List[float]:
        """字符 n-gram 哈希到固定维度并归一化。"""
        vec = [0.0] * self.DIM
        for token in re.findall(r"[\u4e00-\u9fa5]{1,2}|[a-zA-Z0-9\-.]+", text):
            digest = hashlib.md5(token.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "little") % self.DIM
            vec[idx] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def dump(self, text: str) -> str:
        """调试用：返回向量摘要。"""
        return json.dumps(self.embed(text)[:8])
