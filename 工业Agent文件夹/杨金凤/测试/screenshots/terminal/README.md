# 终端运行效果图（20 张）

本目录 20 张 PNG 为**真实运行**各测试脚本/模块探针后的终端效果截图，命令提示符、输出文本与结果徽章均来自实际执行，未编造。生成时间：2026-11-30。

## 截图清单

| # | 场景 | 对应工单 | 终端命令 | 真实结果 |
|---|---|---|---|---|
| 01 | 知识工程构建 | 02/03 | `python main.py build` | 17 份资产 / 590 Parent-Child 块 / 277 五元组 |
| 02 | ERR04 端到端诊断 | 03 | `python main.py diagnose` | 置信度 0.407<0.75 转人工 / LOTO 置顶 / 6 要素 JSON |
| 03 | 工单闭环 | 03/04 | `python main.py workorder` | 缺件预警→越权拦截→派工→6 态流转→飞轮 |
| 04 | MCP 工具发现 | 04 | `python main.py mcp` | 3 个工具，写操作需审批，描述防注入 safe=True |
| 05 | 提示注入防护 | 03/05 | `python security_eval.py` | 5 条攻击全剥离，绕过 0% |
| 06 | 四方案检索评测 | 02/03-2 | `python eval_mvp_pipeline.py` | Hit@3 0.483→0.932，MRR 0.898 |
| 07 | 自动化质量门禁 | 05 | `python eval_gate.py --mode full` | PASS，25 条端到端抽样 |
| 08 | MVP 白盒调试台 | 02 | `python app_mvp_debugger.py --cli` | 5 个可复现 Badcase |
| 09 | 黄金测试集生成 | 02/05 | `python generate_golden_set.py` | 205 条（短码 100/多表 50/应急 54/注入 1） |
| 10 | 资产盘点探针 | 01/03 | `probes.py p_inventory` | 17 份 / 8 大目录 |
| 11 | 分块探针 | 02/03-2 | `probes.py p_chunks` | 固定 147 / 锚点 190 / Parent-Child 590 |
| 12 | 知识图谱探针 | 03 | `probes.py p_kg` | 50 案例 / 277 五元组 / 6 类关系 |
| 13 | 黑话改写探针 | 03 | `probes.py p_slang` | 16 条映射 / 7 条注入规则 / cache 命中 |
| 14 | SCADA 测点探针 | 03/04 | `probes.py p_scada` | 6 测点并发读取，标注 MOCK |
| 15 | SCADA 告警探针 | 03/04 | `probes.py p_alarms` | 活跃告警列表，标注 MOCK |
| 16 | ERP 备件探针 | 03/04 | `probes.py p_erp` | IGBT 缺件预警 + 跨仓调拨，25ms |
| 17 | 技师匹配探针 | 03/04 | `probes.py p_tech` | 资质硬过滤 + S/E/W/L 加权评分 |
| 18 | LOTO 安全校验探针 | 03/05 | `probes.py p_safety` | 缺 LOTO 判不合格强制重构 |
| 19 | 置信度决策探针 | 03 | `probes.py p_conf` | 高/中/低三档，低档转人工 |
| 20 | 缓存与 Trace 探针 | 05 | `probes.py p_cache_trace` | 缓存命中 True / 124 条 Trace |

## 复现方式

```bash
# 9 个现有脚本（研发/ 与 测试/ 目录下）
python main.py build        # 01
python main.py diagnose     # 02
python main.py workorder    # 03
python main.py mcp          # 04
python security_eval.py     # 05
python eval_mvp_pipeline.py # 06
python eval_gate.py --mode full  # 07
python app_mvp_debugger.py --cli # 08
python generate_golden_set.py    # 09

# 11 个模块探针：probes.py 随截图共同归档于 ../run_logs/ 对应的采集逻辑
# 输出日志（可逐行核对）见 ../run_logs/
```

## 口径说明

- 全部运行于本地零外部服务环境：Dense 为字符 n-gram 哈希向量，Reranker 为领域词加权规则，SCADA/ERP/EAM/LLM 均为 `MOCK`。截图指标为该环境真实实测值。
- 生产环境须替换 bge-large-zh / BGE Reranker 及真实外部系统后，在同一 Golden Set 上重测。
- ERR04 为母胎港口场景，教学库（50 案例）无精确案例，系统保持低置信度并转人工，未将历史案例冒充当前故障。
- 探针 02 输出较长，截图保留前 45 行并标注截断，完整输出见 `../run_logs/02_diagnose.log`。
