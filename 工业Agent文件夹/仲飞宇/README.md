# 工业设备故障智能诊断与工单管理 Agent — 9 工单完整交付

> 按工单逐个交付，每个工单独立走完「设计 → 研发 → 测试 → 优化 → 部署」五段式。
> 交付时间：2026-11-27

---

## 一、交付总览

| 工单 | 目录 | 核心主题 | 状态 |
|---|---|---|---|
| 工单01 | `工单01_产业认知与架构规格书/` | 母胎解构、3角色4痛点6ROI、数据盘点、Scada-LTS/ERP/EAM契约、PRD | ✅ |
| 工单02 | `工单02_MVP白盒调试台与黄金测试集/` | Streamlit白盒台、1024维HNSW、100条金测集、Hit@3 78%基线、三大缺陷Badcase | ✅ |
| 工单03-0 | `工单03-0_智能化总纲与综合验收/` | 四模块流水线、ERR04的15动作、9条一票否决、端到端综合验收 | ✅ |
| 工单03-1 | `工单03-1_工业多模态知识工程/` | MinerU/Qwen-VL/OCR、14字段抽取、锚点+Parent-Child分块、五元组图谱 | ✅ |
| 工单03-2 | `工单03-2_混合检索与知识图谱引擎/` | 黑话改写、Dense+BM25+RRF+Reranker、图谱增强、Hit@3≥91.7% | ✅ |
| 工单03-3 | `工单03-3_故障诊断Agent研发/` | LangGraph 12节点、State/Checkpoint、SCADA降级、置信度、注入防护、六字段JSON | ✅ |
| 工单03-4 | `工单03-4_智能工单与ERPEAM闭环/` | 工单Schema、ERP备件、EAM派工评分、状态机、MCP化、数据飞轮 | ✅ |
| 工单04 | `工单04_私有化部署与多端交付/` | vLLM、FP8/INT4、Docker、多端、灰度5%→50%→100%、并发3.2倍 | ✅ |
| 工单05 | `工单05_全链路监控与质量评测/` | Trace、Badcase四级六类、Ragas三指标、六字段Agent评测、eval_gate门禁 | ✅ |

**整体验收：9/9 工单通过**（详见 `验收报告.json`）

---

## 二、每工单的五段式结构

```
工单XX_xxx/
├── 00_工单说明.md              # 目标、任务清单、交付索引
├── 01_设计/
│   ├── 技术组件清单.md          # 组件/版本/职责/选型理由
│   ├── 技术架构设计.md          # 分层架构/数据流/设计决策
│   ├── 接口文档.md              # HTTP/JSON/Request/Response 全契约
│   ├── 流程图/                  # *.png + *.mmd 源文件
│   └── 思维导图/
├── 02_研发/                     # class 封装、详细中文注释、每文件 <300 行
├── 03_测试/
│   ├── 人工测试方案.md
│   ├── test_*.py                # unittest 自动化测试
│   ├── jmeter/*.jmx             # JMeter 压测脚本
│   ├── 性能测试报告.md
│   └── 截图/*.png               # ≥5 张真实运行截图
├── 04_优化/优化方案.md           # 瓶颈→根因→方案→收益→步骤→风险
└── 05_部署/
    ├── install.sh               # conda + CUDA + pip 安装
    ├── start.sh / stop.sh
    └── 部署说明.md
```

---

## 三、硬性标准落实

| 要求 | 落实情况 |
|---|---|
| 设计：技术组件/架构/流程图/思维导图/接口文档(HTTP,JSON,Req,Resp) | 9/9 工单齐全，图含 PNG + mmd 源文件 |
| 研发：详细注释 + 每 py <300 行 + class 封装 OOP | 全部 py <300 行（最大 298），AST 检查全含 class，中文注释齐全 |
| 测试：多截图 + 人工测试 + unittest + Jmeter QPS + 性能测试 | 每工单 ≥5 截图，unittest 共 160+ 用例全通过，JMX 齐全 |
| 优化：优化方案 | 每工单 ≥5 个优化点 |
| 部署：Linux shell / 安装(conda,cuda) / 启动 / 结束 | 每工单 install/start/stop.sh + 部署说明 |

---

## 四、核心演示入口（工单03-3）

```bash
cd 工单03-3_故障诊断Agent研发
# 1) 跑测试
python -m unittest discover -s 03_测试 -v

# 2) 启动诊断 API
cd 02_研发 && python diagnosis_api.py

# 3) 诊断 ERR04
curl -X POST http://127.0.0.1:8000/api/diagnosis -H "Content-Type: application/json" \
  -d '{"query":"主起升汇川变频器跳红灯报04，设备启动不了","device_id":"EQ-PORT-CRANE-03"}'
```

---

## 五、工具与验收

- `scripts/diagram_tool.py`：流程图/思维导图生成器（PIL，PNG + mmd 源文件）
- `scripts/verify_all.py`：9 工单五段式完整性验收 → `验收报告.json`
- `交付规范与模板.md`：统一交付标准

---

## 六、诚实标注

本项目为**离线教学演示**：LLM/Embedding/SCADA/Neo4j/Redis/MongoDB 等外部依赖采用可插拔适配器 + 确定性 Mock 降级。所有模拟数据显式标注 `data_status=MOCK`，性能数据来自本机真实测量，无法实测的 GPU/量化数据标注 `DEMO_ESTIMATED_NOT_MEASURED`。绝不把模拟数据伪装成真实现场采集或真实生产集成。

---

## 七、关于 `参考_旧版合并工程/`

该目录是早期"合并成一个大工程"版本的归档（app/data/docs 等），**不是本次按工单交付的内容**，仅供对照参考。正式交付是 9 个 `工单XX_*/` 独立目录。根目录残留的 `data/` 因被运行中的服务占用未能移入归档，可忽略。
