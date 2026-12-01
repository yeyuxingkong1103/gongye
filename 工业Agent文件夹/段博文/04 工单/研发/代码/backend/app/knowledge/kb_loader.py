"""
知识服务装配层。

启动时一次性完成：文档解析 → 语义分块 → 向量索引 → 图谱加载 → 黑话注册 →
混合检索器装配 → 备件目录解析入库。其他模块只通过 KnowledgeService.get()
获取只读单例，避免每次请求重复建索引。
"""
import json
import logging
import re
import threading
from typing import Dict, List

from app import config, database
from app.knowledge.document_parser import DocumentParser, KnowledgeChunk
from app.knowledge.graph_store import IndustrialGraph
from app.knowledge.hybrid_retriever import HybridRetriever
from app.knowledge.slang import SlangNormalizer
from app.knowledge.vector_store import VectorStore

logger = logging.getLogger(__name__)


class KnowledgeService:
    """知识服务单例：持有分块、索引、图谱与检索器。"""

    _instance = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self.chunks: List[KnowledgeChunk] = []
        self.graph = IndustrialGraph()
        self.normalizer = SlangNormalizer()
        self.vector_store: VectorStore = None  # type: ignore
        self.retriever: HybridRetriever = None  # type: ignore
        self.spares: List[Dict] = []

    @classmethod
    def get(cls) -> "KnowledgeService":
        """线程安全的懒加载单例。"""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    svc = cls()
                    svc.build()
                    cls._instance = svc
        return cls._instance

    def build(self) -> None:
        """构建全部知识资产。"""
        self.graph.load()
        parser = DocumentParser()
        self.chunks = parser.parse_directory(config.KB_DIR)
        self.normalizer.register_from_graph(self.graph.graph)
        self.vector_store = VectorStore(self.chunks).build()
        self.retriever = HybridRetriever(self.chunks, self.vector_store, self.normalizer, self.graph)
        self.spares = self._load_spares()
        logger.info("知识服务就绪：%s，向量后端=%s，图谱=%s",
                    {"chunks": len(self.chunks)}, self.vector_store.backend, self.graph.backend)

    # ---------- 备件目录 ----------
    def _load_spares(self) -> List[Dict]:
        """从《备件安全库存表》解析备件，并补充图谱短代码专用件。"""
        path = config.KB_DIR / "备件安全库存表.md"
        parts: List[Dict] = []
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if len(cells) < 10 or not cells[0].isdigit():
                    continue
                seq = int(cells[0])
                try:
                    parts.append({
                        "part_no": f"SP-KB-{seq:03d}", "name": cells[1], "model": cells[2],
                        "brand": cells[3], "unit": cells[4], "stock": int(cells[5]),
                        "safety_stock": int(cells[6]), "lead_days": int(cells[7]),
                        "supplier": cells[8], "abc": cells[9],
                    })
                except ValueError:
                    continue
        parts.extend(self._extra_parts())
        self._sync_spares(parts)
        return parts

    @staticmethod
    def _extra_parts() -> List[Dict]:
        """图谱短代码专用备件（教学编码），保证关键件库存可查。"""
        return [
            {"part_no": "SP-INV-IGBT-03", "name": "IGBT 功率模块组件（教学编码）", "model": "MD500-IGBT-KIT",
             "brand": "汇川", "unit": "套", "stock": 1, "safety_stock": 1, "lead_days": 45,
             "supplier": "汇川授权代理", "abc": "A"},
            {"part_no": "SP-BRK-RES-01", "name": "制动电阻及回路器件（教学编码）", "model": "BR-5.5kW",
             "brand": "通用", "unit": "套", "stock": 2, "safety_stock": 1, "lead_days": 14,
             "supplier": "电气商行", "abc": "B"},
            {"part_no": "SP-INV-G120", "name": "变频器 SINAMICS G120 PM240-2 5.5kW", "model": "PM240-2",
             "brand": "西门子", "unit": "台", "stock": 1, "safety_stock": 1, "lead_days": 30,
             "supplier": "西门子授权代理", "abc": "A"},
            {"part_no": "SP-BEAR-6208", "name": "深沟球轴承 6208-2Z", "model": "6208-2Z",
             "brand": "SKF", "unit": "套", "stock": 4, "safety_stock": 2, "lead_days": 14,
             "supplier": "SKF 授权轴承商", "abc": "B"},
            {"part_no": "SP-FUSE-RT16", "name": "熔断器+熔芯 RT16-32A", "model": "RT16-32A",
             "brand": "国标", "unit": "套", "stock": 10, "safety_stock": 4, "lead_days": 7,
             "supplier": "电气商行", "abc": "C"},
            {"part_no": "SP-CONT-LC1D18", "name": "交流接触器 LC1D18M7", "model": "LC1D18M7",
             "brand": "施耐德", "unit": "台", "stock": 8, "safety_stock": 3, "lead_days": 10,
             "supplier": "施耐德授权分销", "abc": "B"},
            {"part_no": "SP-MCCB-NSX100", "name": "塑壳断路器 NSX100F TMD100 3P3D", "model": "NSX100F",
             "brand": "施耐德", "unit": "台", "stock": 2, "safety_stock": 1, "lead_days": 14,
             "supplier": "施耐德授权分销（蓝格赛）", "abc": "B"},
            {"part_no": "SP-FAN-CAB-01", "name": "柜顶轴流风扇 380V Φ120", "model": "Φ120-380V",
             "brand": "通用", "unit": "套", "stock": 6, "safety_stock": 3, "lead_days": 7,
             "supplier": "柜体配套商", "abc": "C"},
        ]

    @staticmethod
    def _sync_spares(parts: List[Dict]) -> None:
        """把备件目录幂等写入业务库，供 ERP 工具与前端查询。"""
        for p in parts:
            database.execute(
                """INSERT INTO spare_parts(part_no,name,model,brand,unit,stock,safety_stock,lead_days,abc,supplier)
                   VALUES(?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(part_no) DO UPDATE SET stock=excluded.stock,
                   safety_stock=excluded.safety_stock, lead_days=excluded.lead_days""",
                (p["part_no"], p["name"], p["model"], p["brand"], p["unit"],
                 p["stock"], p["safety_stock"], p["lead_days"], p["abc"], p["supplier"]),
            )

    # ---------- 只读查询 ----------
    def find_spares(self, code: str, keyword: str = "", limit: int = 5) -> List[Dict]:
        """按故障码映射 + 名称关键词查备件。"""
        required = self.graph.spares_for(code)
        rows: List[Dict] = []
        for item in required:
            row = database.query_one("SELECT * FROM spare_parts WHERE part_no=?", (item["part_no"],))
            if row:
                row["quantity"] = item.get("quantity", 1)
                rows.append(row)
        if keyword:
            extra = database.query(
                "SELECT * FROM spare_parts WHERE name LIKE ? OR model LIKE ? LIMIT ?",
                (f"%{keyword}%", f"%{keyword}%", limit),
            )
            seen = {r["part_no"] for r in rows}
            rows.extend([r for r in extra if r["part_no"] not in seen][:limit - len(rows)])
        return rows[:limit]

    def stats(self) -> Dict:
        """知识资产统计。"""
        return {
            "chunks": len(self.chunks),
            "sources": sorted({c.source for c in self.chunks}),
            "vector": self.vector_store.stats(),
            "graph": self.graph.snapshot(),
            "spares": len(self.spares),
        }

    def dump_chunk_map(self) -> Dict[str, str]:
        """导出 doc_id → 正文，评测时用于证据溯源。"""
        return {c.doc_id: c.content for c in self.chunks}


def warm_up() -> Dict:
    """启动预热：建库 + 建索引，返回统计。"""
    database.init_db()
    svc = KnowledgeService.get()
    return svc.stats()
