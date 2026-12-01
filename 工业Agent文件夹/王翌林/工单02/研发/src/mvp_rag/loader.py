# -*- coding: utf-8 -*-
"""通用 Markdown 加载器。

对应基线要求：使用通用字符读取器（等价于 LangChain 的 TextLoader /
UnstructuredMarkdownLoader），只做纯文本读取，不做版面分析、不抽取表格结构，
从而有意保留"通用方案在工业文档上的先天缺陷"。
"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List


@dataclass
class Document:
    """一篇源文档。

    Attributes:
        doc_id: 相对知识库根目录的路径，作为文档唯一标识（如 "故障库/50个故障案例库.md"）。
        text: 原始文本内容。
        source_path: 绝对路径。
        char_count: 字符数，便于统计与观测。
    """

    doc_id: str
    text: str
    source_path: str
    char_count: int = 0

    def __post_init__(self) -> None:
        self.char_count = len(self.text)


class MarkdownLoader:
    """批量加载知识库目录下的 .md 文件。

    只做通用字符读取：
      * 不识别标题层级、表格、代码块；
      * 不做 OCR、不做版面还原；
      * 不清理页眉页脚。
    这样后续固定切块才会出现"表格被拦腰切断、表头与数据分离"的真实缺陷。
    """

    def __init__(self, kb_dir: Path, encoding: str = "utf-8") -> None:
        self.kb_dir = Path(kb_dir)
        self.encoding = encoding

    def load_file(self, path: Path) -> Document:
        """读取单个 Markdown 文件。"""
        text = path.read_text(encoding=self.encoding, errors="replace")
        rel = path.relative_to(self.kb_dir).as_posix()
        return Document(doc_id=rel, text=text, source_path=str(path))

    def load_all(self) -> List[Document]:
        """递归加载目录下全部 .md 文件，按路径排序保证可复现。"""
        if not self.kb_dir.exists():
            raise FileNotFoundError(f"知识库目录不存在：{self.kb_dir}")
        files = sorted(p for p in self.kb_dir.rglob("*.md") if p.is_file())
        docs = [self.load_file(p) for p in files]
        if not docs:
            raise FileNotFoundError(f"知识库目录下没有 Markdown 文件：{self.kb_dir}")
        return docs

    def iter_docs(self) -> Iterable[Document]:
        """流式迭代（大目录时使用）。"""
        for path in sorted(self.kb_dir.rglob("*.md")):
            if path.is_file():
                yield self.load_file(path)
