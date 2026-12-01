# 工单02 · MVP最小闭环与白盒工作台

**一句话能力**：固定切块+纯Dense检索基线、100条黄金集（40短码/30多表/30高危）、28个Badcase三类缺陷抓包、Streamlit白盒Top3召回透视。

**测试**：10 passed ｜ **实测 Hit@3=0.77**（77/100，母胎目标 78.0%±2.0% 区间内）｜ 严格内容级 0.64 ｜ 硬性失败 23%

**强制交付物**（按 PDF 验收表）：
| # | 交付物 | 路径 | 要点 |
|---|---|---|---|
| 1 | MVP 最小运行闭环原型 | `wo02/src/mvp_rag/` + `app_mvp_debugger.py` | Streamlit 左右分栏；5 个预设 Badcase；一键打标写 `badcases_pool.jsonl`；真实运行截图 `wo02/docs/白盒工作台截图.png` |
| 2 | 基于故障推演的黄金测试集 | `data/golden_qa_v1.jsonl` | 100 条（40/30/30）；高危 30 条证据章节逐条核对修正 |
| 3 | 自动化压测脚本与原始日志 | `scripts/eval_pipeline.py` → `data/artifacts/eval_results_raw.json` | 异步并发 8；逐条 Top-3/分数/耗时/Token；含模拟 I/O 加速 3.3~7.3x（纯 CPU 无加速，如实记录） |
| 4 | 现场排雷与缺陷解剖报告 | `wo02/docs/WO-002-REPORT.pdf` + `.xlsx` | 28 例抓包；三类缺陷量化；02→03 改造映射与实测改善 |

**关键口径修正（2026-12-01）**：黄金集初版 30 条高危题统一误标《电气安全红线十条》，实际答案分散在应急预案/演练复盘/制度汇编/票样/案例库。逐条核对后高危类 Hit@3 0.30→0.667，总基线 0.66→0.77，落入 78±2 区间；修正前快照保留在 `data/artifacts/wo02_golden_v1_before_label_fix.jsonl`。查询语句未改。

**降级清单**：
- ⚠️ Embedding 后端：本机无 bge-large-zh 权重，默认 hash 向量降级；数字不代表 bge 真语义上限。
- ⚠️ LLM：批量评测走确定性离线回答；白盒可勾选真实 DeepSeek，但默认关闭以避免演示依赖网络。
- ⚠️ 母胎短码 ERR04/KM1/QF2/BF 教学库无原文，相关 Badcase 标 MOCK 扩展。
- ⚠️ 严格内容级命中 0.64：固定切块切碎表格/安全框，是真实缺陷，留待 03-1 锚点切块修复。

复现：
```bash
python wo02/src/golden.py                       # 重建黄金集
python scripts/eval_pipeline.py --concurrency 8 # 异步评测
streamlit run app_mvp_debugger.py --server.port 8501
python wo02/src/build_report.py                 # 重建 PDF/XLSX
```

详见 `docs/01-设计与实现.md`、`docs/02-测试结果.md`、`data/artifacts/`。
