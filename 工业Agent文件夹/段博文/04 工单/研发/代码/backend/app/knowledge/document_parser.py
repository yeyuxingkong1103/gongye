"""
工业维护文档多模态解析与语义分块。

支持：
1. Markdown / 纯文本维护文档（故障案例库、安全红线、点检表、备件表）；
2. PDF 维护手册（可选 pymupdf，未安装时给出明确提示）；
3. 现场照片/铭牌图片：登记文件名与类型，OCR 结果由上传接口的轻量解析器补充。

分块原则：按标题切分，保留“来源文件 + 章节路径”，保证每条证据可溯源；
超长章节再按段落二次切分，重叠 80 字，避免切断排查步骤。
"""
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class KnowledgeChunk:
    """知识分块：doc_id 唯一，metadata 携带案例号/故障码/设备类型等检索特征。"""
    doc_id: str
    source: str
    section: str
    content: str
    metadata: Dict[str, str] = field(default_factory=dict)


class DocumentParser:
    """维护文档解析器：面向知识库目录批量产出分块。"""

    MAX_CHARS = 900       # 单块上限，避免一次塞入过多背景稀释检索
    OVERLAP = 80          # 二次切分重叠字符数

    def parse_directory(self, kb_dir: Path) -> List[KnowledgeChunk]:
        """遍历目录，解析所有 .md/.txt/.pdf 文件。"""
        chunks: List[KnowledgeChunk] = []
        for path in sorted(kb_dir.iterdir()):
            if path.suffix.lower() in (".md", ".txt"):
                chunks.extend(self.parse_markdown(path))
            elif path.suffix.lower() == ".pdf":
                chunks.extend(self.parse_pdf(path))
        return chunks

    def parse_markdown(self, path: Path) -> List[KnowledgeChunk]:
        """按 #/##/### 标题切块；每个三级标题（如“案例 04”）独立成块。"""
        text = path.read_text(encoding="utf-8", errors="ignore")
        title = path.stem
        buffer: List[str] = []
        out: List[KnowledgeChunk] = []
        seq = 0

        def flush() -> None:
            nonlocal seq, buffer
            body = "\n".join(buffer).strip()
            buffer = []
            if not body:
                return
            for piece in self._split_long(body):
                seq += 1
                meta = self._extract_meta(title, body)
                out.append(KnowledgeChunk(
                    doc_id=f"{title}-{seq:03d}", source=path.name,
                    section=title, content=piece, metadata=meta,
                ))

        for line in text.splitlines():
            if re.match(r"^#{1,3}\s+", line):
                flush()
                title = re.sub(r"^#{1,3}\s+", "", line).strip()
            else:
                buffer.append(line)
        flush()
        return out

    def parse_pdf(self, path: Path) -> List[KnowledgeChunk]:
        """解析 PDF 维护手册：按页提取文本，再按段落聚合。"""
        try:
            import pymupdf  # type: ignore
        except Exception:
            return [KnowledgeChunk(
                doc_id=path.stem + "-pdf", source=path.name, section=path.stem,
                content=f"[PDF 未解析] 需要安装 pymupdf 才能解析 {path.name}",
                metadata={"type": "pdf", "status": "SKIPPED"},
            )]
        doc = pymupdf.open(str(path))
        out: List[KnowledgeChunk] = []
        for page_no, page in enumerate(doc, start=1):
            text = page.get_text().strip()
            if not text:
                continue
            for seq, piece in enumerate(self._split_long(text), start=1):
                out.append(KnowledgeChunk(
                    doc_id=f"{path.stem}-p{page_no:03d}-{seq:02d}", source=path.name,
                    section=f"{path.stem} 第{page_no}页", content=piece,
                    metadata={"type": "pdf", "page": str(page_no)},
                ))
        return out

    def _split_long(self, text: str) -> List[str]:
        """超长章节按段落 + 重叠窗口切分。"""
        if len(text) <= self.MAX_CHARS:
            return [text]
        pieces, start = [], 0
        while start < len(text):
            end = min(start + self.MAX_CHARS, len(text))
            if end < len(text):
                cut = text.rfind("\n", start + 200, end)
                end = cut if cut > start else end
            pieces.append(text[start:end].strip())
            if end >= len(text):
                break
            start = max(end - self.OVERLAP, start + 1)
        return [p for p in pieces if p]

    @staticmethod
    def _extract_meta(title: str, body: str) -> Dict[str, str]:
        """抽取案例号、故障码、设备类型等检索特征（未命中则留空）。"""
        meta: Dict[str, str] = {"title": title}
        case = re.search(r"案例\s*(\d{1,2})", title)
        if case:
            meta["case_no"] = case.group(1).zfill(2)
        codes = re.findall(r"\b(ERR\d{2}|F\d{4}|E-[A-Z]{2,3}|KM\d|QF\d)\b", title + "\n" + body)
        if codes:
            meta["fault_codes"] = ",".join(sorted(set(codes)))
        for kind in ("电机", "PLC", "伺服", "通讯", "传感器"):
            if kind in title:
                meta["equipment_type"] = kind
                break
        return meta

    def parse_nameplate(self, filename: str) -> Dict[str, str]:
        """设备铭牌/现场照片的轻量解析：从文件名约定提取设备号与类型。"""
        name = Path(filename).stem
        device = ""
        match = re.search(r"(EQ-[A-Z]+-[A-Z]+-\d+|EJ2-[A-Z0-9]+-[A-Z]-\d+|XN-[A-Z]+-[A-Z]-\d+)", name.upper())
        if match:
            device = match.group(1)
        kind = "nameplate" if "铭牌" in name else "fault_scene"
        return {"device_no": device, "kind": kind, "note": f"现场上传：{filename}"}


def chunk_summary(chunks: List[KnowledgeChunk]) -> Dict[str, int]:
    """统计分块结果，供启动日志与验收脚本使用。"""
    files = {c.source for c in chunks}
    return {"files": len(files), "chunks": len(chunks)}
