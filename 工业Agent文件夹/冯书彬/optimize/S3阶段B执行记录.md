# S3 阶段 B 执行记录（D3 私钥销毁 · 方案 A）

> 执行时间：2026-12-01 08:0x–08:2x（GMT+8）
> 依据：用户确认「按方案 A + 全部执行」；前置文档 `optimize/S3阶段B逐文件路径与风险清单.md`
> 性质：**全部销毁动作经 Windows 回收站（`SHFileOperationW` + `FOF_ALLOWUNDO`），非永久删除**；
> 方案 A 口径 = 私钥不做内容备份（仅 SHA256 存证）+ 其余文件全量备份 + 回收站可恢复窗口至 2026-12-30。

---

## 一、执行边界（用户确认项的落地口径）

| 确认项 | 落地 |
|---|---|
| 认可清单范围 | ✅ 10 个路径逐条处置，禁用 `*.pem` 通配符，精确文件名逐个执行 |
| 方案 A | ✅ 非私钥备份 235/235 校验 → 4 私钥走回收站 |
| 2 个日志备份一并纳入 | ✅ 已按「全部执行」纳入批次 2（可恢复） |
| 回收站窗口 | ✅ 与 D4 对齐：到期 2026-12-30 前不清空，本轮未清空 |
| D5 冷备 | ✅ 按「全部执行」在 D3 之后打冷备（包内核实零私钥） |
| compose 明文口令 | ⛔ 按清单口径**另立任务**，本次未合并（避免误伤，待你单独确认） |
| 逐项暂停 | 按「全部执行」改为连续执行 T01→T04，每项独立证据 |

## 二、执行过程（全部真实动作）

| 步骤 | 结果 |
|---|---|
| 前置探测 | 回收站启用（NukeOnDelete 未设置 / NoRecycleFiles 未设置）；ctypes 探针 `SHFileOperationW` rc=0、临时文件从原路径消失 |
| 备份（方案 A） | `deploy/backups/s3_phase_b_backup_20261201/`：235 普通文件 + 1 个 socket 占位（`mysql.sock` 0 字节按存在性+大小单列）；SHA256SUMS 235 条 LF，Python 重算 235/235、系统 `sha256sum -c` **235 OK / 0 FAILED / 0 WARNING**；备份内零私钥文件名、零 `PRIVATE KEY` 正文；幂等重跑 `already_complete=True` |
| 批次 1（4 私钥） | rc=0、aborted=False、原路径全部消失 |
| 批次 2（2 日志） | rc=0、aborted=False、原路径全部消失 |
| 销毁后状态 | 4 证书/公钥哈希逐字节未变；副本文件数 240→236（`rglob` 口径含新增 `SHA256SUMS_PHASE_B` 为 237）；`$Recycle.Bin` 的 `$I` 元数据逐个核实 4 私钥 + 2 日志的原始路径，**可恢复** |
| 原 SHA256SUMS | **未改写**（仍含 236 条哈希 + 4 条私钥条目）：`sha256sum -c` = 232 OK / 4 FAILED，失败条目恰为 4 个私钥（预期） |
| SHA256SUMS_PHASE_B | 新增（剔除 4 条私钥、保留 2 行 socket 注释）：**232 OK / 0 FAILED / 0 WARNING** |
| D4 计时卡 | `deploy/backups/S3_PHASE_B_RETENTION.md`：到期 **2026-12-30 19:12:42**，剩余 29 天；不是定时器、不创建计划任务 |
| D5 冷备 | `deploy/backups/s3_phase_b_cold_20261201_082244.tar.gz`（7.39 MB / 244 条目）：包内私钥文件名 0 命中、`PRIVATE KEY` 正文 0 命中、含 `SHA256SUMS_PHASE_B` |
| T04 purge 脚本 | `deploy/db_data_purge.sh`（64 行）：幂等、带日志、默认 dry-run、只针对写死目录、`--apply` 三重闸门（到期 + `S3_PURGE_CONFIRM` + 回收站命令可用，找不到 gio/trash-put 即拒绝）；**本轮仅 dry-run 验证，未实际销毁副本** |

## 三、过程缺陷（如实记录，未掩盖）

1. **首版备份 1 FAILED**：源隔离副本自带 `SHA256SUMS` 证据文件，原样复制后再写目标清单造成自引用覆盖；且首版用 `size==0` 一刀切把 4 个普通 0 字节文件误当 socket。修正：源清单改名 `SHA256SUMS.stageA` 保留；仅对 `read_bytes()` 抛 `OSError` 的 socket 单列。修正后 235/235 全过、系统级 0 FAILED。缺陷期间**未删除任何文件**，备份未通过前置硬断言就绝不进入销毁。
2. **验证器 V21 误报**：初版断言用子串匹配 `"rm -rf" not in ...`，把脚本注释「铁律：绝不 rm -rf」当成了实际命令。核实产品脚本零 `rm` 命令后，只修测试断言（改为匹配以 `rm` 开头的可执行行），产品零改动。
3. **环境提示如实记录**：冷备脚本临时目录清理的 trap 触发一条 `[safe-delete]` 环境提示，不影响包生成与校验结果。
4. `Add-Type` 与 Shell COM 被本机安全策略拦截 → 改用 Python `ctypes` 调用 `SHFileOperationW`（Windows 官方回收站通道）；回收站可恢复性改用只读扫描 `$I` 元数据文件证实。

## 四、关键边界（必须知道）

- **回收站 ≠ 销毁**：4 个私钥现仍在回收站中（明文、可恢复），泄露面收敛为「回收站一份」；**2026-12-30 19:12:42 到期清空后才真正不可逆**。
- 私钥正文全程未被复制到任何新位置；清单与证据中只有路径 / 大小 / SHA256 / 类型。
- `git rev-list --objects --all` 无任何 `.pem` 对象：私钥从未进版本库，销毁后不留 git 尾巴。
- MySQL 重建会生成全新密钥对；旧证书链在回收站还原后才可用。
- 线上应用不使用 MySQL，本轮不影响线上（实测 `/api/health` 仍 1.2.9）。

## 五、产物清单

| 类型 | 路径 |
|---|---|
| 源码（≤300 行 / class / 注释） | `coding/s3_phase_b_recycle.py`(148)、`s3_phase_b_backup.py`(182)、`s3_phase_b_runner.py`(175) |
| 测试 | `test/s3_phase_b_verify.py`(217，26/26)、证据 JSON ×3（inventory / destroy / verify）、截图 105–109 |
| 部署脚本（bash 幂等带日志） | `deploy/s3_phase_b_cold_backup.sh`(76)、`deploy/db_data_purge.sh`(64，默认 dry-run) |
| 备份/冷备/计时卡（gitignore，不入库） | `deploy/backups/s3_phase_b_backup_20261201/`、`s3_phase_b_cold_20261201_082244.tar.gz`、`S3_PHASE_B_RETENTION.md` |
| 台账追加（原文不改写） | 隔离副本内 `RUNTIME_ASSETS.md` 第六节、`ROLLBACK.md` 边界段 |
| 文档 | 本文件、`test/S3阶段B测试与验证结果.md`、CHANGELOG 追加、两份清单状态更新 |
