# -*- coding: utf-8 -*-
"""目录资产盘点：扫描源仓库，统计格式、大小、业务分类并生成资产台账。"""
import os
from pathlib import Path
from typing import Dict, List

from . import config
from .models import AssetRecord
from .utils import make_asset_id, sha256_bytes

# 八大业务目录（与源仓库 README 的目录结构一致）
CATEGORY_ORDER = [
    "制度文件", "点检标准", "保养计划", "故障库",
    "应急演练", "台账与票样", "备件管理", "培训材料",
]
SUPPORTED_EXT = {".md", ".pdf", ".docx", ".xlsx", ".png", ".jpg", ".jpeg"}


class AssetInventory:
    """扫描 `data/source` 下的原始资产，输出可入库的 AssetRecord 列表。"""

    def __init__(self, source_dir: Path = config.SOURCE_DIR) -> None:
        self.source_dir = Path(source_dir)

    @staticmethod
    def category_of(rel_path: str) -> str:
        """按相对路径判定业务分类，兼容 `repo/` 与 `generated/` 两层包装。

        生成的多格式文件（docx/pdf/xlsx）按文件名归回原始业务目录，
        这样资产台账的“8 大目录覆盖”不会因为多格式副本而被稀释。
        """
        parts = list(Path(rel_path).parts)
        if parts and parts[0] == "repo":
            parts = parts[1:]
        if parts and parts[0] == "generated":
            name = parts[-1]
            if "备件" in name:
                return "备件管理"
            if "应急预案" in name:
                return "应急演练"
            return "制度文件"
        if parts and parts[0] == "images":
            return "原型界面"
        if parts and parts[0] == "drawings":
            return "多模态图纸"
        if parts and parts[0] in CATEGORY_ORDER:
            return parts[0]
        return "根目录"

    def scan(self) -> List[AssetRecord]:
        """递归扫描支持的文件，生成资产记录（不做解析）。"""
        records: List[AssetRecord] = []
        for path in sorted(self.source_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_EXT:
                continue
            rel = path.relative_to(self.source_dir).as_posix()
            data = path.read_bytes()
            records.append(AssetRecord(
                asset_id=make_asset_id(rel),
                rel_path=rel,
                file_name=path.name,
                file_ext=path.suffix.lower(),
                biz_category=self.category_of(rel),
                size_bytes=len(data),
                source_hash=sha256_bytes(data),
                repo_commit=config.REPO_VERSION,
            ))
        return records

    def statistics(self, records: List[AssetRecord]) -> Dict:
        """统计文件数量、格式分布、大小与分类覆盖。"""
        by_ext: Dict[str, int] = {}
        by_cat: Dict[str, int] = {}
        total_size = 0
        for r in records:
            by_ext[r.file_ext] = by_ext.get(r.file_ext, 0) + 1
            by_cat[r.biz_category] = by_cat.get(r.biz_category, 0) + 1
            total_size += r.size_bytes
        covered = [c for c in CATEGORY_ORDER if by_cat.get(c, 0) > 0]
        return {
            "file_count": len(records),
            "total_size_kb": round(total_size / 1024, 1),
            "by_ext": by_ext,
            "by_category": by_cat,
            "category_coverage": f"{len(covered)}/8",
            "doc_count_excluding_images": sum(1 for r in records if r.file_ext != ".png"),
        }


def detect_commit(source_dir: Path = config.SOURCE_DIR) -> str:
    """若源目录是 Git 仓库则读取真实 HEAD，否则用配置中的占位 Commit。"""
    head = Path(source_dir) / ".git" / "HEAD"
    if not head.exists():
        return config.REPO_VERSION
    try:
        ref = head.read_text(encoding="utf-8").strip().split()[-1]
        sha = (Path(source_dir) / ".git" / ref).read_text(encoding="utf-8").strip()
        return sha or config.REPO_VERSION
    except Exception:  # noqa: BLE001
        return config.REPO_VERSION


def env_flag(name: str, default: str = "0") -> bool:
    """环境变量布尔开关。"""
    return os.getenv(name, default) in {"1", "true", "True", "yes"}
