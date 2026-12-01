# HTTP 接口文档（工单03-1）

- Base URL：`http://127.0.0.1:8031`
- 协议：HTTP/1.1，`Content-Type: application/json; charset=utf-8`
- 统一响应：

```json
{"code": 0, "message": "ok", "data": {}}
```

| code | 含义 |
|---|---|
| 0 | 成功 |
| 404 | 资源不存在（资产 ID / 故障码） |
| 400 | 参数非法（如路径越界） |
| 422 | 请求体校验失败（FastAPI 自动） |

## 1. 健康检查

`GET /health`

Response：

```json
{"code": 0, "message": "ok", "data": {"status": "up", "service": "wo031-knowledge-api"}}
```

## 2. 资产列表

`GET /api/v1/assets?category=故障库&limit=20`

Response：

```json
{
  "code": 0, "message": "ok",
  "data": {
    "total": 2,
    "items": [{
      "doc_id": "DOC-A1B2C3D4E5",
      "path": "故障库/50个故障案例库.md",
      "category": "故障库",
      "fmt": ".md",
      "size": 48211,
      "sha256": "f0c1...9ab2",
      "pages": 36,
      "commit_sha": "a1b2c3d",
      "parsed_at": "2026-11-29T18:28:01",
      "parse_status": "PARSED",
      "note": ""
    }]
  }
}
```

## 3. 资产溯源

`GET /api/v1/assets/{doc_id}`

- 200：返回与列表相同的单条结构（含 SHA-256、Commit SHA，可按 ID 反查源文件）。
- 404：`{"detail": "资产 DOC-XXX 不存在"}`。

## 4. 知识查询

`GET /api/v1/knowledge?fault_code=ERR04&component=IGBT&limit=20`

Response（节选）：

```json
{
  "code": 0, "message": "ok",
  "data": {
    "total": 1,
    "items": [{
      "item_id": "DOC-...-T01",
      "doc_type": "topic",
      "fault_code": "ERR04",
      "device_type": "变频器",
      "device_id": "EQ-PORT-CRANE-03",
      "component_name": "IGBT 模块、变频器",
      "fault_symptom": "加速运行中报 ERR04 ...",
      "root_cause": "电机参数与变频器不匹配 ...",
      "repair_action": "检查电机参数 ...",
      "safety_requirement": "必须执行停电→验电→放电...",
      "spare_part_no": "SP-INV-IGBT-03",
      "source_document": "故障库/变频器ERR04故障专题.md",
      "source_section": "变频器ERR04故障专题",
      "source_page": 1,
      "needs_review": true,
      "review_reasons": ["字段 component_id 缺失"]
    }]
  }
}
```

## 5. 语义检索

`POST /api/v1/knowledge/search`

Request：

```json
{"query": "变频器 ERR04 过流怎么处理", "top_k": 3, "entity_id": ""}
```

Response：

```json
{
  "code": 0, "message": "ok",
  "data": {
    "query": "变频器 ERR04 过流怎么处理",
    "hits": [{
      "chunk_id": "DOC-E9E39A52BD-T01-A00",
      "text": "【变频器ERR04故障专题】来源：故障库/... 故障码：ERR04 ...",
      "source": "故障库/变频器ERR04故障专题.md",
      "section": "变频器ERR04故障专题",
      "entity_id": "ERR04",
      "memory_type": "long_term",
      "fault_codes": ["ERR04"],
      "spare_part_no": "SP-INV-IGBT-03",
      "score": 0.8421
    }]
  }
}
```

## 6. 人工复核队列

`GET /api/v1/review/queue?limit=100`

Response：

```json
{
  "code": 0, "message": "ok",
  "data": {
    "total": 87,
    "items": [{
      "item_id": "DOC-...-C03",
      "title": "电机启动瞬间跳闸",
      "reasons": ["字段 spare_part_no 置信度 0.60 低于阈值 0.75", "关键字段缺失：device_id"],
      "missing_fields": ["device_id"],
      "low_confidence_fields": {"spare_part_no": 0.6},
      "decision": "采纳《备件安全库存表》映射的建议备件编码，领料前复核",
      "status": "TRIAGED"
    }]
  }
}
```

## 7. 故障五元组查询

`GET /api/v1/graph/fault/ERR04`

Response：

```json
{
  "code": 0, "message": "ok",
  "data": {
    "found": true,
    "fault_code": "ERR04",
    "title": "变频器 ERR04 加速运行过电流故障专题",
    "devices": [{"id": "EQ-PORT-CRANE-03", "name": "港口门机主起升机构", "evidence": "..."}],
    "components": [{"name": "IGBT 模块", "evidence": "..."}],
    "causes": [{"name": "电机参数与变频器不匹配", "status": "已确认", "evidence": "..."}],
    "measures": [{"name": "检查电机铭牌参数并重新执行参数自学习", "evidence": "..."}],
    "spares": [{"part_no": "SP-INV-IGBT-03", "name": "IGBT 模块", "stock": "3", "evidence": "..."}],
    "safety": [{"name": "LOTO 停电验电放电挂牌上锁安全红线", "evidence": "..."}]
  }
}
```

## 8. 部件故障 / 备件影响面

- `GET /api/v1/graph/component/接触器`
- 返回该部件关联的故障码与证据。

## 9. 运行指标

`GET /api/v1/metrics`

```json
{
  "code": 0, "message": "ok",
  "data": {
    "assets": {"doc_count": 21, "categories": 8, "parseable": 20},
    "parse": {"speedup": 3.64, "serial_s": 4.42, "concurrent_s": 1.21, "errors": 1},
    "multimodal": {"accuracy": 0.975, "review": 1},
    "knowledge": {"items": 173, "needs_review": 87},
    "chunking": {"fixed": 0.8, "anchor": 0.86, "parent_child": 0.89},
    "graph": {"nodes": 300, "edges": 400},
    "storage": {"mysql": "sqlite", "mongodb": "file", "redis": "memory"}
  }
}
```

## 10. 向量快照

`POST /api/v1/snapshot`

Request：`{"tag": "v1.0"}`

Response：`{"code":0,"data":{"snapshot":"data/snapshots/anchor_v1.0/vectors.npz","count":203,"config_version":"..."}}`

## 11. 单文档重解析

`POST /api/v1/parse`

Request：`{"path": "点检标准/日点检表.md"}`

Response：

```json
{"code":0,"data":{"doc_id":"DOC-API-日点检表","page_count":1,"sections":6,"tables":5,"images":0,"artifact":"data/parsed/DOC-API-日点检表.json"}}
```
