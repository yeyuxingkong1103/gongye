# 工单04：私有化部署、推理加速与多端交付

## 交付说明
本工单承接03系列诊断与业务闭环，定位为**本地可验证系统 + 生产部署配置草案**，不代表生产验收通过。本次仅进行五目录重构，保留FastAPI入口、pytest、现有账号和数据库，不改动8080 SCADA/MySQL。

## 五目录导航
|目录|用途|
|---|---|
|研发/src/wo04|认证、持久化、权限、诊断图及FastAPI入口|
|研发/web|PC/PAD/手机响应式PWA|
|设计/docs|设计、接口、用户指南、模型Prompt及历史截图|
|测试/tests、测试/验收、测试/reports|自动化测试、验收矩阵及历史证据|
|优化/scripts、优化/reports|HTTP/JMeter压测模板及历史性能报告|
|部署/scripts、部署/deploy|安装启停、备份恢复、发布门禁及容器配置|

根目录保留`pyproject.toml`、本导航和发现元配置；运行数据始终保留在根`var/`。默认数据库路径锚定工单根`var/wo04.db`，不随启动cwd变化；显式`WO04_DATABASE_URL`仍优先。迁移清单保存在外部备份`baseline/04-moves.json`。

## 本地运行（Linux / WSL）
```bash
cd /home/dabaie/code/实训二/工单04
export WO04_PYTHON=/home/dabaie/.venvs/w02/bin/python
# 仅全新部署时复制并编辑；现有服务不得覆盖环境或重置账号
# cp 部署/.env.example 部署/.env
bash 部署/scripts/start.sh
bash 部署/scripts/health.sh
/home/dabaie/.venvs/w02/bin/python -m pytest -q
bash 部署/scripts/stop.sh
/home/dabaie/.venvs/w02/bin/python 部署/scripts/backup.py backup /安全目录/唯一备份目录
```

页面`http://localhost:8084/`；健康检查`/health`；版本`/api/version`；OpenAPI`/openapi.json`。沿用原有`operator`现场人员、`expert`专家等账号及原密码，现有账号不会因环境变量变化被覆盖。不要为验证重构重置密码；不应在日志或交付说明中展示密码。已有会话和业务数据保留。

压测：`$WO04_PYTHON 优化/scripts/benchmark.py --requests 100 --concurrency 10`，仅在授权压测且提供原账号密码环境变量时执行，会写入诊断记录。默认报告输出到`优化/reports/benchmark.json`。脚本不包含凭据。

Docker构建从工单根执行`docker build -f 部署/Dockerfile .`；Compose位于`部署/deploy/compose.yml`，构建上下文为工单根，环境文件为`部署/.env`。**Compose仍是待联调生产设计草案**，当前SQLite本地服务不支持其中PostgreSQL配置，`WO04_ENV=production`仍强制拒绝启动，不得当作已验收的一键生产方案。

子目录CI模板位于`部署/.github/workflows/local-tests.yml`，已适配新路径；GitHub不会自动发现嵌套工作流，本次不启用仓库级远端CI、不提交或发布。

## 验收与证据边界
- 迁移前基线：Python3.10、pytest **6 passed**；迁移后 **7 passed**（新增cwd无关数据库路径及显式环境优先级验证，静态资源回归扩展），Shell与前端JS语法检查通过；包发现为`wo04`，全部Python文件不超过300行。新结果不覆盖历史验收结论。
- 本次8084受控切换：PID `226045` → `252983`；切换前后users=3、orders=2、diagnoses=102、events=0、sessions=1，逐表内容摘要完全一致。数据库仍为根`var/wo04.db`，未重置账号。`/health`、页面与静态资源、`/api/version`、`/openapi.json`返回200，未认证`/api/me`返回401。外部证据见备份目录`baseline/04-switch-verification.json`与`04-post-verification.json`。
- 历史100请求/10并发报告：成功100、失败0、94.59 QPS，P50 22.22ms、P95 402.79ms。仅为**Mock工程吞吐**，不是模型/CUDA加速成绩，不证明3.2倍提升；本次不重新压测生产数据。
- 历史截图仅有`设计/docs/images/mock-approved.jpg`，表示当时816×758 Mock业务闭环；**不是本次重构的新截图**，手机实机、弱网、相机语音及多设备截图仍缺项。
- JMeter模板`优化/scripts/http-benchmark.jmx`已归档；未安装/运行JMeter，无可交付的新JMeter成绩。
- CUDA/真实GPU推理、72B/7B/14B权重、FP16/FP8/INT4量化及同硬件同数据同负载3.2倍对比均未验收；不得以GPU型号、配置或Mock数据冒充实测成绩。
- 当前环境缺少可用Docker验收条件、客户SCADA/ERP/EAM网络凭证、应用商店账号。真实知识库/图谱、业务同步补偿、OTel全链路、PostgreSQL/Redis生产适配、离线容器演练、灰度回滚和商店发布未通过。
- 离线安装校验工具`offline.py`原本未交付，安装脚本会明确拒绝跳过校验，不能声称离线安装已完成。
- 发布门禁历史结果为`allowed=false`；本次不执行模型部署、容器启动、远端CI或生产发布。

设计见`设计/docs/DESIGN.md`，接口见`设计/docs/API.md`与`设计/docs/openapi.json`；逐项验收见`测试/验收/ACCEPTANCE.md`和`测试/reports/VALIDATION.md`；运维部署说明位于`部署/docs/`。这些迁移后的历史文档与日志可能包含旧命令，执行时以本导航和当前脚本为准。
