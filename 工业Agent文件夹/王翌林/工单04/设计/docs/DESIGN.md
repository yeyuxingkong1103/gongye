# 技术架构、网络与业务设计

## 1. 场景及选型
目标是在三个基地内网支持维修技师、设备主管、专家及管理员，不把工控网直接暴露给终端。中心处理复杂故障与多证据推理，边缘支持简单查询及中心不可达时的有限服务；无法取得实时证据时转人工而非捏造安全结论。

|组件|选择与理由|边界|
|---|---|---|
|业务接口|FastAPI，生成OpenAPI契约，便于多端复用|鉴权与站点隔离不能只依赖前端|
|诊断流程|LangGraph，明确节点、状态与安全闸门|Mock节点与真实检索必须区分|
|中心推理|Qwen 72B + vLLM OpenAI协议|8GB本机不可承载，需企业GPU资源|
|边缘推理|Qwen 7B/14B同协议|模型路由并不代表本机已部署|
|业务存储|本地SQLite演示，生产PostgreSQL|生产禁静默回退SQLite/内存|
|向量/图谱|Qdrant/Neo4j独立部署|配置就绪不等于已导入03知识资产|
|缓存队列|Redis与持久业务补偿记录|权限和版本均须进入缓存键|
|前端|原生响应式PWA，减少离线依赖|PWA不是商店上架证明|
|可观测|自托管OpenTelemetry + Prometheus/Grafana + Trace后端|不用默认外网SaaS，禁止记录原始工业敏感内容|

## 2. 技术架构图
```mermaid
flowchart TB
  U[PC / PAD / 手机PWA] --> G[Nginx HTTPS网关]
  G --> A[FastAPI 认证 / 站点设备权限]
  A --> LG[LangGraph诊断与工单编排]
  LG --> R[检索 / 图谱 / SCADA证据]
  LG --> M[中心边缘路由 / 安全校验]
  M --> C[内网中心72B vLLM]
  M --> E[基地边缘7B/14B vLLM]
  R --> V[Qdrant / Neo4j]
  R --> I[只读SCADA连接器]
  LG --> B[ERP库存 / EAM工单连接器]
  A --> DB[PostgreSQL / 本地SQLite演示]
  LG --> K[Redis缓存 / 补偿队列]
  A --> O[OTel采集 / Prometheus / Grafana]
  LG --> O
```

## 3. 工厂网络拓扑与权限
```mermaid
flowchart LR
  subgraph 终端接入区
    HD[华东VPN终端]
    HN[华南VPN终端]
    XN[西南VPN终端]
  end
  subgraph Agent服务区
    GW[443 HTTPS网关]
    API[8084业务API]
    INF[8000中心与边缘推理]
  end
  subgraph 数据库区
    SQL[Postgres]
    Q[Qdrant / Neo4j / Redis]
  end
  subgraph 业务系统接入区
    OT[SCADA只读代理]
    ERP[ERP库存只读]
    EAM[EAM建单派工 / 签名回调]
  end
  HD --> GW
  HN --> GW
  XN --> GW
  GW --> API
  API --> INF
  API --> SQL
  API --> Q
  API --> OT
  API --> ERP
  API --> EAM
```

网络图是部署设计，不代表客户网络已配置。防火墙实施必须使用客户审批后的IP/端口清单：终端仅访问网关443；网关仅访问API；数据库不向终端发布端口；SCADA仅允许连接器源地址且禁止控制写操作；ERP库存只读；EAM只授予指定基地建单/派工/状态查询，回调独立验签。容器内部网络不能替代工厂防火墙、VPN、出站控制与证书管理。生产部署须拒绝指向未经批准的外部模型、重定向及不受控DNS目标。

## 4. 诊断与工单流程图
```mermaid
flowchart TD
  Login[登录 / 校验令牌] --> Permit{角色/基地/设备授权}
  Permit -- 拒绝 --> Audit[审计拒绝]
  Permit -- 允许 --> Dedup[request_id幂等检查]
  Dedup --> Evidence[检索 / 图谱 / SCADA]
  Evidence --> Route[复杂性 / 可用性 / 成本路由]
  Route --> Gen[中心或边缘模型生成]
  Gen --> Gate{证据/置信度/LOTO/参数校验}
  Gate -- 不通过 --> Human[阻断执行 / 转人工]
  Gate -- 通过 --> Draft[生成工单草稿]
  Draft --> Spare[ERP备件校验]
  Spare --> Approval[主管审批 / EAM派工]
  Approval --> Repair[现场按安全步骤维修]
  Repair --> Feedback[反馈结果]
  Feedback --> Expert[专家审核]
  Expert --> Archive[关闭归档 / 知识候选]
```
生产中不允许将诊断输出直接作为自动控制命令。低置信、缺实时数据、短代码歧义及设备参数冲突均应明确标注待人工确认。离线草稿不是已提交工单，离线不得完成高风险审批。

## 5. 思维导图
```mermaid
mindmap
  root((工单04))
    私有推理
      中心72B
      边缘7B/14B
      FP16/FP8/INT4
      Token成本与缓存
    全栈部署
      Compose与网络隔离
      Volume与密钥注入
      离线包与备份恢复
    工业集成
      SCADA只读
      ERP库存
      EAM幂等回调
      超时熔断与补偿
    多端体验
      PC/PAD/手机
      语音拍照二维码
      草稿与重连同步
    生产治理
      身份权限审计
      OTel监控告警
      Git版本追溯
      灰度与回滚
```

## 6. 安全与一致性
- 令牌只在服务端确认主体后授予角色、站点和设备范围；到期、轮换、吊销可验证。客户端传入actor不改变主体。
- 登录密码不硬编码、不入库，演示初始化凭证仅在本地受限文件保存；生产应对接企业身份系统及密钥管理。
- 业务幂等键必须绑定用户、请求内容与业务对象；同键不同内容不能误复用。Webhook先验签与时间窗，再在同一数据库事务中去重并更新状态。
- 对写接口的重试必须具备幂等语义；未知EAM写入结果应先核对远端工单，不能盲目重试造重复派工。
- 日志保留主体、时间、操作、目标、结果及Trace ID，移除密码、Authorization、签名和原始敏感文本。监控指标标签不得包含工单正文或用户级无限基数字段。

## 7. 故障治理及离线边界
SCADA失效时标记数据不可用与时间新鲜度，拒绝以缓存当实时数据；ERP未知库存阻止自动派工；EAM异常持久记录待补偿，不返回已创建；模型异常转人工并保留错误类别。缓存命中不应掩盖权限变化、模型/知识版本更新。离线只保证静态壳、当前用户草稿及允许查看的本地信息；登录、审批、真实库存与实时SCADA依赖网络。

## 8. 复用溯源
参考03-3 `OpenAICompatibleLLM` 的消息/usage协议和LangGraph显式状态流，参考03-4 `ClosedLoop.run_async` 的诊断—建单—ERP—派工—反馈—审核业务语义。04独立实现安全边界，不直接沿用03-4请求体actor身份信任，也不复制03运行密钥/数据库/Git历史。前序完整知识工程与检索质量不能因新部署配置自动判定验收通过。
