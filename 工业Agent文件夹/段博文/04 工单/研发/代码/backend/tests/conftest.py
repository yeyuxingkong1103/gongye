"""测试前置：使用独立临时数据库与 Trace 目录，避免污染演示数据。"""
import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="ia_test_"))
os.environ["AGENT_DB_PATH"] = str(_TMP / "test.db")
os.environ["AGENT_TRACE_DIR"] = str(_TMP / "traces")
os.environ["AGENT_BACKUP_DIR"] = str(_TMP / "backups")
os.environ["AGENT_UPLOAD_DIR"] = str(_TMP / "uploads")
os.environ["VECTOR_BACKEND"] = "tfidf"
os.environ["NEO4J_URI"] = ""
os.environ["LLM_MODE"] = "offline"
os.environ["SCADA_MODE"] = "mock"
os.environ["CACHE_ENABLED"] = "1"
os.environ["AUDIT_HTTP"] = "0"

import pytest  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def init_database():
    """所有用例前先建表，避免非 HTTP 用例访问未初始化的库。"""
    from app import database
    database.init_db()
    yield
