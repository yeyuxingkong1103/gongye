"""MVP 离线建库：挂载工单01确立的 17 份 Markdown 资产并固定切块入库。

职责：从知识库 zip 读取全部 Markdown，按 section 标注来源，切块后写入向量库。
注意：loader 仅做字符读取，不做版面分析或语义感知（工单强制的基线缺陷）。
"""
import re
import zipfile
from typing import List, Tuple

from mvp_chunker import FixedCharChunker
from mvp_config import MvpConfig
from mvp_vectordb import MemoryVectorDB


class MvpIngestor:
    """知识库挂载、纯字符加载与固定切块的编排器。"""

    def __init__(self, chunker: FixedCharChunker = None) -> None:
        """初始化建库器。"""
        self.chunker = chunker or FixedCharChunker(
            MvpConfig.CHUNK_SIZE, MvpConfig.CHUNK_OVERLAP,
            MvpConfig.SEPARATORS)

    def load_documents(self) -> List[Tuple[str, str]]:
        """从 zip 读取 17 份核心 Markdown，返回 (相对路径, 正文)。"""
        docs = []
        with zipfile.ZipFile(MvpConfig.KB_ZIP) as zf:
            for name in zf.namelist():
                if not name.startswith(MvpConfig.KB_PREFIX):
                    continue
                if not name.endswith(".md"):
                    continue
                rel = name[len(MvpConfig.KB_PREFIX):]
                # 只挂载工单01确立的 8 大业务目录，排除 resume/README 等非知识资产
                business_dirs = ("制度文件/", "故障库/", "点检标准/", "备件管理/",
                                 "台账与票样/", "应急演练/", "保养计划/", "培训材料/")
                if not rel.startswith(business_dirs):
                    continue
                docs.append((rel, zf.read(name).decode("utf-8",
                                           errors="replace")))
        return docs

    def build_index(self, db: MemoryVectorDB) -> List[dict]:
        """对所有文档切块入库，返回 chunk 清单（含来源与章节标注）。"""
        manifest = []
        counter = 0
        for rel, content in self.load_documents():
            sections = self._split_sections(content)
            for section_title, body in sections:
                for piece in self.chunker.split(body):
                    chunk_id = f"C{counter:04d}"
                    db.add(chunk_id, rel, section_title, piece)
                    manifest.append({
                        "chunk_id": chunk_id, "source_doc": rel,
                        "section": section_title, "char_len": len(piece),
                    })
                    counter += 1
        return manifest

    @staticmethod
    def _split_sections(text: str) -> List[Tuple[str, str]]:
        """按 Markdown 标题粗切章节（仅供来源标注，不改变切块内容）。"""
        matches = list(re.finditer(r"^(#{1,4})\s+(.+)$", text, re.M))
        if not matches:
            return [("全文", text)]
        out = []
        for i, m in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            out.append((m.group(2).strip(), text[m.start():end]))
        return out
