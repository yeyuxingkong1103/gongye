# 工单02 · 02_研发 模块说明

## 一、模块总览

| 文件 | 核心类 | 职责 |
|------|--------|------|
| `kb_chunks.py` | `Chunk` | 演示知识库切片数据（模拟 500/50 固定切块），刻意保留表格切断与安全首行丢失缺陷 |
| `mock_vector_db.py` | `MockVectorDB` | 纯向量检索：字符 n-gram 生成 1024 维向量 + Cosine Top-3；复现 ERR04→ERR02 语义漂移 |
| `golden_dataset.py` | `GoldenDataset` | 按 40%/30%/30% 生成 100 条黄金测试集并写入 jsonl |
| `mvp_debugger.py` | `MVPDebugger` | 白盒调试逻辑：问答、耗时/Token 统计、Badcase 打标留痕 |
| `eval_pipeline.py` | `EvalPipeline` | 异步批量评测、Hit@3 统计、缺陷归类、Badcase 抓包、报告落盘 |
| `app_mvp_debugger.py` | `DebuggerApp` | Streamlit 白盒调试台：左右 1:1 分栏，5 个 Badcase 按钮，一键打标 |
| `golden_test_set.jsonl` | — | 真实生成的 100 条金测集数据 |
| `badcases_pool.jsonl` | — | 真实抓包的 Badcase（≥20 条，三类齐全） |
| `eval_report.json` | — | 评测报告（演示基线，非真实 LLM 调用） |

## 二、运行方式

在 `02_研发/` 目录下执行：

```bash
# 1) 生成 100 条黄金测试集
python golden_dataset.py

# 2) 批量评测 + 生成 Badcase 池 + 报告
python eval_pipeline.py

# 3) 启动白盒调试台（需安装 streamlit）
streamlit run app_mvp_debugger.py

# 4) 验证纯向量检索漂移（ERR04 被召成 ERR02）
python mock_vector_db.py
```

## 三、设计要点

- **全部 class 封装**，每个 `.py` < 300 行，含详细中文注释与类型注解（`wc -l *.py` 可核验）。
- **零外部服务依赖**：向量库、LLM 生成均为本地确定性 Mock，便于离线演示；所有数值标注为"演示"。
- **可复现**：固定 seed=42，固定 hash 向量，固定知识库切片。
- **范围红线**：不实现黑话增强、混合检索、知识图谱、结构化诊断 Agent。

## 四、实测基线（演示数据）

| 指标 | 实测值 | 说明 |
|------|--------|------|
| Hit@3 | 0.80 | 位于 78.0%±2.0% 演示基线区间；规则裁判，非真实 LLM |
| 硬性检索失败率 | 20% | 归类 CODE_DRIFT / CHUNK_BROKEN / NO_ACTION |
| P95 时延 | < 2ms | 纯本机 Mock 检索测量；含生成的端到端目标 ≤8s |
| Badcase 抓包 | ≥20 条 | 三类缺陷齐全，含 Top-1 语义漂移补充抓包 |

## 五、AI 工具提效说明

- **DeepSeek/Qwen**：模仿一线电工口语，批量生成 100 条工业针对性金测集（本仓库以模板化 AI 整理结果落盘）。
- **Cursor + Streamlit**：快速生成左右分栏白盒调试台，可复现、可留痕。
- **自动化脚本**：`eval_pipeline.py` 异步跑完全集并自动归类，替代人工逐条统计。
