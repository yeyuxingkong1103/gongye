# version 同步至 1.2.9 · 测试与验证结果

> 日期：2026-12-01
> 用户约束：**回归脚本先不改** —— 本轮未修改任何 `test/*.py`。
> 所有数字来自真实命令输出，不模拟、不预写。

## 一、验证矩阵

| # | 验证项 | 方式 | 实测结果 | 判定 |
|---|---|---|---|---|
| 1 | 后端语法 | `py_compile` 3 个改动文件 | `PY_COMPILE OK` | PASS |
| 2 | 前端语法 | Node v22 ESM `--check` 全 7 个 js | 7/7 `SYNTAX OK` | PASS |
| 3 | `/api/health` version | 真实启动服务 + HTTP GET | `version: "1.2.9"` | PASS |
| 4 | `/api/meta` version | 同上 | `version: "1.2.9"` | PASS |
| 5 | HTTP `Server` 头 | 同上读取响应头 | `IndustrialAgent/1.2.9 Python/3.13.14` | PASS |
| 6 | 登录页版本号 | 真实 GET `/js/views-auth.js` | 含 `v1.2.9`，不含 `v1.2.5` | PASS |
| 7 | B6 全量回归 | `python test/b6_security_verify.py` | `SUMMARY 43/43 -> ALL PASS` | PASS |
| 8 | B5 三 profile | `python test/b5_auth_verify.py` | `SUMMARY 37/37 -> ALL PASS` | PASS |
| 9 | B4 持久化 | `python test/b4_persistence_verify.py` | `B4_VERIFY 21/21 -> PASS` | PASS |
| 10 | 行数规范 | Python `splitlines()` | 78 / 263 / 5 / 94，全部 ≤300 | PASS |
| 11 | 改动范围 | `git diff --stat` | 4 files changed, 4 insertions(+), 4 deletions(-) | PASS |

## 二、核心证据（真实 HTTP 响应）

```
PATH /api/health STATUS 200 SERVER_HEADER IndustrialAgent/1.2.9 Python/3.13.14
  {"ok": true, "data": {"status": "ok", "version": "1.2.9",
   "engine": "LOCAL_RULE_PROXY_NO_LLM", "port": 52192,
   "storage": "SQLITE_FILE", "live_models": false}}
PATH /api/meta STATUS 200 SERVER_HEADER IndustrialAgent/1.2.9 Python/3.13.14
  {"ok": true, "data": {"name": "工业设备故障智能诊断与工单管理平台",
   "version": "1.2.9", "engine": "LOCAL_RULE_PROXY_NO_LLM",
   "notice": "诊断推理为确定性本地代理，未接真实 LLM/SCADA/ERP/EAM"}}
```

结构化证据：`test/data/version_sync_evidence.json`
（`schema: version.sync/v1`，`all_version_129: true`，
含 three checks：health / meta / views-auth.js）。

## 三、回归脚本零改动的核对

事前逐文件检查 `test/*.py`，**未发现任何 `version == "1.2.5"` 硬断言**：

- `wo6_api_selftest.py:103-105` 健康检查：`s == 200 and status == "ok"`；
- `b1b2_verify.py:134-137` 健康检查：`s == 200 and status == "ok"`，
  `version` 仅出现在 `"status=%s version=%s"` 的 detail 文本中；
- `b5_auth_verify.py:146-158` 逐字等价：`/api/auth/config` 字段 dict 比对
  与 `Access-Control-Allow-Headers` 比对，均不含 version；
- `b6_security_verify.py:54-72` 等价层：复用上述两个验证器的
  `all_passed` / `total`，不比对响应体全文。

因此改 version 后回归仍全绿。这一点如实说明：**没有出现「因 version
变化而变红、再改脚本适配」的情形**，也没有为了让结果好看而修改任何
脚本或证据页。真正的语义变化是 health/meta 响应体逐字内容不再等于
线上 v1.2.5，已在 `optimize/version同步至1.2.9执行记录.md` 第五节记录。

## 四、复跑对证据文件的影响（如实记录）

复跑 3 套回归后，`git status` 显示 9 个既有 JSON 被真实运行产物刷新、
1 个新证据文件新增：

```
M test/data/b1b2_b5platform_verify.json      M test/data/b5_auth_verify.json
M test/data/b1b2_b6equiv_verify.json         M test/data/b5_platform_api_selftest.json
M test/data/b4_persistence_verify.json       M test/data/b6_equiv_api_selftest.json
M test/data/b6_log_redaction_evidence.json   M test/data/b6_security_verify.json
?? test/data/version_sync_evidence.json
```

其中 `b1b2_*_verify.json` 的 01 用例 detail 由 `version=1.2.5` 自然变为
`version=1.2.9`（验证器把实测值写进 detail，未改代码）。这些是**运行产物
刷新**，不是手工改写历史证据；历史提交中的旧版本仍保留在 git 历史中。

## 五、环境复位说明

B6 的 `I17a` 用例读取 `coding/webapp/logs/webapp.log` 中的历史明文行作为
「改造前真实缺陷证据」。该文件在 2026-11-30 发布前被可逆移动至
`logs/release_prepublish_20261130-221044/`，导致本轮初始状态 `MISSING`。
按字节从备份复制还原（内容未改写，`git check-ignore` 确认受忽略），
复跑结果 `I17a 历史明文行=2（均为未脱敏）` PASS。此举仅为让回归在
与历史相同环境下运行，不改写任何历史内容。

## 六、未覆盖 / 未执行项（诚实边界）

- **未重新发布上线**：本轮只改本地源码，线上 `/api/health` 仍为 1.2.5；
  未做线上探测、未采集新截图，故无新增截图编号（现有最大 98）。
- **未采集 CDP 截图**：改动为版本号字符串，不触及前端交互逻辑；
  前端改动（`views-auth.js` 副标题）已由真实 HTTP GET 校验文本，
  并由 Node 语法校验覆盖。
- **未更新历史证据页文本**：`test/b6_evidence_pages.py:214` 等处仍写
  「运行时 version 1.2.5」，属 B6 时期历史状态记录，按用户「回归脚本
  先不改」与「历史不重写」保留。
