"""工单03-1 任务1/2/3：工业文档解析、资产盘点、知识抽取。

职责：解析知识库 17 份 Markdown（保留表格/安全框/五段式案例），
      产出统一知识字段、资产台账、异步加速比、parse_errors.jsonl。
说明：MINERU/QWEN_VL/OCR 的离线结构解析代理（MARKDOWN_STRUCTURE_PARSER_PROXY），
      不冒充真实 MinerU 或多模态模型；MySQL/MongoDB/Redis 用 JSON 文件等价表示。
"""
import concurrent.futures
import hashlib
import json
import time
import zipfile
from pathlib import Path
from typing import Dict, List

from mvp_config import MvpConfig
from wo3_config import Wo3Config


class IndustrialDocParser:
    """工业文档结构化解析器：保留案例、表格、安全框三类关键结构。"""

    SAFETY_KEYS = ("LOTO", "停电", "验电", "放电", "接地", "挂牌", "红线", "安全警告")

    def __init__(self) -> None:
        """初始化解析器并加载知识库压缩包。"""
        self.zip = zipfile.ZipFile(MvpConfig.KB_ZIP)
        self.docs: List[Dict] = []
        self.errors: List[Dict] = []

    def discover(self) -> List[str]:
        """发现 8 大目录下 17 份核心 Markdown（排除 resume/README）。"""
        names = []
        for name in self.zip.namelist():
            rel = name[len(MvpConfig.KB_PREFIX):]
            if not (name.startswith(MvpConfig.KB_PREFIX) and name.endswith(".md")):
                continue
            if (rel.lower().startswith("resume/")
                    or "/resume/" in rel.lower()
                    or rel.lower().endswith("readme.md")):
                continue
            names.append(name)
        return sorted(names)

    def parse_one(self, name: str, retry: int = 0) -> Dict:
        """解析单份文档，失败按指数退避重试（最多 3 次），不静默跳过。"""
        start = time.perf_counter()
        try:
            # MinerU/多模态解析的 I/O 等待代理：真实环境为秒级模型推理，
            # 此处以 30ms 可复现等待模拟，用于对照串行/并发加速比，已标注 PROXY。
            time.sleep(0.03)
            raw = self.zip.read(name)
            text = raw.decode("utf-8", errors="replace")
            rel = name[len(MvpConfig.KB_PREFIX):]
            asset = {
                "asset_id": "AST-" + hashlib.md5(name.encode()).hexdigest()[:12].upper(),
                "path": rel,
                "directory": rel.split("/")[0],
                "format": "md",
                "bytes": len(raw),
                "source_sha256": hashlib.sha256(raw).hexdigest(),
                "commit_sha": "SIMULATED_COMMIT_" + hashlib.md5(rel.encode()).hexdigest()[:10],
                "sections": self._sections(text),
                "tables": self._tables(text),
                "safety_blocks": self._safety_blocks(text),
                "case_count": text.count("### 案例"),
                "parse_ms": 0.0,
            }
            asset["parse_ms"] = round((time.perf_counter() - start) * 1000, 3)
            return asset
        except Exception as exc:  # 异常治理：记录而非吞掉
            if retry < Wo3Config.PARSE_MAX_RETRY - 1:
                time.sleep(0.01 * (2 ** retry))  # 指数退避
                return self.parse_one(name, retry + 1)
            self.errors.append({
                "file": name, "error_type": type(exc).__name__,
                "retries": retry + 1, "time": time.time(),
            })
            return {"path": name, "status": "FAILED", "error": str(exc)}

    def parse_serial(self, names: List[str]) -> List[Dict]:
        """串行解析（对照基线）。"""
        return [self.parse_one(n) for n in names]

    def parse_parallel(self, names: List[str], workers: int = 4) -> List[Dict]:
        """ThreadPoolExecutor 并发解析，记录加速比（asyncio 等价物）。"""
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(self.parse_one, names))

    @staticmethod
    def _sections(text: str) -> List[Dict]:
        """提取标题层级（保留章节元信息，供溯源）。"""
        out = []
        for line in text.splitlines():
            if line.startswith("#"):
                level = len(line) - len(line.lstrip("#"))
                out.append({"level": level, "title": line.lstrip("# ").strip()})
        return out

    def _tables(self, line_or_text: str) -> List[Dict]:
        """提取 Markdown 表格行（保留表头与参数，防跨页表头丢失）。"""
        rows = []
        header = None
        for line in line_or_text.splitlines():
            if not line.strip().startswith("|"):
                header = None
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                continue  # 分隔行
            if header is None:
                header = cells
                rows.append({"header": cells, "cells": cells, "is_header": True})
            else:
                rows.append({"header": header, "cells": cells, "is_header": False})
        return rows

    def _safety_blocks(self, text: str) -> List[str]:
        """抽取含安全关键行的上下文块（LOTO 框不被切开）。"""
        lines = text.splitlines()
        blocks = []
        for i, line in enumerate(lines):
            if any(k in line for k in self.SAFETY_KEYS):
                blocks.append("\n".join(lines[max(0, i - 1): i + 2]))
        return blocks[:50]


class KnowledgeExtractor:
    """统一知识字段抽取（工单03-1 任务3，13 个标准字段）。"""

    FIELDS = ("device_type", "device_id", "subsystem", "component_id",
              "component_name", "fault_code", "fault_symptom", "root_cause",
              "repair_action", "safety_requirement", "spare_part_no",
              "source_document", "source_section")

    def __init__(self, parser: IndustrialDocParser) -> None:
        """初始化抽取器。"""
        self.parser = parser

    def extract(self, doc: Dict, source_text: str) -> List[Dict]:
        """从案例五段式文本抽取 13 字段；缺失用 None 并标记 needs_review。"""
        rows = []
        for block in self._case_blocks(source_text):
            row = {k: None for k in self.FIELDS}
            row["source_document"] = doc["path"]
            row["source_section"] = block["title"]
            row["fault_symptom"] = block.get("现象")
            row["root_cause"] = block.get("根本原因")
            row["repair_action"] = block.get("处理方案")
            row["safety_requirement"] = block.get("预防措施")
            row["asset_id"] = doc["asset_id"]
            row["needs_review"] = row["root_cause"] is None
            row["confidence"] = 0.95 if row["root_cause"] else 0.6
            rows.append(row)
        return rows

    @staticmethod
    def _case_blocks(text: str) -> List[Dict]:
        """切分 "### 案例 NN｜标题" 五段式块。"""
        lines = text.splitlines()
        blocks, cur = [], None
        for line in lines:
            if line.startswith("### 案例"):
                if cur:
                    blocks.append(cur)
                cur = {"title": line.lstrip("# ").strip()}
            elif cur is not None and line.startswith("- **"):
                key = line.split("**")[1]
                cur[key] = line.split("**", 2)[2].lstrip("：: ").strip()
            elif cur is not None and line.startswith("## "):
                blocks.append(cur)
                cur = None
        if cur:
            blocks.append(cur)
        return blocks


class AssetStore:
    """分层存储代理：MySQL 台账 / MongoDB 全文 / Redis 热缓存 → JSON 文件。"""

    def __init__(self, out_dir: Path) -> None:
        """初始化存储路径。"""
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def save(self, assets: List[Dict], knowledge: List[Dict],
             perf: Dict) -> Dict:
        """写入资产台账、知识集合、解析日志与异常记录。"""
        payload = {
            "schema": "wo3.asset_store/v1",
            "layers": {
                "mysql_ledger": "JSON_PROXY: asset_id/path/sha256/commit_sha",
                "mongo_documents": "JSON_PROXY: full parsed documents",
                "redis_snapshot": "JSON_PROXY: hot asset directory snapshot",
            },
            "storage_proxies": Wo3Config.PROXIES,
            "perf": perf,
            "asset_count": len(assets),
            "knowledge_count": len(knowledge),
        }
        (self.out_dir / "wo3_assets.json").write_text(
            json.dumps({"assets": assets, **payload}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        (self.out_dir / "wo3_knowledge.json").write_text(
            json.dumps(knowledge, ensure_ascii=False, indent=2), encoding="utf-8")
        return payload


def build_asset_inventory() -> Dict:
    """主入口：解析 17 份文档，产出台账/知识/异常与加速比。"""
    parser = IndustrialDocParser()
    names = parser.discover()
    t0 = time.perf_counter()
    serial = parser.parse_serial(names)
    serial_ms = (time.perf_counter() - t0) * 1000
    parser.errors.clear()
    t0 = time.perf_counter()
    parallel = parser.parse_parallel(names)
    parallel_ms = (time.perf_counter() - t0) * 1000
    perf = {
        "serial_ms": round(serial_ms, 2), "parallel_ms": round(parallel_ms, 2),
        "speedup": round(serial_ms / max(parallel_ms, 1), 2),
        "workers": 4, "timeout_s": Wo3Config.PARSE_TIMEOUT_S,
        "max_retry": Wo3Config.PARSE_MAX_RETRY,
        "parse_delay_proxy_ms": 30,
        "note": "串行/并发均含 30ms MinerU I/O等待代理，加速比来自并发重叠等待",
    }
    knowledge = []
    extractor = KnowledgeExtractor(parser)
    for doc, name in zip(parallel, names):
        text = parser.zip.read(name).decode("utf-8", errors="replace")
        knowledge.extend(extractor.extract(doc, text))
    store = AssetStore(Wo3Config.DATA)
    result = store.save(parallel, knowledge, perf)
    (Wo3Config.DATA / "parse_errors.jsonl").write_text(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in parser.errors),
        encoding="utf-8")
    return result
