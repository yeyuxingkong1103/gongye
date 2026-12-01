"""A3（T09）真实向量 / 图数据库能力探测。

职责：
    1) 对真实 Milvus 2.5.4（REST v2）做 HNSW 建库→插入→ANN 检索→自清理握手；
    2) 用现成 neo4j:5-community 镜像起一次性隔离容器，真实执行项目
       design/wo3_knowledge_graph.cypher 的 MERGE 语句，跑关系 / 多跳查询；
    3) 与既有代理口径（内存余弦 / 内存倒排）逐项对照，记录「代理 ≠ 真实」；
    4) 所有自建资源测完自清理，绝不触碰既有容器、数据、产品代码或 git 历史。
说明：仅探能力、不接入产品代码；结果落 test/data/a3_capability_probe.json；用法: python a3_capability_probe.py
"""
import base64
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "test/data"
CYPHER = ROOT / "design/wo3_knowledge_graph.cypher"
OUT = DATA / "a3_capability_probe.json"


class HttpJson:
    """最小 JSON over HTTP 客户端（标准库，零第三方依赖）。

    参数: base: 服务根地址；auth: 可选 Authorization 头值。
    """
    def __init__(self, base: str, auth: str = "") -> None:
        self.base = base.rstrip("/")
        self.auth = auth

    def request(self, path: str, body: dict = None, timeout: int = 60) -> dict:
        """POST JSON（body 为 None 时发 GET），返回 {http, body}。"""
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


class MilvusProbe:
    """真实 Milvus REST v2 能力握手：健康 / 列集 / HNSW 建检删。"""
    NAME = "t09_probe_cap"

    def __init__(self, base: str = "http://127.0.0.1:19531") -> None:
        """参数: base: Milvus HTTP 端点（rag-milvus 映射到 19531）。"""
        self.http = HttpJson(base)

    def hnsw_roundtrip(self) -> dict:
        """自建隔离 collection：HNSW 索引 → 插入 → ANN 检索 → 自清理。"""
        out = {"collection": self.NAME, "steps": [], "cleaned": False}
        create = {"collectionName": self.NAME,
                  "schema": {"autoId": False, "enabledDynamicField": True, "fields": [
                      {"fieldName": "id", "dataType": "Int64", "isPrimary": True},
                      {"fieldName": "vec", "dataType": "FloatVector",
                       "elementTypeParams": {"dim": "8"}},
                      {"fieldName": "txt", "dataType": "VarChar",
                       "elementTypeParams": {"max_length": "128"}}]},
                  "indexParams": [{"fieldName": "vec", "indexName": "vec_hnsw",
                                   "metricType": "COSINE", "indexType": "HNSW",
                                   "params": {"M": 16, "efConstruction": 200}}]}
        r = self.http.request("/v2/vectordb/collections/create", create)
        out["steps"].append({"step": "create_hnsw", "http": r["http"],
                             "code": self._code(r), "body": r["body"]})
        if self._code(r) != 0:
            self._drop(out)
            return out
        rows = [{"id": i, "vec": [1.0 if j == i % 8 else 0.0 for j in range(8)],
                 "txt": "chunk-%d" % i} for i in range(5)]
        r = self.http.request("/v2/vectordb/entities/insert",
                              {"collectionName": self.NAME, "data": rows})
        out["steps"].append({"step": "insert_5", "http": r["http"],
                             "code": self._code(r), "body": r["body"]})
        r = self.http.request("/v2/vectordb/entities/search", {
            "collectionName": self.NAME, "data": [[1.0, 0, 0, 0, 0, 0, 0, 0]],
            "annsField": "vec", "limit": 3, "outputFields": ["id", "txt"],
            "searchParams": {"metricType": "COSINE", "params": {"ef": 64}}})
        out["steps"].append({"step": "ann_search", "http": r["http"],
                             "code": self._code(r), "body": r["body"]})
        hits = []
        if isinstance(r["body"], dict) and isinstance(r["body"].get("data"), list):
            hits = [{"id": h.get("id"), "distance": h.get("distance"),
                     "txt": h.get("txt")} for h in r["body"]["data"]]
        out["top3"] = hits
        self._drop(out)
        return out

    def _drop(self, out: dict) -> None:
        """删除本探针自建的 collection，记录结果。"""
        r = self.http.request("/v2/vectordb/collections/drop",
                              {"collectionName": self.NAME})
        out["steps"].append({"step": "drop_self", "http": r["http"],
                             "code": self._code(r), "body": r["body"]})
        out["cleaned"] = self._code(r) == 0

    @staticmethod
    def _code(r: dict) -> int:
        """取 Milvus 响应 code；非字典返回 -999。"""
        return r["body"].get("code", -999) if isinstance(r["body"], dict) else -999

    def run(self) -> dict:
        """汇总 Milvus 能力证据：healthz(9092) + 列集 + HNSW 握手。"""
        res = HttpJson("http://127.0.0.1:9092").request("/healthz")
        health = {"http": res["http"], "body": res["body"]}
        cols = self.http.request("/v2/vectordb/collections/list", {"dbName": "default"})
        names = cols["body"].get("data", []) if isinstance(cols["body"], dict) else []
        rt = self.hnsw_roundtrip()
        ok = (health["http"] == 200 and isinstance(cols["body"], dict)
              and cols["body"].get("code") == 0
              and all(s["code"] == 0 for s in rt["steps"]) and rt["cleaned"])
        return {"endpoint": self.http.base, "instance": "rag-milvus / milvusdb:milvus:v2.5.4", "healthz": health, "collections": names, "hnsw": rt, "available": ok}


class Neo4jProbe:
    """用现成镜像起一次性隔离 Neo4j 容器，真实执行项目 Cypher。"""
    IMAGE = "neo4j:5-community"
    NAME = "t09_neo4j_probe"
    LABEL = "t09.probe=true"
    PASSWORD = "t09probe123"
    QUERIES = [
        "MATCH ()-[r]->() RETURN type(r) AS rel, count(*) AS n ORDER BY rel",
        "MATCH (n:Entity) RETURN count(n) AS nodes",
        "MATCH ()-[r]->() RETURN count(r) AS relations",
        "MATCH (a:Entity {name:'04'})-[r:HAS_ROOT_CAUSE]->(b) RETURN b.name AS cause",
        "MATCH p=(a:Entity {name:'01'})-[*1..2]->(x) RETURN length(p) AS hops, type(relationships(p)[0]) AS rel, x.name AS tail LIMIT 6",
    ]

    def __init__(self, http_port: int = 7475, bolt_port: int = 7688) -> None:
        self.http = HttpJson("http://127.0.0.1:%d" % http_port,
                             "Basic " + base64.b64encode(
                                 ("neo4j:" + self.PASSWORD).encode()).decode())
        self.http_port, self.bolt_port = http_port, bolt_port

    @staticmethod
    def _docker(args: list) -> tuple:
        """执行 docker CLI，返回 (rc, stdout 文本)。"""
        try:
            p = subprocess.run(["docker"] + args, capture_output=True,
                               text=True, timeout=180)
            return p.returncode, p.stdout.strip()
        except Exception as e:
            return -1, repr(e)[:200]

    def ensure(self) -> dict:
        """幂等起容器：同名容器仅当镜像精确匹配才清理，绝不误删他人容器。"""
        rc, img = self._docker(["inspect", self.NAME, "--format", "{{.Config.Image}}"])
        if rc == 0:
            if img.strip() != self.IMAGE:
                raise RuntimeError("同名容器镜像不符，拒绝清理: " + img)
            self._docker(["rm", "-f", self.NAME])
        rc, out = self._docker([
            "run", "-d", "--name", self.NAME, "--label", self.LABEL,
            "-p", "%d:7474" % self.http_port, "-p", "%d:7687" % self.bolt_port,
            "-e", "NEO4J_AUTH=neo4j/" + self.PASSWORD,
            "-e", "NEO4J_server_memory_heap_initial__size=256m",
            "-e", "NEO4J_server_memory_heap_max__size=512m",
            "-e", "NEO4J_server_memory_pagecache_size=256m", self.IMAGE])
        return {"rc": rc, "container_id": out[:24] if rc == 0 else out}

    def wait_ready(self) -> dict:
        """轮询 HTTP 200 判定就绪，最多 18×5 秒。"""
        for i in range(18):
            r = HttpJson("http://127.0.0.1:%d" % self.http_port).request("/")
            if r["http"] == 200:
                return {"ready": True, "attempt": i + 1}
            time.sleep(5)
        return {"ready": False, "attempt": 18}

    def load_graph(self) -> dict:
        """读取项目 cypher 的 MERGE 行，分批真实提交，统计成功与错误。"""
        lines = [l.strip() for l in CYPHER.read_text(encoding="utf-8").splitlines()
                 if l.strip().startswith("MERGE")]
        ok, errors = 0, []
        for i in range(0, len(lines), 20):
            batch = lines[i:i + 20]
            r = self.http.request("/db/neo4j/tx/commit",
                                  {"statements": [{"statement": s} for s in batch]}, 120)
            body = r["body"]
            if isinstance(body, dict) and body.get("errors"):
                errors.append({"batch": i, "msg": str(body["errors"][0])[:160]})
            else:
                ok += len(batch)
        return {"cypher_lines": len(lines), "submitted_ok": ok,
                "batch_errors": errors, "source": str(CYPHER.relative_to(ROOT))}

    def query(self) -> dict:
        """真实跑 5 条查询，解析 Neo4j {row,meta} 包装返回真实值。"""
        r = self.http.request("/db/neo4j/tx/commit",
                              {"statements": [{"statement": s} for s in self.QUERIES]}, 90)
        body = r["body"]
        if not isinstance(body, dict) or body.get("errors"):
            return {"errors": str(body)[:300], "results": {}}
        rows = [[d["row"] for d in res.get("data", [])]
                for res in body.get("results", [])]
        return {"errors": [], "results": {
            "rel_distribution": rows[0] if len(rows) > 0 else [],
            "nodes": rows[1][0][0] if len(rows) > 1 and rows[1] else None,
            "relations": rows[2][0][0] if len(rows) > 2 and rows[2] else None,
            "err04_cause": rows[3][0][0] if len(rows) > 3 and rows[3] else None,
            "multi_hop": rows[4][:3] if len(rows) > 4 else []}}

    def cleanup(self) -> dict:
        """仅删除带本探针 label 的自建容器，双保险避免误删。"""
        rc, tag = self._docker(["inspect", self.NAME, "--format",
                                "{{index .Config.Labels \"t09.probe\"}}"])
        if rc == 0 and tag.strip() == "true":
            rc2, _ = self._docker(["rm", "-f", self.NAME])
            return {"removed": rc2 == 0, "label_verified": True}
        return {"removed": False, "label_verified": False, "note": "label 不匹配，未删除"}

    def run(self) -> dict:
        """完整生命周期：起 → 等 → 灌 → 查 → 清理。"""
        out = {"image": self.IMAGE, "http_port": self.http_port,
               "bolt_port": self.bolt_port, "container": self.NAME}
        out["ensure"] = self.ensure()
        out["ready"] = self.wait_ready()
        if out["ready"]["ready"]:
            out["load"] = self.load_graph()
            out["query"] = self.query()
        out["cleanup"] = self.cleanup()
        q = out.get("query", {}).get("results", {})
        out["available"] = bool(out["ready"]["ready"] and q.get("nodes")
                                and out.get("load", {}).get("submitted_ok"))
        return out


class ProbeReport:
    """编排两类探测，读取代理基线，写证据 JSON。"""
    @staticmethod
    def proxy() -> dict:
        """读取既有代理口径文件（只读，不改写、不重写历史）。"""
        def text(p):
            return (ROOT / p).read_text(encoding="utf-8")
        ir = json.loads(text("test/data/wo3_ir_result.json"))
        gq = json.loads(text("test/data/p0_graph_query_eval_result.json"))
        return {"vectordb_proxy": "IN_MEMORY_COSINE_INDEX" in text("coding/mvp_vectordb.py"),
                "graph_proxy": "IN_MEMORY_QUINTUPLE_GRAPH_PROXY_FOR_NEO4J"
                               in text("coding/wo3_ke_graph.py"),
                "ir_hybrid_hit_at_3": ir["hybrid_hit_at_3"],
                "graph_engine": gq["engine"],
                "graph_main_accuracy": gq["metrics"]["main_accuracy"],
                "graph_nodes_in_source": "183 entities",
                "graph_facts_in_source": "131 facts",
                "limitations": gq["limitations"][:2]}

    def run(self) -> dict:
        """真实执行并落盘，返回证据字典。"""
        milvus = MilvusProbe().run()
        neo4j = Neo4jProbe().run()
        report = {
            "schema": "a3.capability_probe/v1",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "scope": "T09 第一子步：仅探真实能力，不接入产品代码",
            "milvus": milvus, "neo4j": neo4j, "proxy_baseline": self.proxy(),
            "verdict": ("REAL_CAPABILITY_AVAILABLE"
                        if milvus["available"] and neo4j["available"]
                        else "PARTIAL_OR_UNAVAILABLE"),
            "boundaries": [
                "Milvus 使用他人 rag-stack 项目的 rag-milvus 实例，仅做隔离临时 collection 并自清理",
                "Neo4j 为本探针一次性隔离容器，测完自清理；既有 medical-neo4j 等容器零触碰",
                "代理指标（Top-3 96% / 关系查询 1.0）不可等同真实 Milvus/Neo4j 生产结论",
                "本轮未把产品检索器 / 图谱评测器接到真实库，接入重测为下一子步",
            ]}
        DATA.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report


class Cli:
    """命令行入口：真实执行并打印摘要。"""
    @staticmethod
    def main(argv: list) -> int:
        r = ProbeReport().run()
        m, n = r["milvus"], r["neo4j"]
        print("VERDICT=", r["verdict"])
        print("MILVUS", m["available"], len(m["collections"]),
              len(m["hnsw"]["steps"]), m["hnsw"]["cleaned"])
        print("NEO4J", n["available"], n["ready"]["ready"],
              n.get("load", {}).get("submitted_ok"),
              n.get("query", {}).get("results", {}).get("nodes"), n["cleanup"])
        return 0 if r["verdict"] == "REAL_CAPABILITY_AVAILABLE" else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
