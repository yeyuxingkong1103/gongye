# S3 阶段 A 测试与验证结果

> 测试时间：2026-11-30 19:12–19:20（GMT+8）；全部真实执行，不模拟、不预写。
> 验证对象：`deploy/db_data` → `deploy/backups/db_data_20261130_191242/` 归档隔离。

## 一、执行链路真实验证

| 步骤 | 命令/动作 | 实测结果 |
|---|---|---|
| dry-run | `DRY_RUN=1 bash deploy/db_data_quarantine.sh` | 237 files / 213,097,057 bytes / 8 pem（4 私钥）/ 1 special，未移动任何文件 |
| 真实隔离 | `bash deploy/db_data_quarantine.sh` | mv 成功，verify **237/237 all_ok=True**，source_absent=True，deleted=0 |
| 独立复核 | `python test/s3_quarantine_verify.py` | **16/16 PASS**（见第二节） |
| 幂等重跑 | 再次执行隔离脚本 | `already_quarantined`，未二次移动、未覆盖证据 |
| 规范化幂等 | `--normalize-sums` 两次 | 第一次 changed=true（CRLF→LF），第二次 changed=false |
| 回滚验证 | 未执行（保持隔离态） | `ROLLBACK.md` 已生成，命令经人工核读；不实际回滚以免破坏隔离状态 |

## 二、独立复核 16 项明细（`s3_quarantine_verify.json`）

| # | 检查项 | 结果 | 关键实测值 |
|---|---|---|---|
| 01 | 原路径 deploy/db_data 已消失 | PASS | exists=False |
| 02 | 隔离副本目录存在 | PASS | deploy/backups/db_data_20261130_191242 |
| 03 | LATEST 指针指向本次副本 | PASS | db_data_20261130_191242 |
| 04 | 副本文件数 = 237 + 3 证据 | PASS | actual=240 |
| 05 | 原始数据字节数一致 | PASS | total=213,124,282（差额为 3 个小证据文件） |
| 06 | SHA256SUMS 为 LF 且 236 条有效 | PASS | rows=236，CRLF=False |
| 07 | Python 独立重算 236 个哈希全匹配 | PASS | mismatched=0 |
| 08 | 系统 `sha256sum -c` 236 OK / 0 FAILED | PASS | ok=236 failed=0 warnings=0 rc=0 |
| 09 | JSON 清单摘要与文件实际哈希一致 | PASS | 54b206445344a22b… |
| 10 | socket 特殊文件随整体保留 | PASS | mysql.sock（0 字节）存在 |
| 11 | 4 个私钥仍在隔离副本（零删除） | PASS | ca-key/client-key/private_key/server-key |
| 12 | scadalts 56 张表空间文件完整 | PASS | files=56（唯一不可重建资产） |
| 13 | 证据 JSON 关键字段自洽 | PASS | deleted=0，checked=237，matched=237，all_ok=True |
| 14 | 隔离脚本幂等重跑不二次移动 | PASS | rc=0，status=already_quarantined |
| 15 | design/manifest.json 历史快照未改写 | PASS | git status 干净 |
| 16 | compose 仍挂载 ./db_data（未启动容器） | PASS | 下次启动按 MYSQL_DATABASE=scadalts 重建空库 |

## 三、发现并修复的缺陷

| 缺陷 | 现象（真实复现） | 修复 | 修复后 |
|---|---|---|---|
| SHA256SUMS 写成 CRLF | 系统 `sha256sum -c` 236 条全部 FAILED（`\r` 被并入文件名） | `write_sums()` 强制 LF + 新增 `--normalize-sums` 规范化 | 236 OK / 0 FAILED / 0 WARNING，JSON 摘要同步一致 |
| `mysql.sock` 无法按字节读取 | 逐文件哈希抛 OSError(Errno 22)（0 字节 unix socket） | `_digest()` 返回 kind=special，按存在性+大小校验，清单中以注释单列 | 236 条哈希 + 1 条特殊文件全部校验通过 |
| 脚本超 300 行 | 首版单文件 386 行，违反项目规范 | 拆分为 `s3_db_data_quarantine.py`(284) + `s3_quarantine_artifacts.py`(244) | 全部 ≤300 行，class 封装、带注释 |

## 四、截图证据（真实浏览器渲染，逐张复核）

| 编号 | 文件 | 内容 |
|---|---|---|
| 72 | `72-S3阶段A隔离总览.png` | 16/16 PASS、237 文件 / 203.23 MB、删除 0、隔离结果与复核表 |
| 73 | `73-S3清单与系统级校验.png` | SHA256SUMS 真实片段、系统 236 OK / 0 FAILED、私钥与 socket 说明 |
| 74 | `74-S3回滚与阶段B待确认.png` | 回滚命令、D1–D5 处置、阶段 B 待二次确认、影响范围 |

## 五、诚实边界

- 阶段 B（私钥销毁、保留期后压缩/销毁、tar.gz）**未执行**，需用户再次单独确认；
- 未实际执行回滚（避免破坏隔离态）；回滚命令已在 `ROLLBACK.md` 给出并核读；
- 未启动/停止任何 Docker 容器；未改写 `design/manifest.json`；
- 线上应用未受影响、未重新发布（仍为 v1.2.5）。
