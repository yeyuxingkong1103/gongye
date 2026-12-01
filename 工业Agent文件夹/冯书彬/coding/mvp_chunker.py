"""通用固定字符切块器。

职责：复现 RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50,
      separators=["\\n\\n","\\n"," ",""]) 的无语义感知切块行为。
故意保留其缺陷：Markdown 表格会被拦腰切断、安全红线首行可能落入上一块。
"""
from typing import List


class FixedCharChunker:
    """按字符数递归切分文本，不做版面分析或语义感知。"""

    def __init__(self, chunk_size: int = 500, chunk_overlap: int = 50,
                 separators: List[str] = None) -> None:
        """初始化切块器。

        Args:
            chunk_size: 单块最大字符数。
            chunk_overlap: 相邻块重叠字符数。
            separators: 递归分隔符优先级列表。
        """
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.separators = separators or ["\n\n", "\n", " ", ""]

    def split(self, text: str) -> List[str]:
        """将单篇文档切成固定长度的字符块列表。"""
        chunks: List[str] = []
        self._recursive_split(text, self.separators, chunks)
        return [c for c in chunks if c.strip()]

    def _recursive_split(self, text: str, seps: List[str],
                         out: List[str]) -> None:
        """按分隔符优先级递归拆分，直到每段不超过 chunk_size。"""
        if len(text) <= self.chunk_size:
            out.append(text)
            return
        # 选择当前可用的最高优先级分隔符
        sep, rest = seps[0], seps[1:]
        if sep == "":
            self._sliding_window(text, out)
            return
        parts = text.split(sep)
        if len(parts) == 1:  # 该分隔符无效，降级到下一优先级
            self._recursive_split(text, rest or [""], out)
            return
        buf = ""
        for part in parts:
            candidate = part if not buf else buf + sep + part
            if len(candidate) <= self.chunk_size:
                buf = candidate
            else:
                if buf:
                    out.append(buf)
                    buf = part[-self.chunk_overlap:] + sep + part \
                        if len(part) > self.chunk_size else part
                else:
                    self._recursive_split(part, rest or [""], out)
        if buf:
            out.append(buf)

    def _sliding_window(self, text: str, out: List[str]) -> None:
        """无分隔符时用滑动窗口强制切分（体现固定切块的生硬性）。"""
        step = self.chunk_size - self.chunk_overlap
        start = 0
        while start < len(text):
            out.append(text[start:start + self.chunk_size])
            start += step
