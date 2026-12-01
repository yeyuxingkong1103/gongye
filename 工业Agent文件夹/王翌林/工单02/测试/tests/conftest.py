# -*- coding: utf-8 -*-
"""pytest 公共配置：把 src 加入 import 路径。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))
