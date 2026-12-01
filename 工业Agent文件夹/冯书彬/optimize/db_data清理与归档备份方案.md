# deploy/db_data 清理与归档备份方案（阶段 A 已执行）

> 编制时间：2026-11-30 18:4x；阶段 A 执行时间：2026-11-30 19:12:42（GMT+8）
> 触发：用户「先出个清理 db_data 的方案」→ 确认「按阶段 A 开始清理 db_data」；对应 S3 遗留项
> 状态：**阶段 A 已执行并全量校验（纯移动、零删除、可逆）**；阶段 B 未执行、待二次确认。
> 执行结果见第九节与 `optimize/S3阶段A执行记录.md`；以下盘点数据均为本机只读实测。
> 原则：历史不重写、不伪造实测、不擅自删除含私钥的运行时数据。

---

## 一、结论先行

**推荐方案：两阶段「移出隔离 + 保留期后销毁」，全程零 `rm -rf`、零不可逆删除。**

- 阶段 A（可逆）：把整个 `deploy/db_data/` **原样移动**到 `deploy/backups/db_data_<时间戳>/`，
  同时生成逐文件 SHA256 清单与汇总台账。原路径消失即达成"清理"目标，
  `docker compose up` 下次启动会按 `MYSQL_DATABASE=scadalts` 自动重建空库。
  回滚只需一次 `mv` 反向移动。
- 阶段 B（需二次确认）：保留期（建议 30 天）结束后，压缩归档或销毁隔离副本；
  其中 4 个私钥文件（`*-key.pem`、`private_key.pem`）**建议不留存、直接销毁**，
  MySQL 重建时会重新生成自签证书，备份私钥只会扩大泄露面。

~~本轮不执行阶段 A~~ → **阶段 A 已于 2026-11-30 19:12 执行**（用户确认 D1，
D2–D5 按推荐/保守值处置，见第九节）；阶段 B 待二次确认。

---

## 二、现状实测盘点（2026-11-30）

| 项 | 实测值 |
|---|---|
| 路径 | `C:\Users\Administrator\Desktop\工业\deploy\db_data\` |
| 文件数 / 总体积 | **237 个文件 / 203.23 MB**（213,097,057 字节） |
| 目录性质 | MySQL Server **8.0.32 物理数据目录**（InnoDB），非业务源码 |
| 挂载方 | `deploy/docker-compose.yml:18` → `- ./db_data:/var/lib/mysql:rw`（容器名 `mysql`） |
| 容器状态 | `mysql` / `deploy-scadalts-1` / `deploy-mqtt-1` 均 `Exited (255)`（44 分钟前） |
| Git 状态 | `git ls-files deploy/db_data` = **0**（`.gitignore:11` 已忽略），删除不影响版本库 |
| 版本库引用 | `design/manifest.json`（`wo3.manifest/v1`，tag `v0.1-03-1` 历史快照）列出 **237 条**该目录路径 |
| 其他忽略项 | `.gitignore` 同时忽略 `deploy/backups/`、`deploy/tomcat_log/`、`coding/webapp/data/app.db` |

### 文件构成（按体积）

| 分类 | 文件数 | 体积 | 说明 |
|---|---:|---:|---|
| `#innodb_redo/` | 32 | 100.00 MB | InnoDB redo log，纯运行时、可重建 |
| 根目录运行时文件 | 22 | 94.47 MB | `mysql.ibd`(30MB)、`undo_001/002`(各16MB)、`ibdata1`(12MB)、`ibtmp1`(12MB)、双击写文件、binlog、`auto.cnf`、socket/lock |
| `scadalts/` | 56 | 6.44 MB | **Scada-LTS 业务库表空间**（`pointvalues.ibd`、`datapoints.ibd`、`usersusersprofiles.ibd` 等 56 张表） |
| `performance_schema/` | 110 | 1.41 MB | 系统库，可重建 |
| `#innodb_temp/` / `sys/` / `mysql/` | 17 | 0.91 MB | 系统库与临时表空间，可重建 |
| **`.pem` 密钥与证书** | **8** | ~11 KB | `ca-key.pem`、`server-key.pem`、`client-key.pem`、`private_key.pem`（4 个私钥）+ 4 个公钥/证书 |

> 容器日志实测：`[Warning] CA certificate ca.pem is self signed`、`Version: '8.0.32' ... ready for connections`
> —— 密钥为 MySQL 首次初始化时**自动生成的自签证书**，不是人工签发的生产 credential；
> 但仍是明文私钥文件，不得入库、不得随项目打包外发。

### 逻辑备份当前不可行的原因（实测）

- `deploy/.env` **不存在**，而 `deploy/wo4_backup.sh` / `wo4_restore.sh` 依赖
  `docker compose -f docker-compose.wo4.yml --env-file .env`；
- `mysql` 容器 `Exited (255)`，且 `docker-compose.yml` 中 `MYSQL_ROOT_PASSWORD=root` 为演示明文；
- 因此 **不尝试强行拉起容器做 mysqldump**，避免为了备份反而改动运行环境。
  物理冷备不依赖容器，是本机唯一确定可执行、可校验的备份路径。

---

## 三、归属与可重建性分析

| 资产 | 删除后能否重建 | 依据 |
|---|---|---|
| InnoDB 系统文件 / redo / undo / 临时表空间 | ✅ 能 | 空目录启动 MySQL 自动重建 |
| `performance_schema` / `mysql` / `sys` 系统库 | ✅ 能 | MySQL 初始化脚本生成 |
| 自签 `.pem` 密钥与证书 | ✅ 能 | MySQL 8 初始化时自动生成新的一套 |
| `scadalts` 库表结构 | ✅ 能 | Scada-LTS 首次启动自动建表 |
| **`scadalts` 库内业务数据**（测点、历史值、用户配置） | ❌ **不能** | 6.44 MB 表空间内含实际写入数据；一旦物理目录销毁且无备份即永久丢失 |

> 结论：`db_data` 不是"纯垃圾"，其中 `scadalts/` 是唯一不可重建资产。
> 但它是**工单04 演示/探查环境的运行时副本**，项目源码、工单产物、`test/data/`、
> `coding/webapp/data/seed.json` 均不依赖它，清理不影响工单01–06 任何交付物与线上应用。

---

## 四、风险分级

| 级别 | 风险 | 缓解 |
|---|---|---|
| 🔴 高 | 4 个明文私钥若被打包/上传/入库会泄露凭据 | 阶段 A 隔离后从隔离副本中单独剔除；阶段 B 销毁；永不入库（已 gitignore） |
| 🔴 高 | 直接 `rm -rf` 误删 `scadalts` 业务数据且无备份 | **禁止 `rm -rf`**；阶段 A 只 `mv` 不删；逐文件 SHA256 清单 + 备份完整性校验后才算完成 |
| 🟡 中 | `design/manifest.json` 历史快照列有 237 条已不存在的路径 | 按用户「历史不重写」原则**不改历史文件**；在方案中声明它是 `v0.1-03-1` 时点快照，不代表当前文件树；另建 `deploy/backups/` 台账记录当前运行时资产状态 |
| 🟡 中 | 隔离副本仍占 203 MB 磁盘 | 阶段 B 压缩（tar.gz）或到期销毁；保留期由用户定 |
| 🟢 低 | 清理后 `docker compose up` 重建空库，Scada-LTS 回到初始状态 | 属预期行为；如需保留演示数据，用隔离副本 `mv` 回去即可完全回滚 |

**⚠️ 此操作非常危险，可能导致不可逆的数据丢失！**
上述风险仅在**阶段 B 永久删除隔离副本**时成立；阶段 A 为纯移动，可逆，无数据丢失。
执行阶段 B 前会再次逐项列出受影响文件、给出校验结果并要求单独确认。

---

## 五、备份策略对比

| 方案 | 做法 | 依赖 | 体积 | 可恢复性 | 结论 |
|---|---|---|---:|---|---|
| L1 逻辑备份 | `mysqldump --all-databases` → `mysql.sql` | 容器可启动 + `.env` + 口令 | 小 | 高（可跨版本导入） | ❌ 当前条件不具备（容器 Exited、无 `.env`） |
| **L2 物理冷备（推荐）** | 整体 `mv` 到隔离区 + 逐文件 SHA256 清单 + 汇总台账 | 仅文件系统 | 203 MB | 高（`mv` 回去即可原样恢复） | ✅ 采用 |
| L3 不备份直接删 | 直接删除目录 | 无 | 0 | 无 | ❌ 禁止 |

> 补强（可选，用户确认后）：隔离副本再打一份 `tar.gz` + `SHA256SUMS` 存冷备；
> 但即便不压缩，`mv` 出的原目录本身就是完整可恢复副本。

---

## 六、需用户确认的 5 个决策点

| # | 决策 | 推荐值 | 说明 |
|---|---|---|---|
| D1 | 是否执行阶段 A（移出隔离，可逆） | **是，但等确认** | 本轮只出方案，不动文件 |
| D2 | 隔离副本存放位置 | `deploy/backups/db_data_20261130_HHMMSS/` | 已被 `.gitignore` 忽略，不入库 |
| D3 | 4 个私钥如何处理 | **不留存、隔离后单独销毁** | 自签可重建；备份私钥反而扩大泄露面 |
| D4 | 保留期与阶段 B | **30 天后二次确认**再压缩或销毁 | 期间可随时 `mv` 回滚 |
| D5 | 是否额外打 `tar.gz` 冷备包 | 可选（推荐打，约数十 MB） | 增加一层校验与异地保管能力 |

确认后拟新增/执行（均幂等、带日志，符合项目部署脚本规范）：

- `deploy/db_data_quarantine.sh`：停容器确认 → 生成清单 → `mv` 隔离 → 校验 → 写台账；
- `deploy/db_data_purge.sh`：仅在保留期到期 + 二次确认后，逐文件送回收站/销毁，
  打印每一批路径并校验，禁止 `rm -rf`；
- `deploy/backups/RUNTIME_ASSETS.md`：当前运行时资产台账（与历史 `manifest.json` 并存，不改写历史）。

---

## 七、与 B3 / B4 的衔接（2026-11-30 更新：B3/B4 已随 v1.2.5 闭环）

- **B4（已完成）**：`coding/webapp/data_backup.py` + `deploy/webapp_backup.sh` /
  `webapp_restore.sh` 已实现并实测（热备/导出/导入/恢复 21/21、脚本幂等），
  复用本方案「时间戳目录 + SHA256SUMS + LATEST 指针 + 幂等日志」约定，
  `deploy/backups/` 成为 MySQL 归档与 Web 应用备份的统一位置；
- **B4 线上边界（诚实声明）**：托管平台每次重新发布重建沙箱目录，
  `coding/webapp/data/app.db` 不保证跨发布存活；跨发布保全需运维执行
  「发布前导出 → 发布后导入」，平台侧持久化卷未提供时无法自动保证；
- **B3（已完成）**：`wo5_gate_result.json` 的版本字段改为运行时真实采集
  （`VersionResolver`），`git_commit_sha` 实测 `56977c0b65d2` 与 HEAD 一致，
  旧静态值清除，15/15 校验通过；历史归档 `test/data/archive/` 保持不动；
- **本方案（S3）**：~~`deploy/db_data/` 仍未做任何移动/删除~~ →
  **阶段 A 已执行（2026-11-30 19:12）**：整体 mv 至
  `deploy/backups/db_data_20261130_191242/`，237/237 校验通过，
  零删除、零压缩、可逆；独立复核 16/16，见第九节。

---

## 八、方案阶段实际动作（2026-11-30 18:4x，可复核）

- ✅ 只读盘点：文件数、体积、类型分布、敏感文件元数据、容器状态、日志、git 跟踪状态；
- ✅ 产出本方案文档；
- ✅ 该阶段未删除 / 未移动 / 未压缩 / 未修改任何 `deploy/db_data/` 文件；
- ✅ 未改写 `design/manifest.json`（历史快照）；未启动或停止任何 Docker 容器。

## 九、阶段 A 执行结果（2026-11-30 19:12，全部实测）

| 项 | 实测值 |
|---|---|
| 执行方式 | `deploy/db_data_quarantine.sh`（幂等带日志）→ `coding/s3_db_data_quarantine.py`（DbDataQuarantine）+ `s3_quarantine_artifacts.py`（ArtifactWriter） |
| 隔离副本 | `deploy/backups/db_data_20261130_191242/` |
| 文件数 / 字节 | 237 / 213,097,057（203.23 MB），与盘点完全一致 |
| 删除 / 压缩 | **0 / 无**（纯 mv，可逆，回滚见副本内 ROLLBACK.md） |
| 移动后校验 | 237/237 全匹配；系统 `sha256sum -c` **236 OK / 0 FAILED / 0 WARNING** |
| 私钥 | 4 个随整体隔离保留，未销毁（阶段 B 二次确认后处置） |
| 特殊文件 | `mysql.sock`（0 字节 unix socket）按存在性+大小校验，不进哈希清单 |
| 证据 | 副本内 SHA256SUMS / RUNTIME_ASSETS.md / ROLLBACK.md、`DB_DATA_QUARANTINE_LATEST`、`test/data/s3_db_data_quarantine.json`、`s3_quarantine_verify.json`、`s3_screenshots.json` |
| 独立复核 | `test/s3_quarantine_verify.py` **16/16 PASS**（含幂等、manifest 未改写、scadalts 56 表空间完整） |
| 截图 | 72–74（真实浏览器渲染证据页，逐张复核） |
| 过程缺陷 | 首版 SHA256SUMS 为 CRLF 致 `sha256sum -c` 全失败 → 强制 LF 修正后复核全过（如实记录，未掩盖） |

**阶段 B 未执行**：D3 私钥销毁、D4 保留期（建议 30 天）、D5 tar.gz 均待用户
二次确认；阶段 B 专用 `db_data_purge.sh` 本轮不编写、不执行。
