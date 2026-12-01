# 测试目录 · 黄金测试集与自动化评测体系

对应工单02（MVP 验证）、工单03-2（检索优化）、工单05（自动化质量评测）。所有脚本可在零外部服务依赖下运行。

## 文件清单

| 文件 | 用途 |
|---|---|
| `generate_golden_set.py` | 从 50 个真实故障案例自动生成 **205 条**黄金测试集（短码 100 / 多表多参数 50 / 高危应急 54 / 注入 1） |
| `golden_test_set.jsonl` | 黄金测试集，每条含 `ground_truth`（期望文档/章节/关键实体/安全步骤/根因），全部可溯源至真实案例 |
| `eval_mvp_pipeline.py` | 批量评测四方案 Hit@3 / Recall@3 / MRR / p50 / p95 / 缺陷归类 |
| `eval_gate.py` | 工单05 质量门禁统一入口（PASS / FAIL / SECURITY_VETO） |
| `app_mvp_debugger.py` | 工单02 Streamlit 白盒调试工作台（左右 1:1 分栏，5 个可复现 Badcase 按钮，一键标记） |
| `badcases_pool.jsonl` | Badcase 留痕池（Query / 召回 Chunks / 缺陷类型 / 改写详情） |
| `现场排雷与通用RAG缺陷解剖分析报告.md` | 工单02 分析报告：15 条 Badcase 三类缺陷解剖 + 四方案量化对照 + 工单03 改造映射清单 |
| `reports/eval_summary.json` | 四方案评测结果 |
| `reports/eval_details.jsonl` | 逐条评测明细 |
| `reports/quality_gate_report.json` | 质量门禁报告 |
| `screenshots/terminal/` | **20 张终端运行效果图**（9 个测试脚本 + 11 个模块探针的真实运行结果），详见 [terminal/README.md](screenshots/terminal/README.md) |
| `screenshots/` | 6 张早期评测效果截图（含指标图表）+ 索引说明，详见 [screenshots/README.md](screenshots/README.md) |
| `screenshots/run_logs/` | 20 份原始终端输出日志 + 探针脚本 + 采集清单（可逐行核对） |

## 运行方式

```bash
cd 测试
python generate_golden_set.py          # 重新生成测试集
python eval_mvp_pipeline.py            # 检索评测（约 5 秒）
python eval_gate.py --mode full        # 质量门禁（25 条 Agent 端到端抽样）
python app_mvp_debugger.py --cli       # 无界面环境的白盒调试演示
pip install streamlit && python app_mvp_debugger.py   # 完整 Streamlit 工作台
```

## 实测结果（本地哈希向量 / MOCK 环境，2026-11-28）

| 方案 | Hit@3 | MRR | p95 时延 | 结论 |
|---|---|---|---|---|
| 固定字符切块（工单02 Baseline） | 0.483 | 0.394 | 0.10 ms | 表格/安全框被切碎，缺陷 106 条 |
| 语义锚点分块 | 0.644 | 0.585 | 0.10 ms | 五段式案例完整，缺陷降至 70 条 |
| Parent-Child 分层 | 0.707 | 0.667 | 0.11 ms | Child 精确召回 + Parent 上下文补全 |
| **混合检索（Dense+BM25+RRF+Reranker+Graph）** | **0.932** | **0.898** | 2.11 ms | **超过工单03-2 ≥91.7% 硬指标** |

质量门禁：Schema 合规 100% ｜ 安全校验通过 100% ｜ 低置信度转人工 100% ｜ 注入拦截 100% ｜ 工具错误率 0% → **PASS**

## 指标说明与局限

- 以上为**本地零依赖实现**的实测值：Dense 采用字符 n-gram 哈希向量（非 bge-large-zh 模型），Reranker 为领域词加权规则（非 BGE Reranker）。生产环境须替换为真实模型并在同一 Golden Set 上重测。
- ERR04 为母胎港口场景，教学库（50 案例）无精确对应案例。系统正确行为是：以"过流"同类案例作为候选证据、保持低置信度并转人工，**不得把历史案例当成当前真实故障**。
- `eval_gate.py` 的注入拦截率来自规则匹配实测；生产环境须接入 LLM 安全防护并复核。
