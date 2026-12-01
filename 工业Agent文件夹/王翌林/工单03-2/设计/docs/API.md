# HTTP 接口文档（工单03-2）

Base URL：`http://127.0.0.1:8032`
统一响应：`{"code": 0, "message": "ok", "data": {...}}`；错误 `code != 0` 或 HTTP 4xx/5xx。

## 1. 健康检查

`GET /health`

```json
{"code": 0, "message": "ok",
 "data": {"status": "up", "service": "wo032-retrieval-api",
          "config": "graphrag", "config_version": "wo032-v1.0-graphrag-xxxxxxxx",
          "commit_sha": "a1b2c3d"}}
```

## 2. Query 改写

`POST /api/v1/rewrite`

Request：

```json
{"query": "主起升汇川变频器跳红灯报04，设备启动不了，怎么处理？"}
```

Response（节选）：

```json
{"code": 0, "message": "ok", "data": {
  "clean_query": "主起升汇川变频器跳红灯报04，设备启动不了，怎么处理？",
  "normalized_query": "主起升汇川变频器故障指示灯报警ERR04 过流故障，设备启动不了，怎么处理？ 故障代码 报警 ERR04 过流 部件 变频器",
  "entities": {"fault_codes": ["ERR04"], "components": ["变频器"],
                "device_models": [], "spare_parts": [], "device_type": "变频器"},
  "candidates": [{"phrase": "04", "options": ["ERR04 过流", "ERR02 过压", "ERR08 通信异常"],
                  "resolved": "ERR04", "method": "context-rule"}],
  "slang_used": ["跳红灯", "报04"], "injections": [], "from_cache": false}}
```

## 3. 混合检索

`POST /api/v1/search`

Request：

```json
{"query": "再生制动电阻表面温度点检判据是多少？", "top_k": 3, "use_cache": true, "trace_id": ""}
```

Response（节选）：

```json
{"code": 0, "message": "ok", "data": {
  "trace_id": "TR-1f2e3d4c5b",
  "from_cache": false,
  "rewrite": {"normalized_query": "...", "entities": {"fault_codes": []}},
  "hits": [{
    "chunk_id": "DOC-XXXX-G03-A01",
    "source": "点检标准/日点检表.md",
    "section": "二、日点检项目与判据",
    "dense_score": 0.62, "bm25_score": 18.31, "rrf_score": 0.0328,
    "rerank_score": 4.21, "query_coverage": 0.77, "combined_score": 6.52,
    "text": "再生制动电阻表面温度 ≤150℃ ..."
  }],
  "graph": {"found": false},
  "timings": {"embed_ms": 352.1, "dense_ms": 1.2, "bm25_ms": 0.9,
              "dual_wall_ms": 1.5, "serial_dual_ms": 2.1, "parallel_saved_pct": 28.6,
              "rrf_ms": 0.1, "rerank_ms": 1720.4, "total_ms": 2103.2},
  "tokens": {"rewrite": 158, "embedding": 30, "rerank": 1860},
  "cost": {"cny": 0.0017, "total_tokens": 2048, "breakdown": {}},
  "reranker_status": "ok",
  "config_version": "wo032-v1.0-hybrid-xxxxxxxx",
  "commit_sha": "a1b2c3d",
  "cache_stats": {"hits": 0, "misses": 1, "hit_rate": 0.0}}}
```

`reranker_status`：

| 值 | 含义 |
|---|---|
| `ok` | 精排成功 |
| `fallback` | 精排超时/异常，已降级为 RRF 顺序 |
| `disabled` | 当前配置未启用精排 |
| `cached` | 命中检索缓存，未重新计算 |

## 4. 兼容接口

`POST /api/v1/knowledge/search`：兼容工单02/03-1 前端，返回 `{query, hits, answer, graph, timings, reranker_status}`。

## 5. 诊断摘要

`POST /api/v1/diagnose`

```json
{"query": "主起升变频器 ERR04 过流怎么处理？"}
```

返回 `answer`（识别结果/首要依据/补充依据/图谱推理/安全要求）、`entities`、`candidates`、
`injections`、`cost`。

## 6. 图谱五元组

`GET /api/v1/graph/fault/ERR04`

```json
{"code": 0, "data": {
  "found": true, "faults": ["ERR04"],
  "facts": [{
    "fault_code": "ERR04", "title": "变频器 ERR04 加速运行过电流故障专题",
    "causes": [{"name": "IGBT 模块异常或驱动电路失效", "evidence": "故障库/变频器ERR04故障专题.md"}],
    "measures": [{"name": "- 确认 IGBT 模块损坏时，更换同型号 IGBT 模块...", "evidence": "..."}],
    "spares": [{"part_no": "SP-INV-IGBT-03", "evidence": "..."}],
    "safety": [{"name": "LOTO 停电验电放电挂牌上锁安全红线", "evidence": "..."}],
    "paths": [["ERR04", "CAUSED_BY", "IGBT 模块异常或驱动电路失效", "FIXED_BY", "..."]]
  }]
}}
```

## 7. 指标与运维

- `GET /api/v1/metrics`：配置版本、索引规模、图谱规模、缓存命中、存储后端；
- `GET /api/v1/traces/{trace_id}`：单次检索完整 Trace；
- `POST /api/v1/traces/flush`：内存 Trace 批量写入 `retrieval_traces`；
- `GET /api/v1/badcases?limit=50`：Badcase 修复对照列表。
