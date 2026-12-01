"""预下载 BGE 嵌入模型，验证可达性（运行一次即可缓存到本地）。"""
import os

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from sentence_transformers import SentenceTransformer

m = SentenceTransformer("BAAI/bge-large-zh-v1.5", device="cpu")
v = m.encode(["变频器报 ERR04 怎么修"], normalize_embeddings=True)
print("BGE model ready, vec shape:", v.shape)
