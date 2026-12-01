# version 字段同步至 1.2.9 · 执行记录

> 日期：2026-12-01
> 触发：用户「version 同步成 1.2.9，回归脚本先不改」
> 约束：逐项执行完毕后暂停；不得伪造实测；历史不重写；源码单文件 ≤300 行、
> class 封装、注释齐全；本轮**不修改任何回归脚本**。

## 一、决策背景

v1.2.9 于 2026-11-30 发布上线，但运行时 `/api/health` 的 `version` 字段仍为
`1.2.5` —— 这是 E1（B5）至 E3 期间为保持「默认零配置 API 响应逐字等价」
刻意保留的口径，并已在 `optimize/剩余任务清单.md` 第六节列为待决策项。
用户本次明确选择同步为 1.2.9，并要求回归脚本先不改。

## 二、改动清单（4 个文件，各 1 行）

| 文件 | 改动前 | 改动后 | 作用 |
|---|---|---|---|
| `coding/webapp/app/config.py:46` | `self.version = "1.2.5"` | `"1.2.9"` | `/api/health`、`/api/meta` 的唯一真值来源 |
| `coding/webapp/server.py:140` | `server_version = "IndustrialAgent/1.2.5"` | `"IndustrialAgent/1.2.9"` | HTTP `Server` 响应头 |
| `coding/webapp/static/js/views-auth.js:25` | `IndustrialAgent v1.2.5 · …` | `v1.2.9 · …` | 登录页副标题 |
| `coding/webapp/app/__init__.py:5` | `__version__ = "1.2.0"` | `"1.2.9"` | 包级版本元数据（原为更早期遗留值） |

未改动项（理由）：
- `static/js/app.js:74` 顶栏品牌为 `IndustrialAgent v1.2`（不含补丁号的系列
  标识，对新旧版本均成立），不属于版本号硬编码；
- `app/audit.py`、`app/auth_transport.py`、`static/js/auth-config.js`、
  `static/js/core.js` 注释中的「与线上 v1.2.5 逐字等价」属**历史设计口径
  说明**，按「历史不重写」保留；
- `test/` 目录所有 `.py` 脚本、证据页模板与 HTML **一行未改**；
- `design/CHANGELOG.md` 既有条目不重写，仅以「发布后补记」追加。

## 三、为何「回归脚本先不改」不会导致红项（事前核对）

逐文件核查 `test/*.py` 中与 version 相关的断言：

| 脚本 | 位置 | 实际断言 | 是否锁死 1.2.5 |
|---|---|---|---|
| `wo6_api_selftest.py` | 01 健康检查 | `status == "ok"` | 否 |
| `b1b2_verify.py` | 01 健康检查 | `status == "ok"`，version 仅进 detail 字符串 | 否 |
| `b5_auth_verify.py` | platform 逐字等价 | config 端点字段 + `Access-Control-Allow-Headers` | 否 |
| `b6_security_verify.py` | E01/E02 等价层 | 复用上述两个验证器的汇总结果 | 否 |
| `b6_evidence_pages.py` | 证据页文本 | 静态展示文字（历史证据页，非断言） | 否（非断言） |

结论：脚本中**不存在** `version == "1.2.5"` 硬断言。因此按用户要求
「先不改」后，改 version 不会让回归变红；但 `/api/health`、`/api/meta`
响应体的逐字内容确实变化，属于**语义基线变更**而非脚本失败，已如实记录，
未通过改脚本或改证据去粉饰。

## 四、真实验证结果（不模拟、不预写数字）

| 验证项 | 命令 / 方式 | 结果 |
|---|---|---|
| 后端语法 | `py_compile` config / `__init__` / server | OK |
| 前端语法 | Node v22 `node --input-type=module --check` 全 7 个 js | 7/7 SYNTAX OK |
| 运行时 version | 真实启动服务后 GET `/api/health`、`/api/meta` | 均 `version: "1.2.9"` |
| Server 头 | 同上读取响应头 | `IndustrialAgent/1.2.9 Python/3.13.14` |
| 登录页版本 | 真实 GET `/js/views-auth.js` | 含 v1.2.9、不含 v1.2.5 |
| B6 全量回归 | `python test/b6_security_verify.py` | **43/43 ALL PASS** |
| B5 三 profile | `python test/b5_auth_verify.py` | **37/37 ALL PASS** |
| B4 持久化 | `python test/b4_persistence_verify.py` | **21/21 PASS** |
| 行数规范 | Python `splitlines()` | 78 / 263 / 5 / 94，全部 ≤300 |

证据文件：`test/data/version_sync_evidence.json`（本轮真实探测）、
`test/data/b6_security_verify.json`、`b5_auth_verify.json`、
`b4_persistence_verify.json` 等（复跑真实产物）。

**环境复位（如实记录）**：B6 的 I17a 用例依赖
`coding/webapp/logs/webapp.log` 中的历史明文行；该文件在 2026-11-30
发布前被可逆移动至 `logs/release_prepublish_20261130-221044/`。
本轮按**字节复制**还原（内容未改写，且受 `.gitignore` 忽略），
使回归在与历史相同的环境下运行，避免把环境缺失误报成代码回归失败。

## 五、语义口径变化（诚实边界）

- E1–E3 的验收基线是「默认零配置 API 响应与线上 v1.2.5 逐字等价」，
  并以此支撑 B5 37/37、B6 43/43 的等价性结论。**本次改动主动终止该基线**：
  从此本地源码的 health/meta 响应与线上 v1.2.5 不再逐字一致。
- 历史测试文档、证据页（含 `b6_evidence_pages.py` 中「运行时 version
  1.2.5」的静态说明）记录的是当时状态，按「历史不重写」保留；如需更新
  应作为后续独立任务，本轮不触碰（与用户「回归脚本先不改」一致）。
- `test/data/` 下 9 个证据 JSON 因复跑被真实更新（其中
  `b1b2_*_verify.json` 的 detail 由 `version=1.2.5` 变为 `version=1.2.9`），
  属运行产物自然刷新，非手工改写。

## 六、当前状态与待决策

- 本地仓库：`main` 领先线上发布代码 1 个提交（本次 4 行改动 + 文档）。
- **线上仍是 1.2.5**：本轮**未重新发布**。要让线上 `/api/health` 显示
  1.2.9，必须再发布一次；平台无持久卷，发布将按 `seed.json` 重建线上
  业务数据（账号/工单/Trace 等运行时数据会清零，需先 B4 导出、发布后导入）。
- 未打新 Tag：沿用 `v1.2.9`，以「发布后补记」形式追加，避免与
  「同步成 1.2.9」产生版本号冲突。
- **待用户决策**：是否立即重新发布上线使 version 生效。

## 七、提交

`feat(version)` 源码分支 + `docs(version)` 证据文档分支，均 `--no-ff`
合并入 `main`；不打 Tag。详见 `git log`。
