"""知识库装载与故障案例解析。

负责把 data/kb 下的 Markdown 资产读成 Document，并解析《50个故障案例库》
的五段式结构，产出结构化 FaultCase，供切块、抽取、图谱使用。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .config import get_settings
from .models import Document, FaultCase

# 案例标题行：### 案例 01｜电机启动即跳闸
CASE_HEADING = re.compile(r"^###\s*案例\s*(\d+)\s*[｜|]\s*(.+?)\s*$", re.M)
# 五段式字段：- **现象**：xxx
FIELD_PATTERN = re.compile(r"^-\s*\*\*(现象|排查步骤|根本原因|处理方案|预防措施)\*\*[：:]\s*(.+)$", re.M)
# 工业短代码：ERR04 / KM1 / SP-INV-IGBT-03
CODE_PATTERN = re.compile(r"\b(?:ERR\d{2,3}|[A-Z]{2,3}\d{1,3}|SP-[A-Z0-9-]+)\b")


class KbLoader:
    """遍历知识库目录，产出 Document 列表。"""

    def __init__(self, kb_dir: Optional[Path] = None) -> None:
        self.kb_dir = Path(kb_dir or get_settings().kb_dir)

    def iter_markdown(self) -> List[Path]:
        """列出所有 Markdown 资产（忽略 README 与 git 元数据）。"""
        files = []
        for path in self.kb_dir.rglob("*.md"):
            if path.name.lower() == "readme.md":
                continue
            files.append(path)
        return sorted(files)

    @staticmethod
    def _doc_id(path: Path) -> str:
        """基于相对路径生成稳定 doc_id（同名不同目录也不冲突）。"""
        return "DOC-" + hashlib.md5(str(path).encode("utf-8")).hexdigest()[:10]

    def load(self) -> List[Document]:
        """读取全部文档，category 取上级目录名。"""
        docs: List[Document] = []
        for path in self.iter_markdown():
            rel = path.relative_to(self.kb_dir)
            category = rel.parts[0] if len(rel.parts) > 1 else "根目录"
            content = path.read_text(encoding="utf-8", errors="ignore")
            docs.append(Document(
                doc_id=self._doc_id(path),
                source=str(rel).replace("\\", "/"),
                category=category,
                content=content,
                metadata={"size": len(content), "filename": path.name},
            ))
        return docs

    def inventory(self) -> List[dict]:
        """资产盘点：文件数、格式、大小、分类（工单01/04 要求）。"""
        rows = []
        for path in self.iter_markdown():
            rel = path.relative_to(self.kb_dir)
            rows.append({
                "source": str(rel).replace("\\", "/"),
                "category": rel.parts[0] if len(rel.parts) > 1 else "根目录",
                "format": path.suffix.lstrip("."),
                "size_bytes": path.stat().st_size,
                "doc_id": self._doc_id(path),
            })
        return rows


class CaseParser:
    """解析《50个故障案例库.md》的五段式案例。"""

    def __init__(self, kb_dir: Optional[Path] = None) -> None:
        self.kb_dir = Path(kb_dir or get_settings().kb_dir)

    @staticmethod
    def split_blocks(content: str) -> List[Tuple[str, str, str]]:
        """把文档切成 [(案例号, 标题, 正文块), ...]。"""
        matches = list(CASE_HEADING.finditer(content))
        blocks = []
        for idx, m in enumerate(matches):
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content)
            body = content[start:end].strip()
            blocks.append((m.group(1), m.group(2).strip(), body))
        return blocks

    @staticmethod
    def parse_fields(body: str) -> Dict[str, str]:
        """提取五段式字段文本。"""
        fields = {}
        for m in FIELD_PATTERN.finditer(body):
            fields[m.group(1)] = m.group(2).strip()
        return fields

    @staticmethod
    def _split_steps(raw: str) -> List[str]:
        """把「①…②…」排查步骤拆成列表。"""
        parts = re.split(r"[①②③④⑤⑥⑦⑧⑨⑩]", raw)
        return [p.strip("；;。 ") for p in parts if p.strip("；;。 ")]

    def parse_supplement(self) -> List[FaultCase]:
        """解析《补充案例_起升变频器ERR04过流.md》（教学补充）。"""
        path = self.kb_dir / "故障库" / "补充案例_起升变频器ERR04过流.md"
        if not path.exists():
            return []
        content = path.read_text(encoding="utf-8", errors="ignore")
        fields = self.parse_fields(content)
        return [FaultCase(
            case_id="CASE-51", category="变频器",
            title="主起升汇川变频器 ERR04 加速过流",
            phenomenon=fields.get("现象", ""),
            steps=self._split_steps(fields.get("排查步骤", "")),
            root_cause=fields.get("根本原因", ""),
            solution=fields.get("处理方案", ""),
            prevention=fields.get("预防措施", ""),
            fault_code="ERR04", spare_part="SP-INV-IGBT-03",
            safety_required=True, source="故障库/补充案例_起升变频器ERR04过流.md",
        )]

    def parse_case_library(self) -> List[FaultCase]:
        """解析案例库，返回结构化 FaultCase 列表。"""
        path = self.kb_dir / "故障库" / "50个故障案例库.md"
        if not path.exists():
            return []
        content = path.read_text(encoding="utf-8", errors="ignore")
        cases = []
        # 先定位每个案例所属分类：通过最近的「# 第X类：…」标题判断
        category_spans = [(m.start(), m.group(1))
                          for m in re.finditer(r"^#\s*第[一二三四五]类[：:](.+)", content, re.M)]
        for case_no, title, body in self.split_blocks(content):
            fields = self.parse_fields(body)
            # 找该案例前最近的分类标题
            pos = content.find(f"案例 {case_no}")
            category = "未知"
            for span, name in category_spans:
                if span < pos:
                    category = name.strip()
            codes = CODE_PATTERN.findall(body)
            safety = ("LOTO" in body) or ("停电" in body) or ("验电" in body)
            spare = ""
            for code in codes:
                if code.startswith("SP-"):
                    spare = code
                    break
            cases.append(FaultCase(
                case_id=f"CASE-{case_no}",
                category=category,
                title=title,
                phenomenon=fields.get("现象", ""),
                steps=self._split_steps(fields.get("排查步骤", "")),
                root_cause=fields.get("根本原因", ""),
                solution=fields.get("处理方案", ""),
                prevention=fields.get("预防措施", ""),
                fault_code=codes[0] if codes else None,
                spare_part=spare or None,
                safety_required=safety,
                source="故障库/50个故障案例库.md",
            ))
        return cases
