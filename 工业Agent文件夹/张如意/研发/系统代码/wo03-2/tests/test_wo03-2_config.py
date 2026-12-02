"""工单03-2 工程化：检索超参配置化 + 配置版本进入缓存键。"""
import sys
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
sys.path.insert(0, str(DELIVERY))
sys.path.insert(0, str(WO / "src"))

from config_loader import DEFAULT, load_retrieval_config  # noqa: E402
import hybrid  # noqa: E402
from slang import cache_key  # noqa: E402


def test_three_experiment_configs_exist_and_parse():
    root = DELIVERY / "configs" / "retrieval"
    files = {p.name for p in root.glob("*.yaml")}
    assert {"hybrid_default.yaml", "baseline_dense_only.yaml",
            "graphrag_experiment.yaml"} <= files
    default = load_retrieval_config(DEFAULT)
    assert default["config_version"] and default["fusion"]["rrf_k"] == 60
    assert default["reranker"]["timeout_s"] == 3 and default["reranker"]["retries"] == 2
    baseline = load_retrieval_config(root / "baseline_dense_only.yaml")
    assert baseline["dense"]["top_k"] == 3
    assert baseline["graph"]["enabled"] is False
    graph = load_retrieval_config(root / "graphrag_experiment.yaml")
    assert graph["graph"]["enabled"] is True
    assert graph["graph"]["weight"] == 0.30


def test_runtime_uses_config_and_version_invalidates_cache():
    cfg = load_retrieval_config(DEFAULT)
    assert hybrid.INDEX_VERSION == cfg["config_version"]
    assert hybrid.RRF_K == cfg["fusion"]["rrf_k"]
    assert hybrid.RERANK_TIMEOUT == cfg["reranker"]["timeout_s"]
    assert hybrid.RERANK_RETRY == cfg["reranker"]["retries"]
    k1 = cache_key("retrieve", "ERR04 怎么修", "hybrid-v1.1-20261201")
    k2 = cache_key("retrieve", "ERR04 怎么修", "hybrid-v1.2-20261202")
    assert k1 != k2  # 配置版本变更 → 缓存键变化 → 旧缓存自动失效
