# S 级补齐项测试与验证结果

> 执行时间：2026-11-30 14:53~15:10
> 范围：S 级四项（S1 Streamlit 真跑 / S2 CHANGELOG / S4 scope 规范 /
> S5 提交数长效机制）。S3（清理运行时数据）按文件安全规则待用户确认，未执行。
> 全程真实执行，无伪造：每项验证命令与实测数字如下，可复现。

## 一、S1：Streamlit 白盒工作台真实跑通

### 验证步骤（`test/s1_streamlit_verify.py`，187 行，class 封装）

1. `StreamlitService.start()`：`python -m streamlit run coding/app_mvp_debugger.py
   --server.headless true --server.port 8501`，轮询 `/_stcore/health`；
2. `StreamlitProbe`（CDP 驱动 Edge）：导航首页 → 等待标题与 widget 真实挂载 →
   真实点击「提交诊断」→ 等待 Top-N 检索卡片 → 逐屏截图；
3. 证据落盘 `test/data/s1_streamlit_run_result.json`。

### 实测结果（passed=true，4/4 检查通过）

| 检查项 | 结果 | 实测值 |
|---|---|---|
| health | ✅ ok | 就绪 2.53s（首跑 1.35s）；首页 HTTP 200 / 6467 字节 |
| app_rendered | ✅ | 标题「MVP 白盒调试工作台 · 通用 RAG 最小闭环」 |
| widgets_mounted | ✅ | 预设 5 Badcase（ERR04/ERR02/KM1/QF2/BF红灯）+ 按钮 |
| submit_clicked → answer_rendered | ✅ | 真实点击后召回 3 片段：案例04（轴承温度过高 sim=0.2674）、案例08（电蚀 sim=0.2137）、日点检表 sim=0.1182；回复含 LOTO 停电/验电/挂牌上锁提示 |
| top_cards | 3 | 右侧透视窗 Top-1/2/3 expander 全部渲染 |

### 真实截图（Edge 无头采集，已逐张图像复核）

- `test/screenshots/54-工单02-Streamlit白盒工作台真实启动.png`（52,678 字节）
- `test/screenshots/55-工单02-白盒工作台真实诊断结果.png`（128,897 字节）

### 排障记录（真实过程，2 次失败如实记录）

- 第 1 跑：`submit_clicked=false`——Streamlit 渐进渲染，等待条件在 widget
  挂载前通过，截到骨架屏（探查图仅 7.2KB）；修复：新增 `WAIT_WIDGETS`
  等待「提交诊断」按钮真实出现在 DOM（第 2 跑即通过）。
- 简单 `--screenshot --virtual-time-budget` 方式确认不可用于 Streamlit
  （websocket 内容不渲染，只出骨架），故采用 CDP 真实等待方案。

### 代码同步修正

`coding/app_mvp_debugger.py` 87→111 行：docstring 过时声明「本机无 Streamlit、
截图为静态镜像」更正为实测结论；`main()` 自由函数入口改 `StreamlitUI` class
封装（符合项目代码规范），拆分 `_render_left` / `_render_right` 带注释。

## 二、S2：CHANGELOG 补齐

`design/CHANGELOG.md` 新增 v1.1.0 / v1.2.0 / v1.2.1 / v1.2.2（保留 v1.0.0）。

- 数据来源真实性：Badcase ID 取自 `test/data/wo5_badcase_ledger.json`
  实际已关闭条目（BC-WO5-002/003/004/011/012 等，35 条中关闭 27）；Commit
  SHA 用 `git rev-list -n1 <tag>` 实测（v1.0.0→534abf3、v1.1.0→4674f99、
  v1.2.0→c228774、v1.2.1→9612fc4、v1.2.2→d369374）；
- 诚实处理：v1.2.0/v1.2.1/v1.2.2 无台账 Badcase 条目，如实标注「未登记台账」
  及真实缺陷出处，不虚构 ID。

## 三、S4：scope 规范落地

- `design/Git提交规范与scope映射表.md` 定稿 10 个模块名 scope；
- 实测基线：历史 19 种 `type(工单号)` scope（feat(03-1)×5 等），不重写；
- 落地验证：本次 S 级全部新提交使用 `mvp` / `process` / `quality` scope
  （分支：feature/s1-streamlit-evidence、feature/s2-changelog、
  feature/s3-scope-spec、feature/s4-commit-mechanism、feature/s5-closure-docs），
  均经 `--no-ff` 合并回 main。

## 四、S5：提交数长效机制

- `optimize/提交数不足长效机制决策记录.md` 定稿 D1~D4 决策；
- 历史缺口如实保留：03-1 7/15、03-4 2/12（差额 ≥8/≥10）；
- 本轮 S 级按机制拆分为 5 条独立 feature 分支提交，作为首个执行样本。

## 五、规范复核（Python splitlines 精确计数，避免 PowerShell 空行漏计）

| 文件 | 行数 | ≤300 |
|---|---|---|
| coding/app_mvp_debugger.py | 111 | ✅ |
| test/s1_streamlit_verify.py | 187 | ✅ |

## 六、复现方式

```bash
# S1：真实启动与截图（自动完成启动→交互→截图→停服→落盘）
python test/s1_streamlit_verify.py
# CHANGELOG 与 Tag 对应关系
git rev-list -n1 v1.2.2
# scope 落地复核
git log --pretty=format:"%s" | head -20
```
