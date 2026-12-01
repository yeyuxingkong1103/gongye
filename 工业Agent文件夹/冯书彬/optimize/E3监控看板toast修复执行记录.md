# E3 · T16 监控看板 toast 修复执行记录

> 执行时间：2026-11-30 21:3x–22:0x（GMT+8）
> 依据：`optimize/剩余任务清单.md` 执行序列 E3（T16）；用户「E2 认可，进入 E3」
> 规范：单文件 ≤300 行 / class 封装 / 关键逻辑注释 / 真实测试不伪造 / 历史不重写

## 一、缺陷与根因（真实复现在案，非沿用旧判断）

B3B4 记录只有现象：「线上监控看板刷新时一次性 toast『Cannot set properties
of null (setting 'textContent')』，数据渲染不受影响」，无堆栈。本轮不沿用
该判断，用真实浏览器复现定位：

- **根因**：`DiagnosisView.loadMeta()`（views-diagnosis.js 第 50 行）在
  `await /api/meta` 返回后直接 `container.querySelector('#engine-tag')
  .textContent = ...`。若 await 期间用户切换导航，`route()` 已
  `content.innerHTML = ''`，querySelector 返回 null 即抛 TypeError，
  被本方法 catch → `Ui.fail(err)` 转成错误 toast。引擎 tag 只是页面角落
  一个标签，主数据照常渲染 —— 与线上「一次性、数据不受影响」完全吻合。
- **复现方式（如实披露为构造时序）**：线上偶发难以抓拍，`test/e3_reproduce.py`
  用 CDP 在每个新文档注入「`#id` 选择器空结果堆栈收集器 + toast 观察器」，
  并用 sessionStorage 标记让 `/api/meta` 延迟 650ms，在其 await 期间真实
  切换 hash 导航，使竞态确定发生。这是真实浏览器里的真实异步执行与真实
  异常堆栈，不是模拟错误文本。
- **真实堆栈**（复现 JSON `test/data/e3_reproduce_before.json`）：
  `at DiagnosisView.loadMeta (…/js/views-diagnosis.js:50:17)`
  `at async DiagnosisView.render (…/js/views-diagnosis.js:30:5)`
- 自然刷新场景（不注入延迟）0 复现 —— 如实记录线上为偶发时序。
- 同类风险排查：全前端 `textContent=/innerHTML=` 写入点逐一核对，
  await 之后无保护写入共 10 余处（诊断/监控/工单/关于/知识库视图），
  本次一并纳入守卫。

## 二、修复方案（两层，最小侵入，不改任何 API）

| 层 | 实现 | 作用 |
|---|---|---|
| 视图代次 | `App.epoch` 每次路由渲染前递增；各视图 `render(container, epoch)` 记录代次，await 后 `epoch !== app.epoch` 即放弃写入 | 防过期视图写入新视图 DOM / 覆盖新内容 |
| 安全写入 | `Ui.alive(node)`（isConnected）、`Ui.setHtml/setText`（空节点或已移除节点静默跳过） | 防 null 写入抛 TypeError |

改动文件（行数均 ≤300）：
- `static/js/core.js`（173→195）：Ui 新增 alive / setHtml / setText
- `static/js/app.js`（139→146）：epoch 引入、route 传代次、`#page-title` 守卫
- `static/js/views-diagnosis.js`（226→242）：根因点修复 + renderResult /
  showTrace / search / submit 守卫（含 KnowledgeView）
- `static/js/views-monitor.js`（167→175）：load / queryTrace / AboutView 守卫
- `static/js/views-workorder.js`（125→132）：工单与 Badcase 视图守卫
- `static/js/views-auth.js`（93→94）：tab 切换防御性 setText

## 三、真实测试结果

| 验证 | 结果 |
|---|---|
| 修复前复现 | 竞态场景 **1 个目标 toast**，堆栈指向 views-diagnosis.js:50（截图 86 右上角红色提示）；自然刷新 0 复现 |
| 修复后同场景 | **0 错误 toast、0 null 写入**（`e3_reproduce_after.json`，截图 88 无任何提示） |
| Node `--check` | 7 个前端模块全量语法通过 |
| 历史 E2E 全流程 | **10/10**（真实注册→登录→引擎 tag 正常渲染→监控数据→旧口令被拒），截图 89–92 |
| B6 回归 | 43/43（含历史 API 29/29 + B1/B2 14/14 等价复跑） |
| B5 / B4 回归 | 37/37、21/21，后端零影响证明 |

截图 85–92 共 8 张逐张目视复核。87/88 字节相同（64909）属预期：修复后
错误消失，自然刷新与竞态场景终态均为同一监控看板画面；前后对比以
86（有 toast）vs 88（无 toast）成立，并有证据 JSON 的计数差异佐证。

## 四、过程缺陷（如实记录）

1. `box.innerHTML = '...' + rows + '</div>';` 改 `Ui.setHtml(box, ...)` 时
   **5 处遗漏收尾 `)`**（monitor×1、workorder×2、diagnosis×2），Node
   `--check` 全量校验定位后修复；均未进入任何提交。
2. 一次 Edit 误把 views-monitor.js 的 catch 块截断，读回受损区域后当场恢复。
3. 复现脚本设计两次收紧：只记 `#id` 选择器空结果（排除 `.toast-box`
   正常路径噪声）；87/88 字节相同经目视复核确认为预期而非采样错误。

## 五、诚实边界

- 线上偶发场景未在本环境自然复现，修复有效性由「构造竞态确定性复现 →
  修复后同场景归零 + 真实堆栈前后对比」证明；
- 线上仍为 v1.2.5，B5/B6/E3 均未发布，是否发布由用户确认；
- 前端无单元测试框架，守卫逻辑以 Node 语法校验 + 真实浏览器 E2E 覆盖。
