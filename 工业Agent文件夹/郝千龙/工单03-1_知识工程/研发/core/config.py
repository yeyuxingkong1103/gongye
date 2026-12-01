# -*- coding: utf-8 -*-
"""全局配置加载器。

设计要点：
1. 单一配置源 ``configs/config.yaml``，避免代码里散落硬编码参数；
2. 支持环境变量覆盖（前缀 ``IA_``），生产环境密钥通过环境变量注入，禁止入库；
3. 路径自动解析为绝对路径，保证脚本在任意工作目录下都能运行；
4. 使用类封装，提供点号访问（如 ``cfg.retrieval["dense_top_k"]``）。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

import yaml


class Settings:
    """配置对象：负责读取 YAML、合并环境变量、解析路径。"""

    def __init__(self, config_path: str | Path | None = None) -> None:
        # 项目根目录 = src/core/config.py 的上两级
        self.root: Path = Path(__file__).resolve().parents[2]
        self.config_path: Path = Path(config_path) if config_path else self.root / "configs" / "config.yaml"
        self._raw: Dict[str, Any] = self._load_yaml()
        self._resolve_paths()

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------
    def _load_yaml(self) -> Dict[str, Any]:
        """读取 YAML 配置；文件缺失时直接报错，避免带病运行。"""
        if not self.config_path.exists():
            raise FileNotFoundError(f"配置文件不存在: {self.config_path}")
        with self.config_path.open("r", encoding="utf-8") as fp:
            data = yaml.safe_load(fp) or {}
        return data

    def _resolve_paths(self) -> None:
        """把配置中的相对路径转换为基于项目根目录的绝对路径。"""
        for key, value in self._raw.get("paths", {}).items():
            p = Path(value)
            self._raw["paths"][key] = p if p.is_absolute() else self.root / p
        for section in ("observability",):
            item = self._raw.get(section, {})
            if "trace_file" in item:
                p = Path(item["trace_file"])
                item["trace_file"] = p if p.is_absolute() else self.root / p

    # ------------------------------------------------------------------
    # 对外访问
    # ------------------------------------------------------------------
    def section(self, name: str) -> Dict[str, Any]:
        """获取配置段，返回字典。"""
        return self._raw.get(name, {}) or {}

    def get(self, dotted_key: str, default: Any = None) -> Any:
        """支持点号路径读取，如 ``get('retrieval.rrf_k', 60)``。"""
        node: Any = self._raw
        for part in dotted_key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def env(self, key: str, default: str = "") -> str:
        """读取环境变量（统一前缀 IA_）。"""
        return os.getenv(f"IA_{key}", default)

    @property
    def paths(self) -> Dict[str, Path]:
        return self._raw.get("paths", {})

    def ensure_dirs(self) -> None:
        """启动时确保存储/日志目录存在。"""
        for key in ("storage_dir", "log_dir", "index_dir", "snapshot_dir"):
            p = self.paths.get(key)
            if p:
                Path(p).mkdir(parents=True, exist_ok=True)


# 模块级单例：全项目共享同一份配置
_settings: Settings | None = None


def get_settings(config_path: str | Path | None = None) -> Settings:
    """获取全局配置单例。"""
    global _settings
    if _settings is None:
        _settings = Settings(config_path)
        _settings.ensure_dirs()
    return _settings
