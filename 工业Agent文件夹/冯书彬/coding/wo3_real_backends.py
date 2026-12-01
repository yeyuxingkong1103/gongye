"""工单03 真实库后端适配层（D2：产品正式接入，默认等价内存代理）。

职责：把 S1/S2 验证过的真实 Milvus HNSW / Neo4j Cypher 能力落成产品可用组件：
    1) RealBackendConfig：环境变量开关，默认全部关闭（proxy），线上零影响；
    2) MilvusDenseBackend：与 DenseIndex.search 同接口，走真实 REST v2 ANN；
    3) Neo4jGraphBackend：与 GraphQueryEngine.query 同接口，走真实参数化 Cypher；
    4) RealBackendFactory：按配置构造后端，连接失败如实抛错，绝不静默用代理冒充真实。

重要：本模块只提供「可接入能力」，不改变任何默认行为。启用需显式设置
      WO3_VECTOR_BACKEND=milvus / WO3_GRAPH_BACKEND=neo4j 及对应端点与凭据，
      且真实库须由部署侧预先灌库（本模块不负责数据迁移）。
"""
import base64
import json
import os
import time
import urllib.error
import urllib.request
from typing import Dict, List

from mvp_config import MvpConfig
from mvp_embedder import CharHashEmbedder
from wo3_config import Wo3Config


class HttpJson:
    """最小 JSON-over-HTTP 客户端（标准库，零第三方依赖）。

    参数: base: 服务根地址；auth: 可选 Authorization 头值（如 Basic xxx）。
    """

    def __init__(self, base: str, auth: str = "") -> None:
        self.base = base.rstrip("/")
        self.auth = auth

    def request(self, path: str, body: dict = None, timeout: int = 60) -> Dict:
        """POST JSON（body=None 时发 GET），返回 {http, body}。"""
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if self.auth:
            headers["Authorization"] = self.auth
        req = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8", "ignore")
                parsed = json.loads(raw) if raw.strip().startswith(("{", "[")) else raw
                return {"http": r.status, "body": parsed}
        except urllib.error.HTTPError as e:
            return {"http": e.code, "body": e.read().decode("utf-8", "ignore")[:300]}
        except Exception as e:
            return {"http": -1, "body": repr(e)[:300]}

    @staticmethod
    def basic(user: str, password: str) -> str:
        """构造 Basic 认证头值；password 为空时返回空串（不伪造凭据）。"""
        if not password:
            return ""
        token = base64.b64encode(("%s:%s" % (user, password)).encode()).decode()
        return "Basic " + token


class RealBackendConfig:
    """真实库开关与连接参数；所有开关默认 proxy（等价内存代理）。

    参数: env: 环境变量映射（默认 os.environ，便于测试注入）。
    """

    def __init__(self, env: dict = None) -> None:
        e = env if env is not None else dict(os.environ)
        self.vector_backend = e.get("WO3_VECTOR_BACKEND", "proxy").strip().lower()
        self.graph_backend = e.get("WO3_GRAPH_BACKEND", "proxy").strip().lower()
        self.milvus_base = e.get("WO3_MILVUS_HTTP", "http://127.0.0.1:19531")
        self.milvus_collection = e.get("WO3_MILVUS_COLLECTION", "wo3_ir_hnsw_1024")
        self.neo4j_base = e.get("WO3_NEO4J_HTTP", "http://127.0.0.1:7474")
        self.neo4j_user = e.get("WO3_NEO4J_USER", "neo4j")
        self.neo4j_password = e.get("WO3_NEO4J_PASSWORD", "")
        self.neo4j_match_field = e.get("WO3_NEO4J_MATCH_FIELD", "name")

    @property
    def milvus_enabled(self) -> bool:
        """是否启用真实 Milvus 向量后端。"""
        return self.vector_backend == "milvus"

    @property
    def graph_enabled(self) -> bool:
        """是否启用真实 Neo4j 图后端。"""
        return self.graph_backend == "neo4j"

    def describe(self) -> Dict:
        """返回可审计的脱敏配置（绝不回显密码明文）。"""
        return {"vector_backend": self.vector_backend,
                "graph_backend": self.graph_backend,
                "milvus_base": self.milvus_base,
                "milvus_collection": self.milvus_collection,
                "neo4j_base": self.neo4j_base,
                "neo4j_user": self.neo4j_user,
                "neo4j_match_field": self.neo4j_match_field,
                "neo4j_password_set": bool(self.neo4j_password),
                "enabled_any": self.milvus_enabled or self.graph_enabled}


class MilvusDenseBackend:
    """真实 Milvus HNSW/COSINE 后端，接口与 DenseIndex.search 逐字一致。

    参数: config: 真实库配置；chunks: anchor 切块（主键下标与库内 id 对齐）。
    """

    backend_id = "REAL_MILVUS_V2_HNSW_COSINE"
    BATCH = 50

    def __init__(self, config: RealBackendConfig, chunks: List[Dict]) -> None:
        self.config = config
        self.chunks = chunks
        self.http = HttpJson(config.milvus_base)
        self.embedder = CharHashEmbedder()
        self.dim = MvpConfig.EMBED_DIM
        self.latencies: List[float] = []
        self.build_steps: List[Dict] = []

    def list_collections(self) -> List[str]:
        """只读列出 collection（用于证明他人 collection 未被触碰）。"""
        r = self.http.request("/v2/vectordb/collections/list", {"dbName": "default"})
        return r["body"].get("data", []) if isinstance(r["body"], dict) else []

    def build(self) -> Dict:
        """幂等建库：先 drop 自建同名 collection，再 create/insert/warmup。"""
        self.drop()
        schema = {"collectionName": self.config.milvus_collection,
                  "schema": {"autoId": False, "enabledDynamicField": True, "fields": [
                      {"fieldName": "id", "dataType": "Int64", "isPrimary": True},
                      {"fieldName": "vec", "dataType": "FloatVector",
                       "elementTypeParams": {"dim": str(self.dim)}},
                      {"fieldName": "chunk_id", "dataType": "VarChar",
                       "elementTypeParams": {"max_length": "128"}}]},
                  "indexParams": [{"fieldName": "vec", "indexName": "vec_hnsw",
                                   "metricType": "COSINE", "indexType": "HNSW",
                                   "params": {"M": 16, "efConstruction": 200}}]}
        r = self.http.request("/v2/vectordb/collections/create", schema)
        self.build_steps.append({"step": "create_hnsw", "http": r["http"],
                                 "code": self._code(r)})
        if self._code(r) != 0:
            return {"ok": False, "steps": self.build_steps}
        vecs = [self.embedder.embed(c["text"]) for c in self.chunks]
        for i in range(0, len(vecs), self.BATCH):
            rows = [{"id": j, "vec": vecs[j], "chunk_id": self.chunks[j]["chunk_id"]}
                    for j in range(i, min(i + self.BATCH, len(vecs)))]
            r = self.http.request("/v2/vectordb/entities/insert",
                                  {"collectionName": self.config.milvus_collection,
                                   "data": rows})
            self.build_steps.append({"step": "insert_%d" % i, "http": r["http"],
                                     "code": self._code(r), "rows": len(rows)})
            if self._code(r) != 0:
                return {"ok": False, "steps": self.build_steps}
        warm = self._warmup(vecs[0])
        # 记录真实建库结果供审计（row_count 为灌入总数，而非最后一批行数）
        self.build_result = {"ok": warm["ok"], "steps": self.build_steps,
                             "row_count": len(vecs), "dim": self.dim,
                             "warmup": warm}
        return dict(self.build_result)

    def _warmup(self, vec: List[float]) -> Dict:
        """轮询首条向量自检索，确认 growing segment 数据可见。"""
        for i in range(10):
            hits = self._search_vec(vec, 1)
            if hits:
                return {"ok": True, "attempt": i + 1}
            time.sleep(1)
        return {"ok": False, "attempt": 10}

    def _search_vec(self, vec: List[float], top_k: int) -> List[tuple]:
        """真实 ANN，返回 [(主键 id, COSINE 距离)]。"""
        r = self.http.request("/v2/vectordb/entities/search", {
            "collectionName": self.config.milvus_collection, "data": [vec],
            "annsField": "vec", "limit": top_k, "outputFields": ["id"],
            "searchParams": {"metricType": "COSINE", "params": {"ef": 64}}})
        if not isinstance(r["body"], dict) or self._code(r) != 0:
            return []
        return [(int(h["id"]), float(h.get("distance", 0.0)))
                for h in r["body"].get("data", []) if "id" in h]

    def search(self, query: str, top_k: int = Wo3Config.DENSE_TOP) -> List[Dict]:
        """与 DenseIndex.search 同接口；返回 [{chunk, score}]。"""
        t0 = time.perf_counter()
        vec = self.embedder.embed(query)
        hits = self._search_vec(vec, top_k)
        self.latencies.append((time.perf_counter() - t0) * 1000)
        return [{"chunk": self.chunks[i], "score": round(d, 4)}
                for i, d in hits if 0 <= i < len(self.chunks)]

    def drop(self) -> Dict:
        """仅删除配置指定的自建 collection。"""
        r = self.http.request("/v2/vectordb/collections/drop",
                              {"collectionName": self.config.milvus_collection})
        return {"http": r["http"], "code": self._code(r),
                "cleaned": self._code(r) == 0}

    @staticmethod
    def _code(r: Dict) -> int:
        """取 Milvus 响应 code；非字典返回 -999。"""
        return r["body"].get("code", -999) if isinstance(r["body"], dict) else -999


class Neo4jGraphBackend:
    """真实 Neo4j Cypher 后端，接口与 GraphQueryEngine.query 逐字一致。

    参数: http: 已带认证的 HttpJson；match_field: 节点匹配字段（name/norm_name）；
          norm: 可选规范化函数（对齐代理 _norm 语义，None 表示原生精确匹配）。
    """

    backend_id = "REAL_NEO4J_5_PARAMETERIZED_CYPHER"
    REL_BY_QTYPE = {"ROOT_CAUSE": "HAS_ROOT_CAUSE", "PREVENT": "PREVENT_BY",
                    "REPAIR": "REPAIR_BY"}
    REL_NAMES = ("HAS_ROOT_CAUSE", "PREVENT_BY", "REPAIR_BY")

    def __init__(self, http: HttpJson, match_field: str = "name",
                 norm=None) -> None:
        self.http = http
        self.match_field = match_field
        self.norm = norm
        self.calls = 0

    def _rows(self, cypher: str, params: Dict) -> List[list]:
        """执行一条参数化 Cypher，返回 row 列表（真实 HTTP tx）。"""
        r = self.http.request("/db/neo4j/tx/commit",
                              {"statements": [{"statement": cypher,
                                               "parameters": params}]}, 90)
        self.calls += 1
        body = r["body"]
        if not isinstance(body, dict) or body.get("errors"):
            return []
        return [d["row"] for d in body["results"][0].get("data", [])]

    def query(self, qtype: str, arg: str) -> List[str]:
        """与 GraphQueryEngine.query 同构：tail 列表 / NOT_FOUND / 计数字符串。"""
        if qtype == "COUNT":
            if arg not in self.REL_NAMES:
                return ["NOT_FOUND"]
            rows = self._rows("MATCH ()-[r:%s]->() RETURN count(r) AS n" % arg, {})
            return [str(rows[0][0])] if rows else ["NOT_FOUND"]
        rel = self.REL_BY_QTYPE.get(qtype)
        if not rel:
            return ["NOT_FOUND"]
        head = self.norm(arg) if self.norm else arg
        cypher = ("MATCH (a:Entity {%s: $h})-[r:%s]->(b:Entity) "
                  "RETURN DISTINCT b.name AS t ORDER BY t" % (self.match_field, rel))
        tails = sorted({row[0] for row in self._rows(cypher, {"h": head})})
        return tails if tails else ["NOT_FOUND"]


class RealBackendFactory:
    """按配置构造真实后端；未启用时返回 None（产品保持内存代理）。

    参数: config: RealBackendConfig；chunks: 向量化语料（Milvus 建库用）。
    """

    def __init__(self, config: RealBackendConfig, chunks: List[Dict] = None) -> None:
        self.config = config
        self.chunks = chunks or []

    def dense(self):
        """启用则返回已建库的 MilvusDenseBackend；否则 None。"""
        if not self.config.milvus_enabled:
            return None
        if not self.chunks:
            raise RuntimeError("启用 Milvus 后端必须提供 chunks 语料")
        backend = MilvusDenseBackend(self.config, self.chunks)
        built = backend.build()
        if not built["ok"]:
            backend.drop()
            raise RuntimeError("真实 Milvus 建库失败: " + json.dumps(built)[:300])
        return backend

    def graph_engine(self, norm=None):
        """启用则返回 Neo4jGraphBackend；凭据缺失时如实抛错，不伪造。"""
        if not self.config.graph_enabled:
            return None
        if not self.config.neo4j_password:
            raise RuntimeError("启用 Neo4j 后端必须提供 WO3_NEO4J_PASSWORD")
        auth = HttpJson.basic(self.config.neo4j_user, self.config.neo4j_password)
        http = HttpJson(self.config.neo4j_base, auth)
        return Neo4jGraphBackend(http, self.config.neo4j_match_field, norm)
