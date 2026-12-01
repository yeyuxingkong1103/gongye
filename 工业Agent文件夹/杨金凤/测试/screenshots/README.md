# 测试效果截图

本目录的 6 张 PNG 截图来自**真实运行**测试脚本后的终端输出渲染，非绘制的模拟数据。生成时间：2026-11-30。

## 截图清单

| 截图 | 对应工单 | 测试内容 | 关键结果 |
|---|---|---|---|
| `01_retrieval_eval.png` | 02 / 03-2 | 205 条黄金测试集四方案检索评测 | Hit@3 0.483→0.644→0.707→**0.932**（超 91.7% 硬指标），MRR 0.898 |
| `02_quality_gate.png` | 05 | 25 条 Agent 端到端质量门禁 | **PASS**：Schema/安全/低置信转人工/注入拦截均 100%，工具错误 0% |
| `03_diagnosis_e2e.png` | 03 | ERR04 诊断 Agent 全链路 | 黑话改写识别 ERR04、置信度 0.407<0.75 转人工、LOTO 置顶、6 要素 JSON |
| `04_workorder_loop.png` | 03 / 04 | 工单闭环状态机 | 缺件预警→跨仓草稿→越权拦截→主管派工→6 态流转→专家复核飞轮 |
| `05_injection_defense.png` | 03 / 05 | 提示注入防护专项 | 5 条攻击全部剥离，LOTO 保留，绕过 0% |
| `06_whitebox_debugger.png` | 02 | MVP 白盒调试台 | 5 个可复现 Badcase 的 Top-3 召回与缺陷留痕 |

## 复现方式

```bash
cd 测试
python eval_mvp_pipeline.py            # 生成 01
python eval_gate.py --mode full        # 生成 02
cd ../研发
python main.py diagnose                # 生成 03
python main.py workorder               # 生成 04
python security_eval.py                # 生成 05
cd ../测试
python app_mvp_debugger.py --cli       # 生成 06
```

原始终端输出日志归档于 `../run_logs/`，可与截图中文字逐行核对。

## 口径说明

- 全部运行于本地零外部服务环境：Dense 为字符 n-gram 哈希向量，Reranker 为领域词加权规则，SCADA/ERP/EAM/LLM 均为 `MOCK`。
- 截图指标为该 MOCK 环境的真实实测值；生产环境须替换为 bge-large-zh / BGE Reranker 及真实系统后在同一 Golden Set 上重测。
- ERR04 为母胎港口场景，教学库（50 案例）无精确案例，系统保持低置信度并转人工，未将历史案例冒充当前故障。
