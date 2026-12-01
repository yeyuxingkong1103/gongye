# -*- coding: utf-8 -*-
"""
通用文档加载器（MVP 故意使用"通用字符读取"）
===========================================
工单02 的基线要求：**不做任何版面分析与标记抽取**，只把 Markdown 原样读成文本，
保留"这是我故意留下的通用方案缺陷"——表格会被后续固定切块切碎。

对外只暴露两个类：
    Document      —— 一份源文档（含来源、目录、全文）
    TextLoader    —— 扫描 8 大目录，返回 Document 列表
"""
from dataclasses import dataclass
from pathlib import Path
from typing import List

from .config import SETTINGS


@dataclass
class Document:
    """一份源文档的最小描述。

    doc_id : 稳定编号（相对路径），用于检索结果溯源
    source : 展示用来源（目录/文件名），如 "故障库/50个故障案例库.md"
    folder : 一级目录名（故障库、点检标准 ...），用于分类统计
    text   : 全文
    """
    doc_id: str
    source: str
    folder: str
    text: str


class TextLoader:
    """通用文本加载器：等价于 LangChain 的 TextLoader / UnstructuredMarkdownLoader。

    它只做三件事：找文件、读字符串、记录来源。
    不做标题抽取、不做表格识别、不做语义分块——这些都属于工单03 的增强范围。
    """

    def __init__(self, kb_dir: Path = None, suffix: str = ".md"):
        self.kb_dir = Path(kb_dir or SETTINGS.kb_dir)
        self.suffix = suffix

    def load_all(self) -> List[Document]:
        """递归加载知识库目录下全部 Markdown 文件，按路径排序保证可复现。"""
        if not self.kb_dir.exists():
            raise FileNotFoundError("知识库目录不存在：%s" % self.kb_dir)

        docs: List[Document] = []
        # 用 rglob 递归扫描；sorted 保证每次运行顺序一致（评测可复现的前提）
        for fp in sorted(self.kb_dir.rglob("*%s" % self.suffix)):
            if not fp.is_file():
                continue
            # 读取失败（编码异常）时直接暴露，不静默跳过，避免"少文件"却无感知
            text = fp.read_text(encoding="utf-8")
            rel = fp.relative_to(self.kb_dir).as_posix()
            parts = rel.split("/")
            docs.append(Document(
                doc_id=rel,
                source=rel,                       # 展示用来源 = 目录/文件名
                folder=parts[0] if len(parts) > 1 else "根目录",
                text=text,
            ))
        return docs

    def stats(self, docs: List[Document]) -> dict:
        """统计资产规模（供评测报告/验收脚本引用，避免手填数字）。"""
        by_folder = {}
        for d in docs:
            by_folder.setdefault(d.folder, {"files": 0, "chars": 0})
            by_folder[d.folder]["files"] += 1
            by_folder[d.folder]["chars"] += len(d.text)
        return {
            "files": len(docs),
            "chars": sum(len(d.text) for d in docs),
            "folders": len(by_folder),
            "by_folder": by_folder,
        }
