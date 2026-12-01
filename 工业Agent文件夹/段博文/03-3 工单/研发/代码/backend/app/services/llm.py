"""
工单03-3 大模型调用封装。

两种模式：
1. online：调用 OpenAI 兼容接口（DeepSeek / Qwen），需配置 LLM_API_KEY；
2. offline：离线确定性推理器。它不编造结论，而是把“已检索证据 + 图谱关系 + 现场数据”
   组织成可读的诊断说明，保证没有 API Key 时也能完整演示全链路。

无论哪种模式，最终结构化结论都由证据融合与规则校验生成，模型只负责组织文字，
避免把模型自报内容直接当作事实。
"""
import json
from pathlib import Path
from typing import Dict, List

import httpx

from app import config
from app.services.cache import count_tokens


class LLMClient:
    """统一大模型客户端。"""

    def __init__(self):
        self.online = config.LLM_MODE == "online" and bool(config.LLM_API_KEY)

    def load_prompt(self, name: str = "system_v1.txt") -> str:
        """读取版本化 Prompt（Prompt 随 Git 管理，禁止只存数据库）。"""
        path = config.PROMPT_DIR / name
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def generate(self, prompt: str, fallback: str) -> Dict:
        """生成文本：在线失败自动降级为离线文案，保证可用性。"""
        if not self.online:
            return {"text": fallback, "mode": "offline", "input_tokens": count_tokens(prompt),
                    "output_tokens": count_tokens(fallback)}
        try:
            response = httpx.post(
                f"{config.LLM_BASE_URL}/chat/completions",
                headers={"Authorization": f"Bearer {config.LLM_API_KEY}"},
                json={
                    "model": config.LLM_MODEL,
                    "temperature": config.LLM_TEMPERATURE,
                    "messages": [
                        {"role": "system", "content": self.load_prompt()},
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=30,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            usage = response.json().get("usage", {})
            return {
                "text": content, "mode": "online",
                "input_tokens": usage.get("prompt_tokens", count_tokens(prompt)),
                "output_tokens": usage.get("completion_tokens", count_tokens(content)),
            }
        except Exception:
            return {"text": fallback, "mode": "offline_fallback",
                    "input_tokens": count_tokens(prompt), "output_tokens": count_tokens(fallback)}

    @staticmethod
    def compose_summary(device_name: str, fault_code: str, fault_name: str,
                        hits: List, causes: List[Dict], scada: Dict,
                        confidence: float) -> str:
        """离线诊断说明：严格根据已有证据组织文字，不新增事实。"""
        parts = [f"{device_name} 报 {fault_code}（{fault_name}）。"]
        alarms = scada.get("alarms", [])
        if alarms:
            parts.append("SCADA 活跃告警：" + "；".join(f"{a['code']} {a['message']}" for a in alarms) + "。")
        exceeded = [p for p in scada.get("points", []) if p.get("exceeded")]
        if exceeded:
            detail = "、".join(f"{p['name']} {p['value']}{p['unit']}（预警阈值 {p.get('warning_threshold')}）" for p in exceeded)
            parts.append(f"现场测点超限：{detail}。")
        elif scada.get("points"):
            parts.append("现场测点未发现明显超限，但故障码仍然存在，需要结合停机时段数据复核。")
        else:
            parts.append("现场数据不可用，以下判断仅基于历史知识与图谱，不能替代现场检测。")
        if causes:
            parts.append("候选根因按证据支持度排序：" + "；".join(
                f"{c['candidate']}（{c['status']}）" for c in causes[:3]) + "。")
        if hits:
            sections = []
            for hit in hits[:2]:
                sections.append(hit.get("section", "") if isinstance(hit, dict) else getattr(hit, "section", ""))
            parts.append("依据知识：" + "；".join(s for s in sections if s) + "。")
        parts.append(f"综合置信度 {confidence:.2f}，" + ("需人工复核" if confidence < config.CONFIDENCE_REVIEW_THRESHOLD else "可按流程输出诊断建议") + "。")
        return "".join(parts)

    @staticmethod
    def compose_step_text(step: Dict) -> str:
        """生成单条维修步骤的自然语言描述（保持与结构化字段一致）。"""
        prefix = "【安全】" if step.get("is_safety_warning") else ""
        return f"{prefix}{step.get('action', '')}"


_client = None


def get_llm() -> LLMClient:
    """获取 LLM 客户端单例。"""
    global _client
    if _client is None:
        _client = LLMClient()
    return _client
