"""
工单03-3 工业数据访问层。

职责：
1. 加载知识库 Markdown 并按标题切分为“语义分块”（对应 03-1 的锚点分块成果）；
2. 加载工业知识图谱离线镜像（生产环境替换为 Neo4j 驱动）；
3. 加载 Scada-LTS 测点快照（MOCK 数据，字段对齐真实 REST API）。
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from app import config


@dataclass
class KnowledgeChunk:
    """知识分块：保留来源文件与章节路径，保证证据可溯源。"""
    doc_id: str
    source: str
    section: str
    content: str
    tokens: List[str] = field(default_factory=list)


def tokenize(text: str) -> List[str]:
    """轻量中英文分词：英文/数字整词 + 中文二元组，兼顾工业型号与故障码。"""
    text = text.lower()
    ascii_tokens = re.findall(r"[a-z0-9][a-z0-9\-_.]*", text)  # 型号、故障码、参数名
    han = re.sub(r"[^\u4e00-\u9fa5]", "", text)                # 仅保留汉字
    bigrams = [han[i:i + 2] for i in range(max(0, len(han) - 1))]  # 中文二元组
    unigrams = list(han)                                        # 单字，提升短查询召回
    return ascii_tokens + bigrams + unigrams


class IndustrialDataStore:
    """工业数据仓库：进程内单例，首次访问时加载全部静态数据。"""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._loaded = False
        return cls._instance

    def __init__(self):
        if self._loaded:
            return
        self.kb_chunks: List[KnowledgeChunk] = self._load_kb()
        self.graph: Dict = self._load_json(config.GRAPH_FILE)
        self.scada: Dict = self._load_json(config.SCADA_FILE)
        self.devices = {d["device_id"]: d for d in self.graph.get("devices", [])}
        self._loaded = True

    # ---------- 加载 ----------
    @staticmethod
    def _load_json(path: Path) -> Dict:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _load_kb(self) -> List[KnowledgeChunk]:
        """按 Markdown 标题切块：每个三级标题（### 案例 xx）作为一个独立证据单元。"""
        chunks: List[KnowledgeChunk] = []
        for path in sorted(config.KB_DIR.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            current_title = path.stem
            buffer: List[str] = []
            seq = 0

            def flush():
                nonlocal seq, buffer
                body = "\n".join(buffer).strip()
                if body:
                    seq += 1
                    chunks.append(KnowledgeChunk(
                        doc_id=f"{path.stem}-{seq:03d}",
                        source=path.name,
                        section=current_title,
                        content=body,
                        tokens=tokenize(current_title + " " + body),
                    ))
                buffer = []

            for line in text.splitlines():
                if re.match(r"^#{1,3}\s+", line):
                    flush()
                    current_title = re.sub(r"^#{1,3}\s+", "", line).strip()
                else:
                    buffer.append(line)
            flush()
        return chunks

    # ---------- 查询辅助 ----------
    def get_device(self, device_id: str) -> Dict:
        return self.devices.get(device_id, {})

    def find_device_by_text(self, text: str) -> str:
        """从自然语言中定位设备：优先设备号，其次“门机03”等口语描述。"""
        upper = text.upper()
        for device_id in self.devices:
            if device_id.upper() in upper:
                return device_id
        for device_id, dev in self.devices.items():
            short = dev["device_name"].replace("港口", "").replace("号", "")
            if short and short in text:
                return device_id
        if "门机" in text and "03" in text:
            return "EQ-PORT-CRANE-03"
        if "门机" in text and "07" in text:
            return "EQ-PORT-CRANE-07"
        if ("输送线" in text or "二车间" in text) and ("电机" in text):
            return "EJ2-A01-M-003"
        if "3#" in text or "3号" in text:
            return "EJ2-A01-F-003"
        return "EQ-PORT-CRANE-03"  # 默认演示设备（前端会显式选择）

    def default_device(self) -> str:
        return "EQ-PORT-CRANE-03"


def get_store() -> IndustrialDataStore:
    """获取全局数据仓库实例。"""
    return IndustrialDataStore()
