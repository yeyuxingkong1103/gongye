"""可插拔 embedding：本地 bge 语义向量（首选） + 字符 hash 降级。

设计原则（不破坏既有交付）：
- 默认 USE_BGE_EMBED=0 → 走 hash，96 条既有测试与基线数字保持不变、可复现。
- USE_BGE_EMBED=1 → 加载本地缓存的 bge-small-zh-v1.5，返回真语义向量。
- 模型加载失败自动回退 hash 并在 LAST_BACKEND 标注，绝不静默编造。
- 所有调用方（hash_embed）签名不变，零改动升级。
"""
from __future__ import annotations
import hashlib
import math
import os
import re
from pathlib import Path

MODEL_ID = os.environ.get("BGE_MODEL", "BAAI/bge-small-zh-v1.5")
USE_BGE = os.environ.get("USE_BGE_EMBED", "0") == "1"
LAST_BACKEND = "hash"
_MODEL = None
_DIM = 512


def _setup_offline():
    """有本地缓存才开离线，避免 transformers 对不存在文件反复 HEAD 探测卡十几分钟。"""
    cache = Path(os.environ.get("HF_HOME", str(Path.home() / ".cache" / "huggingface")))
    if (cache / "hub").is_dir():
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


def _load_model():
    global _MODEL, _DIM, LAST_BACKEND
    if _MODEL is not None:
        return _MODEL
    if not USE_BGE:
        return None
    try:
        _setup_offline()
        from sentence_transformers import SentenceTransformer
        # MODEL_ID 可为 HF repo id（走缓存）或本地绝对路径（如 D:/zg6/bge-m3）
        model_ref = MODEL_ID if os.path.isdir(MODEL_ID) else MODEL_ID
        _MODEL = SentenceTransformer(model_ref, local_files_only=os.path.isdir(MODEL_ID))
        _DIM = int(_MODEL.get_sentence_embedding_dimension())
        LAST_BACKEND = f"bge:{MODEL_ID}"
        return _MODEL
    except Exception as e:  # noqa: BLE001
        LAST_BACKEND = f"hash(fallback:{type(e).__name__})"
        _MODEL = False  # 标记为已尝试，避免反复加载
        return None


def hash_vector(text: str, dim: int = 256) -> list[float]:
    vec = [0.0] * dim
    grams = re.findall(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]", text.lower())
    for g in grams:
        for n in (1, 2):
            for i in range(max(1, len(g) - n + 1)):
                h = hashlib.md5(g[i:i + n].encode("utf-8")).digest()
                idx = int.from_bytes(h[:4], "big") % dim
                vec[idx] += 1.0 if n == 1 else 0.5
    return _normalize(vec)


def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def embed(text: str, dim: int = 256) -> list[float]:
    """统一入口：有本地 bge 用语义向量，否则字符 hash。"""
    global LAST_BACKEND
    model = _load_model()
    if model:
        v = model.encode(text, normalize_embeddings=True, show_progress_bar=False)
        return [float(x) for x in v]
    LAST_BACKEND = "hash" if LAST_BACKEND == "hash" else LAST_BACKEND
    return hash_vector(text, dim)


def backend_info() -> dict:
    return {"use_bge_env": USE_BGE, "model": MODEL_ID if USE_BGE else None,
            "last_backend": LAST_BACKEND, "dim": _DIM if _MODEL else 256}
