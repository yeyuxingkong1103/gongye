# 验证记录

## 环境证据
原始版本与GPU信息保存于environment.txt。可用运行解释器为`/home/dabaie/.venvs/w02/bin/python`（Python3.10），已验证可导入FastAPI、LangGraph、SQLAlchemy、httpx和pytest。

## 浏览器验证尝试
静态前端预览由WSL Python HTTP Server监听8085。浏览器代理未能获得浏览器控制锁，工具报告`is_locked: false`和`Human input disabled.`，随后提示`No browser page is available for handover. Navigate to a page first.`。

初次浏览器代理判定BLOCKED；随后主会话使用可用浏览器工具直接导航成功并通过真实UI操作完成以下验证（816×758视口，2026-11-30）：
- 选择显式Mock模式登录，工作台展示“Mock 演示 · 非生产”。
- 输入设备PUMP-A-023及“轴承振动异常，温升明显，ERR04，请核查KM1。”，诊断区出现三项安全操作步骤。
- 由诊断结果创建工单MO-1796015082023，工单中心显示同一编号、设备、原始描述和待处理状态。

结论：Mock前端诊断→建单→列表闭环PASS；不代表后端HTTP、真实模型或生产业务集成通过。

后续真实UI操作验证同一工单：提交“已按上锁挂牌流程隔离设备，更换轴承并由专业人员复核。”后重新打开详情，页面包含该反馈；填写专家核验意见并确认审核，列表状态更新为“审核通过”，通知明确标识“Mock 演示：审核提交已获接口确认。”。真实截图见[审核闭环](../../设计/docs/images/mock-approved.jpg)。该截图只证明816×758浏览器中的Mock界面行为，不证明真实模型诊断质量。

已运行`node --check web/app.js`、`node --check web/sw.js`及现有全部Shell脚本`bash -n`，退出码为0。当前浏览器工具未提供视口调整/网络离线切换能力，因此PC大屏/手机尺寸与弱网恢复仍按未测保留，未冒充实机通过。

## 已发现的兼容性问题
静态检查发现备份脚本使用`hashlib.file_digest`，该方法要求Python3.11+，而目标环境为Python3.10；已交由部署实现阶段修复为分块读取哈希，待运行复验。不能在修复前声称备份恢复通过。

## 后端与工具实测（2026-11-30）
- `reports/pytest.log`：6 passed in 2.13s。TestClient验证真实FastAPI路由，不涉及真实大模型。
- `reports/benchmark.json`：100请求/10并发全部成功，94.586 QPS，P50 22.222ms，P95 402.789ms，mock=true；model_speedup=null。
- `reports/start.log`、`stop.log`、`backup.log`、`restore.log`：启动停止及SQLite快照恢复已执行，恢复报告verified=true。备份位于工作区外/tmp/wo04-backup-final，包含敏感数据库，仅作本机验证。
- 真实HTTP健康返回200，status=ok，mode=mock，production_accepted=false。
- `docs/openapi.json`已从运行中的8084服务导出。
- `reports/release-gate.log`：allowed=false、deployment_executed=false，证据不满足时阻止上线。
- 初次压测调用因PowerShell变量展开使解释器变量丢失而Permission denied；改为显式解释器后压测成功。一次健康检查未传WO04_PYTHON失败；传入实际解释器后返回200。未隐去这些失败日志，最终结果以上述原始JSON为准。

## 未通过与实现限制
- 真实GPU模型/量化/3.2倍性能、Docker全栈、客户业务联调、商店发布未执行。
- 本地只有SQLite、固定Mock备件和两节点LangGraph；生产数据库、共享会话、登录限流、RAG/图谱、完整OTel、工业连接器补偿均未实现。
- Webhook只验签落库，不改变业务状态，applied_to_business=false。
- 手机/PAD/PC大屏实机、弱网离线恢复、扫码拍照语音授权未执行。JMeter与远端CI未执行。
- production模式强制失败，防止本地样机误用为验收通过。
