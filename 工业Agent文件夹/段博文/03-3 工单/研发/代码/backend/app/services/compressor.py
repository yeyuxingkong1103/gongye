"""
工单03-3 Prompt / 上下文压缩模块。

工单建议使用 LLMLingua；本模块实现同等目标的**抽取式压缩**（无需额外模型即可运行）：
1. 删除寒暄、重复描述与低信息量句子；
2. 强制保留故障代码、设备编号、数值+单位、安全红线关键词；
3. 输出压缩前后 Token 数，便于生成《性能优化报告》。
生产环境可将 compress() 替换为 LLMLingua-2 模型，接口保持不变。
"""
import re
from typing import Dict, List, Tuple

from app.services.cache import count_tokens


# 必须保留的高价值模式：故障码、设备号、数值单位、安全词
KEEP_PATTERNS = [
    r"ERR\s*\d+", r"F\d{4}", r"EQ-[A-Z0-9\-]+", r"EJ\d-[A-Z0-9\-]+",
    r"\d+(\.\d+)?\s*(℃|A|V|Hz|mm|MΩ|Ω|kPa|kW|秒|分钟|小时|天)",
    r"LOTO|停电|验电|放电|接地|挂牌|上锁|安全|红线|资质|审批",
]
KEEP_REGEX = re.compile("|".join(KEEP_PATTERNS), re.I)

# 低信息量填充词，压缩时优先剔除
FILLER = ["你好", "麻烦", "帮我看看", "谢谢", "请", "一下", "那个", "就是", "然后"]


class PromptCompressor:
    """抽取式压缩器：面向工业诊断上下文。"""

    def compress(self, text: str, max_chars: int = 900) -> Dict:
        """压缩单段文本，返回压缩结果与 Token 统计。"""
        before_tokens = count_tokens(text)
        if not text:
            return {"text": "", "before_tokens": 0, "after_tokens": 0, "ratio": 0.0, "kept": []}

        # 1. 分句
        sentences = [s.strip() for s in re.split(r"[。！？\n；]", text) if s.strip()]
        kept: List[str] = []
        seen = set()

        # 2. 逐句打分：命中关键模式的句子必留；其余句按长度与重复度筛选
        for sentence in sentences:
            key = sentence[:24]
            if key in seen:
                continue
            seen.add(key)
            has_key_info = bool(KEEP_REGEX.search(sentence))
            is_short_noise = len(sentence) <= 4 or any(sentence == filler for filler in FILLER)
            if has_key_info or (not is_short_noise and len(sentence) >= 12):
                cleaned = sentence
                for filler in FILLER:
                    cleaned = cleaned.replace(filler, "")
                kept.append(cleaned.strip())

        compressed = "；".join(kept)
        if len(compressed) > max_chars:
            compressed = compressed[:max_chars] + "…"

        # 3. 安全兜底：确保关键实体未被截断丢失
        critical = sorted(set(KEEP_REGEX.findall(text)))
        lost = [item for item in critical if item and str(item) not in compressed]
        if lost:
            compressed += "｜关键信息：" + "、".join(str(item) for item in lost[:12])

        after_tokens = count_tokens(compressed)
        return {
            "text": compressed,
            "before_tokens": before_tokens,
            "after_tokens": after_tokens,
            "ratio": round(1 - after_tokens / max(1, before_tokens), 4),
            "kept_patterns": list(critical)[:12],
        }

    def compress_hits(self, hits: List, max_chars_per_hit: int = 260) -> Tuple[List[Dict], Dict]:
        """压缩 Top-K 检索证据，返回压缩后的证据列表与汇总统计。"""
        compressed_hits: List[Dict] = []
        before_total = 0
        after_total = 0
        for hit in hits:
            result = self.compress(hit.content, max_chars=max_chars_per_hit)
            before_total += result["before_tokens"]
            after_total += result["after_tokens"]
            compressed_hits.append({
                "doc_id": hit.doc_id, "source": hit.source, "section": hit.section,
                "content": result["text"], "score": hit.score,
            })
        return compressed_hits, {
            "before_tokens": before_total,
            "after_tokens": after_total,
            "ratio": round(1 - after_total / max(1, before_total), 4),
        }


_compressor = None


def get_compressor() -> PromptCompressor:
    """获取压缩器单例。"""
    global _compressor
    if _compressor is None:
        _compressor = PromptCompressor()
    return _compressor
