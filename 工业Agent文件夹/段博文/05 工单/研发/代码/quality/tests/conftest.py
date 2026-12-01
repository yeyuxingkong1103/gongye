"""pytest 前置：把 quality 目录加入导入路径，并设置隔离数据目录。"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("AGENT_TRACE_DIR", str(ROOT / "data" / "traces"))
os.environ.setdefault("AGENT_DB_PATH", str(ROOT / "data" / "agent_test.db"))
