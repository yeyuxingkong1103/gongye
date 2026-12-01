# HTTP JSON接口

以`docs/openapi.json`为机器可读契约；启动后访问`/docs`交互调试。所有业务接口使用`Authorization: Bearer <access_token>`，身份角色、基地及设备权限来自服务端，不接受客户端自报权限。

|方法|路径|输入/作用|
|---|---|---|
|POST|/api/auth/login|username、password；返回access_token、3600秒有效期|
|GET|/api/me|当前身份|
|POST|/api/auth/logout|吊销当前令牌|
|POST|/api/diagnose|equipment_id、description、request_id；返回summary、safety_steps、mock、trace|
|GET/POST|/api/workorders|可见工单列表；创建使用同诊断输入|
|GET|/api/workorders/{id}|设备/基地范围内详情|
|POST|/api/workorders/{id}/feedback|result；转待审核|
|POST|/api/workorders/{id}/review|approved、comment；专家限定，需先反馈|
|GET|/api/spares|显式演示库存，非真实ERP库存|
|POST|/api/webhooks/eam|event_id事件；验签后仅收件，不应用业务状态|
|GET|/health、/api/version|服务存活、显式模式和生产未验收标识|
|GET|/metrics|专家认证；HTTP请求/错误计数|

## 请求示例

```json
{"equipment_id":"PUMP-A-023","description":"ERR04 KM1轴承温升异常","request_id":"现场唯一UUID"}
```

相同账号及request_id重复诊断/建单返回原结果，标识绑定不同内容返回409。反馈和审核不支持离线提交。401未认证/会话失效，403越权，404工单不存在，409状态或幂等冲突，422输入不合规，503模型或配置不可用。

## Webhook契约
`X-Timestamp`为Unix秒，允许时差300秒；`X-Signature`为hex HMAC-SHA256(secret, timestamp + '.' + 原始请求字节)。密钥至少32字符，最大请求65536字节。同event_id同正文返回duplicate=true，不同正文返回409。返回`applied_to_business=false`，不能据此认定ERP/EAM集成已完成。

## 已知边界
当前实现只有SQLite本地持久化、两节点LangGraph运行记录，无真实RAG/知识图谱检索、OTel导出、ERP补偿、Redis共享会话、登录限流和生产数据库适配。部署配置是待联调草案。production启动强制拒绝，防止将本地工程样机误当生产验收通过。
