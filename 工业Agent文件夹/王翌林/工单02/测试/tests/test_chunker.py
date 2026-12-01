# -*- coding: utf-8 -*-
"""加载与切块单元测试。"""
from pathlib import Path

from mvp_rag.chunker import MDChunker
from mvp_rag.config import Config
from mvp_rag.loader import Document, MarkdownLoader


def test_loader_reads_knowledge_base():
    loader = MarkdownLoader(Config.KB_DIR)
    docs = loader.load_all()
    assert len(docs) >= 17
    assert all(d.char_count > 0 for d in docs)
    assert any(d.doc_id.endswith("50个故障案例库.md") for d in docs)


def test_chunker_respects_size_and_metadata():
    text = "# 标题A\n\n" + ("这是一段用于测试的工业设备故障排查说明。" * 80) + "\n\n## 标题B\n\n第二段内容。"
    doc = Document(doc_id="demo.md", text=text, source_path="demo.md")
    chunks = MDChunker().split_document(doc)
    assert chunks
    # 常规块不超过 chunk_size；重叠兜底允许轻微超出
    assert max(c.length for c in chunks) <= Config.CHUNK_SIZE + 5
    assert chunks[0].doc_id == "demo.md"
    assert chunks[0].section == "标题A"
    assert chunks[-1].section in ("标题A", "标题B")


def test_chunker_section_tracking():
    text = "# 第一章\n\n内容一" * 1 + "\n\n## 第一节\n\n" + "内容二" * 400
    doc = Document(doc_id="x.md", text=text, source_path="x.md")
    chunks = MDChunker().split_document(doc)
    assert len(chunks) >= 2
    assert chunks[-1].section == "第一节"
    # chunk_id 唯一
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_loader_missing_dir():
    try:
        MarkdownLoader(Path("/tmp/not_exist_kb_12345")).load_all()
        assert False, "应抛出 FileNotFoundError"
    except FileNotFoundError:
        pass
