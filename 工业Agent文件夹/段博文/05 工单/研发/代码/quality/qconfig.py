"""
质量平台配置：路径、运行环境、版本信息。

重要约定：
1. 工单05 只写自己的 data 目录；工单04 的 backend 与 data 只读引用。
2. 评测前把 04 的 AGENT_DB_PATH / AGENT_TRACE_DIR 指到 05 自己的目录，
   避免污染 04 的演示库与 Trace。
3. 所有外部系统 MOCK、LLM OFFLINE，并在报告中显式标注。
"""
import os
import subprocess
import sys
from pathlib import Path

# ---------- 路径 ----------
QUALITY_ROOT = Path(__file__).resolve().parent                 # 05 工单/研发/代码/quality
CODE_ROOT = QUALITY_ROOT.parent                                 # 05 工单/研发/代码
WORKORDER_05 = QUALITY_ROOT.parents[2]                          # 05 工单
WORKORDER_ROOT = QUALITY_ROOT.parents[3]                        # 工业Agent工单成品
BACKEND_04 = Path(os.environ.get("QUALITY_BACKEND_DIR",
                                 str(WORKORDER_ROOT / "04 工单" / "研发" / "代码" / "backend")))
KB_04 = Path(os.environ.get("QUALITY_KB_DIR", str(BACKEND_04 / "data" / "kb")))

DATA_DIR = QUALITY_ROOT / "data"
TRACE_DIR = DATA_DIR / "traces"
REPORT_DIR = DATA_DIR / "reports"
BADCASE_DIR = DATA_DIR / "badcases"
GOLDEN_DIR = DATA_DIR / "golden"
FEEDBACK_DIR = DATA_DIR / "feedback"
FLYWHEEL_DIR = DATA_DIR / "flywheel"
DASHBOARD_DIR = QUALITY_ROOT / "dashboard"

for _d in (DATA_DIR, TRACE_DIR, REPORT_DIR, BADCASE_DIR, GOLDEN_DIR,
           FEEDBACK_DIR, FLYWHEEL_DIR):
    _d.mkdir(parents=True, exist_ok=True)

GOLDEN_JSONL = GOLDEN_DIR / "golden_test_set.jsonl"
GOLDEN_CSV = GOLDEN_DIR / "golden_test_set.csv"
GOLDEN_VERSION = GOLDEN_DIR / "golden_version.json"
BADCASE_JSONL = Path(os.environ.get("QUALITY_BADCASE_FILE",
                                    str(BADCASE_DIR / "badcases.jsonl")))
BADCASE_ISSUES = BADCASE_JSONL.parent / "git_issues.md"
TRACE_SAMPLE = TRACE_DIR / "sample-04.jsonl"


def ensure_backend_path() -> None:
    """把工单04 backend 加入 sys.path（只读引用，不修改其文件）。"""
    path = str(BACKEND_04)
    if path not in sys.path:
        sys.path.insert(0, path)


def configure_env(profile: str = "optimized", scada_mode: str = "mock",
                  cache_enabled: str = "0") -> None:
    """在导入 04 代码之前设置隔离环境变量。

    - AGENT_DB_PATH / AGENT_TRACE_DIR 指向 05 的 data 目录；
    - VECTOR_BACKEND=tfidf、NEO4J_URI="" 避免离线环境连接探测超时；
    - LLM_MODE=offline、SCADA/ERP/EAM=mock 明确标注离线与模拟。
    """
    os.environ.setdefault("AGENT_DB_PATH", str(DATA_DIR / "agent_quality.db"))
    os.environ.setdefault("AGENT_TRACE_DIR", str(TRACE_DIR))
    os.environ.setdefault("AGENT_BACKUP_DIR", str(DATA_DIR / "backups"))
    os.environ.setdefault("AGENT_UPLOAD_DIR", str(DATA_DIR / "uploads"))
    os.environ["LLM_MODE"] = "offline"
    os.environ["SCADA_MODE"] = scada_mode
    os.environ["ERP_MODE"] = "mock"
    os.environ["EAM_MODE"] = "mock"
    os.environ["VECTOR_BACKEND"] = "tfidf"
    os.environ["NEO4J_URI"] = ""
    os.environ["RETRIEVAL_PROFILE"] = profile
    os.environ["CACHE_ENABLED"] = cache_enabled
    os.environ["PERSIST_DIAGNOSES"] = "0"
    os.environ["PERSIST_COST"] = "0"
    os.environ["AUDIT_HTTP"] = "0"


def init_backend_db() -> None:
    """初始化 04 的隔离数据库（幂等），评测与 API 启动前调用。"""
    ensure_backend_path()
    from app import database  # noqa: WPS433
    database.init_db()


def git_sha(short: bool = False) -> str:
    """读取 05 本地仓库 HEAD SHA；无仓库或未提交时返回 UNCOMMITTED。"""
    cmd = ["git", "rev-parse", "--short", "HEAD"] if short else ["git", "rev-parse", "HEAD"]
    try:
        out = subprocess.run(cmd, cwd=str(WORKORDER_05), capture_output=True,
                             text=True, timeout=10)
        sha = out.stdout.strip()
        return sha or "UNCOMMITTED"
    except Exception:
        return "UNCOMMITTED"


def git_dirty() -> bool:
    """工作区是否有未提交改动（报告标注用）。"""
    try:
        out = subprocess.run(["git", "status", "--porcelain"], cwd=str(WORKORDER_05),
                             capture_output=True, text=True, timeout=10)
        return bool(out.stdout.strip())
    except Exception:
        return True


def dataset_sha() -> str:
    """返回最后一次修改 Golden Set 数据文件的提交 SHA（真正的测试集版本号）。"""
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%H", "--",
                              "研发/代码/quality/data/golden/golden_test_set.jsonl"],
                             cwd=str(WORKORDER_05), capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or "UNCOMMITTED"
    except Exception:
        return "UNCOMMITTED"


def versions() -> dict:
    """报告关联的版本信息：模型 / Prompt / 知识库 / 检索档。"""
    return {
        "commit_sha": git_sha(),
        "dataset_commit_sha": dataset_sha(),
        "commit_dirty": git_dirty(),
        "llm_mode": os.getenv("LLM_MODE", "offline"),
        "llm_model": "Qwen2.5-72B-Instruct / Qwen2.5-7B-Instruct",
        "llm_version": "OFFLINE-local-deterministic-v1",
        "prompt_version": "diagnosis-narrative-v1.2",
        "kb_version": "04-kb-2026.09 (8 docs / read-only)",
        "retrieval_profile": os.getenv("RETRIEVAL_PROFILE", "optimized"),
        "scada": "MOCK", "erp": "MOCK", "eam": "MOCK",
        "python": sys.version.split()[0],
    }
