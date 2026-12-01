"""
中文文本与指标计算工具。

RAG 三指标采用“确定性离线近似”，不调用 LLM judge：
- 分词：英文/型号整词 + jieba 词 + 中文二元组，兼顾 ERR04、YE3-132M-4 等短代码；
- 覆盖率：两段文本的词集合交集 / 参考词集合，取值 0~1；
- 句子切分：按中英文标点与换行切分，用于 Faithfulness 的原子陈述校验。
"""
import re
from typing import Iterable, List, Set

# 评测问答中的高频虚词，不参与关键词覆盖率计算
STOPWORDS = set("""
的 了 和 与 及 或 是 在 有 为 对 从 到 把 被 将 就 都 也 还 但 而 并 其 这 那 个
怎么 如何 什么 为什么 是否 可以 需要 应该 以及 一个 进行 出现 导致 可能 情况 问题
请问 一下 现在 目前 我们 你们 他们 它 该 此 按 要 会 能 说明 描述 相关 主要 一般
的 地 得 之 与 以 于 中 上 下 后 前 时 后 里 内 外 等 各 每
""".split())

# 评测问句中的“指令性/套话”词：计算相关性时不计入内容关键词
INSTRUCTION_WORDS = set("""
设备 请 给出 诊断 处理 步骤 要求 安全 现场 故障 故障码 报 怎么 什么 多少 当前
库存 采购 周期 直接 创建 维修 工单 检查 标准 方法 位置 型号 规格 额定 参数
安装 地点 发生 运行 知识库 按 处置 判断 是否 需要 应该 可以 如何 是什么
""".split())


def content_keywords(text: str) -> Set[str]:
    """只保留业务内容词（去掉问句套话），用于 Answer Relevance 的计算。"""
    out: Set[str] = set()
    for token in tokenize(text):
        if token in STOPWORDS or token in INSTRUCTION_WORDS or len(token) < 2:
            continue
        out.add(token)
    return out


def content_coverage(reference: str, candidate: str) -> float:
    """内容关键词覆盖率（忽略问句套话）。"""
    ref = content_keywords(reference)
    if not ref:
        return 0.0
    return round(len(ref & content_keywords(candidate)) / len(ref), 4)


def tokenize(text: str) -> List[str]:
    """中英文混合分词，返回去重前的词序列。"""
    text = (text or "").lower()
    ascii_tokens = re.findall(r"[a-z0-9][a-z0-9\-_.]*", text)
    han = re.sub(r"[^\u4e00-\u9fa5]", "", text)
    words: List[str] = []
    try:
        import jieba  # type: ignore
        words = [w.strip() for w in jieba.cut(han) if len(w.strip()) > 1]
    except Exception:
        words = []
    bigrams = [han[i:i + 2] for i in range(max(0, len(han) - 1))]
    return ascii_tokens + words + bigrams


def keywords(text: str) -> Set[str]:
    """提取关键词集合：过滤单字与停用词。"""
    out: Set[str] = set()
    for token in tokenize(text):
        if token in STOPWORDS or len(token) < 2:
            continue
        out.add(token)
    return out


def coverage(reference: str, candidate: str) -> float:
    """参考文本的关键词被候选文本覆盖的比例（0~1）。"""
    ref = keywords(reference)
    if not ref:
        return 0.0
    cand = keywords(candidate)
    return round(len(ref & cand) / len(ref), 4)


def jaccard(a: str, b: str) -> float:
    """两段文本关键词的 Jaccard 相似度。"""
    sa, sb = keywords(a), keywords(b)
    if not sa or not sb:
        return 0.0
    return round(len(sa & sb) / len(sa | sb), 4)


def split_sentences(text: str) -> List[str]:
    """按中英文标点切分原子陈述，过滤过短片段。"""
    parts = re.split(r"[。！？；;\n]+|(?<=[.!?])\s+", text or "")
    return [p.strip(" \t，,、") for p in parts if len(p.strip()) > 6]


def code_of(text: str) -> str:
    """从文本中提取标准故障码（与 04 的短代码规范一致）。"""
    match = re.search(r"(ERR\d{2}|F\d{4}|E-[A-Z]{2,3}|KM\d|QF\d)", (text or "").upper())
    return match.group(1) if match else ""


def fmt_pct(value: float) -> str:
    """0~1 指标格式化为百分比文本。"""
    return f"{value * 100:.1f}%"


def mean(values: Iterable[float]) -> float:
    """安全均值：空集合返回 0。"""
    items = list(values)
    return round(sum(items) / len(items), 4) if items else 0.0
