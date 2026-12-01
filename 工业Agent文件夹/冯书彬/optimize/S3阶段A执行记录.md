# S3 阶段 A 执行记录（deploy/db_data 归档隔离）

> 执行时间：2026-11-30 19:12:42（GMT+8）
> 依据：`optimize/db_data清理与归档备份方案.md` 阶段 A + 用户确认「按阶段 A 开始清理」
> 性质：**纯移动、零删除、零压缩、完全可逆**；未启动/停止任何 Docker 容器。

---

## 一、执行方式与产物

| 项 | 值（实测） |
|---|---|
| 入口脚本 | `deploy/db_data_quarantine.sh`（幂等、带日志 `logs/db_data_quarantine.log`） |
| 核心模块 | `coding/s3_db_data_quarantine.py`（DbDataQuarantine，284 行）+ `coding/s3_quarantine_artifacts.py`（ArtifactWriter，244 行），均 class 封装、带注释、≤300 行 |
| 原路径 | `deploy/db_data/` → **已消失**（实测 `exists=False`） |
| 隔离副本 | `deploy/backups/db_data_20261130_191242/`（`deploy/backups/` 已被 .gitignore 忽略，不入库） |
| 文件数 / 字节 | **237 / 213,097,057（203.23 MB）**，与方案盘点完全一致 |
| 删除 / 压缩 | **0 / 无** |
| 副本内证据 | `SHA256SUMS`（236 条 + 2 行 socket 注释，LF）、`RUNTIME_ASSETS.md`（台账）、`ROLLBACK.md`（回滚说明） |
| 指针 | `deploy/backups/DB_DATA_QUARANTINE_LATEST`（与 B4 的 `webapp/LATEST` 互不干扰） |
| 入库证据 | `test/data/s3_db_data_quarantine.json`、`test/data/s3_quarantine_verify.json`、`test/data/s3_screenshots.json` |

## 二、校验结果（全部真实执行）

1. **移动前清单**：237 文件逐个 SHA256（`mysql.sock` 为 0 字节 unix socket，
   Windows 上无法按字节读取，按「存在性 + 大小」单独校验，不混入哈希清单）；
2. **移动后复核**：237/237 相对路径、字节数、SHA256 全匹配（`all_ok=True`）；
3. **系统级独立校验**：Git Bash `sha256sum -c SHA256SUMS` → **236 OK / 0 FAILED / 0 WARNING**；
4. **第三方复核器**：`test/s3_quarantine_verify.py` **16/16 PASS**——含源路径消失、
   副本完整（240 = 237 + 3 证据）、LF 清单、Python 独立重算、系统命令、
   JSON 摘要一致性、socket 保留、4 私钥保留、scadalts 56 张表空间完整、
   幂等重跑（`already_quarantined`，不二次移动）、`design/manifest.json`
   历史快照未改写、compose 挂载未变；
5. **幂等性**：隔离脚本与规范化命令重复执行均不改动任何文件（实测两次）。

## 三、过程缺陷（如实记录，未掩盖）

- 首版 `SHA256SUMS` 由 Python 在 Windows 写成 **CRLF**，系统 `sha256sum -c`
  把 `\r` 当作文件名一部分，**236 条全部 FAILED**；
- 修正：`write_sums()` 强制 LF（`open(newline="\n")`）+ 新增
  `normalize_sums()` 规范化入口（`--normalize-sums`，幂等），
  重新复核 **236 OK / 0 FAILED**；JSON 证据中清单摘要同步更新并复核一致。

## 四、决策点处置（D1–D5）

| # | 处置 |
|---|---|
| D1 | ✅ 用户确认，阶段 A 已执行 |
| D2 | 采用推荐位置 `deploy/backups/db_data_<时间戳>/` |
| D3 | 阶段 A **零删除**：4 个私钥（ca-key/server-key/client-key/private_key.pem）随整体隔离保留，未销毁、未外发；销毁留待阶段 B 二次确认 |
| D4 | 保留期建议 30 天；期间可随时 `mv` 回滚 |
| D5 | **本轮未打 tar.gz**：打包会再复制一份私钥、扩大泄露面，与「私钥不留存」冲突；待用户单独确认 |

## 五、阶段 B（未执行，需用户再次单独确认）

- D3 私钥从隔离副本单独销毁（MySQL 重建会自动生成新的一套）；
- D4 保留期到期后压缩或销毁整个隔离副本；
- 阶段 B 专用 `db_data_purge.sh` 本轮**不编写、不执行**；
  执行前会再次逐项列出受影响文件、给出校验结果并要求单独确认。

## 六、影响范围（实测）

- 工单01–06 源码、报告、`test/data/`、Web 应用 `seed.json` 均不依赖该目录；
- 线上 `industrial-fault-agent` 不使用 MySQL，本次隔离不影响线上服务
  （线上仍为 v1.2.5，本版本未重新发布）；
- `deploy/docker-compose.yml` 仍挂载 `./db_data:/var/lib/mysql`，
  下次 `docker compose up` 按 `MYSQL_DATABASE=scadalts` 重建空库（预期行为）；
- `design/manifest.json` 为 `v0.1-03-1` 历史快照，按「历史不重写」保持原样，
  当前运行时资产状态以 `deploy/backups/RUNTIME_ASSETS.md` 为准。

## 七、回滚（一次 mv，完全可逆）

```bash
cd "<项目根>"
mv "deploy/backups/db_data_20261130_191242" "deploy/db_data"
```

回滚后可用 `cd deploy/backups/db_data_20261130_191242 && sha256sum -c SHA256SUMS`
复核完整性；回滚前请确认 mysql 容器处于停止状态。

## 八、截图证据

- `72-S3阶段A隔离总览.png`：16/16 PASS、237 文件 / 203.23 MB、删除 0；
- `73-S3清单与系统级校验.png`：SHA256SUMS 真实片段 + 系统 236 OK / 0 FAILED；
- `74-S3回滚与阶段B待确认.png`：回滚命令、D1–D5 处置、阶段 B 待确认项。
